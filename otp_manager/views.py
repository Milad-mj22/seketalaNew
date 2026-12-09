from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods
from requests.exceptions import RequestException

from users.decorators import TOOLS_JOBS, job_required

from .forms import NamedSMSForm
from .models import OTPVar_Enum, SMS_Service, SMS_Template, SMSServiceName_Enum
from .service import send_sms


NAMED_SMS_TEMPLATE_ID = '194031'


@job_required(TOOLS_JOBS)
@require_http_methods(['GET', 'POST'])
def send_named_sms(request):
    form = NamedSMSForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        services = SMS_Service.objects.filter(
            sms_panel=SMSServiceName_Enum.SMS_IR,
            api_key__isnull=False,
        ).exclude(api_key='')
        linked_services = services.filter(templates__template_id=NAMED_SMS_TEMPLATE_ID).distinct()
        try:
            service = linked_services.get() if linked_services.exists() else services.get()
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
