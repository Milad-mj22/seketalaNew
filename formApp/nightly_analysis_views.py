from datetime import datetime, timedelta

from django import forms
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from users.decorators import TOOLS_JOBS, job_required

from .models import NightlyDemandEvent, NightlyFormModel
from .nightly_analysis import (
    HOLIDAY_SOURCE, business_date, clock, forecast, form_business_date,
    historical_timing, holiday_status, night_rows, sales_by_day,
)


class AnalysisDateForm(forms.Form):
    night = forms.DateField(label='تاریخ شب', required=False, input_formats=['%Y-%m-%d'],
                            widget=forms.DateInput(attrs={'type': 'date'}))


@job_required(TOOLS_JOBS)
@never_cache
@require_safe
def nightly_analysis(request):
    now = datetime.now(timezone.get_current_timezone())
    last_complete = business_date(now) - timedelta(days=1)
    target = now.date() + timedelta(days=1)
    first = last_complete - timedelta(days=179)
    days = sales_by_day(first, last_complete)

    night_form = AnalysisDateForm(request.GET)
    selected = night_form.cleaned_data['night'] if night_form.is_valid() else None
    if selected and selected > last_complete:
        night_form.add_error('night', 'این شب هنوز به پایان نرسیده است.')
        selected = None

    form_nights = {
        form_business_date(data.get('date'), created_at)
        for data, created_at in NightlyFormModel.objects.values_list('data', 'created_at').iterator()
    }
    if selected is None:
        selected = max(
            (day for day in form_nights if day <= last_complete),
            default=max(days, default=last_complete),
        )
    sales = days.get(selected, {}) if first <= selected <= last_complete else sales_by_day(
        selected, selected,
    ).get(selected, {})
    latest, rows = night_rows(sales)
    for row in rows:
        row['clock'] = clock(row['last'])

    event = NightlyDemandEvent.objects.filter(date=target).first()
    prediction, sample, method = forecast(days, target, event.adjustment_percent if event else 0)
    return render(request, 'nightly_analysis.html', {
        'night_form': night_form, 'selected': selected, 'night_rows': rows,
        'last_meal': clock(latest), 'last_invoice': clock(sales.get('last')),
        'has_form': selected in form_nights, 'last_complete': last_complete,
        'target': target, 'holiday': holiday_status(target), 'holiday_source': HOLIDAY_SOURCE,
        'event': event, 'prediction': prediction, 'sample': sample, 'method': method,
        'latest_data': max(days, default=None), 'history': historical_timing(days),
    })
