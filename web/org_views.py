"""Partner organization portal: sign in with email (the staff sign-in page), see the donation
menus for today and tomorrow, claim plates, and show the pickup code at the counter.
"""
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST

from donations.models import DonationClaim
from donations.services import DonationError, cancel_claim, claim_donation, claimable_menus, claims_for
from menu import calendar
from users.models import OrganizationProfile, User

PAST_CLAIMS_PER_PAGE = 10


def organization_required(view):
    """Signed-in organizations only. Passes the organization's profile as `org`."""

    @login_required(login_url='web:login')
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if request.user.role != User.Role.ORGANIZATION:
            return redirect('web:home')
        # Accounts made in the Django admin may not have a profile yet; the name is on the user.
        org, _ = OrganizationProfile.objects.get_or_create(user=request.user)
        return view(request, org, *args, **kwargs)

    return wrapper


def _menu_context(org, failed: dict | None = None) -> dict:
    today = calendar.today()
    days = []
    for menu in claimable_menus():
        dishes = []
        for entry in sorted(menu.items.all(), key=lambda e: e.menu_item.name):
            failed_here = failed if failed and failed['item_id'] == entry.id else None
            dishes.append({
                'entry': entry,
                'gone': entry.available_quantity == 0,
                'error': failed_here and failed_here['error'],
                'quantity': failed_here['quantity'] if failed_here else 1,
                'auto_open': failed_here is not None,
            })
        days.append({
            'date': menu.date,
            'label': 'Today' if menu.date == today else 'Tomorrow',
            'dishes': dishes,
            'left': sum(d['entry'].available_quantity for d in dishes),
        })
    return {
        'days': days,
        'org': org,
        'open_claims': claims_for(org).filter(status=DonationClaim.Status.RESERVED, claim_date__gte=today).count(),
    }


@require_GET
@organization_required
def org_menu(request, org):
    return render(request, 'web/org_menu.html', _menu_context(org))


@require_POST
@organization_required
def claim(request, org):
    try:
        item_id = int(request.POST.get('item', ''))
    except ValueError:
        messages.error(request, 'Choose a dish to claim.')
        return redirect('web:org-menu')
    raw = request.POST.get('quantity', '').strip()
    try:
        quantity = int(raw)
    except ValueError:
        error = 'Enter a whole number of plates.'
    else:
        try:
            done = claim_donation(organization=org, item_id=item_id, quantity=quantity)
        except DonationError as exc:
            error = str(exc)
        else:
            day = 'today' if done.claim_date == calendar.today() else f'on {done.claim_date:%A}'
            messages.success(
                request,
                f'Claimed {done.quantity} × {done.donation_menu_item.menu_item.name}. Collect it {day} '
                f'with pickup code {done.pickup_code[:3]} {done.pickup_code[3:]}.',
            )
            return redirect('web:org-claims')
    context = _menu_context(org, failed={'item_id': item_id, 'error': error, 'quantity': raw})
    return render(request, 'web/org_menu.html', context, status=400)


CLAIM_BADGES = {
    DonationClaim.Status.RESERVED: ('Ready to collect', 'badge-parrot-soft'),
    DonationClaim.Status.COMPLETED: ('Picked up', 'badge-muted'),
    DonationClaim.Status.CANCELLED: ('Cancelled', 'badge-muted'),
}


def _claim_row(claim, today) -> dict:
    label, css = CLAIM_BADGES[claim.status]
    open_ = claim.status == DonationClaim.Status.RESERVED
    if open_ and claim.claim_date < today:
        label, css = 'Not collected', 'badge-muted'
    return {
        'c': claim,
        'dish': claim.donation_menu_item.menu_item,
        'is_today': claim.claim_date == today,
        'status_label': label,
        'status_class': css,
        'show_code': open_ and claim.claim_date >= today,
        'can_cancel': open_ and claim.claim_date >= today,
    }


@require_GET
@organization_required
def org_claims(request, org):
    today = calendar.today()
    claims = claims_for(org)
    upcoming = claims.filter(status=DonationClaim.Status.RESERVED, claim_date__gte=today).order_by('claim_date', 'created_at')
    past = claims.exclude(pk__in=upcoming.values('pk')).order_by('-claim_date', '-created_at')
    page = Paginator(past, PAST_CLAIMS_PER_PAGE).get_page(request.GET.get('page'))
    return render(request, 'web/org_claims.html', {
        'org': org,
        'upcoming': [_claim_row(c, today) for c in upcoming],
        'past': [_claim_row(c, today) for c in page.object_list],
        'past_page': page,
    })


@require_POST
@organization_required
def cancel(request, org, pk):
    try:
        done = cancel_claim(organization=org, claim_id=pk)
    except DonationError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f'Cancelled {done.quantity} × {done.donation_menu_item.menu_item.name}.')
    return redirect('web:org-claims')
