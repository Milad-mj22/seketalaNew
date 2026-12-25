from tempfile import SpooledTemporaryFile

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from jalali_date import datetime2jalali
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell

from users.decorators import TOOLS_JOBS

from .date_range import dashboard_range
from .sales import SALES_REPORTS, sales_report


def can_view_sales_contacts(user):
    if user.is_staff or user.is_superuser:
        return True
    job = getattr(getattr(user, 'profile', None), 'job_position', None)
    if job is None:
        return False
    if job.name in (*TOOLS_JOBS, 'Technical Manager'):
        return True
    dashboard = reverse('mian_dashboard')
    paths = (dashboard, dashboard.rstrip('/'))
    return job.items.filter(Q(url__in=paths) | Q(submenus__url__in=paths)).exists()


@login_required
@never_cache
def sales_ranking_view(request, slug):
    if slug not in SALES_REPORTS:
        raise Http404
    if not can_view_sales_contacts(request.user):
        raise PermissionDenied

    date_filter = dashboard_range(request.GET)
    report = sales_report(date_filter['legacy_sales_period'], slug, date_filter['sales_date_range'])
    if request.GET.get('download') == 'xlsx':
        return ranking_workbook(report, slug)

    page = Paginator(report['rows'], 100).get_page(request.GET.get('page'))
    return render(request, 'dashboard/sales_ranking.html', {
        'report': report, 'page': page, 'slug': slug, **date_filter,
    })


def ranking_workbook(report, slug):
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet('گزارش فروش')
    sheet.sheet_view.rightToLeft = True
    if report['products']:
        sheet.append(['رتبه', 'کالا', 'تعداد فروخته‌شده', 'تعداد سفارش'])
        for rank, row in enumerate(report['rows'], 1):
            name = WriteOnlyCell(sheet, value=row['food_name'])
            name.data_type = 's'
            sheet.append([rank, name, row['units'], row['orders']])
    else:
        sheet.append(['رتبه', 'نام مشتری', 'شماره همراه', 'تعداد سفارش', 'جمع مبلغ فاکتورها (ریال)', 'مبلغ پس از تخفیف (ریال)', 'آخرین خرید شمسی'])
        for rank, row in enumerate(report['rows'], 1):
            name = WriteOnlyCell(sheet, value=row['name'] or 'نام ثبت نشده')
            name.data_type = 's'
            last_order = datetime2jalali(row['last_order']).strftime('%Y/%m/%d')
            sheet.append([rank, name, row['phone'], row['orders'], row['amount'], row['net_amount'], last_order])
        summary = workbook.create_sheet('جمع فهرست')
        summary.sheet_view.rightToLeft = True
        summary.append(['تعداد مشتری', 'تعداد سفارش', 'جمع مبلغ فاکتورها (ریال)', 'مبلغ پس از تخفیف (ریال)'])
        summary.append([len(report['rows']), report['total_orders'], report['total_amount'], report['net_amount']])

    output = SpooledTemporaryFile(max_size=4 * 1024 * 1024)
    try:
        workbook.save(output)
        output.seek(0)
    except Exception:
        output.close()
        raise
    return FileResponse(output, as_attachment=True, filename=f'sales-{slug}-{report["period"]}.xlsx')
