from django.core.validators import MinValueValidator
from django.db import models

from menu.models import MenuItem

from .donation_menu import DonationMenu


class DonationMenuItem(models.Model):
    """A catalog dish on a day's donation menu, with how many plates can be donated (the `donation_menu_items` table)."""

    donation_menu = models.ForeignKey(DonationMenu, on_delete=models.CASCADE, related_name='items')
    menu_item = models.ForeignKey(MenuItem, on_delete=models.PROTECT, related_name='+')
    available_quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    price_override = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)

    class Meta:
        db_table = 'donation_menu_items'
        constraints = [
            models.UniqueConstraint(fields=['donation_menu', 'menu_item'], name='unique_dish_per_donation_menu'),
        ]
        ordering = ['id']

    def __str__(self):
        return f'{self.menu_item} × {self.available_quantity} ({self.donation_menu})'

    @property
    def price(self):
        return self.price_override if self.price_override is not None else self.menu_item.price
