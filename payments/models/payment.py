from django.db import models

from reservations.models import Reservation


class Payment(models.Model):
    """One attempt to pay for a reservation through a gateway (the `payments` table).

    A reservation can have several attempts (a student cancels on the bKash page and tries
    again); at most one of them ends up COMPLETED.
    """

    class Provider(models.TextChoices):
        BKASH = 'bkash', 'bKash'

    class Status(models.TextChoices):
        INITIATED = 'initiated', 'Initiated'  # sent to the gateway, student is on the bKash page
        COMPLETED = 'completed', 'Completed'  # money taken
        FAILED = 'failed', 'Failed'
        CANCELLED = 'cancelled', 'Cancelled'  # student cancelled on the bKash page
        REFUNDED = 'refunded', 'Refunded'

    reservation = models.ForeignKey(Reservation, on_delete=models.PROTECT, related_name='payments')
    provider = models.CharField(max_length=20, choices=Provider.choices, default=Provider.BKASH)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    # Our reference, sent to bKash as merchantInvoiceNumber.
    invoice_number = models.CharField(max_length=64, unique=True)
    # bKash's paymentID, set once the gateway accepts the create call.
    payment_id = models.CharField(max_length=128, unique=True, null=True, blank=True)
    trx_id = models.CharField('transaction ID', max_length=64, blank=True)
    customer_msisdn = models.CharField('payer wallet', max_length=20, blank=True)
    refund_trx_id = models.CharField('refund transaction ID', max_length=64, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.INITIATED)
    # Last message from the gateway (or from us), for support staff.
    status_message = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'payments'
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.invoice_number} – {self.amount} BDT ({self.get_status_display()})'
