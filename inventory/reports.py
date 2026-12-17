"""Numbers for the dashboard charts. Units only: orders don't carry prices yet."""
from collections import defaultdict
from datetime import timedelta

from django.db.models import Sum
from django.utils import timezone

from .models import SaleOrder, SaleOrderEvent, SaleOrderLine, StockLevel

LOW_STOCK_LIMIT = 10
WEEKS = 8
TOP_ITEMS = 8
TOP_DAYS = 30
# A sale counts as sold when the goods leave: handed to the carrier or collected.
LEFT_STATUSES = ("DISPATCHED", "COLLECTED")


def _units_by_order():
    rows = SaleOrderLine.objects.values("order_id").annotate(units=Sum("quantity"))
    return {r["order_id"]: r["units"] for r in rows}


def _sold_events():
    return list(SaleOrderEvent.objects.filter(status__in=LEFT_STATUSES)
                .select_related("order"))


def weekly_sales(today=None):
    """Units sold per week for the last WEEKS weeks, split by sale type."""
    today = today or timezone.localdate()
    this_monday = today - timedelta(days=today.weekday())
    mondays = [this_monday - timedelta(weeks=i) for i in range(WEEKS - 1, -1, -1)]
    units = _units_by_order()

    totals = {m: defaultdict(int) for m in mondays}
    for event in _sold_events():
        day = timezone.localtime(event.timestamp).date()
        monday = day - timedelta(days=day.weekday())
        if monday in totals:
            totals[monday][event.order.method] += units.get(event.order_id, 0)

    return {
        "labels": [m.strftime("%d %b") for m in mondays],
        "delivery": [totals[m]["DELIVERY"] for m in mondays],
        "pickup": [totals[m]["PICKUP"] for m in mondays],
    }


def open_orders():
    """How many orders are waiting at each stage, split by sale type."""
    stages = [("PENDING", "Ordered"), ("PICKED", "Picked"), ("DISPATCHED", "With carrier")]
    counts = defaultdict(int)
    for order in SaleOrder.objects.filter(status__in=[s for s, _ in stages]):
        counts[(order.status, order.method)] += 1
    return {
        "labels": [label for _, label in stages],
        "delivery": [counts[(s, "DELIVERY")] for s, _ in stages],
        "pickup": [counts[(s, "PICKUP")] for s, _ in stages],
    }


def top_sellers(now=None):
    """Best-selling items by units over the last TOP_DAYS days."""
    now = now or timezone.now()
    since = now - timedelta(days=TOP_DAYS)
    order_ids = {e.order_id for e in _sold_events() if e.timestamp >= since}
    rows = (SaleOrderLine.objects.filter(order_id__in=order_ids)
            .values("variant__product__name", "variant__colour")
            .annotate(units=Sum("quantity")).order_by("-units", "variant__product__name")[:TOP_ITEMS])
    return {
        "labels": [f"{r['variant__product__name']} ({r['variant__colour']})" for r in rows],
        "units": [r["units"] for r in rows],
    }


def low_stock():
    """Items at or below the limit at a real location, emptiest first."""
    levels = (StockLevel.objects.filter(location__is_transit=False, quantity__lte=LOW_STOCK_LIMIT)
              .select_related("variant__product", "location")
              .order_by("quantity", "variant__product__name")[:10])
    return [{"item": str(level.variant), "sku": level.variant.sku,
             "location": level.location.name, "quantity": level.quantity} for level in levels]


def summary(weekly, open_data):
    """The four headline numbers shown as cards."""
    low = StockLevel.objects.filter(
        location__is_transit=False, quantity__lte=LOW_STOCK_LIMIT).count()
    return {
        "units_this_week": weekly["delivery"][-1] + weekly["pickup"][-1],
        "open_orders": sum(open_data["delivery"]) + sum(open_data["pickup"]),
        "to_pick": open_data["delivery"][0] + open_data["pickup"][0],
        "low_stock_count": low,
    }


def dashboard():
    weekly, open_data = weekly_sales(), open_orders()
    return {
        "weekly": weekly, "open": open_data, "top": top_sellers(),
        "low_stock": low_stock(), "low_stock_limit": LOW_STOCK_LIMIT,
        "summary": summary(weekly, open_data),
    }
