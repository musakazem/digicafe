from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase

from menu.models import DailyMenu, DailyMenuItem, MenuItem
from users.models import StudentProfile, User

from .models import Reservation
from .services import ReservationError, browse_menu, calorie_intake, cancel_reservation, make_reservation

WEDNESDAY = date(2026, 11, 18)
TOMORROW = date(2026, 11, 19)


def make_student(email='s@ulab.edu.bd', student_id='S-1'):
    user = User.objects.create_user(email, 'x', full_name='Student', role='student')
    return StudentProfile.objects.create(user=user, student_id=student_id, phone='01700000000')


@mock.patch('menu.calendar.today', return_value=WEDNESDAY)
class ReservationServiceTests(TestCase):
    def setUp(self):
        self.student = make_student()
        self.biryani = MenuItem.objects.create(name='Chicken Biryani', price=Decimal('150'), category='lunch')
        self.menu = DailyMenu.objects.create(date=TOMORROW, meal_type='lunch', is_published=True)
        self.entry = DailyMenuItem.objects.create(daily_menu=self.menu, menu_item=self.biryani, available_quantity=3)

    def reserve(self, qty=1, **kwargs):
        return make_reservation(student=self.student, daily_menu_item_id=self.entry.id, quantity=qty, **kwargs)

    def test_reservation_is_pending_and_takes_stock(self, _):
        r = self.reserve(2, donation_amount=Decimal('20'))
        self.assertEqual(r.status, Reservation.Status.PENDING)
        self.assertEqual((r.total_amount, r.donation_amount, r.amount_due), (Decimal('300'), Decimal('20'), Decimal('320')))
        self.assertEqual(r.reservation_date, TOMORROW)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.available_quantity, 1)

    def test_price_override_is_used(self, _):
        DailyMenuItem.objects.filter(pk=self.entry.pk).update(price_override=Decimal('120'))
        self.assertEqual(self.reserve(2).total_amount, Decimal('240'))

    def test_not_enough_plates(self, _):
        with self.assertRaisesMessage(ReservationError, 'Only 3 plates of Chicken Biryani are left.'):
            self.reserve(4)
        self.reserve(3)
        with self.assertRaisesMessage(ReservationError, 'sold out'):
            self.reserve(1)

    def test_quantity_limits(self, _):
        for qty in (0, 6):
            with self.assertRaisesMessage(ReservationError, '1 to 5 plates'):
                self.reserve(qty)

    def test_unpublished_menu_is_not_reservable(self, _):
        DailyMenu.objects.filter(pk=self.menu.pk).update(is_published=False)
        with self.assertRaisesMessage(ReservationError, 'not on the menu'):
            self.reserve()
        self.assertEqual(browse_menu(TOMORROW, 'lunch'), [])

    def test_past_meal_is_not_reservable(self, _):
        DailyMenu.objects.filter(pk=self.menu.pk).update(date=WEDNESDAY - timedelta(days=1))
        with self.assertRaisesMessage(ReservationError, 'already been served'):
            self.reserve()

    def test_browse_menu_by_meal_type(self, _):
        self.assertEqual([e.menu_item.name for e in browse_menu(TOMORROW, 'lunch')], ['Chicken Biryani'])
        self.assertEqual(browse_menu(TOMORROW, 'breakfast'), [])

    def test_cancel_restores_stock(self, _):
        r = self.reserve(2)
        cancel_reservation(student=self.student, reservation_id=r.id)
        r.refresh_from_db()
        self.entry.refresh_from_db()
        self.assertEqual(r.status, Reservation.Status.CANCELLED)
        self.assertEqual(self.entry.available_quantity, 3)
        with self.assertRaisesMessage(ReservationError, 'waiting for payment'):
            cancel_reservation(student=self.student, reservation_id=r.id)

    def test_cannot_cancel_someone_elses_reservation(self, _):
        r = self.reserve()
        other = make_student('t@ulab.edu.bd', 'S-2')
        with self.assertRaisesMessage(ReservationError, 'not found'):
            cancel_reservation(student=other, reservation_id=r.id)


