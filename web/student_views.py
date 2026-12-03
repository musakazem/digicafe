"""Student portal: sign in by student ID, browse published menus, reserve meals, see and cancel reservations.

Follows spec Use Case 1 (login, shared with admins), Use Case 3 (browse menu & reserve) and
Use Case 4 (pay with bKash). The profile page shows the student's details and calorie intake.
"""
import math
from datetime import timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth import authenticate, login
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.dateparse import parse_date
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from menu import calendar
from menu.models import MealType
from notifications.services import mark_all_read, mark_read
from payments.models import Payment
from payments.services import PaymentError, complete_payment, start_payment
from reservations.models import Reservation
from reservations.services import (
    MAX_PLATES_PER_RESERVATION,
    ReservationError,
    bookable_menus,
    calorie_intake,
    cancel_reservation,
    make_reservation,
    reservations_for,
)
from users.models import StudentProfile, User
from users.services import AccountAlreadySetUp, set_daily_calorie_limit, set_up_student_account

from .forms import CalorieLimitForm, ReserveForm, SetPasswordForm, StudentIdForm, StudentPasswordForm

MEAL_ICONS = {MealType.BREAKFAST: 'sunrise', MealType.LUNCH: 'sun'}


def _day_label(day) -> str:
    return f'{day:%A}, {day.day} {day:%B}'


def student_required(view):
    """Signed-in students with a student profile. Passes the profile as `student`."""

    @login_required(login_url='web:student-login')
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if request.user.role != User.Role.STUDENT:
            return redirect('web:home')
        try:
            student = request.user.student_profile
        except StudentProfile.DoesNotExist:
            return render(request, 'web/student_profile_missing.html', status=403)
        return view(request, student, *args, **kwargs)

    return wrapper


@require_http_methods(['GET', 'POST'])
def student_login(request):
    """Student sign-in by student ID.

    1. The student enters their ID; it must be on the roster.
    2. First time: they choose a password, which creates their account.
       After that: they enter their password.
    Which step to show is decided from the database on every request, never from the form.
    """
    if request.user.is_authenticated:
        return redirect('web:home')

    next_url = request.POST.get('next') or request.GET.get('next', '')
    context = {'next': next_url}
    if request.method == 'GET':
        return render(request, 'web/student_login.html', {**context, 'step': 'id', 'id_form': StudentIdForm()})

    id_form = StudentIdForm(request.POST)
    if not id_form.is_valid():
        return render(request, 'web/student_login.html', {**context, 'step': 'id', 'id_form': id_form})

    roster_entry = id_form.roster_entry
    student_id = id_form.cleaned_data['student_id']
    context.update({'roster_entry': roster_entry, 'student_id': student_id})
    submitted_step = request.POST.get('step')
    has_account = StudentProfile.objects.filter(student_id=student_id).exists()

    if has_account:
        form = StudentPasswordForm(request.POST if submitted_step == 'password' else None)
        if submitted_step == 'password' and form.is_valid():
            user = authenticate(request, student_id=student_id, password=form.cleaned_data['password'])
            if user is not None:
                login(request, user)
                return redirect(_safe_next(request, next_url) or 'web:student-menu')
            form.add_error('password', 'Incorrect password.')
        if submitted_step == 'set_password':
            messages.info(request, 'This student ID already has a password. Enter it to sign in.')
        return render(request, 'web/student_login.html', {**context, 'step': 'password', 'form': form})

    form = SetPasswordForm(request.POST if submitted_step == 'set_password' else None, roster_entry=roster_entry)
    if submitted_step == 'set_password' and form.is_valid():
        try:
            user = set_up_student_account(roster_entry, form.cleaned_data['password'])
        except AccountAlreadySetUp:
            messages.info(request, 'This student ID already has a password. Enter it to sign in.')
            return render(request, 'web/student_login.html',
                          {**context, 'step': 'password', 'form': StudentPasswordForm()})
        login(request, user, backend='users.backends.StudentIdBackend')
        messages.success(request, f'Welcome to DigiCafe, {user.full_name.split()[0]}! Your password is set.')
        return redirect(_safe_next(request, next_url) or 'web:student-menu')
    return render(request, 'web/student_login.html', {**context, 'step': 'set_password', 'form': form})


def _safe_next(request, url):
    if url and url_has_allowed_host_and_scheme(url, {request.get_host()}, request.is_secure()):
        return url
    return None


# --- Menu ------------------------------------------------------------------------------

