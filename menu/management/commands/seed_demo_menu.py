"""Fills the database with demo dishes and a fortnight of menus (port of the React mock in src/mocks/db.ts)."""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from menu import calendar
from menu.dish_calories import calories_for_name
from menu.dish_photos import photo_for_name
from menu.models import DailyMenu, DailyMenuItem, MealType, MenuItem
from menu.services import attach_stock_photo

SEED_ITEMS = [
    ('Paratha with Dal', 'Two parathas with yellow lentils', 40, 'breakfast'),
    ('Khichuri with Egg', 'Rice and lentil khichuri, boiled egg', 70, 'breakfast'),
    ('Bread & Omelette', 'Toasted bread with a two-egg omelette', 50, 'breakfast'),
    ('Luchi with Aloo Dum', 'Fried flatbread with spiced potatoes', 45, 'breakfast'),
    ('Chicken Biryani', 'Kacchi-style biryani with a chicken leg piece', 150, 'lunch'),
    ('Rice with Chicken Curry', 'Plain rice, chicken curry, salad', 120, 'lunch'),
    ('Rice with Fish Curry', 'Plain rice, rui fish curry, dal', 110, 'lunch'),
    ('Vegetable Thali', 'Rice, dal, two seasonal vegetables', 80, 'lunch'),
    ('Beef Tehari', 'Spiced rice cooked with beef', 140, 'lunch'),
    ('Rice with Dal & Bhaji', 'Plain rice, dal, mixed vegetable bhaji', 70, 'lunch'),
    ('Morog Polao', 'Fragrant polao with chicken roast', 160, 'lunch'),
    ('Rice with Egg Curry', 'Plain rice, two-egg curry, dal', 85, 'lunch'),
    ('Beef Khichuri', 'Thick khichuri with tender beef', 130, 'lunch'),
    ('Rice with Beef Bhuna', 'Plain rice, slow-cooked beef bhuna', 145, 'lunch'),
    ('Shorshe Ilish with Rice', 'Hilsa in mustard gravy, plain rice', 220, 'lunch'),
    ('Chicken Fried Rice', 'Fried rice with chicken and vegetables', 125, 'lunch'),
    ('Singara', 'Potato-filled pastry', 10, 'breakfast'),
    ('Milk Tea', 'Hot milk tea', 15, 'breakfast'),
]

BREAKFAST_ROTATION = [
    ['Paratha with Dal', 'Khichuri with Egg', 'Bread & Omelette'],
    ['Luchi with Aloo Dum', 'Paratha with Dal'],
    ['Khichuri with Egg', 'Bread & Omelette', 'Luchi with Aloo Dum'],
]
LUNCH_ROTATION = [
    ['Chicken Biryani', 'Rice with Chicken Curry', 'Rice with Fish Curry', 'Vegetable Thali',
     'Rice with Dal & Bhaji', 'Rice with Egg Curry'],
    ['Beef Tehari', 'Rice with Fish Curry', 'Rice with Egg Curry', 'Vegetable Thali', 'Chicken Fried Rice'],
    ['Morog Polao', 'Rice with Beef Bhuna', 'Rice with Chicken Curry', 'Rice with Dal & Bhaji',
     'Vegetable Thali', 'Beef Khichuri'],
    ['Shorshe Ilish with Rice', 'Chicken Biryani', 'Rice with Egg Curry', 'Vegetable Thali',
     'Rice with Fish Curry'],
    ['Beef Khichuri', 'Chicken Fried Rice', 'Rice with Chicken Curry', 'Rice with Dal & Bhaji',
     'Morog Polao', 'Rice with Egg Curry'],
]
QUANTITIES = [80, 60, 50, 40, 70, 30]


@transaction.atomic
def seed_demo_menu():
    """Replaces all menus, dishes and reservations with demo data.

    Seeds every working day from a week ago to a week ahead:
      past + today          -> published
      next 2 working days   -> published (already planned)
      the 2 after that      -> drafts
      the rest              -> empty, ready to plan
    """
    from payments.models import Payment  # payments point at reservations
    from reservations.models import Reservation  # reservations point at menu dishes

    Payment.objects.all().delete()
    Reservation.objects.all().delete()
    DailyMenuItem.objects.all().delete()
    DailyMenu.objects.all().delete()
    for old in MenuItem.objects.exclude(image=''):
        old.image.delete(save=False)  # don't leave old photo files behind in media/
    MenuItem.objects.all().delete()

    by_name = {
        name: MenuItem.objects.create(name=name, description=desc, price=Decimal(price), category=cat,
                                 calories=calories_for_name(name))
        for name, desc, price, cat in SEED_ITEMS
    }
    for item in by_name.values():  # every demo dish has a bundled photo
        photo = photo_for_name(item.name)
        if photo:
            attach_stock_photo(item, photo.slug)

    def add_menu(day, meal_type, is_published, dishes):
        menu = DailyMenu.objects.create(date=day, meal_type=meal_type, is_published=is_published)
        for i, name in enumerate(dishes):
            item = by_name[name]
            DailyMenuItem.objects.create(
                daily_menu=menu,
                menu_item=item,
                available_quantity=QUANTITIES[i % len(QUANTITIES)],
                # Occasionally discount a dish to show the price-override styling.
                price_override=item.price - 10 if i == 2 and day.day % 10 == 2 else None,
            )

    today = calendar.today()
    future_index = 0
    rotation = 0
    for offset in range(-7, 9):
        day = today + timedelta(days=offset)
        if not calendar.is_working_day(day):
            continue
        r = rotation
        rotation += 1
        if offset > 0:
            future_index += 1
            if future_index > 4:
                continue  # leave the last planning days empty
        is_published = offset <= 0 or future_index <= 2
        add_menu(day, MealType.BREAKFAST, is_published, BREAKFAST_ROTATION[r % len(BREAKFAST_ROTATION)])
        add_menu(day, MealType.LUNCH, is_published, LUNCH_ROTATION[r % len(LUNCH_ROTATION)])


class Command(BaseCommand):
    help = 'Replace all menus and dishes with demo data. Only runs when DEBUG is on.'

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError('Refusing to wipe menus while DEBUG is off.')
        seed_demo_menu()
        self.stdout.write(self.style.SUCCESS(
            f'Seeded {MenuItem.objects.count()} dishes and {DailyMenu.objects.count()} menus.'
        ))
