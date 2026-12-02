import os
import uuid

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils.text import slugify

from .choices import MenuCategory


def dish_image_path(instance, filename):
    """media/dishes/<dish-name>-<random>.<ext>, so uploads never overwrite each other."""
    ext = os.path.splitext(filename)[1].lower() or '.jpg'
    return f'dishes/{slugify(instance.name) or "dish"}-{uuid.uuid4().hex[:8]}{ext}'


class MenuItem(models.Model):
    """A dish in the catalog (the `menu_items` table)."""

    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    category = models.CharField(max_length=20, choices=MenuCategory.choices)
    is_available = models.BooleanField(default=True)
    # Estimated kcal in one plate. Empty means unknown (not zero), so it's left out of intake totals.
    calories = models.PositiveIntegerField(null=True, blank=True)
    # Picked from the bundled library (menu/dish_photos.py) or uploaded by an admin; optional.
    image = models.ImageField(upload_to=dish_image_path, blank=True)
    # Library photos need their credit shown next to them (CC BY / BY-SA). Empty for uploads.
    image_credit = models.CharField(max_length=255, blank=True)
    image_source_url = models.URLField(max_length=500, blank=True)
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