def _menu_context(request, failed_form: ReserveForm | None = None, failed_item_id: int | None = None) -> dict:
    """The day chips, meal tabs and dishes for the chosen day and meal."""
    menus = list(bookable_menus())
    today = calendar.today()

    days = {}
    for menu in menus:
        days.setdefault(menu.date, {})[menu.meal_type] = menu
    dates = list(days)

    selected_date = parse_date(request.GET.get('date') or '') if request.method == 'GET' else None
    if failed_form is not None:
        selected_date = parse_date(request.POST.get('date') or '')
    if selected_date not in days:
        selected_date = dates[0] if dates else None

    meals_that_day = days.get(selected_date, {})
    selected_meal = request.POST.get('meal') if failed_form is not None else request.GET.get('meal')
    if selected_meal not in meals_that_day:
        # First meal of the day that has a menu, in breakfast → lunch order.
        selected_meal = next((m for m in MealType.values if m in meals_that_day), None)

    menu = meals_that_day.get(selected_meal)
    dishes = []
    for entry in (menu.items.all() if menu else []):
        is_failed = failed_form is not None and entry.id == failed_item_id
        dishes.append({
            'entry': entry,
            'sold_out': entry.available_quantity == 0,
            'max_plates': min(MAX_PLATES_PER_RESERVATION, entry.available_quantity),
            'form': failed_form if is_failed else ReserveForm(initial={'daily_menu_item': entry.id, 'quantity': 1}),
            'auto_open': is_failed,
        })

    return {
        'days': [{'date': d, 'is_today': d == today, 'selected': d == selected_date} for d in dates],
        'selected_date': selected_date,
        'selected_date_label': _day_label(selected_date) if selected_date else '',
        'meal_tabs': [
            {'value': value, 'label': label, 'icon': MEAL_ICONS[value],
             'available': value in meals_that_day, 'selected': value == selected_meal}
            for value, label in MealType.choices
        ],
        'selected_meal': selected_meal,
        'selected_meal_label': MealType(selected_meal).label if selected_meal else '',
        'selected_meal_icon': MEAL_ICONS[selected_meal] if selected_meal else '',
        'dishes': dishes,
        'photo_credits': [d['entry'].menu_item for d in dishes if d['entry'].menu_item.image_credit],
        'max_plates': MAX_PLATES_PER_RESERVATION,
        'pending_count': Reservation.objects.filter(
            student=request.user.student_profile, status=Reservation.Status.PENDING, reservation_date__gte=today,
        ).count(),
    }


@require_GET
@student_required
def student_menu(request, student):
    return render(request, 'web/student_menu.html', _menu_context(request))


@require_POST
@student_required
def reserve(request, student):
    form = ReserveForm(request.POST)
    item_id = None
    if form.is_valid():
        data = form.cleaned_data
        item_id = data['daily_menu_item']
        try:
            reservation = make_reservation(
                student=student,
                daily_menu_item_id=item_id,
                quantity=data['quantity'],
                donation_amount=data['donation_amount'],
            )
        except ReservationError as exc:
            form.add_error(None, str(exc))
        else:
            dish = reservation.daily_menu_item.menu_item.name
            meal = reservation.daily_menu_item.daily_menu.get_meal_type_display().lower()
            messages.success(
                request,
                f'Reserved {reservation.quantity} × {dish} for {meal} on {_day_label(reservation.reservation_date)}.',
            )
            date = reservation.reservation_date.isoformat()
            return redirect(f"{reverse('web:student-menu')}?date={date}&meal={reservation.daily_menu_item.daily_menu.meal_type}")
    else:
        try:
            item_id = int(request.POST.get('daily_menu_item', ''))
        except ValueError:
            item_id = None

    # Show the whole menu again with this dish's dialog open and the errors filled in.
    return render(request, 'web/student_menu.html', _menu_context(request, form, item_id), status=400)


# --- Reservations ------------------------------------------------------------------------

#: Rows per page in "Past and cancelled" (newest first).
PAST_RESERVATIONS_PER_PAGE = 10

STATUS_BADGES = {
    Reservation.Status.PENDING: ('Waiting for payment', 'badge-marigold-solid'),
    Reservation.Status.PAID: ('Paid', 'badge-parrot-soft'),
    Reservation.Status.COMPLETED: ('Picked up', 'badge-muted'),
    Reservation.Status.CANCELLED: ('Cancelled', 'badge-muted'),
    Reservation.Status.REFUNDED: ('Refunded', 'badge-muted'),
}


