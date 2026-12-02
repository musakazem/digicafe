"""Gives dishes without a calorie figure the estimate for the same name (menu/dish_calories.py).

Leaves dishes that already have calories alone. Safe to run again.
"""
from django.core.management.base import BaseCommand

from menu.dish_calories import calories_for_name
from menu.models import MenuItem


class Command(BaseCommand):
    help = 'Fill in estimated calories for dishes that have none, matching by dish name.'

    def handle(self, *args, **options):
        filled, missing = [], []
        for item in MenuItem.objects.filter(calories__isnull=True):
            kcal = calories_for_name(item.name)
            if kcal is None:
                missing.append(item.name)
                continue
            item.calories = kcal
            item.save(update_fields=['calories'])
            filled.append(item.name)
        self.stdout.write(self.style.SUCCESS(f'Filled in calories for {len(filled)} dishes.'))
        if missing:
            self.stdout.write(f'No estimate for: {", ".join(missing)}')
