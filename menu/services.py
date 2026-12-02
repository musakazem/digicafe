"""Menu rules, shared by every interface (template views today, DRF endpoints later).

Python port of the React app's src/services/menu-service.ts. Functions raise MenuError
with a message that is safe to show to the admin.
"""
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path

from django.core.files import File
from django.core.files.base import ContentFile
from PIL import Image, ImageOps
from django.db import IntegrityError, transaction
from django.db.models import Prefetch

from . import calendar
from .dish_photos import BY_SLUG
from .models import DailyMenu, DailyMenuItem, MenuItem

STATIC_DIR = Path(__file__).resolve().parent / 'static'


class MenuError(Exception):
    pass


def available_menu_items():
    return MenuItem.objects.filter(is_available=True)


def daily_menus_between(start: date, end: date):
    """Daily menus between two dates (inclusive), with their items and dishes loaded."""
    items = DailyMenuItem.objects.select_related('menu_item')
    return DailyMenu.objects.filter(date__range=(start, end)).prefetch_related(
        Prefetch('items', queryset=items)
    )


@transaction.atomic
def create_menu_item(*, name, price, category, description='', user=None, calories: int | None = None,
                     photo=None, stock_photo: str = '') -> MenuItem:
    """Adds a dish to the catalog.

    `photo` is an uploaded image file; `stock_photo` is the slug of a bundled photo
    (menu/dish_photos.py). Both are optional, and an upload wins if both are given.
    `calories` is the estimated kcal in one plate; None means unknown.
    """
    name = name.strip()
    if MenuItem.objects.filter(name__iexact=name).exists():
        raise MenuError(f'"{name}" is already in the catalog. Pick it from the list instead.')
    if calories is not None and calories < 0:
        raise MenuError('Calories cannot be negative.')
    if stock_photo and not photo and stock_photo not in BY_SLUG:
        raise MenuError('That photo is not in the library.')
    item = MenuItem.objects.create(
        name=name, description=description.strip(), price=price, category=category,
        calories=calories, created_by=user,
    )
    if photo:
        attach_uploaded_photo(item, photo)
    elif stock_photo:
        attach_stock_photo(item, stock_photo)
    return item


#: Highest kcal per plate an admin can enter; anything above is almost certainly a typo.
MAX_CALORIES = 5000


def set_dish_calories(item_id: int, calories: int | None) -> MenuItem:
    """Sets (or with None, clears) a dish's estimated kcal per plate.

    Calorie intake is worked out from the dish's current figure, so this also changes the
    totals students see for meals they've already paid for.
    """
    if calories is not None and not 0 <= calories <= MAX_CALORIES:
        raise MenuError(f'Calories must be between 0 and {MAX_CALORIES:,} kcal.')
    item = MenuItem.objects.filter(pk=item_id).first()
    if item is None:
        raise MenuError('Dish not found.')
    item.calories = calories
    item.save(update_fields=['calories'])
    return item


def attach_stock_photo(item: MenuItem, slug: str) -> None:
    """Copies a bundled photo into the dish's image (media/dishes/) and records its credit."""
    photo = BY_SLUG[slug]
    item.image_credit = photo.credit_line
    item.image_source_url = photo.source
    with open(STATIC_DIR / photo.static_path, 'rb') as fh:
        item.image.save(f'{slug}.jpg', File(fh))  # also saves the credit fields


#: Uploaded photos are scaled down to fit in this many pixels, so menu pages stay light.
MAX_PHOTO_SIDE = 1200


def attach_uploaded_photo(item: MenuItem, upload) -> None:
    """Saves an admin's photo as a JPEG no larger than MAX_PHOTO_SIDE, without its metadata."""
    upload.seek(0)
    with Image.open(upload) as im:
        im = ImageOps.exif_transpose(im)  # phone photos store rotation in EXIF
        if im.mode in ('RGBA', 'LA', 'P'):
            im = im.convert('RGBA')
            background = Image.new('RGB', im.size, 'white')
            background.paste(im, mask=im.getchannel('A'))
            im = background
        else:
            im = im.convert('RGB')
        im.thumbnail((MAX_PHOTO_SIDE, MAX_PHOTO_SIDE))
        out = BytesIO()
        im.save(out, 'JPEG', quality=85, optimize=True, progressive=True)
    item.image_credit = ''
    item.image_source_url = ''
    item.image.save('photo.jpg', ContentFile(out.getvalue()))


@transaction.atomic
def add_daily_menu_item(
    *,
    date: date,
    meal_type: str,
    available_quantity: int,
    price_override: Decimal | None = None,
    menu_item: MenuItem | None = None,
    new_menu_item: dict | None = None,
    user=None,
) -> DailyMenuItem:
    """Adds a dish to a day's meal, creating the daily menu (and catalog item) if needed."""
    if not calendar.is_planning_day(date):
        raise MenuError(
            f'Menus can only be planned for working days up to {calendar.PLANNING_DAYS_AHEAD} days ahead.'
        )
    if new_menu_item:
        menu_item = create_menu_item(**new_menu_item, user=user)
    if menu_item is None:
        raise MenuError('Choose a menu item.')

    menu, _ = DailyMenu.objects.get_or_create(
        date=date, meal_type=meal_type, defaults={'created_by': user}
    )
    if menu.items.filter(menu_item=menu_item).exists():
        raise MenuError('That item is already on this menu.')
    try:
        with transaction.atomic():
            return DailyMenuItem.objects.create(
                daily_menu=menu,
                menu_item=menu_item,
                available_quantity=available_quantity,
                price_override=price_override,
            )
    except IntegrityError:  # two admins adding the same dish at the same moment
        raise MenuError('That item is already on this menu.')


@transaction.atomic
def remove_daily_menu_item(daily_menu_item_id: int) -> None:
    entry = (
        DailyMenuItem.objects.select_related('daily_menu')
        .select_for_update()
        .filter(pk=daily_menu_item_id)
        .first()
    )
    if entry is None:
        return
    if entry.daily_menu.is_published:
        raise MenuError('Items cannot be removed from a published menu.')
    entry.delete()


@transaction.atomic
def publish_daily_menu(daily_menu_id: int) -> DailyMenu:
    menu = DailyMenu.objects.select_for_update().filter(pk=daily_menu_id).first()
    if menu is None:
        raise MenuError('Menu not found.')
    if not menu.items.exists():
        raise MenuError('Add at least one item before publishing.')
    menu.is_published = True
    menu.save(update_fields=['is_published'])
    return menu