class CalorieIntakeTests(TestCase):
    def setUp(self):
        self.student = make_student()
        self.paratha = MenuItem.objects.create(name='Paratha with Dal', price=Decimal('40'), category='breakfast', calories=450)
        self.biryani = MenuItem.objects.create(name='Chicken Biryani', price=Decimal('150'), category='lunch', calories=750)
        self.mystery = MenuItem.objects.create(name='Mystery Stew', price=Decimal('90'), category='lunch')

    def book(self, item, day, meal, qty=1, status=Reservation.Status.PAID, student=None):
        menu, _ = DailyMenu.objects.get_or_create(date=day, meal_type=meal, defaults={'is_published': True})
        entry, _ = DailyMenuItem.objects.get_or_create(daily_menu=menu, menu_item=item,
                                                       defaults={'available_quantity': 10})
        return Reservation.objects.create(student=student or self.student, daily_menu_item=entry, quantity=qty,
                                          total_amount=item.price * qty, status=status, reservation_date=day)

    def test_counts_paid_and_picked_up_plates_times_quantity(self):
        self.book(self.paratha, WEDNESDAY, 'breakfast', qty=2)
        self.book(self.biryani, WEDNESDAY, 'lunch', status=Reservation.Status.COMPLETED)
        [day] = calorie_intake(self.student, [WEDNESDAY])
        self.assertEqual(day.by_meal, {'breakfast': 900, 'lunch': 750})
        self.assertEqual((day.total, day.plates, day.unknown_plates), (1650, 3, 0))

    def test_ignores_unpaid_cancelled_refunded_and_other_students(self):
        for status in ['pending', 'cancelled', 'refunded']:
            self.book(self.biryani, WEDNESDAY, 'lunch', status=status)
        self.book(self.biryani, WEDNESDAY, 'lunch', student=make_student('o@ulab.edu.bd', 'S-2'))
        [day] = calorie_intake(self.student, [WEDNESDAY])
        self.assertEqual((day.total, day.plates), (0, 0))

    def test_dishes_without_calories_are_reported_not_counted_as_zero(self):
        self.book(self.mystery, WEDNESDAY, 'lunch', qty=2)
        self.book(self.biryani, WEDNESDAY, 'lunch')
        [day] = calorie_intake(self.student, [WEDNESDAY])
        self.assertEqual((day.total, day.plates, day.unknown_plates), (750, 3, 2))

    def test_returns_every_requested_day_in_order(self):
        tuesday = WEDNESDAY - timedelta(days=1)
        self.book(self.biryani, WEDNESDAY, 'lunch')
        self.book(self.biryani, TOMORROW, 'lunch')  # outside the requested days
        days = calorie_intake(self.student, [tuesday, WEDNESDAY])
        self.assertEqual([(d.date, d.total) for d in days], [(tuesday, 0), (WEDNESDAY, 750)])
        self.assertEqual(calorie_intake(self.student, []), [])

    def test_correcting_a_dish_corrects_past_totals(self):
        self.book(self.biryani, WEDNESDAY, 'lunch')
        MenuItem.objects.filter(pk=self.biryani.pk).update(calories=800)
        self.assertEqual(calorie_intake(self.student, [WEDNESDAY])[0].total, 800)


@mock.patch('menu.calendar.today', return_value=WEDNESDAY)
class SeedCalorieDataTests(TestCase):
    def setUp(self):
        from django.test import override_settings

        patch = override_settings(DEBUG=True)
        patch.enable()
        self.addCleanup(patch.disable)
        self.student = make_student(student_id='243014129')
        MenuItem.objects.create(name='Paratha with Dal', price=Decimal('40'), category='breakfast', calories=450)
        MenuItem.objects.create(name='Chicken Biryani', price=Decimal('150'), category='lunch', calories=750)

    def run_command(self, *args):
        from io import StringIO

        from django.core.management import call_command

        out = StringIO()
        call_command('seed_calorie_data', *args, stdout=out)
        return out.getvalue()

    def test_fills_working_days_with_eaten_meals(self, _):
        out = self.run_command('243014129', '--days', '7', '--skip-chance', '0')
        # 18-12 Nov: Thu 12, Sun 15, Mon 16, Tue 17, Wed 18 are working days -> 5 days × 2 meals.
        meals = Reservation.objects.filter(student=self.student)
        self.assertEqual(meals.count(), 10)
        self.assertEqual(set(meals.exclude(reservation_date=WEDNESDAY).values_list('status', flat=True)), {'completed'})
        self.assertEqual(set(meals.filter(reservation_date=WEDNESDAY).values_list('status', flat=True)), {'paid'})
        self.assertIn('Added 10 meals', out)
        self.assertGreater(calorie_intake(self.student, [WEDNESDAY])[0].total, 0)

    def test_replace_removes_only_fake_meals(self, _):
        from payments.models import Payment

        self.run_command('243014129', '--days', '3', '--skip-chance', '0', '--seed', '1')
        real = Reservation.objects.first()
        Payment.objects.create(reservation=real, amount=real.total_amount, invoice_number='DC-1', status='completed')
        self.run_command('243014129', '--days', '3', '--skip-chance', '0', '--replace')
        self.assertTrue(Reservation.objects.filter(pk=real.pk).exists())
        # Mon-Wed: 3 days × 2 meals of new fake data, plus the one real (paid via bKash) meal kept.
        self.assertEqual(Reservation.objects.filter(student=self.student).count(), 3 * 2 + 1)

    def test_unknown_student_and_debug_off(self, _):
        from django.core.management.base import CommandError
        from django.test import override_settings

        with self.assertRaisesMessage(CommandError, 'Students with accounts: 243014129'):
            self.run_command('999999999')
        with override_settings(DEBUG=False), self.assertRaisesMessage(CommandError, 'DEBUG is off'):
            self.run_command('243014129')


