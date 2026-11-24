from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase

from . import calendar
from .models import DailyMenu, MenuItem
from .services import MenuError, add_daily_menu_item, publish_daily_menu, remove_daily_menu_item

WEDNESDAY = date(2026, 11, 18)


def frozen_today(day):
    return mock.patch('menu.calendar.today', return_value=day)


class CalendarTests(TestCase):
    def test_working_days_are_sunday_to_thursday(self):
        names = [d.strftime('%a') for d in calendar.working_days_of_week() if calendar.is_working_day(d)]
        self.assertEqual(names, ['Sun', 'Mon', 'Tue', 'Wed', 'Thu'])

    def test_current_week_midweek(self):
        with frozen_today(WEDNESDAY):
            self.assertEqual(calendar.working_days_of_week()[0], date(2026, 11, 15))

    def test_weekend_shows_the_upcoming_week(self):
        with frozen_today(date(2026, 11, 20)):  # Friday
            self.assertEqual(calendar.working_days_of_week()[0], date(2026, 11, 22))

    def test_planning_window(self):
        with frozen_today(WEDNESDAY):
            self.assertFalse(calendar.is_planning_day(WEDNESDAY))           # today
            self.assertTrue(calendar.is_planning_day(date(2026, 11, 19)))   # tomorrow
            self.assertFalse(calendar.is_planning_day(date(2026, 11, 20)))  # Friday
            self.assertTrue(calendar.is_planning_day(date(2026, 11, 25)))   # +7
            self.assertFalse(calendar.is_planning_day(date(2026, 11, 26)))  # +8
            self.assertEqual(calendar.last_planning_day(), date(2026, 11, 25))


class ServiceTests(TestCase):
    def setUp(self):
        self.dish = MenuItem.objects.create(name='Singara', price=Decimal('10'), category='breakfast')
        self.tomorrow = date(2026, 11, 19)
        patcher = frozen_today(WEDNESDAY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def add(self, **kwargs):
        return add_daily_menu_item(
            date=kwargs.pop('date', self.tomorrow), meal_type='lunch', available_quantity=5, **kwargs
        )

    def test_add_creates_daily_menu_as_draft(self):
        entry = self.add(menu_item=self.dish)
        self.assertFalse(entry.daily_menu.is_published)

    def test_add_outside_planning_window(self):
        with self.assertRaisesMessage(MenuError, 'working days up to 7 days ahead'):
            self.add(menu_item=self.dish, date=WEDNESDAY)

    def test_add_same_dish_twice(self):
        self.add(menu_item=self.dish)
        with self.assertRaisesMessage(MenuError, 'already on this menu'):
            self.add(menu_item=self.dish)

    def test_add_new_dish_saves_it_to_catalog(self):
        new = {'name': ' Fuchka ', 'description': '', 'price': Decimal('30'), 'category': 'lunch'}
        entry = self.add(new_menu_item=new)
        self.assertEqual(entry.menu_item.name, 'Fuchka')

    def test_new_dish_name_must_be_unique(self):
        new = {'name': 'singara', 'description': '', 'price': Decimal('30'), 'category': 'lunch'}
        with self.assertRaisesMessage(MenuError, 'already in the catalog'):
            self.add(new_menu_item=new)

    def test_publish_then_cannot_remove(self):
        entry = self.add(menu_item=self.dish)
        publish_daily_menu(entry.daily_menu_id)
        with self.assertRaisesMessage(MenuError, 'cannot be removed'):
            remove_daily_menu_item(entry.id)

    def test_cannot_publish_empty_menu(self):
        menu = DailyMenu.objects.create(date=self.tomorrow + timedelta(days=4), meal_type='lunch')
        with self.assertRaisesMessage(MenuError, 'at least one item'):
            publish_daily_menu(menu.id)


class CategoryMigrationTests(TestCase):
    def test_snacks_and_uncategorised_become_breakfast(self):
        from importlib import import_module

        from django.apps import apps

        migration = import_module('menu.migrations.0003_dishes_are_breakfast_or_lunch')
        MenuItem.objects.bulk_create([
            MenuItem(name='Milk Tea', price=Decimal('15'), category='snack'),
            MenuItem(name='Fuchka', price=Decimal('30'), category=''),
            MenuItem(name='Biryani', price=Decimal('150'), category='lunch'),
        ])
        migration.snacks_and_uncategorised_to_breakfast(apps, None)
        self.assertEqual(
            dict(MenuItem.objects.values_list('name', 'category')),
            {'Milk Tea': 'breakfast', 'Fuchka': 'breakfast', 'Biryani': 'lunch'},
        )
