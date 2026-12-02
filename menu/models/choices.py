from django.db import models


class MealType(models.TextChoices):
    BREAKFAST = 'breakfast', 'Breakfast'
    LUNCH = 'lunch', 'Lunch'


class MenuCategory(models.TextChoices):
    """Every dish is a breakfast dish or a lunch dish (the cafeteria's two meals)."""

    BREAKFAST = 'breakfast', 'Breakfast'
    LUNCH = 'lunch', 'Lunch'
