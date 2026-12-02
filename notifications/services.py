"""Notifications for students: going over their daily calorie limit, and reservations to pay for.

Notifications are derived from the student's reservations rather than sent from each place
that changes them: `sync_student_notifications` compares what should be in the tray right now
with what is there, adds what's new, updates what changed and removes what's no longer true
(a reservation was paid or cancelled, the limit was raised). The web frontend calls it before
showing the tray, so it's always current, and paying, cancelling or seeding data needs no hooks.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from menu import calendar
from reservations.models import Reservation
from reservations.services import calorie_intake

from .models import Notification

Kind = Notification.Kind

#: How many notifications the tray shows.
TRAY_SIZE = 15


def _taka(amount: Decimal) -> str:
    return f'৳{amount.normalize():,f}'


def _day(day: date, today: date) -> str:
    if day == today:
        return 'today'
    if day == today + timedelta(days=1):
        return 'tomorrow'
    return f'on {day:%a} {day.day} {day:%b}'


def _wanted(student, today: date) -> dict[str, dict]:
    """Key -> fields of every notification that should exist for the student right now."""
    wanted = {}

    limit = student.daily_calorie_limit
    if limit:
        days = [today + timedelta(days=i) for i in range(calendar.PLANNING_DAYS_AHEAD + 1)]
        for day in calorie_intake(student, days):
            if day.total > limit:
                when = _day(day.date, today)
                wanted[f'{Kind.CALORIE_LIMIT}:{day.date.isoformat()}'] = {
                    'kind': Kind.CALORIE_LIMIT,
                    'title': f'Over your calorie limit {when}',
                    'body': f'Your paid meals {when} come to {day.total:,} kcal, '
                            f'{day.total - limit:,} kcal more than your {limit:,} kcal limit.',
                    'url': reverse('web:student-profile'),
                }

    pending = (
        Reservation.objects.filter(student=student, status=Reservation.Status.PENDING, reservation_date__gte=today)
        .select_related('daily_menu_item__menu_item', 'daily_menu_item__daily_menu')
    )
    for r in pending:
        meal = r.daily_menu_item.daily_menu.get_meal_type_display().lower()
        plates = f'{r.quantity} plates' if r.quantity > 1 else '1 plate'
        wanted[f'{Kind.PAYMENT_DUE}:{r.id}'] = {
            'kind': Kind.PAYMENT_DUE,
            'title': f'Pay for {r.daily_menu_item.menu_item.name}',
            'body': f'{plates} for {meal} {_day(r.reservation_date, today)}. '
                    f'{_taka(r.amount_due)} is waiting for payment with bKash.',
            'url': reverse('web:student-reservations'),
        }
    return wanted


def _still_managed(note: Notification, today: date) -> bool:
    """Whether sync may remove this notification once it's no longer true.

    Calorie notifications for past days are kept as history; everything else is up to sync.
    """
    if note.kind == Kind.CALORIE_LIMIT:
        return date.fromisoformat(note.key.split(':', 1)[1]) >= today
    return True


@transaction.atomic
def sync_student_notifications(student) -> None:
    today = calendar.today()
    wanted = _wanted(student, today)
    existing = {n.key: n for n in Notification.objects.select_for_update().filter(user=student.user)}

    for key, fields in wanted.items():
        note = existing.get(key)
        if note is None:
            Notification.objects.create(user=student.user, key=key, **fields)
        elif any(getattr(note, name) != value for name, value in fields.items()):
            # Same subject, new details (e.g. another meal paid): update it, keep it read or unread.
            for name, value in fields.items():
                setattr(note, name, value)
            note.save(update_fields=list(fields))

    stale = [n.pk for key, n in existing.items() if key not in wanted and _still_managed(n, today)]
    if stale:
        Notification.objects.filter(pk__in=stale).delete()


def tray(user) -> tuple[list[Notification], int]:
    """The most recent notifications and how many are unread."""
    notes = Notification.objects.filter(user=user)
    return list(notes[:TRAY_SIZE]), notes.filter(read_at__isnull=True).count()


def mark_read(user, notification_id: int) -> Notification | None:
    note = Notification.objects.filter(user=user, pk=notification_id).first()
    if note is not None and note.read_at is None:
        note.read_at = timezone.now()
        note.save(update_fields=['read_at'])
    return note


def mark_all_read(user) -> int:
    return Notification.objects.filter(user=user, read_at__isnull=True).update(read_at=timezone.now())
