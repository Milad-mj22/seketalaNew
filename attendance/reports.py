from functools import wraps
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, F, Max, OuterRef, Q, Subquery, Window
from django.db.models.functions import Coalesce, RowNumber
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe

from .models import AttendanceAccount, AttendanceIdentity, AttendanceRecord, EmployeeName, as_utc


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


def employee_records(employee_id):
    aliases = AttendanceIdentity.objects.filter(account__employee_id=employee_id).values("employee_id")
    return AttendanceRecord.objects.filter(Q(employee_id=employee_id) | Q(employee_id__in=aliases))


def canonical_employee_id(employee_id):
    return AttendanceIdentity.objects.filter(pk=employee_id).values_list(
        "account__employee_id", flat=True,
    ).first() or employee_id


@report_access
@require_safe
def dashboard(request):
    query = request.GET.get("q", "").strip()[:80]
    names = EmployeeName.objects.all()
    aliases = AttendanceIdentity.objects.filter(employee_id=OuterRef("employee_id"))
    records = AttendanceRecord.objects.annotate(
        person_id=Coalesce(Subquery(aliases.values("account__employee_id")), F("employee_id")),
    )
    totals = records.aggregate(visits=Count("id"), people=Count("person_id", distinct=True))
    received_names = records.exclude(employee_name="")
    if query:
        records = records.alias(
            display_name=Subquery(names.filter(employee_id=OuterRef("person_id")).values("display_name")),
            received_name=Subquery(
                received_names.filter(person_id=OuterRef("person_id"))
                .order_by("-occurred_at", "-id").values("employee_name")[:1]
            ),
        ).filter(
            Q(person_id__icontains=query) | Q(display_name__icontains=query) | Q(received_name__icontains=query)
            | Q(person_id__in=AttendanceIdentity.objects.filter(employee_id__icontains=query).values("account__employee_id"))
        )
    employees = records.values("person_id").annotate(visits=Count("id"), latest=Max("occurred_at")).order_by(
        "-latest", "person_id",
    )
    page = Paginator(employees, PAGE_SIZE).get_page(request.GET.get("page"))
    people_on_page = [row["person_id"] for row in page]
    display_names = dict(names.filter(employee_id__in=people_on_page).values_list("employee_id", "display_name"))
    latest_names = dict(received_names.filter(person_id__in=people_on_page).annotate(
        latest_row=Window(
            expression=RowNumber(), partition_by=[F("person_id")],
            order_by=[F("occurred_at").desc(), F("id").desc()],
        ),
    ).filter(latest_row=1).order_by().values_list("person_id", "employee_name"))
    zone = report_timezone()
    for row in page:
        person_id = row["person_id"]
        row["employee_id"] = person_id
        row["display_name"] = display_names.get(person_id)
        row["employee_name"] = latest_names.get(person_id)
        row["latest"] = as_utc(row["latest"]).astimezone(zone)
    return render(request, "attendance/dashboard.html", {"page": page, "query": query, "zone": zone, **totals})


@report_access
@require_safe
def employee(request, employee_id):
    employee_id = canonical_employee_id(employee_id)
    events = employee_records(employee_id).order_by("-occurred_at", "-id")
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
        "linked_account": AttendanceAccount.objects.filter(employee_id=employee_id).exists(),
        "zone": zone,
    })


@report_access
@require_POST
def update_name(request, employee_id):
    employee_id = canonical_employee_id(employee_id)
    if not employee_records(employee_id).exists():
        raise Http404
    name = "" if request.POST.get("clear") == "1" else request.POST.get("name", "").strip()
    if len(name) > 80:
        return HttpResponseBadRequest("نام نمایشی باید حداکثر ۸۰ کاراکتر باشد.")
    if name:
        EmployeeName.objects.update_or_create(employee_id=employee_id, defaults={"display_name": name})
    else:
        EmployeeName.objects.filter(employee_id=employee_id).delete()
    return redirect("attendance:employee", employee_id=employee_id)
