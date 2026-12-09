import phonenumbers
from django import forms
from phonenumber_field.formfields import PhoneNumberField

from .models import SMS_Service, SMSServiceName_Enum


def iranian_mobile(phone):
    if phone.country_code != 98 or phonenumbers.number_type(phone) != phonenumbers.PhoneNumberType.MOBILE:
        raise forms.ValidationError('شماره موبایل ایران را وارد کنید.')
    return f'0{phone.national_number}'


class NamedSMSForm(forms.Form):
    name = forms.CharField(
        label='نام',
        max_length=200,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    phone = PhoneNumberField(
        label='شماره تماس',
        region='IR',
        error_messages={'invalid': 'شماره موبایل ایران را وارد کنید.'},
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'type': 'tel',
            'dir': 'ltr',
            'autocomplete': 'tel',
            'placeholder': '09123456789',
        }),
    )

    def clean_phone(self):
        return iranian_mobile(self.cleaned_data['phone'])


class BulkSMSUploadForm(forms.Form):
    workbook = forms.FileField(
        label='فایل اکسل',
        widget=forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': '.xlsx'}),
    )

    def clean_workbook(self):
        workbook = self.cleaned_data['workbook']
        if not workbook.name.lower().endswith('.xlsx'):
            raise forms.ValidationError('فایل را با فرمت XLSX بارگذاری کنید.')
        if workbook.size > 5 * 1024 * 1024:
            raise forms.ValidationError('حجم فایل باید حداکثر ۵ مگابایت باشد.')
        return workbook


def bulk_sms_services():
    return SMS_Service.objects.filter(
        sms_panel=SMSServiceName_Enum.SMS_IR,
        api_key__isnull=False,
        line_number__regex=r'^[0-9]{1,18}$',
    ).exclude(api_key='')


class BulkSMSMessageForm(forms.Form):
    service = forms.ModelChoiceField(
        label='خط ارسال',
        queryset=SMS_Service.objects.none(),
        widget=forms.Select(attrs={'class': 'form-select form-control'}),
    )
    message = forms.CharField(
        label='متن پیامک',
        max_length=1000,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 6, 'maxlength': 1000}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        service = self.fields['service']
        service.queryset = bulk_sms_services()
        service.label_from_instance = lambda account: f'{account.line_number} · {account.user_name or account.sms_panel}'
        accounts = list(service.queryset[:2])
        if len(accounts) == 1:
            service.initial = accounts[0].pk
