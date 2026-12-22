from django.contrib import admin
from django.core.exceptions import ValidationError
from django.forms import BaseInlineFormSet

from .models import AttendanceAccount, LeaveRole, LeaveWorkflow, LeaveWorkflowAssignment


@admin.register(AttendanceAccount)
class AttendanceAccountAdmin(admin.ModelAdmin):
    list_display = ("user", "employee_id")
    search_fields = ("user__username", "employee_id")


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
