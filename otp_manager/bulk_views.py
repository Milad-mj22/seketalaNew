from datetime import timedelta

from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST
from requests.exceptions import RequestException

from users.decorators import TOOLS_JOBS, job_required

from .forms import BulkSMSMessageForm, BulkSMSUploadForm, bulk_sms_services
from .models import BulkSMS, BulkSMSRecipient
from .service import SMS_IR_BULK_LIMIT, send_bulk_sms
from .workbooks import read_sms_workbook


Status = BulkSMSRecipient.Status
LOCK_DURATION = timedelta(seconds=60)


@job_required(TOOLS_JOBS)
@never_cache
@require_http_methods(['GET', 'POST'])
def bulk_sms(request):
    form = BulkSMSUploadForm(request.POST, request.FILES) if request.method == 'POST' else BulkSMSUploadForm()
    if form.is_bound and form.is_valid():
        workbook = form.cleaned_data['workbook']
        try:
            rows = read_sms_workbook(workbook)
        except ValidationError as exc:
            form.add_error('workbook', exc)
        else:
            with transaction.atomic():
                batch = BulkSMS.objects.create(owner=request.user, filename=workbook.name)
                for row in rows:
                    row.batch = batch
                BulkSMSRecipient.objects.bulk_create(rows, batch_size=500)
            return redirect('bulk_sms_detail', batch_id=batch.pk)

    history = BulkSMS.objects.filter(owner=request.user).annotate(
        eligible=Count('recipients', filter=~Q(recipients__status=Status.INVALID)),
    ).order_by('-created_at', '-pk')
    return render(request, 'otp_manager/bulk_upload.html', {
        'form': form,
        'history': Paginator(history, 15).get_page(request.GET.get('page')),
    })


@job_required(TOOLS_JOBS)
@never_cache
@require_http_methods(['GET', 'POST'])
def bulk_sms_detail(request, batch_id):
    batch = get_object_or_404(BulkSMS, pk=batch_id, owner=request.user)
    summary = {
        item['status']: item['count']
        for item in batch.recipients.values('status').order_by().annotate(count=Count('pk'))
    }
    valid_count = sum(count for status, count in summary.items() if status != Status.INVALID)
    pending = summary.get(Status.PENDING, 0)
    active = bool(batch.locked_at and batch.locked_at > timezone.now() - LOCK_DURATION)
    form = None
    step = 'report' if batch.confirmed_at else 'review'
    if not batch.confirmed_at and valid_count and (request.GET.get('step') == 'compose' or request.method == 'POST'):
        step = 'compose'
        form = BulkSMSMessageForm(request.POST if request.method == 'POST' else None)
        if form.is_bound and form.is_valid():
            changed = BulkSMS.objects.filter(pk=batch.pk, confirmed_at__isnull=True).update(
                service=form.cleaned_data['service'],
                message=form.cleaned_data['message'],
                confirmed_at=timezone.now(),
            )
            target = reverse('bulk_sms_detail', args=[batch.pk])
            return redirect(f'{target}?run=1' if changed else target)

    show_invalid = request.GET.get('rows', 'valid' if valid_count else 'invalid') == 'invalid'
    rows = batch.recipients.filter(status=Status.INVALID) if show_invalid else batch.recipients.exclude(status=Status.INVALID)
    return render(request, 'otp_manager/bulk_detail.html', {
        'batch': batch,
        'step': step,
        'form': form,
        'summary': summary,
        'failed_count': summary.get(Status.BLOCKED, 0) + summary.get(Status.REJECTED, 0),
        'valid_count': valid_count,
        'invalid_count': summary.get(Status.INVALID, 0),
        'pending': pending,
        'active': active,
        'show_invalid': show_invalid,
        'rows': Paginator(rows, 40).get_page(request.GET.get('page')),
        'auto_run': step == 'report' and request.GET.get('run') == '1' and pending and not active,
        'process_error': request.GET.get('process_error') == '1',
    })


@job_required(TOOLS_JOBS)
@never_cache
@require_POST
def bulk_sms_process(request, batch_id):
    batch = get_object_or_404(BulkSMS, pk=batch_id, owner=request.user, confirmed_at__isnull=False)
    as_json = request.headers.get('Accept') == 'application/json'
    service = bulk_sms_services().filter(pk=batch.service_id).first()
    if service is None:
        if as_json:
            return JsonResponse({'error': 'خط ارسال یا کلید SMS.ir در تنظیمات در دسترس نیست.'}, status=409)
        return redirect(f"{reverse('bulk_sms_detail', args=[batch.pk])}?process_error=1")

    now = timezone.now()
    pending = batch.recipients.filter(status=Status.PENDING)
    with transaction.atomic():
        acquired = BulkSMS.objects.filter(pk=batch.pk).filter(
            Q(locked_at__isnull=True) | Q(locked_at__lte=now - LOCK_DURATION),
        ).update(locked_at=now)
        if acquired:
            rows = list(pending[:SMS_IR_BULK_LIMIT])
            # Persist the attempt before the network call so an interrupted request cannot resend this chunk.
            batch.recipients.filter(pk__in=[row.pk for row in rows]).update(
                status=Status.UNKNOWN,
                detail='پاسخ قطعی از سرویس ثبت نشده است.',
                attempted_at=now,
            )

    if not acquired:
        if as_json:
            return JsonResponse({'error': 'یک درخواست ارسال در حال پردازش است. کمی بعد دوباره بررسی کنید.'}, status=409)
        return redirect('bulk_sms_detail', batch_id=batch.pk)

    try:
        if rows:
            record_bulk_result(service, batch.message, rows)
    finally:
        BulkSMS.objects.filter(pk=batch.pk, locked_at=now).update(locked_at=None)

    if as_json:
        return JsonResponse({'remaining': pending.count()})
    return redirect('bulk_sms_detail', batch_id=batch.pk)


def record_bulk_result(service, message, rows):
    try:
        pack, message_ids = send_bulk_sms(service, [row.phone for row in rows], message)
    except (RequestException, ValueError):
        return

    for index, row in enumerate(rows):
        row.pack_id = pack
        message_id = message_ids[index] if message_ids is not None else None
        if message_id == 0:
            row.status = Status.BLOCKED
            row.detail = 'شماره در فهرست سیاه سرویس قرار دارد.'
        elif message_id is None:
            row.status = Status.REJECTED
            row.detail = ('درخواست توسط SMS.ir رد شد.' if message_ids is None
                          else 'شماره یا طول متن برای این گیرنده توسط SMS.ir پذیرفته نشد.')
        else:
            row.status = Status.ACCEPTED
            row.provider_id = message_id
            row.detail = ''
    BulkSMSRecipient.objects.bulk_update(rows, ['status', 'detail', 'provider_id', 'pack_id'])
