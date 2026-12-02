"""Donation menu rules: which catalog dishes can be donated, today and tomorrow, and how
partner organizations claim them.

Works like the weekly menu (menu.services): admins add dishes to a draft, then publish it,
and published dishes can't be removed. The differences: one list per day instead of one per
meal, and only today and tomorrow can be planned. Functions raise DonationError with a
message that is safe to show to the admin.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import F, Prefetch, Q, Sum
from django.utils import timezone

from menu import calendar
from menu.models import MenuItem

from reservations.services import ReservationError, draw_pickup_code, normalize_pickup_code

from .models import DonationClaim, DonationMenu, DonationMenuItem

#: Today plus this many days can be planned: today and tomorrow.
DONATION_DAYS_AHEAD = 1


class DonationError(Exception):
    pass


def donation_days() -> list[date]:
    """The days the donation menu can be planned for: today and tomorrow."""
    today = calendar.today()
    return [today + timedelta(days=i) for i in range(DONATION_DAYS_AHEAD + 1)]


def is_donation_day(day: date) -> bool:
    return day in donation_days()


def donation_menus_for(days: list[date]) -> dict[date, DonationMenu]:
    """The donation menus on these days, by date, with their dishes loaded.

    Each dish has `claimed`: plates organizations have claimed and not cancelled. Its
    available_quantity is what is left.
    """
    active = Q(claims__status__in=(DonationClaim.Status.RESERVED, DonationClaim.Status.COMPLETED))
    items = DonationMenuItem.objects.select_related('menu_item').annotate(
        claimed=Sum('claims__quantity', filter=active, default=0),
    )
    menus = DonationMenu.objects.filter(date__in=days).prefetch_related(Prefetch('items', queryset=items))
    return {m.date: m for m in menus}


@transaction.atomic
def add_donation_menu_item(*, date: date, menu_item: MenuItem, available_quantity: int,
                           price_override: Decimal | None = None, user=None) -> DonationMenuItem:
    """Adds a dish to a day's donation menu, creating the menu if needed."""
    if not is_donation_day(date):
        raise DonationError('The donation menu can only be planned for today and tomorrow.')
    if not menu_item.is_available:
        raise DonationError(f'{menu_item.name} is not available any more.')
    if available_quantity < 1:
        raise DonationError('Plates must be at least 1.')
    menu, _ = DonationMenu.objects.get_or_create(date=date, defaults={'created_by': user})
    if menu.items.filter(menu_item=menu_item).exists():
        raise DonationError('That dish is already on this donation menu.')
    try:
        with transaction.atomic():
            return DonationMenuItem.objects.create(
                donation_menu=menu,
                menu_item=menu_item,
                available_quantity=available_quantity,
                price_override=price_override,
            )
    except IntegrityError:  # two admins adding the same dish at the same moment
        raise DonationError('That dish is already on this donation menu.')


@transaction.atomic
def remove_donation_menu_item(item_id: int) -> None:
    entry = (
        DonationMenuItem.objects.select_related('donation_menu')
        .select_for_update()
        .filter(pk=item_id)
        .first()
    )
    if entry is None:
        return
    if entry.donation_menu.is_published:
        raise DonationError('Dishes cannot be removed from a published donation menu.')
    entry.delete()


@transaction.atomic
def publish_donation_menu(menu_id: int) -> DonationMenu:
    menu = DonationMenu.objects.select_for_update().filter(pk=menu_id).first()
    if menu is None:
        raise DonationError('Donation menu not found.')
    if menu.date < calendar.today():
        raise DonationError('That day is over.')
    if not menu.items.exists():
        raise DonationError('Add at least one dish before publishing.')
    menu.is_published = True
    menu.save(update_fields=['is_published'])
    return menu


# --- Claims by partner organizations ------------------------------------------------------

class ClaimCodeUsed(DonationError):
    """The code belongs to a claim that was already picked up."""


def claimable_menus() -> list[DonationMenu]:
    """Published donation menus organizations can claim from: today and tomorrow."""
    menus = donation_menus_for(donation_days())
    return [menus[day] for day in sorted(menus) if menus[day].is_published]


