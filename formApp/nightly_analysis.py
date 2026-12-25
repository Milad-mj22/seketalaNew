import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from math import ceil
from statistics import correlation, median

import jdatetime
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from dashboard.date_range import DIGITS
from DataAnalysis.models import FoodItems, Invoice, InvoiceItem
from DataAnalysis.utils import get_date_range_night_form


HOLIDAY_SOURCE = 'https://www.avazehgostar.com/file/pdf/calendar_1405'
# Official Solar Hijri calendar, 1405, including overlapping holidays only once.
IRAN_HOLIDAYS = {
    1405: {
        1: {1, 2, 3, 4, 12, 13, 25},
        3: {6, 14, 15}, 4: {3, 4}, 5: {13, 21, 22, 30},
        6: {8}, 8: {22}, 10: {2, 16}, 11: {4, 22}, 12: {9, 19, 20, 29},
    },
}
MAIN_DISH = re.compile(r'برگر|پیتزا|ایتالیایی|ساندویچ|سوخاری|بانی چیز|بوفالو')
MONTHS = dict(zip(jdatetime.date.j_months_fa, range(1, 13)))
FORM_DATE = re.compile(r'(\d{1,2})\s+(' + '|'.join(MONTHS) + r')\s+(\d{4})')
LOCAL_WINDOW = timedelta(hours=3)


def local_datetime(value):
    return timezone.localtime(value) if timezone.is_aware(value) else value


def business_date(value):
    return (local_datetime(value) - LOCAL_WINDOW).date()


def form_business_date(value, created_at):
    match = FORM_DATE.search(str(value).translate(DIGITS))
    if match:
        try:
            return jdatetime.date(int(match[3]), MONTHS[match[2]], int(match[1])).togregorian()
        except ValueError:
            pass
    return business_date(created_at)


def holiday_status(day):
    solar = jdatetime.date.fromgregorian(date=day)
    calendar = IRAN_HOLIDAYS.get(solar.year)
    return solar.day in calendar.get(solar.month, ()) if calendar is not None else None


def sale_minute(timestamp):
    local = local_datetime(timestamp)
    return local.hour * 60 + local.minute + (1440 if local.hour < 3 else 0)


def sales_by_day(first, last):
    return cache.get_or_set(
        f'nightly-analysis:v1:{timezone.get_current_timezone_name()}:{first}:{last}',
        lambda: load_sales(first, last), timeout=300,
    )


def load_sales(first, last):
    lower = get_date_range_night_form(first)[0]
    upper = get_date_range_night_form(last)[1]
    if settings.USE_TZ:
        lower, upper = timezone.make_aware(lower), timezone.make_aware(upper)
    invoices = Invoice.objects.filter(created_at__gte=lower, created_at__lt=upper, total_price__gt=0)
    days = {}
    for timestamp in invoices.values_list('created_at', flat=True).iterator(chunk_size=5000):
        day = days.setdefault(business_date(timestamp), {'totals': Counter(), 'night': {}, 'last': None})
        minute = sale_minute(timestamp)
        if minute >= 17 * 60:
            day['last'] = max(day['last'] or 0, minute)

    foodsoft, sepidar = {}, defaultdict(set)
    for name, first_code, second_code in FoodItems.objects.values_list('food_name', 'foodsoft_code', 'sepdar_code'):
        if first_code:
            foodsoft[first_code.strip().translate(DIGITS)] = name
        if second_code:
            sepidar[second_code.strip().translate(DIGITS)].add(name)

    labels = {}
    for timestamp, raw_name, quantity in InvoiceItem.objects.filter(
        invoice__in=invoices, quantity__gt=0,
    ).values_list('invoice__created_at', 'food_name', 'quantity').iterator(chunk_size=5000):
        if raw_name not in labels:
            code = raw_name.strip().translate(DIGITS)
            matches = sepidar[code]
            name = foodsoft.get(code) or (next(iter(matches)) if len(matches) == 1 else code)
            name = ' '.join(name.replace('ي', 'ی').replace('ك', 'ک').split())
            labels[raw_name] = name if MAIN_DISH.search(name) else None
        name = labels[raw_name]
        if name is None:
            continue
        day = days[business_date(timestamp)]
        day['totals'][name] += quantity
        minute = sale_minute(timestamp)
        if minute >= 17 * 60:
            sold, previous = day['night'].get(name, (0, 0))
            day['night'][name] = (sold + quantity, max(previous, minute))
    return days


def forecast(days, target, adjustment=0):
    eligible = sorted((day for day, sale in days.items() if day < target and sale['totals']), reverse=True)
    holiday = holiday_status(target)
    same_day = [day for day in eligible if day.weekday() == target.weekday()]
    similar = [day for day in same_day if holiday_status(day) == holiday]
    if holiday:
        holidays = [day for day in eligible if holiday_status(day) is True]
        sample = similar if len(similar) >= 3 else holidays
        method = 'holiday'
    else:
        sample = similar
        method = 'weekday'
    if len(sample) < 3:
        sample, method = same_day, 'weekday_fallback'
    if len(sample) < 3:
        sample, method = eligible, 'recent'
    sample = sample[:8]
    if len(sample) < 3:
        return [], sample, method

    names = set().union(*(days[day]['totals'] for day in eligible))
    lower_index = (len(sample) - 1) // 4
    upper_index = ceil((len(sample) - 1) * 0.75)
    factor = 1 + adjustment / 100
    rows = []
    for name in names:
        observations = [{'day': day, 'quantity': days[day]['totals'][name]} for day in sample]
        amounts = sorted(item['quantity'] for item in observations)
        baseline = median(amounts)
        lower, upper = amounts[lower_index], amounts[upper_index]
        initial, expected, busy_day = (ceil(amount * factor) for amount in (lower, baseline, upper))
        rows.append({
            'name': name, 'quantity': expected, 'initial': initial,
            'regular_reserve': expected - initial, 'busy_reserve': busy_day - expected,
            'lower': lower, 'baseline': baseline, 'upper': upper, 'busy_day': busy_day,
            'observations': observations, 'ordered_amounts': amounts,
            'selling_days': sum(quantity > 0 for quantity in amounts),
            'lower_rank': lower_index + 1, 'upper_rank': upper_index + 1,
        })
    return sorted(rows, key=lambda row: (-row['quantity'], row['name'])), sample, method


def night_rows(sales):
    products = sales.get('night', {})
    latest = max((last for _, last in products.values()), default=None)
    rows = [
        {'name': name, 'quantity': quantity, 'last': last, 'gap': latest - last,
         'review': quantity >= 5 and latest - last >= 60}
        for name, (quantity, last) in products.items()
    ]
    return latest, sorted(rows, key=lambda row: (-row['quantity'], row['name']))


def clock(minute):
    if minute is None:
        return ''
    value = f'{minute // 60 % 24:02}:{minute % 60:02}'
    return f'{value} (+۱)' if minute >= 1440 else value


def historical_timing(days):
    observations = defaultdict(list)
    for _, sales in sorted(days.items()):
        for name, pair in sales['night'].items():
            observations[name].append(pair)
    rows = []
    for name, pairs in observations.items():
        counts, minutes = zip(*pairs)
        association = None
        if len(pairs) >= 10 and len(set(counts)) > 1 and len(set(minutes)) > 1:
            association = round(correlation(counts, minutes), 2)
        rows.append({
            'name': name, 'nights': len(pairs), 'total': sum(counts),
            'last': clock(round(median(minutes))), 'correlation': association,
        })
    return sorted(rows, key=lambda row: (-row['total'], row['name']))
