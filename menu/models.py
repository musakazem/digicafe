from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models


class MealType(models.TextChoices):
    BREAKFAST = 'breakfast', 'Breakfast'
    LUNCH = 'lunch', 'Lunch'


class MenuCategory(models.TextChoices):
    """Every dish is a breakfast dish or a lunch dish (the cafeteria's two meals)."""

    BREAKFAST = 'breakfast', 'Breakfast'
    LUNCH = 'lunch', 'Lunch'


class MenuItem(models.Model):
    """A dish in the catalog (the `menu_items` table)."""

    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    category = models.CharField(max_length=20, choices=MenuCategory.choices)
    is_available = models.BooleanField(default=True)
    # Nullable so seeded demo dishes and dishes from deleted admins can exist.
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'menu_items'
        ordering = ['name']

    def __str__(self):
        return self.name


class DailyMenu(models.Model):
    """One meal on one date, e.g. lunch on 2026-11-05 (the `daily_menu` table)."""

    date = models.DateField()
    meal_type = models.CharField(max_length=20, choices=MealType.choices)
    is_published = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'daily_menu'
        constraints = [models.UniqueConstraint(fields=['date', 'meal_type'], name='unique_meal_per_day')]
        ordering = ['date', 'meal_type']

    def __str__(self):
        return f'{self.get_meal_type_display()} on {self.date}'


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