@transaction.atomic
def claim_donation(*, organization, item_id: int, quantity: int) -> DonationClaim:
    """Reserves donated plates for an organization and gives the claim its pickup code."""
    if quantity < 1:
        raise DonationError('Claim at least 1 plate.')
    # Lock the row so two organizations can't take the last plates at the same moment.
    entry = (
        DonationMenuItem.objects.select_for_update()
        .select_related('donation_menu', 'menu_item')
        .filter(pk=item_id)
        .first()
    )
    if entry is None or not entry.donation_menu.is_published:
        raise DonationError('That dish is not on the donation menu.')
    if entry.donation_menu.date < calendar.today():
        raise DonationError('That day is over.')
    if entry.available_quantity == 0:
        raise DonationError(f'All plates of {entry.menu_item.name} have been claimed.')
    if quantity > entry.available_quantity:
        raise DonationError(f'Only {entry.available_quantity} plates of {entry.menu_item.name} are left.')

    DonationMenuItem.objects.filter(pk=entry.pk).update(available_quantity=F('available_quantity') - quantity)
    for _ in range(10):
        try:
            code = draw_pickup_code()
        except ReservationError as exc:
            raise DonationError(str(exc))
        try:
            with transaction.atomic():
                return DonationClaim.objects.create(
                    organization=organization,
                    donation_menu_item=entry,
                    quantity=quantity,
                    claim_date=entry.donation_menu.date,
                    pickup_code=code,
                )
        except IntegrityError:  # another claim took the same code a moment ago
            continue
    raise DonationError('Could not create a pickup code. Please try again.')


@transaction.atomic
def cancel_claim(*, organization, claim_id: int) -> DonationClaim:
    """Cancels a claim that hasn't been collected and puts its plates back for other organizations."""
    claim = DonationClaim.objects.select_for_update().filter(pk=claim_id, organization=organization).first()
    if claim is None:
        raise DonationError('Claim not found.')
    if claim.status != DonationClaim.Status.RESERVED:
        raise DonationError('Only claims that have not been picked up can be cancelled.')
    if claim.claim_date < calendar.today():
        raise DonationError('That day is over.')
    DonationMenuItem.objects.filter(pk=claim.donation_menu_item_id).update(
        available_quantity=F('available_quantity') + claim.quantity
    )
    claim.status = DonationClaim.Status.CANCELLED
    claim.save(update_fields=['status', 'updated_at'])
    return claim


def claims_for(organization):
    return DonationClaim.objects.filter(organization=organization).select_related('donation_menu_item__menu_item')


def _with_claim_details(queryset):
    return queryset.select_related('organization__user', 'donation_menu_item__menu_item')


def find_claim_by_pickup_code(raw_code: str) -> DonationClaim:
    """The reserved claim with this code, for the admin to check before handing it over."""
    try:
        code = normalize_pickup_code(raw_code)
    except ReservationError as exc:
        raise DonationError(str(exc))
    claim = _with_claim_details(
        DonationClaim.objects.filter(status=DonationClaim.Status.RESERVED, pickup_code=code)
    ).first()
    if claim is not None:
        return claim
    used = (
        _with_claim_details(DonationClaim.objects.filter(status=DonationClaim.Status.COMPLETED, pickup_code=code))
        .order_by('-picked_up_at').first()
    )
    if used is not None and used.picked_up_at:
        when = timezone.localtime(used.picked_up_at)
        raise ClaimCodeUsed(
            f'Code {code} was already used: {used.organization.name} picked up {used.quantity} × '
            f'{used.donation_menu_item.menu_item.name} on {when:%a} {when.day} {when:%b} at {when:%H:%M}.'
        )
    raise DonationError(f'No donation claim has pickup code {code}.')


@transaction.atomic
def confirm_claim_pickup(*, claim_id: int, code: str, admin) -> DonationClaim:
    """Marks a claim picked up. Only on its day, and only once."""
    try:
        code = normalize_pickup_code(code)
    except ReservationError as exc:
        raise DonationError(str(exc))
    claim = DonationClaim.objects.select_for_update().filter(pk=claim_id, pickup_code=code).first()
    if claim is None:
        raise DonationError(f'No donation claim has pickup code {code}.')
    if claim.status == DonationClaim.Status.COMPLETED:
        raise DonationError('This claim has already been picked up.')
    if claim.status != DonationClaim.Status.RESERVED:
        raise DonationError('This claim was cancelled, so it cannot be picked up.')
    today = calendar.today()
    if claim.claim_date != today:
        day = claim.claim_date
        tense = 'was' if day < today else 'is'
        raise DonationError(f'This claim {tense} for {day:%A} {day.day} {day:%B}. It can only be picked up on that day.')
    claim.status = DonationClaim.Status.COMPLETED
    claim.picked_up_at = timezone.now()
    claim.picked_up_by = admin
    claim.save(update_fields=['status', 'picked_up_at', 'picked_up_by', 'updated_at'])
    return claim
