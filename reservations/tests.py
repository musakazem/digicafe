from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase

from menu.models import DailyMenu, DailyMenuItem, MenuItem
from users.models import StudentProfile, User

from .models import Reservation
from .services import ReservationError, browse_menu, cancel_reservation, make_reservation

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
