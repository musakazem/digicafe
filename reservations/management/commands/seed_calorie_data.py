"""Gives a student a made-up meal history, so their Profile page has calorie data to show.

    python manage.py seed_calorie_data 243014129              # last 30 days
    python manage.py seed_calorie_data 243014129 --days 14 --replace --seed 7

For each working day in the range, the student "eats" breakfast and/or lunch: a picked-up
reservation for a past day, a paid one (with a pickup code) for today. Dishes come from that day's menu. If a day
has no menu (seed_demo_menu only covers about a week back), one is created with a random
catalog dish, so the admin's past weeks will show those menus too.

Fake reservations have no bKash payment, which is how --replace tells them apart from real
paid ones. Only runs while DEBUG is on.
"""
import random
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from menu import calendar
from menu.models import DailyMenu, DailyMenuItem, MealType, MenuItem
from reservations.models import Reservation
from reservations.services import assign_pickup_code
from users.models import StudentProfile

FAKE_STATUSES = (Reservation.Status.PAID, Reservation.Status.COMPLETED)


class Command(BaseCommand):
    help = "Add made-up paid meals to a student's history so their calorie intake has data. DEBUG only."

    def add_arguments(self, parser):
        parser.add_argument('student_id', help='Student ID of a student who has signed in at least once, e.g. 243014129')
        parser.add_argument('--days', type=int, default=30, help='How many days back to fill, including today (default 30)')
        parser.add_argument('--skip-chance', type=float, default=0.2,
                            help='Chance (0-1) of skipping each meal, so the history has gaps (default 0.2)')
        parser.add_argument('--replace', action='store_true',
                            help="First remove the student's earlier fake meals in the range (ones with no bKash payment)")
        parser.add_argument('--seed', type=int, help='Random seed, for repeatable runs on the same data')

    def handle(self, *args, student_id, days, skip_chance, replace, seed, **options):
        if not settings.DEBUG:
            raise CommandError('Refusing to add fake data while DEBUG is off.')
        if days < 1:
            raise CommandError('--days must be at least 1.')
        if not 0 <= skip_chance < 1:
            raise CommandError('--skip-chance must be from 0 up to (not including) 1.')
        student = StudentProfile.objects.select_related('user').filter(student_id=student_id).first()
        if student is None:
            known = ', '.join(StudentProfile.objects.values_list('student_id', flat=True)[:10]) or 'none yet'
            raise CommandError(
                f'No student account with ID {student_id}. The student must sign in once to create it. '
                f'Students with accounts: {known}.'
            )
        dishes = {
            meal: list(MenuItem.objects.filter(category=meal, is_available=True, calories__isnull=False))
            for meal in MealType.values
        }
        if not any(dishes.values()):
            raise CommandError('No dishes with calories yet. Run seed_demo_menu or fill_dish_calories first.')

        rng = random.Random(seed)
        today = calendar.today()
        start = today - timedelta(days=days - 1)
        with transaction.atomic():
            removed = 0
            if replace:
                removed, _ = (
                    Reservation.objects.filter(student=student, status__in=FAKE_STATUSES,
                                               reservation_date__range=(start, today), payments__isnull=True)
                    .delete()
                )
            created, new_menus, kcal = self._fill(student, rng, start, today, skip_chance, dishes)

        if removed:
            self.stdout.write(f'Removed {removed} earlier fake meals.')
        self.stdout.write(self.style.SUCCESS(
            f'Added {created} meals ({kcal:,} kcal) for {student.user.full_name} ({student.student_id}) '
            f'from {start:%d %b} to {today:%d %b}.'
        ))
        if new_menus:
            self.stdout.write(f'Created {new_menus} menus for days that had none.')

    def _fill(self, student, rng, start, today, skip_chance, dishes):
        created = new_menus = kcal = 0
        day = start
        while day <= today:
            if calendar.is_working_day(day):
                for meal in MealType.values:
                    if rng.random() < skip_chance:
                        continue
                    entry, is_new_menu = self._menu_entry(rng, day, meal, dishes[meal])
                    if entry is None:
                        continue
                    new_menus += is_new_menu
                    quantity = 2 if rng.random() < 0.1 else 1  # now and then, a plate for a friend
                    reservation = Reservation.objects.create(
                        student=student,
                        daily_menu_item=entry,
                        quantity=quantity,
                        total_amount=entry.price * quantity,
                        status=Reservation.Status.PAID if day == today else Reservation.Status.COMPLETED,
                        reservation_date=day,
                    )
                    if reservation.status == Reservation.Status.PAID:
                        assign_pickup_code(reservation)  # today's meal can still be picked up
                    created += 1
                    kcal += (entry.menu_item.calories or 0) * quantity
            day += timedelta(days=1)
        return created, new_menus, kcal

    @staticmethod
    def _menu_entry(rng, day, meal, catalog):
        """A dish on that day's meal: from the existing menu, or a new published menu with one dish."""
        menu = DailyMenu.objects.filter(date=day, meal_type=meal).first()
        if menu is not None:
            entries = list(menu.items.select_related('menu_item'))
            if entries:
                return rng.choice(entries), False
        if not catalog:
            return None, False
        is_new = menu is None
        if is_new:
            menu = DailyMenu.objects.create(date=day, meal_type=meal, is_published=True)
        entry = DailyMenuItem.objects.create(daily_menu=menu, menu_item=rng.choice(catalog), available_quantity=50)
        return entry, is_new
