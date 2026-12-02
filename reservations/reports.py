"""Sales figures for the admin Accounts page.

Definitions used throughout:
- An order is a reservation. It counts as **sold** once it's paid or picked up; pending,
  cancelled and refunded orders bring in no money.
- Orders are counted on the day the meal is served (`reservation_date`), not the day they were
  placed, so "Monday's revenue" is what Monday's breakfast and lunch brought in.
- Revenue is the price of the plates (`total_amount`). Donations are counted separately, since
  they're passed on to partner organizations.
"""
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, Sum

from menu import calendar
from menu.models import MealType

from .models import Reservation

SOLD = (Reservation.Status.PAID, Reservation.Status.COMPLETED)
ZERO = Decimal('0')

#: How many dishes the "Top dishes" table lists.
TOP_DISHES = 8


@dataclass
class DaySales:
    date: date
    orders: int = 0
    plates: int = 0
    revenue: Decimal = ZERO
    donations: Decimal = ZERO
    revenue_by_meal: dict[str, Decimal] = field(default_factory=dict)


@dataclass
class MealSales:
    meal: str
    label: str
    orders: int
    plates: int
    revenue: Decimal


@dataclass
class DishSales:
    name: str
    orders: int
    plates: int
    revenue: Decimal


@dataclass
class SalesReport:
    start: date
    end: date
    days: list[DaySales]  # every working day in the period, oldest first
    orders: int
    plates: int
    revenue: Decimal
    donations: Decimal
    previous_revenue: Decimal  # the same number of days just before `start`
    by_meal: list[MealSales]
    top_dishes: list[DishSales]
    status_counts: dict[str, int]  # every order in the period, by status
    pending_orders: int  # unpaid orders that can still be paid (today onwards), any period
    pending_amount: Decimal
    ahead_orders: int  # sold orders for meals after `end`
    ahead_revenue: Decimal

    @property
    def average_order(self) -> Decimal | None:
        return (self.revenue / self.orders).quantize(Decimal('0.01')) if self.orders else None

    @property
    def revenue_change(self) -> int | None:
        """Percentage change from the previous period, or None when there's nothing to compare."""
        if not self.previous_revenue:
            return None
        return round((self.revenue - self.previous_revenue) / self.previous_revenue * 100)


def _totals(queryset):
    return queryset.aggregate(
        orders=Count('id'), plates=Sum('quantity'), revenue=Sum('total_amount'), donations=Sum('donation_amount'),
    )


def sales_report(start: date, end: date) -> SalesReport:
    period = Reservation.objects.filter(reservation_date__range=(start, end))
    sold = period.filter(status__in=SOLD).order_by()
    meal_field = 'daily_menu_item__daily_menu__meal_type'

    days = {}
    day = start
    while day <= end:
        if calendar.is_working_day(day):
            days[day] = DaySales(date=day)
        day += timedelta(days=1)
    rows = sold.values('reservation_date', meal_field).annotate(
        orders=Count('id'), plates=Sum('quantity'), revenue=Sum('total_amount'), donations=Sum('donation_amount'),
    )
    for row in rows:
        # A sale on a closed day (shouldn't happen) still gets its own bar rather than vanishing.
        entry = days.setdefault(row['reservation_date'], DaySales(date=row['reservation_date']))
        entry.orders += row['orders']
        entry.plates += row['plates']
        entry.revenue += row['revenue']
        entry.donations += row['donations']
        meal = row[meal_field]
        entry.revenue_by_meal[meal] = entry.revenue_by_meal.get(meal, ZERO) + row['revenue']

    by_meal_rows = {
        row[meal_field]: row
        for row in sold.values(meal_field).annotate(
            orders=Count('id'), plates=Sum('quantity'), revenue=Sum('total_amount'),
        )
    }
    by_meal = [
        MealSales(meal=value, label=label, orders=by_meal_rows.get(value, {}).get('orders', 0),
                  plates=by_meal_rows.get(value, {}).get('plates') or 0,
                  revenue=by_meal_rows.get(value, {}).get('revenue') or ZERO)
        for value, label in MealType.choices
    ]

    top_dishes = [
        DishSales(name=row['daily_menu_item__menu_item__name'], orders=row['orders'], plates=row['plates'],
                  revenue=row['revenue'])
        for row in sold.values('daily_menu_item__menu_item__name')
        .annotate(orders=Count('id'), plates=Sum('quantity'), revenue=Sum('total_amount'))
        .order_by('-revenue', 'daily_menu_item__menu_item__name')[:TOP_DISHES]
    ]

    status_counts = {status: 0 for status in Reservation.Status.values}
    for row in period.order_by().values('status').annotate(n=Count('id')):
        status_counts[row['status']] = row['n']

    totals = _totals(sold)
    length = (end - start).days + 1
    previous = Reservation.objects.filter(
        status__in=SOLD, reservation_date__range=(start - timedelta(days=length), start - timedelta(days=1)),
    ).aggregate(revenue=Sum('total_amount'))
    today = calendar.today()
    pending = Reservation.objects.filter(status=Reservation.Status.PENDING, reservation_date__gte=today).aggregate(
        orders=Count('id'), plates_amount=Sum('total_amount'), donations=Sum('donation_amount'),
    )
    ahead = Reservation.objects.filter(status__in=SOLD, reservation_date__gt=end).aggregate(
        orders=Count('id'), revenue=Sum('total_amount'),
    )

    return SalesReport(
        start=start,
        end=end,
        days=[days[d] for d in sorted(days)],
        orders=totals['orders'],
        plates=totals['plates'] or 0,
        revenue=totals['revenue'] or ZERO,
        donations=totals['donations'] or ZERO,
        previous_revenue=previous['revenue'] or ZERO,
        by_meal=by_meal,
        top_dishes=top_dishes,
        status_counts=status_counts,
        pending_orders=pending['orders'],
        pending_amount=(pending['plates_amount'] or ZERO) + (pending['donations'] or ZERO),
        ahead_orders=ahead['orders'],
        ahead_revenue=ahead['revenue'] or ZERO,
    )


def recent_orders(limit: int = 10):
    """The most recently placed orders, any status."""
    return Reservation.objects.select_related(
        'student__user', 'daily_menu_item__menu_item', 'daily_menu_item__daily_menu',
    ).order_by('-created_at', '-id')[:limit]
