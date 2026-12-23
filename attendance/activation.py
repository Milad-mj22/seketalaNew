from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import permission_required
from django.contrib.auth.forms import SetPasswordForm
from django.core.validators import MaxLengthValidator
from django.db import transaction
from django.db.models import F
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .enrollment import enroll_employee, find_account
from .leave_forms import PERSIAN_DIGITS
from .models import AttendanceInvitation, AttendanceRecord
from .onboarding import SITE_HOST, activate_invitation, send_invitation
from .reports import employee_records, report_access


class ActivationForm(SetPasswordForm):
    username = forms.CharField(label="نام کاربری", max_length=100)
    code = forms.CharField(
        label="کد یک‌بارمصرف پیامک", min_length=8, max_length=8,
        widget=forms.PasswordInput(attrs={"autocomplete": "one-time-code", "inputmode": "numeric", "dir": "ltr"}),
    )
    field_order = ("username", "code", "new_password1", "new_password2")

    def __init__(self, user, *args, **kwargs):
        super().__init__(user, *args, **kwargs)
        self.fields["new_password1"].label = "رمز عبور جدید"
        self.fields["new_password2"].label = "تکرار رمز عبور جدید"
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"
        for name in ("new_password1", "new_password2"):
            self.fields[name].validators.append(MaxLengthValidator(50))
            self.fields[name].widget.attrs["maxlength"] = 50

    def clean_code(self):
        return self.cleaned_data["code"].translate(PERSIAN_DIGITS)


class EmployeeInvitationForm(forms.Form):
    first_name = forms.CharField(label="نام", max_length=80, widget=forms.TextInput(attrs={"class": "form-control"}))
    last_name = forms.CharField(label="نام خانوادگی", max_length=80, widget=forms.TextInput(attrs={"class": "form-control"}))
    mobile = forms.CharField(
        label="شماره موبایل", max_length=11,
        widget=forms.TextInput(attrs={"type": "tel", "dir": "ltr", "class": "form-control"}),
    )

    def clean_mobile(self):
        mobile = self.cleaned_data["mobile"].translate(PERSIAN_DIGITS)
        forms.RegexField(r"\A09[0-9]{9}\Z", error_messages={"invalid": "شماره موبایل معتبر وارد کنید."}).clean(mobile)
        return mobile


@never_cache
@require_http_methods(["GET", "HEAD"])
def activation_link(request):
    return redirect(f"https://{SITE_HOST}" + reverse("attendance:activate"))


@sensitive_post_parameters("code", "new_password1", "new_password2")
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def activate(request):
    if request.user.is_authenticated:
        return redirect("attendance:personal")

    data = request.POST if request.method == "POST" else None
    username = data.get("username", "").strip()[:100] if data is not None else ""
    invite = AttendanceInvitation.objects.filter(account__user__username=username).select_related(
        "account__user",
    ).first() if username else None
    user = invite.account.user if invite else get_user_model()(username=username)
    form = ActivationForm(user, data)
    if form.is_valid():
        if invite and activate_invitation(invite, form.cleaned_data["code"], form.cleaned_data["new_password1"]):
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            return redirect("attendance:personal")
        form.add_error("code", "کد یا نام کاربری معتبر نیست. اگر کد منقضی شده، از مدیر درخواست ارسال مجدد کنید.")
    return render(request, "attendance/activate.html", {"form": form})


@sensitive_post_parameters("mobile")
@report_access
@permission_required(("attendance.add_attendanceaccount", "auth.add_user"), raise_exception=True)
@require_http_methods(["GET", "HEAD", "POST"])
def invite_employee(request, employee_id):
    records = employee_records(employee_id)
    record_id = records.values_list("pk", flat=True).first()
    if record_id is None:
        raise Http404
    if find_account(employee_id):
        messages.info(request, "این شناسه به یک حساب تردد متصل است.")
        return redirect("attendance:employee", employee_id=employee_id)

    if request.method == "POST":
        form = EmployeeInvitationForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                # Take the SQLite write lock before reading or creating any account.
                AttendanceRecord.objects.filter(pk=record_id).update(employee_name=F("employee_name"))
                invitation_id = enroll_employee(employee_id, **form.cleaned_data)
            if invitation_id is not None:
                if send_invitation(invitation_id):
                    messages.success(request, "حساب تردد ساخته شد و سرویس پیامک دعوت را پذیرفت.")
                else:
                    messages.warning(request, "حساب تردد ساخته شد. وضعیت پیامک را در دعوت‌های ورود اولیه بررسی کنید.")
                return redirect("attendance:employee", employee_id=employee_id)
            form.add_error(None, "نام یا شماره موبایل به یک حساب موجود مربوط است. اتصال شناسه را بررسی کنید.")
    else:
        received_name = records.exclude(employee_name="").values_list("employee_name", flat=True).first() or ""
        first, _, last = received_name.rpartition(" ")
        form = EmployeeInvitationForm(initial={"first_name": first or last, "last_name": last if first else ""})
    return render(request, "attendance/invite_employee.html", {"form": form, "employee_id": employee_id})
