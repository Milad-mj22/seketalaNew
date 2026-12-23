import logging
from datetime import timedelta
from secrets import randbelow

import requests
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.db.models import F, Q
from django.urls import reverse
from django.utils import timezone
from sms_ir import SmsIr

from otp_manager.models import SMS_Service, SMSServiceName_Enum

from .models import AttendanceInvitation


logger = logging.getLogger(__name__)
WELCOME_TEMPLATE_ID = 245604
SITE_HOST = "seketalamanager.ir"
CODE_LIFETIME = timedelta(minutes=10)
MAX_ATTEMPTS = 5


def send_welcome_sms(api_key, mobile, username, code):
    response = requests.post(
        f"{SmsIr.ENDPOINT}/v1/send/verify",
        headers={"X-API-KEY": api_key},
        json={
            "mobile": mobile,
            "templateId": WELCOME_TEMPLATE_ID,
            "parameters": [
                {"name": "USERNAME", "value": username},
                {"name": "PASSWORD", "value": code},
                {"name": "LINK", "value": SITE_HOST + reverse("attendance-activation-link")},
            ],
        },
        timeout=(2, 3),
        allow_redirects=False,
    )
    if not response.ok:
        return False
    body = response.json()
    return isinstance(body, dict) and body.get("status") == 1


def send_invitation(invitation_id, *, resend=False):
    now = timezone.now()
    pending = AttendanceInvitation.objects.filter(
        pk=invitation_id, activated_at__isnull=True, account__user__is_active=True,
    ).filter(Q(expires_at__isnull=True) | Q(expires_at__lte=now))
    if not resend:
        pending = pending.filter(sent_at__isnull=True)
    invite = pending.select_related("account__user").first()
    if invite is None or invite.account.user.has_usable_password():
        return False

    services = SMS_Service.objects.filter(sms_panel=SMSServiceName_Enum.SMS_IR).exclude(api_key__isnull=True).exclude(
        api_key="",
    )
    linked = services.filter(templates__template_id=str(WELCOME_TEMPLATE_ID)).distinct()
    try:
        service = linked.get() if linked.exists() else services.get()
    except (SMS_Service.DoesNotExist, SMS_Service.MultipleObjectsReturned):
        logger.warning("SMS.ir service for attendance template %s is missing or ambiguous", WELCOME_TEMPLATE_ID)
        return False

    code = f"{randbelow(10**8):08d}"
    code_hash = make_password(code)
    # Claim the send before contacting the provider. A retry cannot resend a live code.
    if not pending.filter(mobile=invite.mobile).update(
        code_hash=code_hash, expires_at=now + CODE_LIFETIME, attempts=0,
    ):
        return False
    try:
        sent = send_welcome_sms(service.api_key, invite.mobile, invite.account.user.username, code)
    except (requests.RequestException, ValueError):
        sent = False
    if sent:
        AttendanceInvitation.objects.filter(pk=invite.pk, code_hash=code_hash).update(sent_at=timezone.now())
    else:
        logger.warning("Attendance invitation %s was not confirmed by SMS.ir", invite.pk)
    return sent


def activate_invitation(invite, code, new_password):
    user = invite.account.user
    if user.has_usable_password():
        return False
    current = AttendanceInvitation.objects.filter(
        pk=invite.pk, code_hash=invite.code_hash, activated_at__isnull=True,
        expires_at__gt=timezone.now(), account__user__is_active=True,
    ).exclude(code_hash="")
    if not current.filter(attempts__lt=MAX_ATTEMPTS).update(attempts=F("attempts") + 1):
        return False
    if not check_password(code, invite.code_hash):
        return False

    previous_password = user.password
    user.set_password(new_password)
    with transaction.atomic():
        if not current.filter(expires_at__gt=timezone.now()).update(
            activated_at=timezone.now(), code_hash="",
        ):
            return False
        if not type(user).objects.filter(pk=user.pk, password=previous_password, is_active=True).update(
            password=user.password,
        ):
            transaction.set_rollback(True)
            return False
    return True
