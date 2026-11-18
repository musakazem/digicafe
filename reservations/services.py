"""Browsing the menu and reserving meals (spec Use Case 3: Browse Menu & Reserve Meal).

Payment (Use Case 4) isn't built yet, so reservations stay PENDING. Raises ReservationError
with a message that is safe to show to the student.
"""
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import F, Prefetch

from menu import calendar
from menu.models import DailyMenu, DailyMenuItem

from .models import Reservation

#: Most plates of one dish a student can reserve at once.
MAX_PLATES_PER_RESERVATION = 5


class ReservationError(Exception):
    pass


def bookable_menus():
    """Published menus students can still reserve from: today and later, within the planning window."""
    today = calendar.today()
    end = today + timedelta(days=calendar.PLANNING_DAYS_AHEAD)
    items = DailyMenuItem.objects.select_related('menu_item').order_by('menu_item__name')
    return (
        DailyMenu.objects.filter(is_published=True, date__range=(today, end))
        .prefetch_related(Prefetch('items', queryset=items))
        .order_by('date', 'meal_type')
    )


def browse_menu(date, meal_type):
    """browseMenuGuide(mealType): the dishes on one published meal, or [] if there is none."""
    menu = bookable_menus().filter(date=date, meal_type=meal_type).first()
    return list(menu.items.all()) if menu else []


def is_available(entry: DailyMenuItem, quantity: int = 1) -> bool:
    """isAvailable(): published, not in the past, and enough plates left."""
    return (
        entry.daily_menu.is_published
        and entry.daily_menu.date >= calendar.today()
        and entry.available_quantity >= quantity
    )


@transaction.atomic
def make_reservation(*, student, daily_menu_item_id: int, quantity: int,
                     donation_amount: Decimal = Decimal('0')) -> Reservation:
    """makeReservation(dailyMenuItemId, qty, donationAmt) -> Reservation (PENDING).

    Checks availability, takes the plates off the remaining stock, and records the price at
    the time of reserving.
    """
    if not 1 <= quantity <= MAX_PLATES_PER_RESERVATION:
        raise ReservationError(f'You can reserve 1 to {MAX_PLATES_PER_RESERVATION} plates at a time.')
    if donation_amount < 0:
        raise ReservationError('A donation cannot be negative.')

    # Lock the row so two students can't take the last plates at the same moment.
    entry = (
        DailyMenuItem.objects.select_for_update()
        .select_related('daily_menu', 'menu_item')
        .filter(pk=daily_menu_item_id)
        .first()
    )
    if entry is None or not entry.daily_menu.is_published:
        raise ReservationError('That dish is not on the menu.')
    if not is_available(entry, quantity):
        if entry.daily_menu.date < calendar.today():
            raise ReservationError('That meal has already been served.')
        if entry.available_quantity == 0:
            raise ReservationError(f'{entry.menu_item.name} is sold out.')
        raise ReservationError(f'Only {entry.available_quantity} plates of {entry.menu_item.name} are left.')

    # updateQuantity(qty)
    DailyMenuItem.objects.filter(pk=entry.pk).update(available_quantity=F('available_quantity') - quantity)

    return Reservation.objects.create(
        student=student,
        daily_menu_item=entry,
        quantity=quantity,
        total_amount=entry.price * quantity,
        donation_amount=donation_amount,
        status=Reservation.Status.PENDING,
        reservation_date=entry.daily_menu.date,
    )


@transaction.atomic
def cancel_reservation(*, student, reservation_id: int) -> Reservation:
    """Cancels an unpaid reservation and puts its plates back on the menu.

    Cancelling a paid reservation needs a bKash refund (Use Case 5) and comes with payments.
    """
    reservation = (
        Reservation.objects.select_for_update()
        .filter(pk=reservation_id, student=student)
        .first()
    )
    if reservation is None:
        raise ReservationError('Reservation not found.')
    if reservation.status != Reservation.Status.PENDING:
        raise ReservationError('Only reservations waiting for payment can be cancelled for now.')
    if reservation.reservation_date < calendar.today():
        raise ReservationError('That meal has already been served.')

    DailyMenuItem.objects.filter(pk=reservation.daily_menu_item_id).update(
        available_quantity=F('available_quantity') + reservation.quantity
    )
    reservation.status = Reservation.Status.CANCELLED
    reservation.save(update_fields=['status', 'updated_at'])
    return reservation


def reservations_for(student):
    return Reservation.objects.filter(student=student).select_related(
        'daily_menu_item__menu_item', 'daily_menu_item__daily_menu'
    )
