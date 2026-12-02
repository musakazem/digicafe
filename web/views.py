"""Template views: the server-rendered equivalent of the React app's pages.

These sit beside the DRF views in users/ rather than replacing them. They use Django's
session login (a cookie) instead of JWTs, and call the same menu.services functions a
future DRF menu endpoint would.
"""
import math
from datetime import timedelta
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from menu import calendar
from menu.models import MealType, MenuCategory
from menu.services import (
    MenuError,
    add_daily_menu_item,
    available_menu_items,
    create_menu_item,
    daily_menus_between,
    publish_daily_menu,
    remove_daily_menu_item,
    set_dish_calories,
)
from menu.services import MAX_CALORIES
from reservations.models import Reservation
from reservations.reports import recent_orders, sales_report
from reservations.services import (
    PickupCodeUsed,
    ReservationError,
    confirm_pickup,
    find_order_by_pickup_code,
    normalize_pickup_code,
)
from users.models import User
from users.services import AccountError, create_admin_account, create_organization_account, generate_password

from donations.models import DonationClaim
from donations.services import (
    ClaimCodeUsed,
    DonationError,
    confirm_claim_pickup,
    find_claim_by_pickup_code,
    add_donation_menu_item,
    donation_days,
    donation_menus_for,
    publish_donation_menu,
    remove_donation_menu_item,
)

from .forms import AddDonationItemForm, AddMenuItemForm, AddUserForm, DishForm, LoginForm
from .templatetags.web_tags import taka
from .theme import COOKIE_MAX_AGE, THEME_COOKIE, THEMES


# --- Auth -----------------------------------------------------------------------------

def admin_required(view):
    """Signed-in admins only. Guests go to the login page, other roles to their home page."""

    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if request.user.role != User.Role.ADMIN:
            return redirect('web:home')
        return view(request, *args, **kwargs)

    return wrapper


@require_http_methods(['GET', 'POST'])
def login_view(request):
    if request.user.is_authenticated:
        return redirect('web:home')

    form = LoginForm(request, data=request.POST or None)
    if request.method == 'POST' and form.is_valid():
        login(request, form.user)
        next_url = request.POST.get('next', '')
        if not url_has_allowed_host_and_scheme(next_url, {request.get_host()}, request.is_secure()):
            next_url = reverse('web:home')
        return redirect(next_url)
    return render(request, 'web/login.html', {'form': form, 'next': request.GET.get('next', '')})


@require_POST
def logout_view(request):
    was_student = request.user.is_authenticated and request.user.role == User.Role.STUDENT
    logout(request)
    return redirect('web:student-login' if was_student else 'web:login')


@require_GET
def home(request):
    """'/' sends each user to the right place."""
    if not request.user.is_authenticated:
        # Students are most visitors; the student sign-in links to the staff one.
        return redirect('web:student-login')
    if request.user.role == User.Role.ADMIN:
        return redirect('web:admin-home')
    if request.user.role == User.Role.STUDENT:
        return redirect('web:student-menu')
    if request.user.role == User.Role.ORGANIZATION:
        return redirect('web:org-menu')
    return render(request, 'web/coming_soon.html')


@require_POST
def set_theme(request):
    """Saves the light / dark / system choice and returns to the page it was made on."""
    next_url = request.POST.get('next', '')
    if not url_has_allowed_host_and_scheme(next_url, {request.get_host()}, request.is_secure()):
        next_url = reverse('web:home')
    response = redirect(next_url)
    value = request.POST.get('theme')
    if value in THEMES:
        response.set_cookie(THEME_COOKIE, value, max_age=COOKIE_MAX_AGE, samesite='Lax')
    return response


# --- Admin: weekly menu ---------------------------------------------------------------

MEAL_STYLES = {
    MealType.BREAKFAST: {'icon': 'sunrise', 'chip': 'chip-breakfast'},
    MealType.LUNCH: {'icon': 'sun', 'chip': 'chip-lunch'},
}


def _week_offset(value) -> int:
    try:
        return max(-52, min(52, int(value)))
    except (TypeError, ValueError):
        return 0


def _cell_id(day, meal_type) -> str:
    return f'{day:%Y%m%d}-{meal_type}'


