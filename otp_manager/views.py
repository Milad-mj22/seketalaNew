from random import randint

from django.contrib import messages
from django.http import HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods
from requests.exceptions import RequestException

from users.decorators import TOOLS_JOBS, job_required

from .forms import NamedSMSForm, PaymentSMSForm, ReceiptLookupForm
from .models import OTPVar_Enum, SMS_Service, SMS_Template, SMSServiceName_Enum
from .service import send_sms


NAMED_SMS_TEMPLATE_ID = '194031'
PAYMENT_SMS_TEMPLATE_ID = '597523'
PAYMENT_RECEIPT_LOOKUP_ENABLED = False


def sms_ir_service_for_template(template_id):
    services = SMS_Service.objects.filter(
        sms_panel=SMSServiceName_Enum.SMS_IR,
        api_key__isnull=False,
    ).exclude(api_key='')
    linked_services = services.filter(templates__template_id=template_id).distinct()
    return linked_services.get() if linked_services.exists() else services.get()


@job_required(TOOLS_JOBS)
@require_http_methods(['GET', 'POST'])
def send_named_sms(request):
    form = NamedSMSForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        try:
            service = sms_ir_service_for_template(NAMED_SMS_TEMPLATE_ID)
        except (SMS_Service.DoesNotExist, SMS_Service.MultipleObjectsReturned):
            form.add_error(None, 'سرویس SMS.ir برای قالب ۱۹۴۰۳۱ در تنظیمات پیامک مشخص نیست.')
        else:
            template = SMS_Template(service=service, template_id=NAMED_SMS_TEMPLATE_ID)
            try:
                sent = send_sms(
                    template,
                    phone_number=form.cleaned_data['phone'],
                    vars={OTPVar_Enum.NAME: form.cleaned_data['name']},
                )
            except RequestException:
                form.add_error(None, 'پاسخی از سرویس پیامک دریافت نشد. وضعیت ارسال نامشخص است.')
            else:
                if sent:
                    messages.success(request, 'درخواست ارسال پیامک با موفقیت ثبت شد.')
                    return redirect('send_named_sms')
                form.add_error(None, 'سرویس پیامک درخواست ارسال را نپذیرفت.')

    return render(request, 'otp_manager/send_named_sms.html', {'form': form})


def get_receipt_amount(receipt_number):
    """Return a provisional amount in tomans until receipt lookup is connected."""
    return randint(100, 2000) * 1000


@job_required(TOOLS_JOBS)
@require_http_methods(['GET', 'POST'])
def send_payment_sms(request):
    data = request.POST if request.method == 'POST' else None
    lookup = data is not None and data.get('action') == 'lookup'
    if lookup and not PAYMENT_RECEIPT_LOOKUP_ENABLED:
        return HttpResponseBadRequest('دریافت مبلغ با شماره فیش موقتاً غیرفعال است.')

    receipt_form = ReceiptLookupForm(
        data if lookup else None,
        initial=data,
        use_required_attribute=False,
    )
    if lookup:
        initial = data.dict()
        if receipt_form.is_valid():
            initial['amount'] = get_receipt_amount(receipt_form.cleaned_data['receipt_number'])
        form = PaymentSMSForm(initial=initial)
    else:
        form = PaymentSMSForm(data)
        if data is not None and form.is_valid():
            try:
                service = sms_ir_service_for_template(PAYMENT_SMS_TEMPLATE_ID)
            except (SMS_Service.DoesNotExist, SMS_Service.MultipleObjectsReturned):
                form.add_error(None, 'سرویس SMS.ir برای قالب ۵۹۷۵۲۳ در تنظیمات پیامک مشخص نیست.')
            else:
                card = form.cleaned_data['card']
                template = SMS_Template(service=service, template_id=PAYMENT_SMS_TEMPLATE_ID)
                try:
                    sent = send_sms(
                        template,
                        phone_number=form.cleaned_data['phone'],
                        vars={
                            OTPVar_Enum.PRICE: f"{form.cleaned_data['amount']:,} تومان",
                            'NUMBER': card.card_number,
                            OTPVar_Enum.NAME: card.account_holder_name,
                        },
                    )
                except RequestException:
                    form.add_error(None, 'پاسخی از سرویس پیامک دریافت نشد. وضعیت ارسال نامشخص است.')
                else:
                    if sent:
                        messages.success(request, 'درخواست ارسال پیامک با موفقیت ثبت شد.')
                        return redirect('send_payment_sms')
                    form.add_error(None, 'سرویس پیامک درخواست ارسال را نپذیرفت.')

    return render(request, 'otp_manager/send_payment_sms.html', {
        'form': form,
        'receipt_form': receipt_form,
        'receipt_lookup_enabled': PAYMENT_RECEIPT_LOOKUP_ENABLED,
    })
