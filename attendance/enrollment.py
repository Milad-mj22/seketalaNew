from unicodedata import normalize
from uuid import uuid4

from django.contrib.auth import get_user_model

from users.models import Profile

from .models import AttendanceAccount, AttendanceIdentity, AttendanceInvitation


def name_key(first_name, last_name):
    full_name = normalize("NFKC", f"{first_name or ''} {last_name or ''}")
    full_name = full_name.translate(str.maketrans("يكى‌", "یکی "))
    return " ".join(full_name.casefold().split())


def find_account(employee_id):
    account = AttendanceAccount.objects.filter(employee_id=employee_id).first()
    if account is not None:
        return account
    identity = AttendanceIdentity.objects.filter(employee_id=employee_id).select_related("account").first()
    return identity.account if identity else None


def enroll_employee(employee_id, *, first_name, last_name, mobile):
    account = find_account(employee_id)
    if account is not None:
        return AttendanceInvitation.objects.filter(
            account=account, mobile=mobile, sent_at__isnull=True, activated_at__isnull=True,
        ).values_list("pk", flat=True).first()

    known_numbers = (int(mobile), int("98" + mobile[1:]))
    if Profile.objects.filter(phone__in=known_numbers).exists() or AttendanceInvitation.objects.filter(mobile=mobile).exists():
        # A known number with an unlinked device ID needs a manager to confirm the association.
        return None

    users = get_user_model().objects
    incoming_name = name_key(first_name, last_name)
    unlinked = users.filter(attendanceaccount__isnull=True).values_list(
        "first_name", "last_name", "profile__first_name", "profile__last_name",
    )
    if any(
        incoming_name in (name_key(first, last), name_key(profile_first, profile_last))
        for first, last, profile_first, profile_last in unlinked.iterator()
    ):
        return None

    user = users.create_user(username=f"st-{uuid4().hex[:12]}", first_name=first_name, last_name=last_name)
    Profile.objects.update_or_create(user=user, defaults={
        "first_name": first_name, "last_name": last_name, "phone": int(mobile),
    })
    account = AttendanceAccount.objects.create(user=user, employee_id=employee_id)
    return AttendanceInvitation.objects.create(account=account, mobile=mobile).pk
