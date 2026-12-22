from uuid import uuid4

from django.contrib import messages
from django.contrib.auth.decorators import user_passes_test
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.timezone import is_aware
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from users.models import EntryExitLog

from .leave_forms import LeaveDecisionForm, LeaveRequestForm
from .leave_workflow import UnavailableWorkflow, decide_leave, submit_leave
from .models import AttendanceAccount, AttendanceRecord, LeaveRequest, LeaveRole, LeaveStep, LeaveWorkflow, as_utc
from .reports import PAGE_SIZE, report_timezone


personal_access = user_passes_test(lambda user: user.is_authenticated and user.is_active)


@never_cache
@personal_access
@require_safe
def history(request):
    employee_id = AttendanceAccount.objects.filter(user=request.user).values_list("employee_id", flat=True).first()
    source = request.GET.get("source")
    if source not in ("device", "site"):
        source = "device" if employee_id else "site"

    zone = report_timezone()
    if source == "site":
        events = EntryExitLog.objects.filter(user=request.user).select_related("location").order_by("-timestamp", "-pk")
    else:
        events = AttendanceRecord.objects.filter(employee_id=employee_id).order_by("-occurred_at", "-pk")

    page = Paginator(events, PAGE_SIZE).get_page(request.GET.get("page"))
    for event in page:
        if source == "device":
            event.local_time = as_utc(event.occurred_at).astimezone(zone)
        else:
            event.local_time = event.timestamp.astimezone(zone) if is_aware(event.timestamp) else event.timestamp
    return render(request, "attendance/personal_history.html", {
        "page": page, "source": source, "linked": employee_id is not None,
    })


@never_cache
@personal_access
@require_safe
def leave_list(request):
    page = Paginator(LeaveRequest.objects.filter(owner=request.user), PAGE_SIZE).get_page(request.GET.get("page"))
    return render(request, "attendance/leave_list.html", {"page": page})


@never_cache
@personal_access
@require_http_methods(["GET", "HEAD", "POST"])
def leave_create(request):
    context = {
        "has_workflows": LeaveWorkflow.objects.filter(enabled=True).exists(),
        "preview": None,
    }
    if request.method == "POST":
        form = LeaveRequestForm(request.POST)
        action = request.POST.get("action")
        if action in ("preview", "confirm") and form.is_valid():
            values = form.cleaned_data
            if action == "preview":
                if LeaveWorkflow.objects.filter(leave_type=values["leave_type"], enabled=True).exists():
                    context["preview"] = LeaveRequest(**{
                        key: value for key, value in values.items() if key != "submission_id"
                    })
                else:
                    form.add_error("leave_type", "گردش تأیید برای این نوع مرخصی هنوز فعال نشده است.")
            else:
                try:
                    leave = submit_leave(request.user, **values)
                except UnavailableWorkflow as error:
                    form.add_error("leave_type", str(error))
                else:
                    return redirect("attendance:leave_detail", leave_id=leave.pk)
    else:
        form = LeaveRequestForm(initial={"submission_id": uuid4()})

    return render(request, "attendance/leave_create.html", {"form": form, **context})


@never_cache
@personal_access
@require_safe
def inbox(request):
    steps = LeaveStep.objects.filter(assignee=request.user, reached_at__isnull=False).select_related(
        "leave", "leave__owner",
    ).order_by("-reached_at", "-pk")
    page = Paginator(steps, PAGE_SIZE).get_page(request.GET.get("page"))
    return render(request, "attendance/leave_inbox.html", {"page": page})


@never_cache
@personal_access
@require_safe
def leave_detail(request, leave_id):
    leaves = LeaveRequest.objects.filter(
        Q(owner=request.user) | Q(steps__assignee=request.user, steps__reached_at__isnull=False),
    ).select_related("owner").distinct()
    leave = get_object_or_404(leaves, pk=leave_id)
    steps = list(leave.steps.all())
    current = next((
        step for step in steps
        if step.assignee_id == request.user.pk and step.status == LeaveStep.Status.PENDING
    ), None)
    return render(request, "attendance/leave_detail.html", {"leave": leave, "steps": steps, "current": current})


@never_cache
@personal_access
@require_POST
def leave_decide(request, leave_id, step_id):
    step = get_object_or_404(
        LeaveStep.objects.select_related("leave"), pk=step_id, leave_id=leave_id, assignee=request.user,
        role=LeaveRole.APPROVER, reached_at__isnull=False,
    )
    form = LeaveDecisionForm(request.POST)
    if not form.is_valid():
        return HttpResponseBadRequest("تصمیم معتبر نیست.")
    if decide_leave(step.leave, step_id=step.pk, user=request.user, **form.cleaned_data):
        messages.success(request, "تصمیم شما ثبت شد.")
    else:
        messages.info(request, "این مرحله قبلاً تعیین تکلیف شده است.")
    return redirect("attendance:leave_detail", leave_id=leave_id)
