import json
import re
import sqlite3
from secrets import compare_digest
from time import sleep

from django.core.exceptions import RequestDataTooBig
from django.db import OperationalError, connection, transaction
from django.db.models import F
from django.http import HttpResponse, JsonResponse, UnreadablePostError
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST, require_safe

from .enrollment import enroll_employee
from .models import AttendanceRecord, Device
from .onboarding import send_invitation
from .protocol import TOKEN_PATTERN, parse_timestamp, parse_uuid, token_digest


MAX_BODY_SIZE = 64 * 1024
MAX_RECORDS = 50


def unauthorized():
    return JsonResponse(
        {"error": "invalid_device_credentials"},
        status=401,
        headers={"WWW-Authenticate": "Bearer"},
    )


def read_payload(request):
    if int(request.META.get("CONTENT_LENGTH") or 0) > MAX_BODY_SIZE:
        raise RequestDataTooBig
    body = request.read(MAX_BODY_SIZE + 1)
    if len(body) > MAX_BODY_SIZE:
        raise RequestDataTooBig
    return json.loads(body)


def parse_employee_name(value):
    if not isinstance(value, str) or len(value) > 161 or "\x00" in value:
        raise ValueError
    value.encode("utf-8")
    return value.strip()


def parse_employee_details(row):
    mobile = row.get("employee_mobile")
    if not isinstance(mobile, str) or not re.fullmatch(r"09[0-9]{9}", mobile):
        return None
    try:
        first_name = parse_employee_name(row.get("employee_first_name"))
        last_name = parse_employee_name(row.get("employee_last_name"))
    except ValueError:
        return None
    if not (1 <= len(first_name) <= 80 and 1 <= len(last_name) <= 80):
        return None
    return {"first_name": first_name, "last_name": last_name, "mobile": mobile}


def store_batch(device_id, digest, records):
    with transaction.atomic(durable=True):
        # A first-statement write avoids SQLite read-lock upgrades and serializes
        # receipt with token rotation. The digest guard rechecks authentication.
        if not Device.objects.filter(id=device_id, token_digest=digest).update(token_digest=F("token_digest")):
            return None

        acknowledged = set()
        invitations = set()
        for record_id, (fields, employee_name, employee_details) in sorted(records.items()):
            defaults = {**fields, "employee_name": employee_name}
            record, created = AttendanceRecord.objects.get_or_create(id=record_id, defaults=defaults)
            if created or record.matches(**fields):
                acknowledged.add(record_id)
                if not created and employee_name and not record.employee_name:
                    AttendanceRecord.objects.filter(id=record_id, employee_name="").update(employee_name=employee_name)
                if employee_details:
                    invitation_id = enroll_employee(fields["employee_id"], **employee_details)
                    if invitation_id is not None:
                        invitations.add(invitation_id)
        return [str(record_id) for record_id in records if record_id in acknowledged], invitations


def retry_sqlite_lock(operation, *args):
    for attempt in range(5):
        try:
            return operation(*args)
        except OperationalError as error:
            # SQLite shared-cache locks can fail immediately instead of waiting.
            code = getattr(error.__cause__, "sqlite_errorcode", 0) & 255
            if connection.vendor != "sqlite" or code not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) or attempt == 4:
                raise
            sleep(0.01 * 2**attempt)


@transaction.non_atomic_requests
@csrf_exempt
@never_cache
@require_POST
def receive_batch(request, device_id):
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not TOKEN_PATTERN.fullmatch(token):
        return unauthorized()
    digest = token_digest(token)
    stored = retry_sqlite_lock(Device.objects.filter(id=device_id).values_list("token_digest", flat=True).first)
    if stored is None or not compare_digest(stored, digest):
        return unauthorized()

    content_type = request.content_type.lower()
    if content_type != "application/json" and not (
        content_type.startswith("application/") and content_type.endswith("+json")
    ):
        return JsonResponse({"error": "json_required"}, status=415)
    try:
        body = read_payload(request)
    except RequestDataTooBig:
        return HttpResponse(
            "<!doctype html>\n<html lang=en>\n<title>413 Request Entity Too Large</title>\n"
            "<h1>Request Entity Too Large</h1>\n<p>The data value transmitted exceeds the capacity limit.</p>\n",
            status=413,
        )
    except (ValueError, RecursionError, UnreadablePostError):
        body = None
    if not isinstance(body, dict) or body.get("device_id") != str(device_id):
        return JsonResponse({"error": "invalid_device_id"}, status=400)
    records = body.get("records")
    if not isinstance(records, list) or len(records) > MAX_RECORDS:
        return JsonResponse({"error": "invalid_batch"}, status=400)
    try:
        values = [
            (
                parse_uuid(row["id"]),
                (
                    {
                        "device_id": device_id,
                        "employee_id": parse_uuid(row["employee_id"]),
                        "occurred_at": parse_timestamp(row["occurred_at"]),
                    },
                    parse_employee_name(row.get("employee_name", "")),
                    parse_employee_details(row),
                ),
            )
            for row in records
        ]
    except (KeyError, TypeError, ValueError):
        return JsonResponse({"error": "invalid_attendance_record"}, status=400)
    by_id = dict(values)
    if len(by_id) != len(values):
        return JsonResponse({"error": "duplicate_ids_in_request"}, status=400)
    if not by_id:
        return JsonResponse({"acknowledged_ids": []})
    stored = retry_sqlite_lock(store_batch, device_id, digest, by_id)
    if stored is None:
        return unauthorized()
    acknowledged, invitations = stored
    for invitation_id in sorted(invitations):
        retry_sqlite_lock(send_invitation, invitation_id)
    return JsonResponse({"acknowledged_ids": acknowledged})


@never_cache
@require_safe
def health(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        cursor.fetchone()
    return JsonResponse({"status": "ok"})
