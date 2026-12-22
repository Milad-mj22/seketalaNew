from functools import wraps
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Max, OuterRef, Q, Subquery
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe

from .models import AttendanceRecord, EmployeeName, as_utc


PAGE_SIZE = 25


def can_manage_attendance(user):
    return user.is_active and (user.is_staff or user.is_superuser)


def report_access(view):
    @login_required
    @wraps(view)
    def protected(request, *args, **kwargs):
        if not can_manage_attendance(request.user):
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return never_cache(protected)


def report_timezone():
    return ZoneInfo(getattr(settings, "ATTENDANCE_REPORT_TIME_ZONE", "Asia/Tehran"))


@report_access
@require_safe
def dashboard(request):
    query = request.GET.get("q", "").strip()[:80]
    names = EmployeeName.objects.all()
    records = AttendanceRecord.objects.all()
    totals = records.aggregate(visits=Count("id"), people=Count("employee_id", distinct=True))
    received_names = (
        AttendanceRecord.objects.filter(employee_id=OuterRef("employee_id"))
        .exclude(employee_name="")
        .order_by("-occurred_at", "-id")
        .values("employee_name")
    )
    employees = (
        records.values("employee_id")
        .annotate(visits=Count("id"), latest=Max("occurred_at"))
        .annotate(
            display_name=Subquery(names.filter(employee_id=OuterRef("employee_id")).values("display_name")),
            employee_name=Subquery(received_names[:1]),
        )
        .order_by("-latest", "employee_id")
    )
    if query:
        employees = employees.filter(
            Q(employee_id__icontains=query) | Q(display_name__icontains=query) | Q(employee_name__icontains=query)
        )
    page = Paginator(employees, PAGE_SIZE).get_page(request.GET.get("page"))
    zone = report_timezone()
    for row in page:
        row["latest"] = as_utc(row["latest"]).astimezone(zone)
    return render(request, "attendance/dashboard.html", {"page": page, "query": query, "zone": zone, **totals})


@report_access
@require_safe
def employee(request, employee_id):
    events = AttendanceRecord.objects.filter(employee_id=employee_id).order_by("-occurred_at", "-id")
    paginator = Paginator(events, PAGE_SIZE)
    if not paginator.count:
        raise Http404
    page = paginator.get_page(request.GET.get("page"))
    name = EmployeeName.objects.filter(employee_id=employee_id).values_list("display_name", flat=True).first()
    zone = report_timezone()
    for event in page:
        event.local_time = as_utc(event.occurred_at).astimezone(zone)
    return render(request, "attendance/employee.html", {
        "page": page,
        "employee_id": employee_id,
        "name": name or "",
        "employee_name": events.exclude(employee_name="").values_list("employee_name", flat=True).first(),
        "zone": zone,
    })


@report_access
@require_POST
def update_name(request, employee_id):
    if not AttendanceRecord.objects.filter(employee_id=employee_id).exists():
        raise Http404
    name = "" if request.POST.get("clear") == "1" else request.POST.get("name", "").strip()
    if len(name) > 80:
        return HttpResponseBadRequest("نام نمایشی باید حداکثر ۸۰ کاراکتر باشد.")
    if name:
        EmployeeName.objects.update_or_create(employee_id=employee_id, defaults={"display_name": name})
    else:
        EmployeeName.objects.filter(employee_id=employee_id).delete()
    return redirect("attendance:employee", employee_id=employee_id)
