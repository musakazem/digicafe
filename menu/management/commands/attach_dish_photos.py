"""Gives dishes without a photo the bundled photo of the same name (menu/dish_photos.py).

Leaves dishes that already have a photo alone. Safe to run again.
"""
from django.core.management.base import BaseCommand

from menu.dish_photos import photo_for_name
from menu.models import MenuItem
from menu.services import attach_stock_photo


class Command(BaseCommand):
    help = 'Attach bundled photos to dishes that have none, matching by dish name.'

    def handle(self, *args, **options):
        attached, missing = [], []
        for item in MenuItem.objects.filter(image=''):
            photo = photo_for_name(item.name)
            if photo:
                attach_stock_photo(item, photo.slug)
                attached.append(item.name)
            else:
                missing.append(item.name)
        self.stdout.write(self.style.SUCCESS(f'Attached photos to {len(attached)} dishes.'))
        if missing:
            self.stdout.write(f'No bundled photo for: {", ".join(missing)}')
