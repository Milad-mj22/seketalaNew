from datetime import timezone
from uuid import uuid4

from django.conf import settings
from django.db import models
from django.utils.timezone import is_naive


def as_utc(value):
    if is_naive(value):
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class UTCDateTimeField(models.DateTimeField):
    """Keep attendance timestamps in UTC even when the project uses naive dates."""

    def get_prep_value(self, value):
        value = self.to_python(value)
        if value is not None:
            value = as_utc(value)
            if not settings.USE_TZ:
                value = value.replace(tzinfo=None)
        return super().get_prep_value(value)


class Device(models.Model):
    id = models.UUIDField(primary_key=True)
    token_digest = models.CharField(max_length=64, editable=False)


class AttendanceRecord(models.Model):
    id = models.UUIDField(primary_key=True)
    device = models.ForeignKey(Device, on_delete=models.PROTECT)
    employee_id = models.UUIDField()
    occurred_at = UTCDateTimeField()
    employee_name = models.CharField(max_length=161, blank=True, default="")

    class Meta:
        indexes = [
            models.Index(fields=["employee_id", "-occurred_at", "-id"], name="attendance_employee_time_idx"),
        ]

    def matches(self, *, device_id, employee_id, occurred_at):
        return (
            self.device_id == device_id
            and self.employee_id == employee_id
            and as_utc(self.occurred_at) == as_utc(occurred_at)
        )


class EmployeeName(models.Model):
    employee_id = models.UUIDField(primary_key=True)
    display_name = models.CharField(max_length=80)


class AttendanceAccount(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, verbose_name="حساب کاربر",
    )
    employee_id = models.UUIDField("شناسهٔ پرسنلی دستگاه", unique=True)

    class Meta:
        verbose_name = "اتصال تردد به حساب"
        verbose_name_plural = "اتصال ترددها به حساب‌ها"

    def __str__(self):
        return str(self.user)


class LeaveType(models.TextChoices):
    ANNUAL = "annual", "استحقاقی"
    SICK = "sick", "استعلاجی"
    REWARD = "reward", "تشویقی"


class LeaveRole(models.TextChoices):
    APPROVER = "approver", "تأییدکننده"
    OBSERVER = "observer", "در جریان"


class LeaveWorkflow(models.Model):
    leave_type = models.CharField("نوع مرخصی", max_length=10, choices=LeaveType.choices, unique=True)
    enabled = models.BooleanField("فعال", default=True)

    class Meta:
        verbose_name = "گردش مرخصی"
        verbose_name_plural = "گردش‌های مرخصی"

    def __str__(self):
        return self.get_leave_type_display()


class LeaveWorkflowAssignment(models.Model):
    workflow = models.ForeignKey(LeaveWorkflow, on_delete=models.CASCADE, related_name="assignments")
    layer = models.PositiveIntegerField(
        "شمارهٔ لایه", help_text="شماره‌های یکسان هم‌زمان ارجاع می‌شوند. تأیید همهٔ تأییدکنندگان آن لایه لازم است.",
    )
    assignee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, verbose_name="کاربر")
    role = models.CharField("نقش در لایه", max_length=10, choices=LeaveRole.choices)

    class Meta:
        ordering = ["layer", "pk"]
        verbose_name = "مسئول لایه"
        verbose_name_plural = "مسئولان لایه‌ها"
        constraints = [
            models.UniqueConstraint(fields=["workflow", "layer", "assignee"], name="leave_unique_assignment"),
            models.CheckConstraint(condition=models.Q(layer__gte=1), name="leave_layer_positive"),
        ]


class LeaveRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "در انتظار تأیید"
        APPROVED = "approved", "تأیید شد"
        REJECTED = "rejected", "رد شد"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    leave_type = models.CharField(max_length=10, choices=LeaveType.choices)
    start_date = models.DateField()
    end_date = models.DateField()
    days = models.PositiveIntegerField()
    description = models.TextField(max_length=2000, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class LeaveStep(models.Model):
    class Status(models.TextChoices):
        QUEUED = "queued", "در صف"
        PENDING = "pending", "در انتظار تأیید"
        DELIVERED = "delivered", "در کارتابل قرار گرفت"
        APPROVED = "approved", "تأیید شد"
        REJECTED = "rejected", "رد شد"
        SKIPPED = "skipped", "متوقف شد"

    leave = models.ForeignKey(LeaveRequest, on_delete=models.CASCADE, related_name="steps")
    layer = models.PositiveIntegerField()
    assignee = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    assignee_label = models.CharField(max_length=300)
    role = models.CharField(max_length=10, choices=LeaveRole.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED)
    reached_at = models.DateTimeField(null=True)
    decided_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ["layer", "pk"]
