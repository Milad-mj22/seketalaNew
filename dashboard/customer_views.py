from tempfile import SpooledTemporaryFile
from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count
from django.db.models.functions import Trim
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe
from openpyxl import Workbook

from DataAnalysis.models import Invoice
from otp_manager.models import BulkSMS, BulkSMSRecipient
from users.decorators import TOOLS_JOBS, job_required

from .customer_forms import CampaignForm, CustomerFilters
from .date_range import calendar_bounds, dashboard_range
from .models import CustomerCampaign
from .sales import aggregate_customers


def normalize_customer_name(name):
    variants = str.maketrans({'\u064a': '\u06cc', '\u0643': '\u06a9', '\u200c': ' '})
    return ' '.join(name.translate(variants).casefold().split())


def customer_rows(date_filter, filters):
    start, end = calendar_bounds(date_filter['start_day'], date_filter['end_day'])
    invoices = Invoice.objects.filter(total_price__gt=0, created_at__gte=start, created_at__lt=end)
    if filters['channel']:
        invoices = invoices.annotate(subscription=Trim('moshtarak'))
        if filters['channel'] == 'snapp':
            invoices = invoices.filter(subscription='1')
        else:
            invoices = invoices.exclude(subscription='1')

    customers, _, _, _, unknown_orders = aggregate_customers(invoices, include_subscriptions=True)
    bounds = (
        ('orders', filters['min_orders'], filters['max_orders']),
        ('net_amount', filters['min_amount'], filters['max_amount']),
    )
    sort_key, direction = {
        '': ('orders', -1), 'amount': ('net_amount', -1),
        'fewest': ('orders', 1), 'lowest': ('net_amount', 1),
    }[filters['sort']]
    search = normalize_customer_name(filters['name_search'])
    matching = [
        row for row in customers
        if search in normalize_customer_name(row['name'])
        and all((low is None or row[key] >= low) and (high is None or row[key] <= high)
               for key, low, high in bounds)
    ]
    return sorted(matching, key=lambda row: (direction * row[sort_key], row['phone'])), unknown_orders


def phone_workbook(phones):
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet('شماره‌های همراه')
    sheet.sheet_view.rightToLeft = True
    sheet.append(['شماره همراه'])
    output = SpooledTemporaryFile(max_size=4 * 1024 * 1024)
    try:
        for phone in phones:
            sheet.append([phone])
        workbook.save(output)
        output.seek(0)
    except Exception:
        output.close()
        raise
    return FileResponse(output, as_attachment=True, filename='customer-mobiles.xlsx')


@job_required(TOOLS_JOBS)
@never_cache
@require_http_methods(['GET', 'POST', 'HEAD'])
def customers(request):
    date_keys = ('days', 'start', 'end', 'start_iso', 'end_iso')
    date_filter = dashboard_range({key: request.GET[key] for key in date_keys if key in request.GET})
    filters = CustomerFilters(request.GET)
    campaign_form = CampaignForm(request.POST if request.method == 'POST' else None)
    valid = filters.is_valid() and not date_filter['range_error']
    rows, unknown_orders = customer_rows(date_filter, filters.cleaned_data) if valid else ([], 0)
    filter_values = {
        key: filters.cleaned_data[key] for key in filters.fields
        if key in filters.cleaned_data and filters.cleaned_data[key] not in ('', None)
    }
    active_filters = [
        (filters.fields[key].label, dict(getattr(filters.fields[key], 'choices', ())).get(value, value))
        for key, value in filter_values.items()
    ] if valid else []
    query = urlencode({**dict(date_filter['range_fields']), **filter_values})
    if request.method == 'POST' and campaign_form.is_valid():
        if rows:
            with transaction.atomic():
                batch = BulkSMS.objects.create(owner=request.user, filename=campaign_form.cleaned_data['name'])
                CustomerCampaign.objects.create(batch=batch, filters={
                    'start_iso': date_filter['start_input'], 'end_iso': date_filter['end_input'], **filter_values,
                })
                BulkSMSRecipient.objects.bulk_create((
                    BulkSMSRecipient(
                        batch=batch, row_number=number, name=row['name'],
                        input_phone=row['phone'], phone=row['phone'], status=BulkSMSRecipient.Status.PENDING,
                    ) for number, row in enumerate(rows, 1)
                ), batch_size=500)
            return redirect('bulk_sms_detail', batch_id=batch.pk)
        campaign_form.add_error(None, 'برای ساخت کمپین، ابتدا فهرستی با دست‌کم یک شمارهٔ معتبر انتخاب کنید.')
    if request.method != 'POST' and valid and request.GET.get('download') == 'xlsx':
        return phone_workbook(row['phone'] for row in rows)

    history = CustomerCampaign.objects.filter(batch__owner=request.user).select_related('batch').annotate(
        size=Count('batch__recipients'),
    ).order_by('-batch__created_at', '-pk')
    return render(request, 'dashboard/customers.html', {
        **date_filter, 'filters': filters, 'campaign_form': campaign_form, 'query': query,
        'page': Paginator(rows, 50).get_page(request.GET.get('page')),
        'unknown_orders': unknown_orders,
        'active_filters': active_filters,
        'history': Paginator(history, 15).get_page(request.GET.get('history')),
        'preset_query': urlencode(filter_values),
    })


@job_required(TOOLS_JOBS)
@never_cache
@require_safe
def campaign_phones(request, batch_id):
    campaign = get_object_or_404(CustomerCampaign, batch_id=batch_id, batch__owner=request.user)
    return phone_workbook(campaign.batch.recipients.values_list('phone', flat=True).iterator(chunk_size=1000))
