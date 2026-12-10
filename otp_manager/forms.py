import re

import phonenumbers
from django import forms
from phonenumber_field.formfields import PhoneNumberField

from contactus.models import BankCard

from .models import SMS_Service, SMSServiceName_Enum


def iranian_mobile(phone):
    if phone.country_code != 98 or phonenumbers.number_type(phone) != phonenumbers.PhoneNumberType.MOBILE:
        raise forms.ValidationError('شماره موبایل ایران را وارد کنید.')
    return f'0{phone.national_number}'


class MobileSMSForm(forms.Form):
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


class NamedSMSForm(MobileSMSForm):
    field_order = ('name', 'phone')
    name = forms.CharField(
        label='نام',
        max_length=200,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )


PERSIAN_ARABIC_DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')


class ReceiptLookupForm(forms.Form):
    receipt_number = forms.CharField(
        label='شماره فیش',
        max_length=50,
        widget=forms.TextInput(attrs={
            'class': 'form-control', 'dir': 'ltr', 'inputmode': 'numeric',
        }),
    )

    def clean_receipt_number(self):
        number = self.cleaned_data['receipt_number'].translate(PERSIAN_ARABIC_DIGITS)
        if not re.fullmatch(r'[0-9]+', number):
            raise forms.ValidationError('شماره فیش را به صورت عددی وارد کنید.')
        return number


class BankCardSelect(forms.Select):
    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        if value:
            option['attrs']['data-owner'] = value.instance.account_holder_name
        return option


class BankCardChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, card):
        return f'{card.bank.name} — {card.card_number}'


class PaymentSMSForm(MobileSMSForm):
    field_order = ('amount', 'phone', 'card')
    amount = forms.CharField(
        label='مبلغ (تومان)',
        widget=forms.TextInput(attrs={
            'class': 'form-control', 'dir': 'ltr', 'inputmode': 'numeric',
            'aria-describedby': 'payment-amount-in-words',
        }),
    )
    card = BankCardChoiceField(
        label='شماره کارت جهت واریز',
        queryset=BankCard.objects.select_related('bank').order_by('bank__name', 'pk'),
        empty_label='شماره کارت را انتخاب کنید',
        widget=BankCardSelect(attrs={'class': 'form-control'}),
    )

    def clean_amount(self):
        amount = self.cleaned_data['amount'].translate(PERSIAN_ARABIC_DIGITS)
        if not re.fullmatch(r'[0-9]+|[0-9]{1,3}(?:[,٬][0-9]{3})+', amount):
            raise forms.ValidationError('مبلغ را به صورت عدد صحیح مثبت وارد کنید.')
        digits = amount.replace(',', '').replace('٬', '')
        if len(digits) > 24:
            raise forms.ValidationError('مبلغ حداکثر می‌تواند ۲۴ رقم داشته باشد.')
        amount = int(digits)
        if amount <= 0:
            raise forms.ValidationError('مبلغ باید بیشتر از صفر باشد.')
        return amount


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