def _week_context(week_offset: int, failed_form: AddMenuItemForm | None = None) -> dict:
    """Everything the weekly menu template needs, worked out up front.

    Django templates deliberately can't call functions with arguments, so the per-cell
    flags the React components compute inline (isDraft, hasFooter, editable...) are
    computed here instead.
    """
    today = calendar.today()
    days = calendar.working_days_of_week(week_offset)
    menus = {(m.date, m.meal_type): m for m in daily_menus_between(days[0], days[-1])}
    catalog = list(available_menu_items())

    rows = []
    for day in days:
        editable = calendar.is_planning_day(day)
        is_past = day < today
        meals = []
        for meal_type, meal_label in MealType.choices:
            menu = menus.get((day, meal_type))
            items = list(menu.items.all()) if menu else []
            is_published = bool(menu and menu.is_published)
            is_draft = bool(menu and not is_published and items)
            show_status = not is_past
            cell_id = _cell_id(day, meal_type)

            cell = {
                'id': cell_id,
                'meal_type': meal_type,
                'label': meal_label,
                **MEAL_STYLES[meal_type],
                'menu': menu,
                'items': items,
                'is_published': is_published,
                'is_draft': is_draft,
                'show_status': show_status,
                'can_remove': editable and not is_published,
                'has_footer': editable or is_draft or (show_status and is_published),
            }
            if editable:
                taken = {entry.menu_item_id for entry in items}
                form = failed_form if failed_form and failed_form.prefix == cell_id else AddMenuItemForm(
                    prefix=cell_id, initial={'date': day, 'meal_type': meal_type},
                )
                options = [{'item': item, 'taken': item.id in taken} for item in catalog]
                cell.update({
                    'form': form,
                    'auto_open': form is failed_form,
                    'suggested': [o for o in options if o['item'].category == meal_type],
                    'others': [o for o in options if o['item'].category != meal_type],
                    'others_label': next(label for value, label in MenuCategory.choices if value != meal_type),
                })
            meals.append(cell)

        rows.append({
            'date': day,
            'is_today': day == today,
            'is_past': is_past,
            'editable': editable,
            'meals': meals,
        })

    return {
        'week': week_offset,
        'first': days[0],
        'last': days[-1],
        'rows': rows,
        'meal_headers': [{'label': label, **MEAL_STYLES[value]} for value, label in MealType.choices],
        'last_planning_day': calendar.last_planning_day(),
        'dev_tools': settings.DEBUG,
    }


def _day_label(day) -> str:
    """Wednesday, 18 November"""
    return f'{day:%A}, {day.day} {day:%B}'


def _back_to_week(request):
    return redirect(f"{reverse('web:admin-home')}?week={_week_offset(request.POST.get('week'))}")


@require_GET
@admin_required
def admin_home(request):
    week = _week_offset(request.GET.get('week'))
    return render(request, 'web/admin_home.html', _week_context(week))


@require_POST
@admin_required
def add_item(request):
    prefix = request.POST.get('cell', '')
    form = AddMenuItemForm(request.POST, prefix=prefix)
    week = _week_offset(request.POST.get('week'))

    if form.is_valid():
        data = form.cleaned_data
        try:
            add_daily_menu_item(
                date=data['date'],
                meal_type=data['meal_type'],
                available_quantity=data['quantity'],
                price_override=data['price_override'],
                menu_item=data['menu_item'],
                user=request.user,
            )
        except MenuError as exc:
            form.add_error(None, str(exc))
        else:
            meal = MealType(data['meal_type']).label.lower()
            messages.success(request, f"Added to {meal} on {_day_label(data['date'])}")
            return _back_to_week(request)

    # Re-render the whole week with this cell's dialog open and showing the errors.
    return render(request, 'web/admin_home.html', _week_context(week, failed_form=form), status=400)