@require_GET
@student_required
def student_reservations(request, student):
    today = calendar.today()

    def row(reservation):
        label, css = STATUS_BADGES[reservation.status]
        can_act = reservation.status == Reservation.Status.PENDING and reservation.reservation_date >= today
        return {
            'r': reservation,
            'dish': reservation.daily_menu_item.menu_item,
            'meal': reservation.daily_menu_item.daily_menu.get_meal_type_display(),
            'meal_icon': MEAL_ICONS[reservation.daily_menu_item.daily_menu.meal_type],
            'status_label': label,
            'status_class': css,
            'is_today': reservation.reservation_date == today,
            'can_cancel': can_act,
            'can_pay': can_act,
        }

    # Upcoming: still to be eaten (pending or paid, today or later). Everything else is past.
    is_upcoming = Q(status__in=(Reservation.Status.PENDING, Reservation.Status.PAID), reservation_date__gte=today)
    reservations = reservations_for(student)
    upcoming = [row(r) for r in reservations.filter(is_upcoming).reverse()]  # soonest first
    past_page = Paginator(reservations.exclude(is_upcoming), PAST_RESERVATIONS_PER_PAGE).get_page(request.GET.get('page'))
    return render(request, 'web/student_reservations.html', {
        'upcoming': upcoming,
        'past': [row(r) for r in past_page],
        'past_page': past_page,
    })


@require_POST
@student_required
def cancel(request, student, pk):
    try:
        reservation = cancel_reservation(student=student, reservation_id=pk)
    except ReservationError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(
            request,
            f'Cancelled {reservation.daily_menu_item.menu_item.name} on {_day_label(reservation.reservation_date)}.',
        )
    return redirect('web:student-reservations')


# --- Payment (bKash) -----------------------------------------------------------------------


@require_POST
@student_required
def pay(request, student, pk):
    """Start a bKash payment and send the student to bKash's checkout page."""
    callback_url = request.build_absolute_uri(reverse('web:bkash-callback'))
    try:
        _payment, session = start_payment(student=student, reservation_id=pk, callback_url=callback_url)
    except PaymentError as exc:
        messages.error(request, str(exc))
        return redirect('web:student-reservations')
    return redirect(session.redirect_url)


@require_GET
@student_required
def bkash_callback(request, student):
    """bKash sends the student back here with ?paymentID=...&status=success|failure|cancel."""
    payment_id = request.GET.get('paymentID', '')
    callback_status = request.GET.get('status', '')
    if not payment_id:
        messages.error(request, 'bKash did not say which payment this was.')
        return redirect('web:student-reservations')
    try:
        payment = complete_payment(student=student, payment_id=payment_id, callback_status=callback_status)
    except PaymentError as exc:
        messages.error(request, str(exc))
        return redirect('web:student-reservations')

    if payment.status == Payment.Status.COMPLETED:
        code = Reservation.objects.filter(pk=payment.reservation_id).values_list('pickup_code', flat=True).first()
        pickup = f' Your pickup code is {code[:3]} {code[3:]}: show it at the counter.' if code else ''
        messages.success(
            request,
            f'Paid {payment.amount} BDT with bKash. Transaction ID: {payment.trx_id or "pending"}.{pickup}',
        )
    elif payment.status == Payment.Status.CANCELLED:
        messages.info(request, 'Payment cancelled. Your reservation is still waiting for payment.')
    else:
        messages.error(request, 'The bKash payment did not go through. No money was taken; please try again.')
    return redirect('web:student-reservations')


# --- Profile and calorie intake --------------------------------------------------------------

#: Bars in the intake chart: the most recent cafeteria (working) days, ending today.
CHART_DAYS = 7
#: The average is taken over the days in this window on which the student had a paid meal.
AVERAGE_WINDOW_DAYS = 30


def _recent_working_days(count, until):
    days, day = [], until
    while len(days) < count:
        if calendar.is_working_day(day):
            days.append(day)
        day -= timedelta(days=1)
    return days[::-1]


def _pie_point(fraction):
    """Point on the pie's edge (radius 48 around 50,50 in a 100x100 viewBox), clockwise from 12 o'clock."""
    angle = 2 * math.pi * fraction - math.pi / 2
    return 50 + 48 * math.cos(angle), 50 + 48 * math.sin(angle)


