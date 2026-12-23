from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.forms import BaseInlineFormSet

from .models import (
    AttendanceAccount, AttendanceIdentity, AttendanceInvitation, LeaveQuota, LeaveRole, LeaveWorkflow,
    LeaveWorkflowAssignment,
)
from .onboarding import send_invitation


@admin.register(AttendanceAccount)
class AttendanceAccountAdmin(admin.ModelAdmin):
    list_display = ("user", "employee_id")
    search_fields = ("user__username", "user__first_name", "user__last_name", "employee_id")


@admin.register(AttendanceIdentity)
class AttendanceIdentityAdmin(admin.ModelAdmin):
    list_display = ("employee_id", "account")
    list_select_related = ("account__user",)
    search_fields = ("employee_id", "account__user__username", "account__user__first_name", "account__user__last_name")


@admin.register(AttendanceInvitation)
class AttendanceInvitationAdmin(admin.ModelAdmin):
    list_display = ("account", "sent_at", "expires_at", "activated_at")
    list_select_related = ("account__user",)
    fields = readonly_fields = ("account", "mobile", "sent_at", "expires_at", "activated_at")
    actions = ("resend_welcome",)

    def has_add_permission(self, request):
        return False

    @admin.action(description="ارسال مجدد پیامک ورود برای دعوت‌های منقضی یا ارسال‌نشده")
    def resend_welcome(self, request, queryset):
        sent = sum(
            send_invitation(invitation_id, resend=True)
            for invitation_id in queryset.values_list("pk", flat=True)
        )
        self.message_user(request, f"سرویس پیامک {sent} دعوت را پذیرفت.", messages.INFO)


@admin.register(LeaveQuota)
class LeaveQuotaAdmin(admin.ModelAdmin):
    list_display = ("__str__", "monthly_days", "yearly_days")
    list_select_related = ("user",)
    search_fields = ("user__username", "user__first_name", "user__last_name")
    fieldsets = [(None, {
        "fields": ("user", "monthly_days", "yearly_days"),
        "description": "سهمیه بین همهٔ انواع مرخصی مشترک است و بر اساس ماه و سال شمسی محاسبه می‌شود.",
    })]


class AssignmentFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return

        assignments = [
            form.cleaned_data for form in self.forms
            if form.cleaned_data and not form.cleaned_data.get("DELETE")
        ]
        if self.instance.enabled and not any(item["role"] == LeaveRole.APPROVER for item in assignments):
            raise ValidationError("گردش فعال باید حداقل یک تأییدکننده داشته باشد.")
        if self.instance.enabled and any(not item["assignee"].is_active for item in assignments):
            raise ValidationError("برای گردش فعال، حساب مسئولان لایه‌ها باید فعال باشد.")


class AssignmentInline(admin.TabularInline):
    model = LeaveWorkflowAssignment
    formset = AssignmentFormSet
    extra = 1


@admin.register(LeaveWorkflow)
class LeaveWorkflowAdmin(admin.ModelAdmin):
    list_display = ("leave_type", "enabled")
    fields = ("leave_type", "enabled")
    inlines = (AssignmentInline,)
