from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db.models import Q
from persiantools.jdatetime import JalaliDate

from .models import LeaveQuota, LeaveRequest


def period_bounds(date, *, monthly):
    year, month = date.year, date.month
    first_month, last_month = (month, month) if monthly else (1, 12)
    last_day = JalaliDate.days_in_month(last_month, year)
    return (
        JalaliDate(year, first_month, 1).to_gregorian(),
        JalaliDate(year, last_month, last_day).to_gregorian(),
    )


def validate_leave_quota(leave):
    quotas = {
        quota.user_id: quota
        for quota in LeaveQuota.objects.filter(Q(user=leave.owner_id) | Q(user__isnull=True))
    }
    default = quotas.get(None)
    personal = quotas.get(leave.owner_id)
    for field, monthly, label, date_format in (
        ("monthly_days", True, "ماهانه", "%Y/%m"),
        ("yearly_days", False, "سالانه", "%Y"),
    ):
        limit = getattr(personal, field, None)
        if limit is None:
            limit = getattr(default, field, None)
        if limit is None:
            continue

        period_start, period_end = period_bounds(JalaliDate(leave.start_date), monthly=monthly)
        _, last_period_end = period_bounds(JalaliDate(leave.end_date), monthly=monthly)
        existing = list(LeaveRequest.objects.filter(
            owner_id=leave.owner_id,
            status__in=(LeaveRequest.Status.PENDING, LeaveRequest.Status.APPROVED),
            start_date__lte=last_period_end, end_date__gte=period_start,
        ).exclude(pk=leave.pk).order_by().values_list("start_date", "end_date"))

        while True:
            requested = (min(leave.end_date, period_end) - max(leave.start_date, period_start)).days + 1
            used = sum(
                max(0, (min(end, period_end) - max(start, period_start)).days + 1)
                for start, end in existing
            )
            remaining = max(0, limit - used)
            if requested > remaining:
                period = JalaliDate(period_start).strftime(date_format)
                raise ValidationError(
                    f"سهمیهٔ {label} شما در {period} برای این درخواست کافی نیست. ماندهٔ این دوره {remaining} روز است.",
                    code="leave_quota_exceeded",
                )
            if leave.end_date <= period_end:
                break
            period_start, period_end = period_bounds(
                JalaliDate(period_end + timedelta(days=1)), monthly=monthly,
            )