@require_http_methods(['GET', 'POST'])
@admin_required
def admin_dishes(request):
    """Add new dishes to the catalog (name, meal, price, optional calories and photo), next to the list of available dishes."""
    form = DishForm(request.POST or None, request.FILES or None)
    if request.method == 'POST':
        if form.is_valid():
            try:
                dish = create_menu_item(
                    name=form.cleaned_data['name'],
                    category=form.cleaned_data['category'],
                    price=form.cleaned_data['price'],
                    calories=form.cleaned_data['calories'],
                    photo=form.cleaned_data['photo'],
                    stock_photo=form.cleaned_data['stock_photo'],
                    user=request.user,
                )
            except MenuError as exc:  # e.g. someone added the same name a moment ago
                form.add_error('name', str(exc))
            else:
                messages.success(request, f'Added {dish.name} to the catalog')
                return redirect(f"{reverse('web:admin-dishes')}?added={dish.id}")
    return _render_dishes(request, form, focus=request.GET.get('added') or request.GET.get('edited', ''),
                          is_new=bool(request.GET.get('added')), status=400 if form.errors else 200)


def _render_dishes(request, form, *, focus='', is_new=False, calorie_error=None, status=200):
    """The Dishes page. `focus` is the id of a dish just added or edited: its tab opens and its row is highlighted."""
    dishes = list(available_menu_items())
    # Open on the tab of the dish in focus, so it's in view; otherwise on Breakfast.
    focus_dish = next((d for d in dishes if str(d.id) == str(focus)), None)
    active = focus_dish.category if focus_dish else MenuCategory.BREAKFAST
    filters = [
        {'value': value, 'label': label, 'count': sum(d.category == value for d in dishes), 'active': value == active}
        for value, label in MenuCategory.choices
    ]
    return render(request, 'web/admin_dishes.html', {
        'form': form,
        'dishes': dishes,
        'filters': filters,
        'focus': str(focus),
        'just_added': str(focus) if is_new else '',
        'calorie_error': calorie_error,
        'max_calories': MAX_CALORIES,
    }, status=status)


@require_POST
@admin_required
def edit_dish_calories(request, pk):
    """The Edit dialog on a dish in the Dishes list: change or clear its kcal per plate."""
    raw = request.POST.get('calories', '').strip().replace(',', '')
    try:
        calories = int(raw) if raw else None
        dish = set_dish_calories(pk, calories)
    except ValueError:
        error = 'Enter a whole number of kcal, or leave it empty.'
    except MenuError as exc:
        error = str(exc)
    else:
        if calories is None:
            messages.success(request, f'Removed the calorie figure for {dish.name}')
        else:
            messages.success(request, f'{dish.name} is now {calories:,} kcal per plate')
        return redirect(f"{reverse('web:admin-dishes')}?edited={dish.id}")
    return _render_dishes(request, DishForm(), focus=pk,
                          calorie_error={'id': pk, 'error': error, 'value': raw}, status=400)


# --- Donations menu -------------------------------------------------------------------

def _donation_context(failed_form: AddDonationItemForm | None = None) -> dict:
    """Today's and tomorrow's donation menus, each with its own add dialog."""
    today = calendar.today()
    days = donation_days()
    menus = donation_menus_for(days)
    catalog = list(available_menu_items())
    columns = []
    for day in days:
        menu = menus.get(day)
        items = list(menu.items.all()) if menu else []
        is_published = bool(menu and menu.is_published)
        cell_id = f'donate-{day:%Y%m%d}'
        form = failed_form if failed_form and failed_form.prefix == cell_id else AddDonationItemForm(
            prefix=cell_id, initial={'date': day},
        )
        taken = {entry.menu_item_id for entry in items}
        columns.append({
            'id': cell_id,
            'date': day,
            'label': 'Today' if day == today else 'Tomorrow',
            'is_today': day == today,
            'is_closed': not calendar.is_working_day(day),
            'menu': menu,
            'items': items,
            # available_quantity is what's left; claimed plates have been taken off it.
            'plates': sum(entry.available_quantity + entry.claimed for entry in items),
            'claimed': sum(entry.claimed for entry in items),
            'is_published': is_published,
            'is_draft': bool(items) and not is_published,
            'can_remove': not is_published,
            'form': form,
            'auto_open': form is failed_form,
            'groups': [
                {'label': label, 'options': [
                    {'item': item, 'taken': item.id in taken} for item in catalog if item.category == value
                ]}
                for value, label in MenuCategory.choices
            ],
        })
    return {'columns': columns}