def _calorie_split(days):
    """Breakfast and lunch shares of the kcal over these days, with the SVG path of each pie slice.

    Percentages are whole numbers that add up to 100. A meal with 0 kcal gets no slice; if only
    one meal has calories its slice is the whole circle.
    """
    kcal = {value: sum(d.by_meal.get(value, 0) for d in days) for value in MealType.values}
    total = sum(kcal.values())
    if not total:
        return {'total': 0, 'slices': []}
    slices, start, pct_left = [], 0.0, 100
    eaten = [v for v in MealType.values if kcal[v]]
    for i, value in enumerate(eaten):
        share = kcal[value] / total
        pct = pct_left if i == len(eaten) - 1 else round(share * 100)
        pct_left -= pct
        end = start + share
        if share >= 1:
            path = 'M 50 2 A 48 48 0 1 1 49.99 2 Z'
        else:
            (x0, y0), (x1, y1) = _pie_point(start), _pie_point(end)
            large = 1 if share > 0.5 else 0
            path = f'M 50 50 L {x0:.2f} {y0:.2f} A 48 48 0 {large} 1 {x1:.2f} {y1:.2f} Z'
        slices.append({
            'meal': value, 'label': MealType(value).label, 'icon': MEAL_ICONS[value],
            'kcal': kcal[value], 'pct': pct, 'path': path,
        })
        start = end
    return {'total': total, 'slices': slices}


def _meals(day_intake):
    return [
        {'label': label, 'icon': MEAL_ICONS[value], 'kcal': day_intake.by_meal.get(value, 0)}
        for value, label in MealType.choices
    ]


@require_http_methods(['GET', 'POST'])
@student_required
def student_profile(request, student):
    form = CalorieLimitForm(request.POST or None,
                            initial={'daily_calorie_limit': student.daily_calorie_limit})
    if request.method == 'POST' and form.is_valid():
        limit = form.cleaned_data['daily_calorie_limit']
        set_daily_calorie_limit(student, limit)
        messages.success(request, f'Daily limit set to {limit:,} kcal.' if limit else 'Daily limit removed.')
        return redirect('web:student-profile')

    today = calendar.today()
    limit = student.daily_calorie_limit

    window = calorie_intake(student, [today - timedelta(days=i) for i in range(AVERAGE_WINDOW_DAYS)])
    today_intake = window[0]
    eaten = [d for d in window if d.plates]
    average = round(sum(d.total for d in eaten) / len(eaten)) if eaten else None

    week = calorie_intake(student, _recent_working_days(CHART_DAYS, today))
    # Round the scale up to the next 500 kcal so the gridlines land on round numbers.
    scale = max(500, -(-max([d.total for d in week] + [limit or 0]) // 500) * 500)
    bars = [{
        'day': d,
        'is_today': d.date == today,
        'over_limit': bool(limit) and d.total > limit,
        'pct': round(d.total / scale * 100, 1),
        'meals': _meals(d),
    } for d in week]

    upcoming_days = calorie_intake(
        student, [today + timedelta(days=i) for i in range(1, calendar.PLANNING_DAYS_AHEAD + 1)]
    )
    upcoming = [d for d in upcoming_days if d.plates]

    return render(request, 'web/student_profile.html', {
        'student': student,
        'form': form,
        'limit': limit,
        'today_intake': today_intake,
        'today_meals': _meals(today_intake),
        'today_pct': min(100, round(today_intake.total / limit * 100)) if limit else None,
        'remaining': limit - today_intake.total if limit else None,
        'over_limit': today_intake.total - limit if limit else None,
        'average': average,
        'average_days': len(eaten),
        'average_window': AVERAGE_WINDOW_DAYS,
        'bars': bars,
        'week_has_meals': any(d.plates for d in week),
        'week_unknown': sum(d.unknown_plates for d in week),
        'gridlines': [{'label': f'{scale * i // 2:,}', 'pct': 50 * i} for i in (2, 1, 0)],
        'limit_pct': round(limit / scale * 100, 1) if limit else None,
        'upcoming': upcoming,
        'upcoming_total': sum(d.total for d in upcoming),
        'meal_split': _calorie_split(window),
    }, status=400 if form.errors else 200)


# --- Notifications ---------------------------------------------------------------------------


def _back(request):
    return _safe_next(request, request.POST.get('next', '')) or reverse('web:student-menu')


@require_POST
@student_required
def open_notification(request, student, pk):
    """Marks a notification read and goes to what it's about."""
    note = mark_read(request.user, pk)
    if note is None:
        return redirect(_back(request))
    return redirect(_safe_next(request, note.url) or _back(request))


@require_POST
@student_required
def read_all_notifications(request, student):
    mark_all_read(request.user)
    return redirect(_back(request))