@mock.patch('menu.calendar.today', return_value=WEDNESDAY)
class SalesReportTests(TestCase):
    def setUp(self):
        self.student = make_student()
        self.biryani = MenuItem.objects.create(name='Chicken Biryani', price=Decimal('150'), category='lunch')
        self.paratha = MenuItem.objects.create(name='Paratha with Dal', price=Decimal('40'), category='breakfast')

    def order(self, item, day, meal, qty=1, status='paid', donation='0'):
        menu, _ = DailyMenu.objects.get_or_create(date=day, meal_type=meal, defaults={'is_published': True})
        entry, _ = DailyMenuItem.objects.get_or_create(daily_menu=menu, menu_item=item, defaults={'available_quantity': 10})
        return Reservation.objects.create(student=self.student, daily_menu_item=entry, quantity=qty,
                                          total_amount=item.price * qty, donation_amount=Decimal(donation),
                                          status=status, reservation_date=day)

    def test_totals_count_paid_and_picked_up_orders_only(self, _):
        from .reports import sales_report

        tuesday = WEDNESDAY - timedelta(days=1)
        self.order(self.biryani, WEDNESDAY, 'lunch', qty=2, donation='20')   # ৳300 + ৳20 donation
        self.order(self.paratha, tuesday, 'breakfast', status='completed')   # ৳40
        self.order(self.biryani, tuesday, 'lunch', status='pending')         # not sold
        self.order(self.biryani, tuesday, 'lunch', status='cancelled')
        self.order(self.biryani, tuesday, 'lunch', status='refunded')
        self.order(self.biryani, TOMORROW, 'lunch')                          # booked ahead
        self.order(self.paratha, TOMORROW, 'breakfast', status='pending', donation='10')
        report = sales_report(tuesday, WEDNESDAY)

        self.assertEqual((report.orders, report.plates, report.revenue, report.donations), (2, 3, Decimal('340'), Decimal('20')))
        self.assertEqual(report.average_order, Decimal('170.00'))
        self.assertEqual([(d.date, d.revenue) for d in report.days], [(tuesday, Decimal('40')), (WEDNESDAY, Decimal('300'))])
        self.assertEqual(report.days[1].revenue_by_meal, {'lunch': Decimal('300')})
        self.assertEqual([(m.meal, m.orders, m.revenue) for m in report.by_meal],
                         [('breakfast', 1, Decimal('40')), ('lunch', 1, Decimal('300'))])
        self.assertEqual([(d.name, d.plates) for d in report.top_dishes], [('Chicken Biryani', 2), ('Paratha with Dal', 1)])
        self.assertEqual(report.status_counts, {'pending': 1, 'paid': 1, 'completed': 1, 'cancelled': 1, 'refunded': 1})
        self.assertEqual((report.pending_orders, report.pending_amount), (1, Decimal('50')))  # 40 + 10 donation
        self.assertEqual((report.ahead_orders, report.ahead_revenue), (1, Decimal('150')))

    def test_working_days_only_and_change_on_previous_period(self, _):
        from .reports import sales_report

        start = WEDNESDAY - timedelta(days=6)  # Thu 12 Nov .. Wed 18 Nov
        self.order(self.biryani, start - timedelta(days=1), 'lunch')  # previous period: ৳150
        self.order(self.biryani, WEDNESDAY, 'lunch', qty=2)          # this period: ৳300
        report = sales_report(start, WEDNESDAY)
        # Friday 13 and Saturday 14 are closed.
        self.assertEqual([d.date.day for d in report.days], [12, 15, 16, 17, 18])
        self.assertEqual(report.revenue_change, 100)
        self.assertIsNone(sales_report(start - timedelta(days=30), start - timedelta(days=24)).revenue_change)


