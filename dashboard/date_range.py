import re
from datetime import date, datetime, time, timedelta
from urllib.parse import urlencode

import jdatetime
from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


PERIOD_OPTIONS = ((7, '۷ روز'), (30, '۳۰ روز'), (90, '۹۰ روز'))
DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')


def calendar_bounds(start_day, end_day):
    start = datetime.combine(start_day, time.min)
    end = datetime.combine(end_day + timedelta(days=1), time.min)
    if settings.USE_TZ:
        return timezone.make_aware(start), timezone.make_aware(end)
    return start, end


def parse_jalali(value):
    match = re.fullmatch(r'([0-9]{4})[/-]([0-9]{1,2})[/-]([0-9]{1,2})', value.strip().translate(DIGITS))
    if not match:
        raise ValueError
    return jdatetime.date(*map(int, match.groups())).togregorian()


def dashboard_range(params):
    today = datetime.now(timezone.get_current_timezone()).date()
    days = next((days for days, _ in PERIOD_OPTIONS if str(days) == params.get('days')), 30)
    start, end = today - timedelta(days=days - 1), today
    query = {'days': days}
    error = ''
    picker_range = 'start_iso' in params or 'end_iso' in params
    custom = picker_range or 'start' in params or 'end' in params
    if custom:
        try:
            parser = date.fromisoformat if picker_range else parse_jalali
            start_key, end_key = ('start_iso', 'end_iso') if picker_range else ('start', 'end')
            requested_start = parser(params.get(start_key, ''))
            requested_end = parser(params.get(end_key, ''))
            if requested_start > requested_end:
                raise ValueError
            # Verify that the exclusive end is representable before querying.
            calendar_bounds(requested_start, requested_end)
        except (ValueError, OverflowError):
            error = _('تاریخ‌ها را به شمسی وارد کنید؛ تاریخ آغاز نباید بعد از تاریخ پایان باشد. بازهٔ پیش‌فرض نمایش داده شده است.')
        else:
            start, end = requested_start, requested_end
            query = {'start_iso': start.isoformat(), 'end_iso': end.isoformat()}
            days = None

    legacy_sales_period = params.get('sales_period') if not custom else None
    if legacy_sales_period:
        query['sales_period'] = legacy_sales_period
    return {
        'start_day': start, 'end_day': end, 'selected_period': days,
        'start_input': start.isoformat(), 'end_input': end.isoformat(), 'range_error': error,
        'range_query': urlencode(query), 'range_fields': query.items(),
        'period_options': PERIOD_OPTIONS, 'legacy_sales_period': legacy_sales_period,
        'sales_date_range': None if legacy_sales_period else (start, end),
    }
