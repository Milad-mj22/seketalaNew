from datetime import timedelta

from django.core.cache import cache
from django.db.models import Count, Max, Min, Sum
from django.utils import timezone

from DataAnalysis.models import Invoice, InvoiceItem
from DataAnalysis.utils import normalize_iranian_mobile


SALES_PERIODS = (('7', '۷ روز'), ('30', '۳۰ روز'), ('90', '۹۰ روز'), ('all', 'کل سوابق'))
SALES_REPORTS = {
    'top-amount': ('top_amount', 'بیشترین مبلغ خرید'),
    'top-orders': ('top_orders', 'بیشترین تعداد سفارش'),
    'low-amount': ('low_amount', 'کمترین مبلغ خرید'),
    'single-buyers': ('single_buyers', 'مشتریان تک‌خریدی'),
    'top-products': ('products', 'کالاهای پرفروش'),
}
DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')
LIST_LIMIT = 8


def sales_summary(period):
    period = period if period in dict(SALES_PERIODS) else '30'
    return cache.get_or_set(f'dashboard:sales:v2:{period}', lambda: summarize_sales(period), timeout=120)


def sales_context(period):
    summary = sales_summary(period)
    return {
        **summary,
        'customer_reports': [
            {'slug': slug, 'title': title, 'rows': summary[key][:LIST_LIMIT]}
            for slug, (key, title) in SALES_REPORTS.items() if key != 'products'
        ],
        'products': summary['products'][:LIST_LIMIT],
    }


def sales_report(period, slug):
    summary = sales_summary(period)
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


def summarize_sales(period):
    invoices = Invoice.objects.filter(total_price__gt=0)
    last_at = invoices.aggregate(last=Max('created_at'))['last']
    if period != 'all' and last_at:
        # Include calendar days through the most recent recorded sales, even when imports are delayed.
        local_last = timezone.localtime(last_at) if timezone.is_aware(last_at) else last_at
        start = (local_last - timedelta(days=int(period) - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
        invoices = invoices.filter(created_at__gte=start, created_at__lte=last_at)
    else:
        start = invoices.aggregate(first=Min('created_at'))['first']

    customer_groups = invoices.order_by().values('phone', 'name').annotate(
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
    single_buyers = sorted(
        (buyer for buyer in ranked if buyer['orders'] == 1),
        key=lambda row: (row['last_order'], row['amount'], row['phone']),
        reverse=True,
    )
    products = list(InvoiceItem.objects.filter(
        invoice__in=invoices, quantity__gt=0,
    ).exclude(food_name='').values('food_name').annotate(
        units=Sum('quantity'), orders=Count('invoice_id', distinct=True),
    ).order_by('-units', '-orders', 'food_name'))

    return {
        'period': period, 'options': SALES_PERIODS, 'start': start, 'end': last_at,
        'order_count': order_count, 'amount': amount, 'net_amount': amount - discount, 'unknown_count': unknown_count,
        'customer_count': len(customers), 'single_count': len(single_buyers),
        'repeat_count': len(customers) - len(single_buyers),
        'top_amount': sorted(ranked, key=lambda row: (-row['amount'], -row['orders'], row['phone'])),
        'top_orders': sorted(ranked, key=lambda row: (-row['orders'], -row['amount'], row['phone'])),
        'low_amount': sorted(ranked, key=lambda row: (row['amount'], row['orders'], row['phone'])),
        'single_buyers': single_buyers,
        'products': products,
    }