@require_GET
@admin_required
def admin_donations(request):
    return render(request, 'web/admin_donations.html', _donation_context())


@require_POST
@admin_required
def add_donation_item(request):
    form = AddDonationItemForm(request.POST, prefix=request.POST.get('cell', ''))
    if form.is_valid():
        data = form.cleaned_data
        try:
            entry = add_donation_menu_item(
                date=data['date'],
                menu_item=data['menu_item'],
                available_quantity=data['quantity'],
                price_override=data['price_override'],
                user=request.user,
            )
        except DonationError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Added {entry.menu_item.name} to the donation menu for {_day_label(data['date'])}")
            return redirect('web:admin-donations')
    return render(request, 'web/admin_donations.html', _donation_context(failed_form=form), status=400)


@require_POST
@admin_required
def remove_donation_item(request, pk):
    try:
        remove_donation_menu_item(pk)
    except DonationError as exc:
        messages.error(request, str(exc))
    return redirect('web:admin-donations')


@require_POST
@admin_required
def publish_donations(request, pk):
    try:
        menu = publish_donation_menu(pk)
    except DonationError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f'The donation menu for {_day_label(menu.date)} is now published')
    return redirect('web:admin-donations')


# --- Users (admin and partner organization accounts) --------------------------------------

@require_http_methods(['GET', 'POST'])
@admin_required
def admin_users(request):
    """Add an admin or a partner organization, next to the lists of both.

    After adding, the page is rendered straight away (not redirected) so a generated password
    can be shown once without storing it in the session or a cookie.
    """
    form = AddUserForm(request.POST or None, initial={'kind': request.GET.get('kind', User.Role.ADMIN)})
    created = None
    if request.method == 'POST' and form.is_valid():
        data = form.cleaned_data
        generated = not data['password']
        password = data['password'] or generate_password()
        try:
            if data['kind'] == User.Role.ADMIN:
                user = create_admin_account(email=data['email'], full_name=data['full_name'], password=password,
                                            faculty_id=data['faculty_id'], department=data['department'])
            else:
                user = create_organization_account(email=data['email'], full_name=data['full_name'], password=password,
                                                   contact_person=data['contact_person'], phone=data['phone'],
                                                   address=data['address'])
        except AccountError as exc:
            form.add_error(None, str(exc))
        else:
            created = {'user': user, 'password': password if generated else None}
            form = AddUserForm(initial={'kind': data['kind']})
    return render(request, 'web/admin_users.html', {
        'form': form,
        'kind': form['kind'].value(),
        'created': created,
        'admins': User.objects.filter(role=User.Role.ADMIN).select_related('admin_profile').order_by('full_name'),
        'organizations': (User.objects.filter(role=User.Role.ORGANIZATION)
                          .select_related('organization_profile').order_by('full_name')),
    }, status=400 if form.errors else 200)


# --- Accounts (sales analytics) ---------------------------------------------------------

#: Periods the Accounts page can show, in days ending today.
ACCOUNT_PERIODS = (7, 30, 90)
DEFAULT_ACCOUNT_PERIOD = 30


def _nice_ceiling(value) -> int:
    """The chart's top: the next 1, 2, 2.5 or 5 × a power of ten at or above `value` (at least 100)."""
    if value <= 100:
        return 100
    magnitude = 10 ** (len(str(int(value))) - 1)
    for step in (1, 2, 2.5, 5, 10):
        if value <= step * magnitude:
            return int(step * magnitude)
    return int(10 * magnitude)


