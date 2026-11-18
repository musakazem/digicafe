"""Student portal: sign in by student ID, browse published menus, reserve meals, see and cancel reservations.

Follows spec Use Case 1 (login, shared with admins) and Use Case 3 (browse menu & reserve).
Payment (Use Case 4) comes later, so reservations stay "waiting for payment".
"""
from functools import wraps

from django.contrib import messages
from django.contrib.auth import authenticate, login
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.dateparse import parse_date
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from menu import calendar
from menu.models import MealType
from reservations.models import Reservation
from reservations.services import (
    MAX_PLATES_PER_RESERVATION,
    ReservationError,
    bookable_menus,
    cancel_reservation,
    make_reservation,
    reservations_for,
)
from users.models import StudentProfile, User
from users.services import AccountAlreadySetUp, set_up_student_account

from .forms import ReserveForm, SetPasswordForm, StudentIdForm, StudentPasswordForm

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
        'dishes': dishes,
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
    upcoming, past = [], []
    for reservation in reservations_for(student):
        label, css = STATUS_BADGES[reservation.status]
        row = {
            'r': reservation,
            'dish': reservation.daily_menu_item.menu_item,
            'meal': reservation.daily_menu_item.daily_menu.get_meal_type_display(),
            'meal_icon': MEAL_ICONS[reservation.daily_menu_item.daily_menu.meal_type],
            'status_label': label,
            'status_class': css,
            'is_today': reservation.reservation_date == today,
            'can_cancel': reservation.status == Reservation.Status.PENDING and reservation.reservation_date >= today,
        }
        is_active = reservation.status in (Reservation.Status.PENDING, Reservation.Status.PAID)
        (upcoming if is_active and reservation.reservation_date >= today else past).append(row)
    upcoming.reverse()  # soonest first
    return render(request, 'web/student_reservations.html', {'upcoming': upcoming, 'past': past})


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
