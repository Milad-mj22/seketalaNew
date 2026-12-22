import re
from datetime import timedelta

from django import forms
from django.core.exceptions import ValidationError
from persiantools.jdatetime import JalaliDate

from .models import LeaveRequest, LeaveType


PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


class JalaliStartDateField(forms.DateField):
    def to_python(self, value):
        if isinstance(value, str):
            value = value.strip().translate(PERSIAN_DIGITS)
            if re.fullmatch(r"[0-9]{4}/[0-9]{1,2}/[0-9]{1,2}", value):
                try:
                    return JalaliDate(*map(int, value.split("/"))).to_gregorian()
                except (ValueError, OverflowError):
                    raise ValidationError(self.error_messages["invalid"], code="invalid") from None
        converted = super().to_python(value)
        if converted is not None:
            try:
                JalaliDate(converted)
            except (ValueError, OverflowError):
                raise ValidationError(self.error_messages["invalid"], code="invalid") from None
        return converted

    def prepare_value(self, value):
        if isinstance(value, str) and "/" in value:
            try:
                return self.to_python(value).isoformat()
            except ValidationError:
                return value
        return value


class LeaveRequestForm(forms.Form):
    leave_type = forms.ChoiceField(
        label="نوع مرخصی", choices=LeaveType.choices,
        widget=forms.RadioSelect,
    )
    start_date = JalaliStartDateField(
        label="تاریخ شروع (شمسی)",
        input_formats=["%Y-%m-%d"],
        error_messages={"invalid": "تاریخ شروع معتبری انتخاب کنید."},
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "form-control"}),
    )
    days = forms.IntegerField(
        label="تعداد روز", min_value=1,
        help_text="تاریخ شروع و روزهای تعطیل هم در شمارش روزها لحاظ می‌شوند.",
        widget=forms.NumberInput(attrs={"class": "form-control", "inputmode": "numeric"}),
    )
    description = forms.CharField(
        label="توضیحات", max_length=2000, required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 4}),
    )
    submission_id = forms.UUIDField(widget=forms.HiddenInput)

    def clean(self):
        values = super().clean()
        if "start_date" in values and "days" in values:
            try:
                values["end_date"] = values["start_date"] + timedelta(days=values["days"] - 1)
                JalaliDate(values["end_date"])
            except (ValueError, OverflowError):
                self.add_error("days", "تاریخ پایان خارج از بازهٔ قابل ثبت است.")
        return values


class LeaveDecisionForm(forms.Form):
    decision = forms.ChoiceField(choices=[
        (LeaveRequest.Status.APPROVED, "تأیید"),
        (LeaveRequest.Status.REJECTED, "رد"),
    ])