@mock.patch('menu.calendar.today', return_value=WEDNESDAY)
class PickupCodeTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('a@ulab.edu.bd', 'x', full_name='Admin', role='admin')
        self.student = make_student()
        self.biryani = MenuItem.objects.create(name='Chicken Biryani', price=Decimal('150'), category='lunch')

    def order(self, day=WEDNESDAY, status='pending'):
        menu, _ = DailyMenu.objects.get_or_create(date=day, meal_type='lunch', defaults={'is_published': True})
        entry, _ = DailyMenuItem.objects.get_or_create(daily_menu=menu, menu_item=self.biryani,
                                                       defaults={'available_quantity': 10})
        return Reservation.objects.create(student=self.student, daily_menu_item=entry, total_amount=Decimal('150'),
                                          status=status, reservation_date=day)

    def test_paying_gives_a_six_digit_code(self, _):
        from .services import mark_paid

        r = mark_paid(self.order())
        r.refresh_from_db()
        self.assertEqual(r.status, 'paid')
        self.assertRegex(r.pickup_code, r'^\d{6}$')

    def test_codes_are_unique_among_paid_orders(self, _):
        from .services import assign_pickup_code

        first = assign_pickup_code(self.order(status='paid'))
        # Force the next draw to collide once, then succeed.
        with mock.patch('reservations.services._new_pickup_code', side_effect=[first.pickup_code, '123456']):
            second = assign_pickup_code(self.order(status='paid'))
        self.assertEqual(second.pickup_code, '123456')

    def test_find_and_confirm_pickup(self, _):
        from .services import confirm_pickup, find_order_by_pickup_code, mark_paid

        r = mark_paid(self.order())
        spaced = f'{r.pickup_code[:3]} {r.pickup_code[3:]}'
        self.assertEqual(find_order_by_pickup_code(spaced), r)
        done = confirm_pickup(reservation_id=r.id, code=spaced, admin=self.admin)
        self.assertEqual((done.status, done.picked_up_by), ('completed', self.admin))
        self.assertIsNotNone(done.picked_up_at)
        with self.assertRaisesMessage(ReservationError, 'was already used'):
            find_order_by_pickup_code(r.pickup_code)
        with self.assertRaisesMessage(ReservationError, 'already been picked up'):
            confirm_pickup(reservation_id=r.id, code=r.pickup_code, admin=self.admin)

    def test_only_on_the_day_of_the_meal(self, _):
        from .services import confirm_pickup, find_order_by_pickup_code, mark_paid

        r = mark_paid(self.order(day=TOMORROW))
        self.assertEqual(find_order_by_pickup_code(r.pickup_code), r)  # found, so the admin sees why
        with self.assertRaisesMessage(ReservationError, 'is for Thursday 19 November'):
            confirm_pickup(reservation_id=r.id, code=r.pickup_code, admin=self.admin)
        self.assertEqual(Reservation.objects.get(pk=r.pk).status, 'paid')

    def test_bad_and_unknown_codes(self, _):
        from .services import confirm_pickup, find_order_by_pickup_code

        for raw in ['', '12345', '1234567', 'abcdef']:
            with self.assertRaisesMessage(ReservationError, 'Enter the 6-digit pickup code.'):
                find_order_by_pickup_code(raw)
        with self.assertRaisesMessage(ReservationError, 'No paid order has pickup code 000000'):
            find_order_by_pickup_code('000-000')
        pending = self.order()
        Reservation.objects.filter(pk=pending.pk).update(pickup_code='111111')
        with self.assertRaisesMessage(ReservationError, 'not paid'):
            confirm_pickup(reservation_id=pending.id, code='111111', admin=self.admin)
