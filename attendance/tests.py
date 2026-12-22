import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError, close_old_connections, connection
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from users.models import Tools, jobs

from .api import MAX_BODY_SIZE
from .models import AttendanceRecord, Device, EmployeeName, as_utc
from .protocol import token_digest


def issue(device_id, *, rotate=False):
    output = StringIO()
    call_command("issue_device_token", str(device_id), rotate=rotate, stdout=output)
    return output.getvalue().strip()


def event(**fields):
    return {
        "id": str(uuid4()),
        "employee_id": str(uuid4()),
        "occurred_at": "2026-12-19T10:30:00+00:00",
        **fields,
    }


def post_batch(client, device_id, token, records, *, body_id=None):
    return client.post(
        f"/v1/devices/{device_id}/attendance/batch",
        {"device_id": str(device_id) if body_id is None else body_id, "records": records},
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {token}",
        secure=True,
    )


class DeviceAPITests(TransactionTestCase):
    def setUp(self):
        self.device = uuid4()
        self.token = issue(self.device)

    def assert_api_error(self, response, status, code):
        self.assertEqual(response.status_code, status)
        self.assertEqual(response.json(), {"error": code})

    def test_scoped_bearer_connection_and_rotation(self):
        self.assertRegex(self.token, r"^[A-Za-z0-9_-]{43}$")
        self.assertEqual(Device.objects.get(id=self.device).token_digest, token_digest(self.token))
        with self.assertRaisesMessage(CommandError, "Use --rotate"):
            issue(self.device)

        other = uuid4()
        issue(other)
        for device_id, token in ((other, self.token), (uuid4(), self.token), (self.device, "invalid")):
            response = post_batch(self.client, device_id, token, [])
            self.assert_api_error(response, 401, "invalid_device_credentials")
            self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")
        self.assert_api_error(
            post_batch(self.client, self.device, self.token, [], body_id=str(other)), 400, "invalid_device_id"
        )
        self.assert_api_error(
            post_batch(self.client, self.device, self.token, [], body_id=str(self.device).upper()),
            400, "invalid_device_id",
        )
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(post_batch(client, self.device, self.token, []).json(), {"acknowledged_ids": []})
        path = reverse("attendance-batch", args=[self.device])
        self.assertEqual(path, f"/v1/devices/{self.device}/attendance/batch")
        self.assertEqual(client.get(path, secure=True).status_code, 405)
        self.assertEqual(client.post(path + "/", secure=True).status_code, 404)

        record = event()
        expected = {"acknowledged_ids": [record["id"]]}
        self.assertEqual(post_batch(client, self.device, self.token, [record]).json(), expected)
        replacement = issue(self.device, rotate=True)
        self.assert_api_error(post_batch(client, self.device, self.token, [record]), 401, "invalid_device_credentials")
        self.assertEqual(post_batch(client, self.device, replacement, [record]).json(), expected)
        self.assertEqual(AttendanceRecord.objects.count(), 1)

    def test_optional_employee_name_is_stored_without_changing_event_identity(self):
        record = event()
        expected = {"acknowledged_ids": [record["id"]]}
        self.assertEqual(post_batch(self.client, self.device, self.token, [record]).json(), expected)
        named = {**record, "employee_name": "علی رضایی"}
        self.assertEqual(post_batch(self.client, self.device, self.token, [named]).json(), expected)
        self.assertEqual(AttendanceRecord.objects.get(id=record["id"]).employee_name, named["employee_name"])
        self.assertEqual(post_batch(self.client, self.device, self.token, [record]).json(), expected)
        invalid = event(employee_name=123)
        self.assert_api_error(
            post_batch(self.client, self.device, self.token, [invalid]), 400, "invalid_attendance_record"
        )
        self.assertEqual(AttendanceRecord.objects.count(), 1)

    def test_health_checks_database(self):
        with patch("attendance.api.connection.cursor", wraps=connection.cursor) as cursor:
            response = self.client.get("/healthz", secure=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})
        cursor.assert_called()

    def test_full_batch_validation_before_writing(self):
        good = event()
        for bad in (
            event(id="bad"), event(employee_id=None), event(occurred_at="2026-12-19T10:30:00"),
            event(occurred_at="2026-12-19T14:00:00+03:30"), event(occurred_at="0001-01-01T00:00:00Z"),
            event(occurred_at="2026-02-31T10:30:00Z"), {"id": good["id"]}, None,
        ):
            with self.subTest(bad=bad):
                self.assert_api_error(
                    post_batch(self.client, self.device, self.token, [good, bad]), 400, "invalid_attendance_record"
                )
        self.assert_api_error(
            post_batch(self.client, self.device, self.token, [good, {**good, "id": good["id"].upper()}]),
            400, "duplicate_ids_in_request",
        )
        for records in ({}, None, [good] * 51):
            self.assert_api_error(post_batch(self.client, self.device, self.token, records), 400, "invalid_batch")
        self.assertFalse(AttendanceRecord.objects.exists())
        records = [event() for _ in range(50)]
        self.assertEqual(
            post_batch(self.client, self.device, self.token, records).json(),
            {"acknowledged_ids": [record["id"] for record in records]},
        )

    def test_media_type_malformed_json_and_size_limit(self):
        path = reverse("attendance-batch", args=[self.device])
        headers = {"HTTP_AUTHORIZATION": f"Bearer {self.token}", "secure": True}
        self.assert_api_error(self.client.post(path, "{}", content_type="text/plain", **headers), 415, "json_required")
        self.assert_api_error(
            self.client.post(path, "{", content_type="application/json", **headers), 400, "invalid_device_id"
        )
        payload = json.dumps({"device_id": str(self.device), "records": []}).encode()
        payload = payload.ljust(MAX_BODY_SIZE)
        response = self.client.post(path, payload, content_type="application/vnd.attendance+json", **headers)
        self.assertEqual(response.json(), {"acknowledged_ids": []})
        response = self.client.post(path, payload + b" ", content_type="application/json", **headers)
        self.assertEqual(response.status_code, 413)

    def test_replay_conflicts_and_partial_acknowledgment(self):
        original, second = event(), event()
        self.assertEqual(
            post_batch(self.client, self.device, self.token, [original]).json(),
            {"acknowledged_ids": [original["id"]]},
        )
        replay = {**original, "occurred_at": "2026-12-19T10:30:00.000000Z"}
        self.assertEqual(
            post_batch(self.client, self.device, self.token, [replay]).json(),
            {"acknowledged_ids": [original["id"]]},
        )
        for conflict in (
            {**original, "employee_id": str(uuid4())},
            {**original, "occurred_at": "2026-12-19T10:30:00.000001Z"},
        ):
            self.assertEqual(
                post_batch(self.client, self.device, self.token, [conflict, second]).json(),
                {"acknowledged_ids": [second["id"]]},
            )
        other = uuid4()
        self.assertEqual(post_batch(self.client, other, issue(other), [original]).json(), {"acknowledged_ids": []})
        saved = AttendanceRecord.objects.get(id=original["id"])
        self.assertEqual(str(saved.employee_id), original["employee_id"])
        self.assertEqual(saved.device_id, self.device)
        self.assertEqual(as_utc(saved.occurred_at).isoformat(), original["occurred_at"])
        self.assertEqual(AttendanceRecord.objects.count(), 2)

    def test_parallel_replay_is_committed_before_acknowledgment(self):
        record = event()
        barrier = Barrier(2)

        def send():
            close_old_connections()
            try:
                barrier.wait(timeout=5)
                response = post_batch(Client(), self.device, self.token, [record])
                persisted = AttendanceRecord.objects.filter(id=record["id"]).exists()
                return response.status_code, response.json(), persisted
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as workers:
            requests = [workers.submit(send) for _ in range(2)]
            results = [request.result() for request in requests]
        for result in results:
            self.assertEqual(result, (200, {"acknowledged_ids": [record["id"]]}, True))
        self.assertEqual(AttendanceRecord.objects.count(), 1)

    def test_commit_failure_rolls_back_batch(self):
        with patch.object(connection, "commit", side_effect=DatabaseError("commit failed")):
            with self.assertRaisesMessage(DatabaseError, "commit failed"):
                post_batch(self.client, self.device, self.token, [event(), event()])
        self.assertFalse(AttendanceRecord.objects.exists())


class ReportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.device = Device.objects.create(id=uuid4(), token_digest="0" * 64)
        cls.record = AttendanceRecord.objects.create(
            id=uuid4(), employee_id=uuid4(), device=cls.device,
            occurred_at=datetime(2026, 12, 19, 10, 30, tzinfo=timezone.utc),
        )
        users = get_user_model().objects
        cls.manager = users.create_user(username="attendance-staff", is_staff=True)
        cls.employee = users.create_user(username="attendance-employee")

    def setUp(self):
        self.dashboard = reverse("attendance:dashboard")
        self.detail = reverse("attendance:employee", args=[self.record.employee_id])
        self.rename = reverse("attendance:update_name", args=[self.record.employee_id])

    def test_permissions_use_existing_login_and_management_roles(self):
        for url in (self.dashboard, self.detail):
            self.assertRedirects(
                self.client.get(url, secure=True), f"{reverse('login')}?next={url}", fetch_redirect_response=False
            )
        self.client.force_login(self.employee)
        for url in (self.dashboard, self.detail):
            self.assertEqual(self.client.get(url, secure=True).status_code, 403)
        self.assertEqual(self.client.post(self.rename, {"name": "new"}, secure=True).status_code, 403)
        self.employee.profile.job_position = jobs.objects.create(name="Manager", short_name="MGR")
        self.employee.profile.save(update_fields=["job_position"])
        self.assertEqual(self.client.get(self.dashboard, secure=True).status_code, 403)

    def test_management_tools_lists_attendance_only_for_authorized_users(self):
        tools_url = reverse("management_tools")
        existing_tool = Tools.objects.create(title="ابزار موجود", slug="/existing-tool/", content="توضیحات ابزار")
        self.client.force_login(self.manager)
        response = self.client.get(tools_url, secure=True)
        self.assertContains(response, "مدیریت تردد")
        self.assertContains(response, f'href="{self.dashboard}"')
        self.assertNotContains(response, existing_tool.title)
        self.assertEqual(self.client.get(self.dashboard, secure=True).status_code, 200)

        manager_job = jobs.objects.create(name="Manager", short_name="MGR")
        for user in (self.manager, self.employee):
            user.profile.job_position = manager_job
            user.profile.save(update_fields=["job_position"])
        self.assertContains(self.client.get(tools_url, secure=True), existing_tool.title)

        self.client.force_login(self.employee)
        response = self.client.get(tools_url, secure=True)
        self.assertContains(response, existing_tool.title)
        self.assertNotContains(response, f'href="{self.dashboard}"')

    def test_alias_csrf_persists_escapes_searches_and_clears(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.manager)
        detail = client.get(self.detail, secure=True)
        self.assertContains(detail, "14:00:00")
        self.assertContains(detail, str(self.device.id))
        self.assertContains(detail, 'dir="rtl"')
        self.assertIn("no-store", detail.headers["Cache-Control"])
        self.assertEqual(client.post(self.rename, {"name": "علی"}, secure=True).status_code, 403)
        headers = {
            "HTTP_X_CSRFTOKEN": client.cookies["csrftoken"].value,
            "HTTP_REFERER": f"https://testserver{self.detail}",
            "secure": True,
        }
        response = client.post(self.rename, {"name": "  <b>علی</b>  "}, **headers)
        self.assertRedirects(response, self.detail, fetch_redirect_response=False)
        response = client.get(self.dashboard, {"q": "علی"}, secure=True)
        self.assertContains(response, "&lt;b&gt;علی&lt;/b&gt;")
        response = client.get(self.dashboard, {"q": str(self.record.employee_id).upper()}, secure=True)
        self.assertContains(response, "&lt;b&gt;علی&lt;/b&gt;")
        self.assertEqual(client.post(self.rename, {"name": "ا" * 81}, **headers).status_code, 400)
        self.assertEqual(client.post(self.rename, {"name": "نام تازه"}, **headers).status_code, 302)
        self.assertEqual(EmployeeName.objects.get().display_name, "نام تازه")
        self.assertEqual(client.post(self.rename, {"name": "نام تازه", "clear": "1"}, **headers).status_code, 302)
        self.assertFalse(EmployeeName.objects.exists())

    def test_dashboard_and_detail_paginate_and_count(self):
        timestamp = datetime(2026, 12, 20, 10, 30, tzinfo=timezone.utc)
        records = [
            AttendanceRecord(id=uuid4(), employee_id=employee_id, device=self.device, occurred_at=timestamp)
            for employee_id in [self.record.employee_id] * 25 + [uuid4() for _ in range(25)]
        ]
        AttendanceRecord.objects.bulk_create(records)
        self.client.force_login(self.manager)
        dashboard = self.client.get(self.dashboard, secure=True)
        self.assertEqual(dashboard.context["visits"], 51)
        self.assertEqual(dashboard.context["people"], 26)
        self.assertEqual(len(dashboard.context["page"]), 25)
        detail = self.client.get(self.detail, secure=True)
        self.assertEqual(len(detail.context["page"]), 25)
        self.assertNotContains(detail, "2026/12/19")
        self.assertContains(self.client.get(self.detail, {"page": 2}, secure=True), "2026/12/19")


