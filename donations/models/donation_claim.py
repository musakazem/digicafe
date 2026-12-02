from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from users.models import OrganizationProfile

from .donation_menu_item import DonationMenuItem


class DonationClaim(models.Model):
    """A partner organization's reservation of donated plates (the `donation_claims` table).

    Claims are free, so they get their 6-digit pickup code straight away. At the counter an admin
    enters the code on the Pickup page, the same as for students' paid orders.
    """

    class Status(models.TextChoices):
        RESERVED = 'reserved', 'Reserved'  # has a pickup code, waiting to be collected
        COMPLETED = 'completed', 'Picked up'
        CANCELLED = 'cancelled', 'Cancelled'

    organization = models.ForeignKey(OrganizationProfile, on_delete=models.PROTECT, related_name='claims')
    donation_menu_item = models.ForeignKey(DonationMenuItem, on_delete=models.PROTECT, related_name='claims')
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.RESERVED)
    # The day the plates are collected (the donation menu's date).
    claim_date = models.DateField()
    # Unique among reserved claims and paid student orders (reservations.services.draw_pickup_code).
    pickup_code = models.CharField(max_length=6, blank=True, default='')
    picked_up_at = models.DateTimeField(null=True, blank=True)
    picked_up_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'donation_claims'
        ordering = ['-claim_date', '-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['pickup_code'],
                condition=models.Q(status='reserved') & ~models.Q(pickup_code=''),
                name='unique_claim_code_while_reserved',
            ),
        ]

    def __str__(self):
        return f'{self.organization} – {self.donation_menu_item.menu_item} × {self.quantity} ({self.get_status_display()})'
