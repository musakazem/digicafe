from datetime import date
from decimal import Decimal
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse

from menu.models import DailyMenu, DailyMenuItem, MenuItem
from reservations.models import Reservation
from reservations.services import cancel_reservation, make_reservation
from users.models import StudentProfile, User

from .gateway import CheckoutSession, GatewayError, PaymentResult, RefundResult, get_gateway
from .models import Payment
from .services import PaymentError, complete_payment, refund_payment, start_payment

WEDNESDAY = date(2026, 11, 18)
TOMORROW = date(2026, 11, 19)
CALLBACK = 'http://testserver/web/student/payments/bkash/callback/'


class FakeGateway:
    """Stands in for bKash. Set `execute_error` / `query_status` / `execute_status` to steer it."""

    def __init__(self):
        self.created = []
        self.executed = []
        self.execute_status = 'Completed'
        self.execute_error = None
        self.query_status = 'Initiated'
        self.create_error = None

    def create_payment(self, *, amount, payer_reference, invoice_number, callback_url):
        if self.create_error:
            raise self.create_error
        payment_id = f'PAY{len(self.created) + 1}'
        self.created.append({'amount': amount, 'invoice': invoice_number, 'callback': callback_url,
                             'payer': payer_reference})
        return CheckoutSession(payment_id=payment_id, redirect_url=f'https://sandbox.bka.sh/pay/{payment_id}')

    def execute_payment(self, payment_id):
        self.executed.append(payment_id)
        if self.execute_error:
            raise self.execute_error
        return PaymentResult(payment_id=payment_id, status=self.execute_status, trx_id='TRX123',
                             customer_msisdn='01770618575', message='Successful')

    def query_payment(self, payment_id):
        return PaymentResult(payment_id=payment_id, status=self.query_status)

    def refund(self, *, payment_id, trx_id, amount, reason=''):
        return RefundResult(refund_trx_id='RFD1', status='Completed')


def make_student(student_id='221014003'):
    user = User.objects.create_user(f'{student_id}@ulab.edu.bd', 'x', full_name='Student', role='student')
    return StudentProfile.objects.create(user=user, student_id=student_id, phone='01700000000')


@mock.patch('menu.calendar.today', return_value=WEDNESDAY)
class PaymentServiceTests(TestCase):
    def setUp(self):
        self.gateway = FakeGateway()
        patcher = mock.patch('payments.gateway.get_gateway', return_value=self.gateway)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.student = make_student()
        dish = MenuItem.objects.create(name='Chicken Biryani', price=Decimal('150'), category='lunch')
        menu = DailyMenu.objects.create(date=TOMORROW, meal_type='lunch', is_published=True)
        self.entry = DailyMenuItem.objects.create(daily_menu=menu, menu_item=dish, available_quantity=5)
        with mock.patch('menu.calendar.today', return_value=WEDNESDAY):
            self.reservation = make_reservation(student=self.student, daily_menu_item_id=self.entry.id,
                                                quantity=2, donation_amount=Decimal('20'))

    def start(self, student=None):
        return start_payment(student=student or self.student, reservation_id=self.reservation.id,
                             callback_url=CALLBACK)

    def test_start_records_payment_and_returns_checkout_url(self, _):
        payment, session = self.start()
        self.assertEqual(payment.amount, Decimal('320'))
        self.assertEqual(payment.payment_id, 'PAY1')
        self.assertEqual(payment.status, Payment.Status.INITIATED)
        self.assertEqual(session.redirect_url, 'https://sandbox.bka.sh/pay/PAY1')
        self.assertEqual(self.gateway.created[0]['invoice'], payment.invoice_number)
        self.assertEqual(self.gateway.created[0]['payer'], '01700000000')

    def test_success_callback_executes_and_marks_paid(self, _):
        self.start()
        payment = complete_payment(student=self.student, payment_id='PAY1', callback_status='success')
        self.assertEqual(payment.status, Payment.Status.COMPLETED)
        self.assertEqual((payment.trx_id, payment.customer_msisdn), ('TRX123', '01770618575'))
        self.reservation.refresh_from_db()
        self.assertEqual(self.reservation.status, Reservation.Status.PAID)
        self.assertRegex(self.reservation.pickup_code, r'^\d{6}$')

    def test_callback_twice_executes_once(self, _):
        self.start()
        complete_payment(student=self.student, payment_id='PAY1', callback_status='success')
        complete_payment(student=self.student, payment_id='PAY1', callback_status='success')
        self.assertEqual(self.gateway.executed, ['PAY1'])

    def test_cancel_and_failure_callbacks_do_not_execute(self, _):
        self.start()
        payment = complete_payment(student=self.student, payment_id='PAY1', callback_status='cancel')
        self.assertEqual(payment.status, Payment.Status.CANCELLED)
        self.start()
        payment = complete_payment(student=self.student, payment_id='PAY2', callback_status='failure')
        self.assertEqual(payment.status, Payment.Status.FAILED)
        self.assertEqual(self.gateway.executed, [])
        self.reservation.refresh_from_db()
        self.assertEqual(self.reservation.status, Reservation.Status.PENDING)

    def test_reservation_cancelled_while_on_bkash_is_not_charged(self, _):
        self.start()
        cancel_reservation(student=self.student, reservation_id=self.reservation.id)
        payment = complete_payment(student=self.student, payment_id='PAY1', callback_status='success')
        self.assertEqual(payment.status, Payment.Status.FAILED)
        self.assertEqual(self.gateway.executed, [])

    def test_execute_error_falls_back_to_query(self, _):
        self.start()
        self.gateway.execute_error = GatewayError('timeout')
        self.gateway.query_status = 'Completed'
        payment = complete_payment(student=self.student, payment_id='PAY1', callback_status='success')
        self.assertEqual(payment.status, Payment.Status.COMPLETED)
        self.reservation.refresh_from_db()
        self.assertEqual(self.reservation.status, Reservation.Status.PAID)

    def test_unsuccessful_execution_is_failed(self, _):
        self.start()
        self.gateway.execute_status = 'Failed'
        payment = complete_payment(student=self.student, payment_id='PAY1', callback_status='success')
        self.assertEqual(payment.status, Payment.Status.FAILED)
        self.reservation.refresh_from_db()
        self.assertEqual(self.reservation.status, Reservation.Status.PENDING)

    def test_gateway_down_on_start(self, _):
        self.gateway.create_error = GatewayError('connection refused')
        with self.assertRaisesMessage(PaymentError, 'Could not reach bKash'):
            self.start()
        self.assertEqual(Payment.objects.get().status, Payment.Status.FAILED)

    def test_only_pending_reservations_of_the_student(self, _):
        with self.assertRaisesMessage(PaymentError, 'Reservation not found'):
            self.start(student=make_student('221014004'))
        self.start()
        complete_payment(student=self.student, payment_id='PAY1', callback_status='success')
        with self.assertRaisesMessage(PaymentError, 'not waiting for payment'):
            self.start()

    def test_other_students_cannot_complete_a_payment(self, _):
        self.start()
        with self.assertRaisesMessage(PaymentError, 'Payment not found'):
            complete_payment(student=make_student('221014004'), payment_id='PAY1', callback_status='success')

    def test_refund(self, _):
        self.start()
        payment = complete_payment(student=self.student, payment_id='PAY1', callback_status='success')
        payment = refund_payment(payment=payment, reason='Cancelled')
        self.assertEqual((payment.status, payment.refund_trx_id), (Payment.Status.REFUNDED, 'RFD1'))
        with self.assertRaisesMessage(PaymentError, 'Only completed payments'):
            refund_payment(payment=payment)


