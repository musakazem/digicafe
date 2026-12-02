from django.conf import settings
from django.db import models

from .choices import MealType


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
