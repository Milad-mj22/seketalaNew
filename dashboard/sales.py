from datetime import timedelta

from django.core.cache import cache
from django.db.models import Count, Max, Min, OuterRef, Subquery, Sum
from django.db.models.functions import Coalesce, Trim
from django.utils import timezone

from DataAnalysis.models import FoodItems, Invoice, InvoiceItem
from DataAnalysis.utils import normalize_iranian_mobile


from .date_range import DIGITS, calendar_bounds


SALES_PERIODS = (('7', '۷ روز'), ('30', '۳۰ روز'), ('90', '۹۰ روز'), ('all', 'کل سوابق'))
SALES_REPORTS = {
    'top-amount': ('top_amount', 'بیشترین مبلغ خرید'),
    'top-orders': ('top_orders', 'بیشترین تعداد سفارش'),
    'low-amount': ('low_amount', 'کمترین مبلغ خرید'),
    'single-buyers': ('single_buyers', 'مشتریان تک‌خریدی'),
    'top-products': ('products', 'کالاهای پرفروش'),
}
LIST_LIMIT = 8


def sales_summary(period, date_range=None):
    if date_range is not None:
        start, end = date_range
        return cache.get_or_set(
            f'dashboard:sales:v4:{timezone.get_current_timezone_name()}:{start}:{end}',
            lambda: summarize_sales(None, date_range), timeout=120,
        )
    period = period if period in dict(SALES_PERIODS) else '30'
    return cache.get_or_set(f'dashboard:sales:v4:legacy:{period}', lambda: summarize_sales(period), timeout=120)


def sales_context(period, date_range=None):
    summary = sales_summary(period, date_range)
    return {
        **summary,
        'customer_reports': [
            {'slug': slug, 'title': title, 'rows': summary[key][:LIST_LIMIT]}
            for slug, (key, title) in SALES_REPORTS.items() if key != 'products'
        ],
        'products': summary['products'][:LIST_LIMIT],
    }


def sales_report(period, slug, date_range=None):
    summary = sales_summary(period, date_range)
    key, title = SALES_REPORTS[slug]
    rows = summary[key]
    products = key == 'products'
    return {
        'period': summary['period'], 'options': SALES_PERIODS,
        'start': summary['start'], 'end': summary['end'],
        'title': title, 'rows': rows, 'products': products,
        'total_orders': None if products else sum(row['orders'] for row in rows),
        'total_amount': None if products else sum(row['amount'] for row in rows),
        'net_amount': None if products else sum(row['net_amount'] for row in rows),
    }


def summarize_sales(period, date_range=None):
    invoices = Invoice.objects.filter(total_price__gt=0)
    if date_range is not None:
        start, end = date_range
        lower, upper = calendar_bounds(start, end)
        invoices = invoices.filter(created_at__gte=lower, created_at__lt=upper)
    else:
        end = invoices.aggregate(last=Max('created_at'))['last']
        if period != 'all' and end:
            # Include calendar days through the most recent recorded sales, even when imports are delayed.
            local_last = timezone.localtime(end) if timezone.is_aware(end) else end
            start = (local_last - timedelta(days=int(period) - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
            invoices = invoices.filter(created_at__gte=start, created_at__lte=end)
        else:
            start = invoices.aggregate(first=Min('created_at'))['first']

    ranked, order_count, amount, discount, unknown_count = aggregate_customers(invoices)
    single_buyers = sorted(
        (buyer for buyer in ranked if buyer['orders'] == 1),
        key=lambda row: (row['last_order'], row['amount'], row['phone']),
        reverse=True,
    )
    products = product_rankings(invoices)

    return {
        'period': period, 'options': SALES_PERIODS, 'start': start, 'end': end,
        'order_count': order_count, 'amount': amount, 'net_amount': amount - discount, 'unknown_count': unknown_count,
        'customer_count': len(ranked), 'single_count': len(single_buyers),
        'repeat_count': len(ranked) - len(single_buyers),
        'top_amount': sorted(ranked, key=lambda row: (-row['amount'], -row['orders'], row['phone'])),
        'top_orders': sorted(ranked, key=lambda row: (-row['orders'], -row['amount'], row['phone'])),
        'low_amount': sorted(ranked, key=lambda row: (row['amount'], row['orders'], row['phone'])),
        'single_buyers': single_buyers,
        'products': products,
    }


def aggregate_customers(invoices, *, include_subscriptions=False):
    group_fields = ('phone', 'name', 'moshtarak') if include_subscriptions else ('phone', 'name')
    customer_groups = invoices.order_by().values(*group_fields).annotate(
        orders=Count('pk'), amount=Sum('total_price'), discount=Sum('discount'), last_order=Max('created_at'),
    )
    customers = {}
    order_count = amount = discount = unknown_count = 0
    for group in customer_groups.iterator(chunk_size=2000):
        order_count += group['orders']
        amount += group['amount']
        discount += group['discount']
        valid, normalized = normalize_iranian_mobile(group['phone'].translate(DIGITS))
        if not valid:
            unknown_count += group['orders']
            continue
        phone = normalized[0]
        customer = customers.setdefault(phone, {
            'phone': '0' + phone[3:], 'phone_hint': phone[-4:], 'name': '', 'name_at': None,
            'orders': 0, 'amount': 0, 'discount': 0, 'last_order': group['last_order'],
        })
        if include_subscriptions:
            subscriptions = customer.setdefault('subscriptions', set())
            code = (group['moshtarak'] or '').strip().translate(DIGITS)
            if code:
                subscriptions.add(code)
        customer['orders'] += group['orders']
        customer['amount'] += group['amount']
        customer['discount'] += group['discount']
        customer['last_order'] = max(customer['last_order'], group['last_order'])
        name = group['name'].strip()
        if name and (customer['name_at'] is None or (group['last_order'], name) > (customer['name_at'], customer['name'])):
            customer['name'], customer['name_at'] = name, group['last_order']

    ranked = customers.values()
    for customer in ranked:
        customer['net_amount'] = customer['amount'] - customer.pop('discount')
        customer.pop('name_at')
        if include_subscriptions:
            customer['subscriptions'] = sorted(customer['subscriptions'])
    return ranked, order_count, amount, discount, unknown_count


def product_rankings(invoices):
    # Imported Foodsoft invoices store the product code in food_name.
    foodsoft_name = FoodItems.objects.filter(foodsoft_code=OuterRef('item_code')).values('food_name')
    # A Sepidar code can map to multiple names; do not guess in that case.
    sepidar_name = (
        FoodItems.objects.filter(sepdar_code=OuterRef('item_code')).order_by()
        .values('sepdar_code').annotate(matches=Count('pk'), name=Max('food_name'))
        .filter(matches=1).values('name')
    )
    rows = (
        InvoiceItem.objects.filter(invoice__in=invoices, quantity__gt=0)
        .annotate(item_code=Trim('food_name')).exclude(item_code='')
        .annotate(product_name=Coalesce(Subquery(foodsoft_name), Subquery(sepidar_name), 'item_code'))
        .values('product_name').annotate(units=Sum('quantity'), orders=Count('invoice_id', distinct=True))
        .order_by('-units', '-orders', 'product_name')
    )
    return [
        {'food_name': row['product_name'], 'units': row['units'], 'orders': row['orders']}
        for row in rows
    ]