@mock.patch('menu.calendar.today', return_value=WEDNESDAY)
class PaymentViewTests(TestCase):
    def setUp(self):
        self.gateway = FakeGateway()
        patcher = mock.patch('payments.gateway.get_gateway', return_value=self.gateway)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.student = make_student()
        self.client.force_login(self.student.user)
        dish = MenuItem.objects.create(name='Khichuri', price=Decimal('80'), category='breakfast')
        menu = DailyMenu.objects.create(date=TOMORROW, meal_type='breakfast', is_published=True)
        entry = DailyMenuItem.objects.create(daily_menu=menu, menu_item=dish, available_quantity=5)
        with mock.patch('menu.calendar.today', return_value=WEDNESDAY):
            self.reservation = make_reservation(student=self.student, daily_menu_item_id=entry.id, quantity=1)

    def test_reservations_page_shows_pay_button(self, _):
        response = self.client.get(reverse('web:student-reservations'))
        self.assertContains(response, reverse('web:pay-reservation', args=[self.reservation.id]))

    def test_pay_redirects_to_bkash_then_callback_marks_paid(self, _):
        response = self.client.post(reverse('web:pay-reservation', args=[self.reservation.id]))
        self.assertRedirects(response, 'https://sandbox.bka.sh/pay/PAY1', fetch_redirect_response=False)
        self.assertEqual(self.gateway.created[0]['callback'], CALLBACK)

        response = self.client.get(reverse('web:bkash-callback'), {'paymentID': 'PAY1', 'status': 'success'},
                                   follow=True)
        self.assertContains(response, 'Transaction ID: TRX123')
        self.reservation.refresh_from_db()
        code = self.reservation.pickup_code
        self.assertContains(response, f'Your pickup code is {code[:3]} {code[3:]}')
        self.reservation.refresh_from_db()
        self.assertEqual(self.reservation.status, Reservation.Status.PAID)

    def test_cancelled_on_bkash(self, _):
        self.client.post(reverse('web:pay-reservation', args=[self.reservation.id]))
        response = self.client.get(reverse('web:bkash-callback'), {'paymentID': 'PAY1', 'status': 'cancel'},
                                   follow=True)
        self.assertContains(response, 'Payment cancelled')


class GatewayConfigTests(TestCase):
    def tearDown(self):
        get_gateway.cache_clear()

    @override_settings(BKASH={'USERNAME': '', 'PASSWORD': '', 'APP_KEY': '', 'APP_SECRET': '', 'SANDBOX': True})
    def test_missing_credentials_are_reported(self):
        get_gateway.cache_clear()
        with self.assertRaisesMessage(Exception, 'BKASH_USERNAME'):
            get_gateway()