@require_GET
@admin_required
def admin_accounts(request):
    """Orders, revenue and donations over a period, with a daily chart and breakdowns."""
    from .student_views import MEAL_ICONS, STATUS_BADGES

    try:
        period = int(request.GET.get('days', DEFAULT_ACCOUNT_PERIOD))
    except ValueError:
        period = DEFAULT_ACCOUNT_PERIOD
    if period not in ACCOUNT_PERIODS:
        period = DEFAULT_ACCOUNT_PERIOD
    today = calendar.today()
    report = sales_report(today - timedelta(days=period - 1), today)

    scale = _nice_ceiling(max([d.revenue for d in report.days], default=0))
    count = len(report.days)
    # Label every day when there's room, otherwise about 8 evenly spaced days ending with today.
    label_every = 1 if count <= 10 else math.ceil(count / 8)
    bars = [{
        'day': d,
        'is_today': d.date == today,
        'pct': round(float(d.revenue) / scale * 100, 1),
        'show_label': (count - 1 - i) % label_every == 0,
        # Phones have room for half the labels: every other one, counting back from today.
        'alt_label': count > 10 and (count - 1 - i) // label_every % 2 == 1,
        'meals': [{'label': label, 'revenue': d.revenue_by_meal.get(value, 0)} for value, label in MealType.choices],
    } for i, d in enumerate(report.days)]

    best_dish_revenue = max((dish.revenue for dish in report.top_dishes), default=0)
    return render(request, 'web/admin_accounts.html', {
        'report': report,
        'period': period,
        'periods': ACCOUNT_PERIODS,
        'bars': bars,
        'short_axis': count > 10,
        'gridlines': [{'label': f'৳{scale * i // 2:,}', 'pct': 50 * i} for i in (2, 1, 0)],
        'has_sales': report.orders > 0,
        'top_dishes': [
            {'dish': dish, 'pct': round(float(dish.revenue) / float(best_dish_revenue) * 100) if best_dish_revenue else 0}
            for dish in report.top_dishes
        ],
        'meal_rows': [{'meal': m, 'icon': MEAL_ICONS[m.meal]} for m in report.by_meal],
        'statuses': [
            {'label': STATUS_BADGES[value][0], 'css': STATUS_BADGES[value][1], 'count': report.status_counts[value]}
            for value in Reservation.Status.values
        ],
        'recent': [
            {'r': r, 'status_label': STATUS_BADGES[r.status][0], 'status_class': STATUS_BADGES[r.status][1]}
            for r in recent_orders()
        ],
    })


# --- Pickup (pickup codes at the counter) ------------------------------------------------

def _order_ticket(order) -> dict:
    """What the Pickup page shows for a student's paid order."""
    return {
        'kind': 'order', 'id': order.id, 'code': order.pickup_code, 'date': order.reservation_date,
        'title': f'{order.quantity} × {order.daily_menu_item.menu_item.name}',
        'meal': order.daily_menu_item.daily_menu.get_meal_type_display(),
        'note': f'paid {taka(order.amount_due)}',
        'details': [('Student', order.student.user.full_name), ('Student ID', order.student.student_id)],
    }


def _claim_ticket(claim) -> dict:
    """What the Pickup page shows for an organization's donation claim."""
    org = claim.organization
    details = [('Organization', org.name)]
    if org.contact_person:
        details.append(('Contact', org.contact_person))
    if org.phone:
        details.append(('Phone', org.phone))
    return {
        'kind': 'claim', 'id': claim.id, 'code': claim.pickup_code, 'date': claim.claim_date,
        'title': f'{claim.quantity} × {claim.donation_menu_item.menu_item.name}',
        'meal': 'Donation', 'note': 'donated, nothing to pay', 'details': details,
    }


def _find_ticket(raw_code: str) -> dict:
    """The open order or donation claim with this code. Raises ReservationError with the reason if none."""
    code = normalize_pickup_code(raw_code)
    try:
        return _order_ticket(find_order_by_pickup_code(code))
    except ReservationError as order_error:
        try:
            return _claim_ticket(find_claim_by_pickup_code(code))
        except ClaimCodeUsed as claim_error:
            if isinstance(order_error, PickupCodeUsed):
                raise order_error
            raise ReservationError(str(claim_error))
        except DonationError:
            if isinstance(order_error, PickupCodeUsed):
                raise order_error
            raise ReservationError(
                f'No paid order or donation claim has pickup code {code}. Check the number with the student or organization.'
            )


