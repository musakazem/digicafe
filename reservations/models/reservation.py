from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from menu.models import DailyMenuItem
from users.models import StudentProfile


class Reservation(models.Model):
    """A student's order for a dish on a day's menu (the `reservations` table)."""

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'  # reserved, waiting for payment
        PAID = 'paid', 'Paid'
        COMPLETED = 'completed', 'Completed'  # picked up
        CANCELLED = 'cancelled', 'Cancelled'
        REFUNDED = 'refunded', 'Refunded'

    student = models.ForeignKey(StudentProfile, on_delete=models.PROTECT, related_name='reservations')
    daily_menu_item = models.ForeignKey(DailyMenuItem, on_delete=models.PROTECT, related_name='reservations')
    quantity = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])
    # Price of the plates at the time of reserving (price_override or the dish's price × quantity).
    total_amount = models.DecimalField(max_digits=10, decimal_places=2)
    donation_amount = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal('0'), validators=[MinValueValidator(0)]
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    # The day the meal is served (the daily menu's date).
    reservation_date = models.DateField()
    pickup_time = models.TimeField(null=True, blank=True)
    # Six digits the student shows at the counter, given when the order is paid. Unique among paid
    # orders, so an admin can find the order from the code alone; kept after pickup as a record.
    pickup_code = models.CharField(max_length=6, blank=True, default='')
    picked_up_at = models.DateTimeField(null=True, blank=True)
    picked_up_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'reservations'
        ordering = ['-reservation_date', '-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['pickup_code'],
                condition=models.Q(status='paid') & ~models.Q(pickup_code=''),
                name='unique_pickup_code_while_paid',
            ),
        ]

    def __str__(self):
        return f'{self.student} – {self.daily_menu_item.menu_item} × {self.quantity} ({self.get_status_display()})'

    @property
    def amount_due(self):
        """What the student will pay: the plates plus any donation."""
        return self.total_amount + self.donation_amount
