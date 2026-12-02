from django.conf import settings
from django.db import models


class DonationMenu(models.Model):
    """The dishes that can be donated on one date (the `donation_menu` table).

    Unlike the weekly menu there is one list per day, not one per meal, and admins plan it
    only for today and tomorrow (donations.services.donation_days).
    """

    date = models.DateField(unique=True)
    is_published = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'donation_menu'
        ordering = ['date']

    def __str__(self):
        return f'Donation menu on {self.date}'
