from django.core.validators import MinValueValidator
from django.db import models

from .daily_menu import DailyMenu
from .menu_item import MenuItem


class DailyMenuItem(models.Model):
    """A dish scheduled on a specific day's meal (the `daily_menu_items` table)."""

    daily_menu = models.ForeignKey(DailyMenu, on_delete=models.CASCADE, related_name='items')
    menu_item = models.ForeignKey(MenuItem, on_delete=models.PROTECT, related_name='+')
    available_quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    price_override = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)

    class Meta:
        db_table = 'daily_menu_items'
        constraints = [
            models.UniqueConstraint(fields=['daily_menu', 'menu_item'], name='unique_dish_per_meal'),
        ]
        ordering = ['id']

    def __str__(self):
        return f'{self.menu_item} × {self.available_quantity} ({self.daily_menu})'

    @property
    def price(self):
        return self.price_override if self.price_override is not None else self.menu_item.price
