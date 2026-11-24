"""Menu rules, shared by every interface (template views today, DRF endpoints later).

Python port of the React app's src/services/menu-service.ts. Functions raise MenuError
with a message that is safe to show to the admin.
"""
from datetime import date
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Prefetch

from . import calendar
from .models import DailyMenu, DailyMenuItem, MenuItem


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
def create_menu_item(*, name, price, category, description='', user=None) -> MenuItem:
    name = name.strip()
    if MenuItem.objects.filter(name__iexact=name).exists():
        raise MenuError(f'"{name}" is already in the catalog. Pick it from the list instead.')
    return MenuItem.objects.create(
        name=name, description=description.strip(), price=price, category=category, created_by=user
    )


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