class ImportTests(TransactionTestCase):
    def test_read_only_repeatable_import_preserves_tokens_and_reports_conflicts(self):
        device_id, record = uuid4(), event()
        token = "A" * 43
        with TemporaryDirectory() as directory:
            path = Path(directory) / "Flask attendance.sqlite3"
            with sqlite3.connect(path) as source:
                source.executescript(
                    "CREATE TABLE devices (id TEXT PRIMARY KEY, token_digest TEXT NOT NULL);"
                    "CREATE TABLE attendance (id TEXT PRIMARY KEY, device_id TEXT, employee_id TEXT, occurred_at TEXT);"
                    "CREATE TABLE employee_names (employee_id TEXT PRIMARY KEY, display_name TEXT NOT NULL);"
                )
                source.execute("INSERT INTO devices VALUES (?, ?)", (str(device_id), token_digest(token)))
                source.execute("INSERT INTO attendance VALUES (?, ?, ?, ?)", (
                    record["id"], str(device_id), record["employee_id"], record["occurred_at"],
                ))
                source.execute("INSERT INTO employee_names VALUES (?, ?)", (record["employee_id"], "نام قدیمی"))
            source.close()
            before = path.read_bytes()
            output, errors = StringIO(), StringIO()
            call_command("import_flask_attendance", str(path), stdout=output)
            self.assertIn("attendance: 1 added", output.getvalue())
            output = StringIO()
            call_command("import_flask_attendance", str(path), stdout=output)
            self.assertIn("attendance: 0 added, 1 unchanged, 0 conflicts", output.getvalue())
            self.assertEqual(
                post_batch(self.client, device_id, token, [record]).json(),
                {"acknowledged_ids": [record["id"]]},
            )
            Device.objects.filter(id=device_id).update(token_digest="0" * 64)
            EmployeeName.objects.update(display_name="نام تازه")
            AttendanceRecord.objects.update(employee_id=uuid4())
            call_command("import_flask_attendance", str(path), stdout=StringIO(), stderr=errors)
            for table in ("devices", "attendance", "employee_names"):
                self.assertIn(f"Conflict in {table}", errors.getvalue())
            self.assertEqual(EmployeeName.objects.get().display_name, "نام تازه")
            self.assertEqual(Device.objects.get().token_digest, "0" * 64)
            self.assertNotEqual(str(AttendanceRecord.objects.get().employee_id), record["employee_id"])
            self.assertEqual(path.read_bytes(), before)
