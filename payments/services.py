"""Paying for reservations with bKash (spec Use Case 4) and refunding them (Use Case 5).

Flow (bKash Tokenized Checkout):
1. `start_payment` records a Payment and asks bKash for a checkout page; the student is
   sent to `session.redirect_url`.
2. bKash sends the student's browser back to our callback with `paymentID` and `status`
   (success / failure / cancel). `complete_payment` executes the payment, which is the step
   that actually takes the money, and marks the reservation PAID.

Raises PaymentError with a message that is safe to show to the student.
"""
import logging
import uuid
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from menu import calendar
from reservations.models import Reservation
from reservations.services import mark_paid

from . import gateway
from .gateway import CheckoutSession, GatewayError
from .models import Payment

logger = logging.getLogger(__name__)

#: bKash will not take less than this.
MIN_AMOUNT = Decimal('1')


class PaymentError(Exception):
    pass


def _new_invoice_number(reservation: Reservation) -> str:
    return f'DC-{reservation.pk}-{uuid.uuid4().hex[:8].upper()}'


def start_payment(*, student, reservation_id: int, callback_url: str) -> tuple[Payment, CheckoutSession]:
    """Creates a bKash payment for a pending reservation. Returns it and where to send the student."""
    with transaction.atomic():
        reservation = (
            Reservation.objects.select_for_update()
            .filter(pk=reservation_id, student=student)
            .first()
        )
        if reservation is None:
            raise PaymentError('Reservation not found.')
        if reservation.status != Reservation.Status.PENDING:
            raise PaymentError('This reservation is not waiting for payment.')
        if reservation.reservation_date < calendar.today():
            raise PaymentError('That meal has already been served.')
        amount = reservation.amount_due
        if amount < MIN_AMOUNT:
            raise PaymentError('There is nothing to pay for this reservation.')
        payment = Payment.objects.create(
            reservation=reservation,
            amount=amount,
            invoice_number=_new_invoice_number(reservation),
        )

    # Talk to bKash outside the transaction so we don't hold row locks during a network call.
    try:
        session = gateway.get_gateway().create_payment(
            amount=amount,
            payer_reference=student.phone or student.student_id,
            invoice_number=payment.invoice_number,
            callback_url=callback_url,
        )
    except GatewayError as exc:
        logger.warning('bKash create failed for %s: %s', payment.invoice_number, exc)
        payment.status = Payment.Status.FAILED
        payment.status_message = str(exc)[:255]
        payment.save(update_fields=['status', 'status_message', 'updated_at'])
        raise PaymentError('Could not reach bKash. Please try again in a moment.') from exc

    payment.payment_id = session.payment_id
    payment.save(update_fields=['payment_id', 'updated_at'])
    return payment, session


@transaction.atomic
def complete_payment(*, student, payment_id: str, callback_status: str) -> Payment:
    """Handles bKash's callback. Safe to call twice for the same payment (e.g. a page refresh)."""
    payment = (
        Payment.objects.select_for_update()
        .select_related('reservation')
        .filter(payment_id=payment_id, reservation__student=student)
        .first()
    )
    if payment is None:
        raise PaymentError('Payment not found.')
    if payment.status != Payment.Status.INITIATED:
        return payment  # already handled

    if callback_status != 'success':
        payment.status = Payment.Status.CANCELLED if callback_status == 'cancel' else Payment.Status.FAILED
        payment.status_message = f'bKash callback: {callback_status}'[:255]
        payment.save(update_fields=['status', 'status_message', 'updated_at'])
        return payment

    reservation = Reservation.objects.select_for_update().get(pk=payment.reservation_id)
    if reservation.status != Reservation.Status.PENDING:
        # Cancelled (or paid by another attempt) while the student was on bKash. We have not
        # executed the payment, so no money was taken.
        payment.status = Payment.Status.FAILED
        payment.status_message = 'Reservation was no longer waiting for payment; not executed.'
        payment.save(update_fields=['status', 'status_message', 'updated_at'])
        return payment

    bkash = gateway.get_gateway()
    try:
        result = bkash.execute_payment(payment_id)
    except GatewayError as exc:
        # bKash advises querying when execute errors or times out: it may have gone through.
        logger.warning('bKash execute failed for %s, querying: %s', payment_id, exc)
        try:
            result = bkash.query_payment(payment_id)
        except GatewayError as query_exc:
            logger.error('bKash query failed for %s: %s', payment_id, query_exc)
            payment.status_message = f'Execute and query failed: {query_exc}'[:255]
            payment.save(update_fields=['status_message', 'updated_at'])
            raise PaymentError(
                "We couldn't confirm your payment with bKash. If money was taken, contact the cafe."
            ) from query_exc

    payment.status_message = result.message[:255]
    if result.is_complete:
        payment.status = Payment.Status.COMPLETED
        payment.trx_id = result.trx_id
        payment.customer_msisdn = result.customer_msisdn
        payment.completed_at = timezone.now()
        mark_paid(reservation)  # also gives it its pickup code
    else:
        payment.status = Payment.Status.FAILED
    payment.save()
    return payment


@transaction.atomic
def refund_payment(*, payment: Payment, reason: str = '') -> Payment:
    """Refunds a completed payment in full. Wiring this into cancelling a paid reservation
    (restocking plates, refund deadlines) is Use Case 5 and not decided yet."""
    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    if payment.status != Payment.Status.COMPLETED:
        raise PaymentError('Only completed payments can be refunded.')
    if not payment.trx_id:
        raise PaymentError('This payment has no bKash transaction ID; refund it from the bKash merchant panel.')
    try:
        result = gateway.get_gateway().refund(
            payment_id=payment.payment_id, trx_id=payment.trx_id, amount=payment.amount, reason=reason
        )
    except GatewayError as exc:
        raise PaymentError(f'bKash refused the refund: {exc}') from exc
    if not result.is_complete:
        raise PaymentError(f'bKash refund status: {result.status}')
    payment.status = Payment.Status.REFUNDED
    payment.refund_trx_id = result.refund_trx_id
    payment.save(update_fields=['status', 'refund_trx_id', 'updated_at'])
    return payment
