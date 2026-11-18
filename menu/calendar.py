"""The cafeteria calendar. Python port of the React app's src/lib/calendar.ts.

"Today" is the server's local date (TIME_ZONE = Asia/Dhaka), so every admin sees the same
planning window regardless of their own computer's clock.
"""
from datetime import date, timedelta

from django.utils import timezone

#: Admins can add menu items from tomorrow up to this many days ahead.
PLANNING_DAYS_AHEAD = 7
#: The cafeteria week runs Sunday to Thursday. Friday and Saturday are closed.
WORKING_DAYS_PER_WEEK = 5
_SUNDAY = 6  # date.weekday(): Monday is 0, Sunday is 6


def today() -> date:
    return timezone.localdate()


def _day_of_week(day: date) -> int:
    """0 for Sunday ... 6 for Saturday."""
    return (day.weekday() - _SUNDAY) % 7


def is_working_day(day: date) -> bool:
    return _day_of_week(day) < WORKING_DAYS_PER_WEEK


def is_planning_day(day: date) -> bool:
    """True if admins may add items to this date: a working day from tomorrow to PLANNING_DAYS_AHEAD."""
    diff = (day - today()).days
    return 1 <= diff <= PLANNING_DAYS_AHEAD and is_working_day(day)


def last_planning_day() -> date:
    day = today() + timedelta(days=PLANNING_DAYS_AHEAD)
    while not is_working_day(day):
        day -= timedelta(days=1)
    return day


def working_days_of_week(week_offset: int = 0) -> list[date]:
    """The working days of a week, offset from the current one.

    On Friday/Saturday the current week is the upcoming one, since this week is over.
    """
    now = today()
    start = now - timedelta(days=_day_of_week(now))
    if not is_working_day(now):
        start += timedelta(weeks=1)
    start += timedelta(weeks=week_offset)
    return [start + timedelta(days=i) for i in range(WORKING_DAYS_PER_WEEK)]
