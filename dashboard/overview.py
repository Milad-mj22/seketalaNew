from datetime import timedelta
from math import ceil

from django.db.models import Count, F, Q, Sum
from django.db.models.functions import TruncDate

from StoneFlow.models import PreInvoice, PreInvoiceItem
from users.models import Buyer, BuyerActivity


from .date_range import calendar_bounds, dashboard_range


def overview_context(selected_period, user_id, *, date_filter=None):
    if date_filter is None:
        date_filter = dashboard_range({'days': selected_period})
    start_day, end_day = date_filter['start_day'], date_filter['end_day']
    days = (end_day - start_day).days + 1
    start, end = calendar_bounds(start_day, end_day)

    invoices = PreInvoice.objects.filter(created_at__gte=start, created_at__lt=end)
    invoice_days = list(invoices.order_by().annotate(day=TruncDate('created_at')).values('day').annotate(
        total=Count('pk'),
        sold=Count('pk', filter=Q(is_sell=True)),
    ))
    total = sum(day['total'] for day in invoice_days)
    sold = sum(day['sold'] for day in invoice_days)
    converted_value = PreInvoiceItem.objects.filter(
        pre_invoice__created_at__gte=start, pre_invoice__created_at__lt=end, pre_invoice__is_sell=True,
    ).aggregate(value=Sum(F('unit_price') - F('discount'), default=0))['value']

    activity_types = dict(BuyerActivity.ACTIVITY_TYPE_CHOICES)
    activities = list(BuyerActivity.objects.filter(timestamp__gte=start, timestamp__lt=end)
                      .order_by().values('activity_type').annotate(count=Count('pk')).order_by('-count', 'activity_type'))
    activity_total = sum(item['count'] for item in activities)
    for item in activities:
        item['label'] = activity_types.get(item['activity_type'], item['activity_type'])
        item['percent'] = round(item['count'] * 100 / activity_total)

    new_buyers = Buyer.objects.filter(created_date__gte=start, created_date__lt=end).count()
    latest = invoices.order_by('-created_at', '-pk').values(
        'pk', 'created_at', 'created_by_id', 'created_by__username', 'customer__first_name',
        'customer__last_name', 'is_sell',
    )[:6]

    return {
        **date_filter,
        'total_invoices': total,
        'sold_invoices': sold,
        'conversion_rate': sold * 100 / total if total else 0,
        'converted_value': converted_value,
        'activity_total': activity_total,
        'activities': activities,
        'new_buyers': new_buyers,
        'trend': invoice_trend(start_day, days, invoice_days),
        'latest_invoices': [
            {**invoice, 'can_open': invoice['created_by_id'] == user_id}
            for invoice in latest
        ],
    }


def invoice_trend(start_day, days, invoice_days):
    # Keep the chart compact across the available periods and include days with no records.
    step = ceil(days / 10)
    buckets = [
        {
            'start': start_day + timedelta(days=offset),
            'end': start_day + timedelta(days=min(offset + step, days) - 1),
            'total': 0,
            'sold': 0,
        }
        for offset in range(0, days, step)
    ]
    for day in invoice_days:
        bucket = buckets[(day['day'] - start_day).days // step]
        bucket['total'] += day['total']
        bucket['sold'] += day['sold']

    peak = max(bucket['total'] for bucket in buckets) or 1
    for bucket in buckets:
        bucket['sold_percent'] = round(bucket['sold'] * 100 / peak)
        bucket['pending_percent'] = round((bucket['total'] - bucket['sold']) * 100 / peak)
    return buckets