def _confirm_ticket(kind: str, ticket_id: int, code: str, admin) -> str:
    """Marks the order or claim picked up; returns the success message."""
    if kind == 'claim':
        try:
            claim = confirm_claim_pickup(claim_id=ticket_id, code=code, admin=admin)
        except DonationError as exc:
            raise ReservationError(str(exc))
        return (f'Picked up: {claim.quantity} × {claim.donation_menu_item.menu_item.name} '
                f'for {claim.organization.name}.')
    done = confirm_pickup(reservation_id=ticket_id, code=code, admin=admin)
    return f'Picked up: {done.quantity} × {done.daily_menu_item.menu_item.name} for {done.student.user.full_name}.'


@require_http_methods(['GET', 'POST'])
@admin_required
def admin_pickup(request):
    """The counter: enter a pickup code, check the order, mark it picked up.

    Codes belong to students' paid orders or to organizations' donation claims. Two steps, so
    the admin sees what to hand over (and to whom) before the order is closed.
    """
    ticket, error, code = None, None, ''
    if request.method == 'POST':
        code = request.POST.get('code', '').strip()
        if request.POST.get('step') == 'confirm':
            try:
                ticket_id = int(request.POST.get('order', ''))
            except ValueError:
                error = 'Find the order again, then mark it picked up.'
            else:
                try:
                    message = _confirm_ticket(request.POST.get('kind', 'order'), ticket_id, code, request.user)
                except ReservationError as exc:
                    error = str(exc)
                else:
                    messages.success(request, message)
                    return redirect('web:admin-pickup')
        try:
            ticket = _find_ticket(code)
        except ReservationError as exc:
            error = error or str(exc)

    today = calendar.today()
    todays = Reservation.objects.filter(reservation_date=today)
    todays_claims = DonationClaim.objects.filter(claim_date=today)
    recent = [
        {'at': r.picked_up_at, 'code': r.pickup_code, 'who': r.student.user.full_name, 'who_id': r.student.student_id,
         'what': f'{r.quantity} × {r.daily_menu_item.menu_item.name}',
         'meal': r.daily_menu_item.daily_menu.get_meal_type_display().lower(), 'by': r.picked_up_by}
        for r in Reservation.objects.filter(status=Reservation.Status.COMPLETED, picked_up_at__date=today)
        .select_related('student__user', 'daily_menu_item__menu_item', 'daily_menu_item__daily_menu', 'picked_up_by')
        .order_by('-picked_up_at')[:10]
    ] + [
        {'at': c.picked_up_at, 'code': c.pickup_code, 'who': c.organization.name, 'who_id': '',
         'what': f'{c.quantity} × {c.donation_menu_item.menu_item.name}', 'meal': 'donation', 'by': c.picked_up_by}
        for c in DonationClaim.objects.filter(status=DonationClaim.Status.COMPLETED, picked_up_at__date=today)
        .select_related('organization__user', 'donation_menu_item__menu_item', 'picked_up_by')
        .order_by('-picked_up_at')[:10]
    ]
    recent.sort(key=lambda row: row['at'], reverse=True)
    return render(request, 'web/admin_pickup.html', {
        'ticket': ticket,
        'can_hand_over': ticket is not None and ticket['date'] == today,
        'error': error,
        'code': code,
        'today': today,
        'waiting_count': todays.filter(status=Reservation.Status.PAID).count()
        + todays_claims.filter(status=DonationClaim.Status.RESERVED).count(),
        'picked_up_count': todays.filter(status=Reservation.Status.COMPLETED).count()
        + todays_claims.filter(status=DonationClaim.Status.COMPLETED).count(),
        'recent_pickups': recent[:10],
    }, status=400 if error else 200)


@require_POST
@admin_required
def remove_item(request, pk):
    try:
        remove_daily_menu_item(pk)
    except MenuError as exc:
        messages.error(request, str(exc))
    return _back_to_week(request)


@require_POST
@admin_required
def publish_menu(request, pk):
    try:
        menu = publish_daily_menu(pk)
    except MenuError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(
            request,
            f'{menu.get_meal_type_display()} on {_day_label(menu.date)} is now visible to students',
        )
    return _back_to_week(request)


@require_POST
@admin_required
def reset_demo_data(request):
    if not settings.DEBUG:
        raise Http404
    from menu.management.commands.seed_demo_menu import seed_demo_menu

    seed_demo_menu()
    messages.success(request, 'Demo data reset')
    return redirect('web:admin-home')
