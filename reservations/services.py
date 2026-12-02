"""Browsing the menu and reserving meals (spec Use Case 3: Browse Menu & Reserve Meal).

Reservations start PENDING; paying with bKash (payments/) marks them PAID via `mark_paid`, which
gives them a pickup code. At the counter an admin enters the code to mark the order picked up
(`find_order_by_pickup_code`, `confirm_pickup`). Raises ReservationError with a message that is
safe to show to the user.
"""
import secrets
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.db.models import F, Prefetch, Q, Sum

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


# --- Pickup codes ---------------------------------------------------------------------------

PICKUP_CODE_LENGTH = 6


def _new_pickup_code() -> str:
    return f'{secrets.randbelow(10 ** PICKUP_CODE_LENGTH):0{PICKUP_CODE_LENGTH}d}'


class PickupCodeUsed(ReservationError):
    """The code belongs to an order that was already picked up."""


def pickup_code_in_use(code: str) -> bool:
    """True if a paid student order or a reserved donation claim has this code.

    Both kinds are looked up by code on the same Pickup page, so a code must be unique across both.
    """
    from django.apps import apps  # donations imports this module, so no import at the top

    DonationClaim = apps.get_model('donations', 'DonationClaim')
    return (
        Reservation.objects.filter(status=Reservation.Status.PAID, pickup_code=code).exists()
        or DonationClaim.objects.filter(status=DonationClaim.Status.RESERVED, pickup_code=code).exists()
    )


def draw_pickup_code() -> str:
    """A random 6-digit code no open order or claim has right now."""
    for _ in range(20):
        code = _new_pickup_code()
        if not pickup_code_in_use(code):
            return code
    raise ReservationError('Could not create a pickup code. Please try again.')


def assign_pickup_code(reservation: Reservation) -> Reservation:
    """Gives a paid reservation a random 6-digit code no other open order or claim has.

    The database enforces the uniqueness among paid orders, so two orders paid at the same
    moment can't end up with the same code: on a clash we just draw again.
    """
    for _ in range(10):
        reservation.pickup_code = draw_pickup_code()
        try:
            with transaction.atomic():
                reservation.save(update_fields=['pickup_code', 'updated_at'])
            return reservation
        except IntegrityError:
            continue
    raise ReservationError('Could not create a pickup code. Please try again.')


def mark_paid(reservation: Reservation) -> Reservation:
    """Marks a reservation PAID and gives it its pickup code. The caller should hold its row lock."""
    reservation.status = Reservation.Status.PAID
    reservation.save(update_fields=['status', 'updated_at'])
    return assign_pickup_code(reservation)


def normalize_pickup_code(raw: str) -> str:
    """'482 913' or '482-913' -> '482913'. Raises ReservationError unless it's 6 digits."""
    code = ''.join(ch for ch in (raw or '') if not ch.isspace() and ch != '-')
    if len(code) != PICKUP_CODE_LENGTH or not code.isdigit():
        raise ReservationError(f'Enter the {PICKUP_CODE_LENGTH}-digit pickup code.')
    return code


def _with_order_details(queryset):
    return queryset.select_related('student__user', 'daily_menu_item__menu_item', 'daily_menu_item__daily_menu')


def find_order_by_pickup_code(raw_code: str) -> Reservation:
    """The paid order with this code, for the admin to check before handing it over.

    Explains when the code was already used. The order may be for another day; `confirm_pickup`
    refuses those, so the page can show why.
    """
    code = normalize_pickup_code(raw_code)
    order = _with_order_details(Reservation.objects.filter(status=Reservation.Status.PAID, pickup_code=code)).first()
    if order is not None:
        return order
    used = (
        _with_order_details(Reservation.objects.filter(status=Reservation.Status.COMPLETED, pickup_code=code))
        .order_by('-picked_up_at').first()
    )
    if used is not None and used.picked_up_at:
        when = timezone.localtime(used.picked_up_at)
        raise PickupCodeUsed(
            f'Code {code} was already used: {used.quantity} × {used.daily_menu_item.menu_item.name} '
            f'was picked up on {when:%a} {when.day} {when:%b} at {when:%H:%M}.'
        )
    raise ReservationError(f'No paid order has pickup code {code}. Check the number with the student.')


@transaction.atomic
def confirm_pickup(*, reservation_id: int, code: str, admin) -> Reservation:
    """Marks a paid order picked up (COMPLETED). Only on the day of its meal, and only once."""
    code = normalize_pickup_code(code)
    order = (
        Reservation.objects.select_for_update()
        .filter(pk=reservation_id, pickup_code=code)
        .first()
    )
    if order is None:
        raise ReservationError(f'No paid order has pickup code {code}.')
    if order.status == Reservation.Status.COMPLETED:
        raise ReservationError('This order has already been picked up.')
    if order.status != Reservation.Status.PAID:
        raise ReservationError('This order is not paid, so it cannot be picked up.')
    today = calendar.today()
    if order.reservation_date != today:
        day = order.reservation_date
        tense = 'was' if day < today else 'is'
        raise ReservationError(
            f'This order {tense} for {day:%A} {day.day} {day:%B}. It can only be picked up on that day.'
        )
    order.status = Reservation.Status.COMPLETED
    order.picked_up_at = timezone.now()
    order.picked_up_by = admin
    order.save(update_fields=['status', 'picked_up_at', 'picked_up_by', 'updated_at'])
    return order


def reservations_for(student):
    return Reservation.objects.filter(student=student).select_related(
        'daily_menu_item__menu_item', 'daily_menu_item__daily_menu'
    )


# --- Calorie intake -------------------------------------------------------------------------

#: Reservations that count towards what a student ate: paid for (the plate is theirs) or picked
#: up. Pending ones may never be paid, and cancelled or refunded ones were never eaten.
EATEN_STATUSES = (Reservation.Status.PAID, Reservation.Status.COMPLETED)


@dataclass
class DayIntake:
    """A student's calories for one day, from the cafeteria plates they paid for."""

    date: date
    by_meal: dict[str, int] = field(default_factory=dict)  # meal type -> kcal
    plates: int = 0
    unknown_plates: int = 0  # plates whose dish has no calorie figure, left out of the total

    @property
    def total(self) -> int:
        return sum(self.by_meal.values())


def calorie_intake(student, days: list[date]) -> list[DayIntake]:
    """One DayIntake per day in `days` (same order), with every plate counted (quantity × kcal).

    Calories are read from the dish now rather than stored on the reservation, so correcting a
    dish's figure also corrects past totals.
    """
    result = {day: DayIntake(date=day) for day in days}
    if not days:
        return []
    rows = (
        Reservation.objects.filter(
            student=student, status__in=EATEN_STATUSES, reservation_date__range=(min(days), max(days)),
        )
        .order_by()  # the model's default ordering would otherwise split the groups
        .values('reservation_date', 'daily_menu_item__daily_menu__meal_type')
        .annotate(
            kcal=Sum(F('quantity') * F('daily_menu_item__menu_item__calories')),
            plates=Sum('quantity'),
            unknown=Sum('quantity', filter=Q(daily_menu_item__menu_item__calories__isnull=True)),
        )
    )
    for row in rows:
        day = result.get(row['reservation_date'])
        if day is None:
            continue
        meal = row['daily_menu_item__daily_menu__meal_type']
        day.by_meal[meal] = day.by_meal.get(meal, 0) + (row['kcal'] or 0)
        day.plates += row['plates']
        day.unknown_plates += row['unknown'] or 0
    return [result[day] for day in days]
