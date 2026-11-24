"""Template views: the server-rendered equivalent of the React app's pages.

These sit beside the DRF views in users/ rather than replacing them. They use Django's
session login (a cookie) instead of JWTs, and call the same menu.services functions a
future DRF menu endpoint would.
"""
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
)
from users.models import User

from .forms import AddMenuItemForm, DishForm, LoginForm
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
    # The organization area doesn't exist yet.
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
    """Add new dishes to the catalog (name and price), next to the list of available dishes."""
    form = DishForm(request.POST or None)
    if request.method == 'POST':
        if form.is_valid():
            try:
                dish = create_menu_item(
                    name=form.cleaned_data['name'],
                    category=form.cleaned_data['category'],
                    price=form.cleaned_data['price'],
                    user=request.user,
                )
            except MenuError as exc:  # e.g. someone added the same name a moment ago
                form.add_error('name', str(exc))
            else:
                messages.success(request, f'Added {dish.name} to the catalog')
                return redirect(f"{reverse('web:admin-dishes')}?added={dish.id}")
    dishes = list(available_menu_items())
    just_added = request.GET.get('added', '')
    # Open on the tab of the dish just added, so it's in view; otherwise on Breakfast.
    added_dish = next((d for d in dishes if str(d.id) == just_added), None)
    active = added_dish.category if added_dish else MenuCategory.BREAKFAST
    filters = [
        {'value': value, 'label': label, 'count': sum(d.category == value for d in dishes), 'active': value == active}
        for value, label in MenuCategory.choices
    ]
    return render(request, 'web/admin_dishes.html', {
        'form': form,
        'dishes': dishes,
        'filters': filters,
        'just_added': just_added,
    }, status=400 if form.errors else 200)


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
