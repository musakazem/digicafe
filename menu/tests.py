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


class DishPhotoTests(TestCase):
    def setUp(self):
        import shutil
        import tempfile

        from django.test import override_settings

        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        patch = override_settings(MEDIA_ROOT=media)
        patch.enable()
        self.addCleanup(patch.disable)

    def test_every_library_photo_exists_with_credit(self):
        from pathlib import Path

        from .dish_photos import STOCK_PHOTOS

        static = Path(__file__).resolve().parent / 'static'
        for photo in STOCK_PHOTOS:
            self.assertTrue((static / photo.static_path).is_file(), photo.slug)
            self.assertTrue(photo.author and photo.license and photo.source.startswith('https://commons.wikimedia.org/'))

    def test_every_seed_dish_has_a_library_photo(self):
        from .dish_photos import photo_for_name
        from .management.commands.seed_demo_menu import SEED_ITEMS

        for name, *_ in SEED_ITEMS:
            self.assertIsNotNone(photo_for_name(name), name)

    def test_create_with_unknown_library_photo(self):
        from .services import create_menu_item

        with self.assertRaisesMessage(MenuError, 'not in the library'):
            create_menu_item(name='X', price=Decimal('10'), category='lunch', stock_photo='nope')
        self.assertFalse(MenuItem.objects.exists())

    def test_attach_dish_photos_command(self):
        from io import StringIO

        from django.core.management import call_command

        MenuItem.objects.create(name='milk tea', price=Decimal('15'), category='breakfast')
        MenuItem.objects.create(name='Mystery Stew', price=Decimal('99'), category='lunch')
        out = StringIO()
        call_command('attach_dish_photos', stdout=out)
        self.assertTrue(MenuItem.objects.get(name='milk tea').image)
        self.assertFalse(MenuItem.objects.get(name='Mystery Stew').image)
        self.assertIn('No bundled photo for: Mystery Stew', out.getvalue())
        first = MenuItem.objects.get(name='milk tea').image.name
        call_command('attach_dish_photos', stdout=StringIO())  # leaves existing photos alone
        self.assertEqual(MenuItem.objects.get(name='milk tea').image.name, first)

    def test_seed_gives_every_dish_its_photo_and_cleans_up_old_files(self):
        from .management.commands.seed_demo_menu import seed_demo_menu

        seed_demo_menu()
        first = list(MenuItem.objects.values_list('image', flat=True))
        self.assertTrue(first and all(first))
        storage = MenuItem._meta.get_field('image').storage
        seed_demo_menu()  # re-seeding removes the previous run's files
        self.assertFalse(any(storage.exists(name) for name in first))


class SeedWithPaymentsTests(TestCase):
    def test_reseeding_removes_payments_too(self):
        import shutil
        import tempfile

        from django.test import override_settings

        from payments.models import Payment
        from reservations.models import Reservation
        from users.models import StudentProfile, User

        from .management.commands.seed_demo_menu import seed_demo_menu

        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        with override_settings(MEDIA_ROOT=media):
            seed_demo_menu()
            user = User.objects.create_user(None, 'x', full_name='S', role='student')
            student = StudentProfile.objects.create(user=user, student_id='S-1')
            entry = DailyMenu.objects.first().items.first()
            reservation = Reservation.objects.create(student=student, daily_menu_item=entry, total_amount=10,
                                                     status='paid', reservation_date=entry.daily_menu.date)
            Payment.objects.create(reservation=reservation, amount=10, invoice_number='DC-1', status='completed')
            seed_demo_menu()  # used to fail: a payment protects its reservation
        self.assertFalse(Payment.objects.exists())


class DishCaloriesTests(TestCase):
    def test_every_seed_dish_has_an_estimate(self):
        from .dish_calories import calories_for_name
        from .management.commands.seed_demo_menu import SEED_ITEMS

        for name, *_ in SEED_ITEMS:
            self.assertIsNotNone(calories_for_name(name), name)

    def test_create_with_negative_calories(self):
        from .services import create_menu_item

        with self.assertRaisesMessage(MenuError, 'cannot be negative'):
            create_menu_item(name='X', price=Decimal('10'), category='lunch', calories=-1)

    def test_fill_dish_calories_command(self):
        from io import StringIO

        from django.core.management import call_command

        MenuItem.objects.create(name='  Milk   tea', price=Decimal('15'), category='breakfast')
        MenuItem.objects.create(name='Singara', price=Decimal('10'), category='breakfast', calories=200)
        MenuItem.objects.create(name='Mystery Stew', price=Decimal('99'), category='lunch')
        out = StringIO()
        call_command('fill_dish_calories', stdout=out)
        self.assertEqual(MenuItem.objects.get(name__iexact='  milk   tea').calories, 90)
        self.assertEqual(MenuItem.objects.get(name='Singara').calories, 200)  # left alone
        self.assertIsNone(MenuItem.objects.get(name='Mystery Stew').calories)
        self.assertIn('No estimate for: Mystery Stew', out.getvalue())
