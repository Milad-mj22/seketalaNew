from datetime import date, datetime, timezone
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.forms import modelform_factory
from django.test import Client, TestCase
from django.urls import reverse

from users.models import EntryExitLog, Location

from .models import (
    AttendanceAccount, AttendanceRecord, Device, LeaveQuota, LeaveRequest, LeaveRole, LeaveStep,
    LeaveType, LeaveWorkflow, LeaveWorkflowAssignment,
)


class PersonalAttendanceTests(TestCase):
    def test_device_and_site_history_are_limited_to_the_signed_in_account(self):
        users = get_user_model().objects
        employee = users.create_user(username="employee")
        other = users.create_user(username="other")
        url = reverse("attendance:personal")
        self.assertEqual(self.client.get(url, secure=True).status_code, 302)
        self.client.force_login(employee)

        own_device = Device.objects.create(id=uuid4(), token_digest="unused")
        other_device = Device.objects.create(id=uuid4(), token_digest="unused")
        account = AttendanceAccount.objects.create(user=employee, employee_id=uuid4())
        timestamp = datetime(2026, 12, 22, 10, 30, tzinfo=timezone.utc)
        for device, employee_id in [(own_device, account.employee_id), (other_device, uuid4())]:
            AttendanceRecord.objects.create(id=uuid4(), device=device, employee_id=employee_id, occurred_at=timestamp)

        site = Location.objects.create(name="دفتر", latitude=0, longitude=0, radius_meters=1)
        other_site = Location.objects.create(name="کارگاه", latitude=0, longitude=0, radius_meters=1)
        EntryExitLog.objects.create(user=employee, location=site)
        EntryExitLog.objects.create(user=other, location=other_site)

        response = self.client.get(url, {"employee_id": str(other_device.id)}, secure=True)
        self.assertContains(response, str(own_device.pk))
        self.assertContains(response, "1405/10/01")
        self.assertContains(response, "14:00:00")
        self.assertNotContains(response, str(other_device.pk))
        self.assertIn("no-store", response.headers["Cache-Control"])

        response = self.client.get(url, {"source": "site", "user": other.pk}, secure=True)
        self.assertContains(response, site.name)
        self.assertNotContains(response, other_site.name)
        AttendanceAccount.objects.all().delete()
        response = self.client.get(url, {"source": "device"}, secure=True)
        self.assertContains(response, "مدیر سامانه باید شناسه")
        self.assertNotContains(response, str(own_device.pk))


class LeaveRequestTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user(username="employee")
        cls.first = users.create_user(username="first-approver")
        cls.second = users.create_user(username="second-approver")
        cls.observer = users.create_user(username="observer")
        cls.final = users.create_user(username="final-approver")
        cls.outsider = users.create_user(username="outsider")
        cls.workflow = LeaveWorkflow.objects.create(leave_type=LeaveType.ANNUAL)
        for user, layer, role in (
            (cls.first, 1, LeaveRole.APPROVER),
            (cls.second, 1, LeaveRole.APPROVER),
            (cls.observer, 2, LeaveRole.OBSERVER),
            (cls.final, 3, LeaveRole.APPROVER),
        ):
            LeaveWorkflowAssignment.objects.create(workflow=cls.workflow, assignee=user, layer=layer, role=role)

    def setUp(self):
        self.create = reverse("attendance:leave_create")
        self.inbox = reverse("attendance:leave_inbox")
        self.client.force_login(self.owner)
        start = self.client.get(self.create, secure=True)
        self.assertContains(start, "نوع مرخصی")
        self.data = {
            "submission_id": start.context["form"]["submission_id"].value(),
            "leave_type": LeaveType.ANNUAL, "start_date": "۱۴۰۵/۱۰/۰۱", "days": "۳",
            "description": "متن درخواست <b>نمونه</b>",
        }

    def submit(self):
        review = self.client.post(self.create, {**self.data, "action": "preview"}, secure=True)
        self.assertContains(review, "1405/10/03")
        self.assertContains(review, "&lt;b&gt;نمونه&lt;/b&gt;")
        self.assertContains(review, 'name="start_date" value="2026-12-22"')
        self.assertContains(review, "انصراف")
        self.assertFalse(LeaveRequest.objects.exists())

        posted = {**self.data, "action": "confirm"}
        response = self.client.post(self.create, posted, secure=True)
        leave = LeaveRequest.objects.get()
        detail = reverse("attendance:leave_detail", args=[leave.pk])
        self.assertRedirects(response, detail)
        self.assertRedirects(self.client.post(self.create, posted, secure=True), detail)
        self.assertEqual(LeaveRequest.objects.count(), 1)
        self.assertEqual(leave.start_date, date(2026, 12, 22))
        self.assertEqual(leave.end_date, date(2026, 12, 24))
        return leave, detail

    def decide(self, user, leave, decision, status_code=302):
        self.client.force_login(user)
        step = leave.steps.get(assignee=user)
        endpoint = reverse("attendance:leave_decide", args=[leave.pk, step.pk])
        response = self.client.post(endpoint, {"decision": decision}, secure=True)
        self.assertEqual(response.status_code, status_code)

    def test_parallel_approvals_observer_delivery_and_snapshot(self):
        leave, detail = self.submit()
        self.assertContains(self.client.get(detail, secure=True), "مسیر مرخصی")
        self.assertContains(self.client.get(reverse("attendance:leave_list"), secure=True), detail)
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(detail, secure=True).status_code, 404)
        self.assertNotContains(self.client.get(reverse("attendance:leave_list"), secure=True), detail)
        self.decide(self.final, leave, "approved", 404)

        self.workflow.assignments.all().delete()
        self.decide(self.first, leave, "approved")
        self.decide(self.first, leave, "rejected")
        self.assertEqual(leave.steps.get(assignee=self.first).status, LeaveStep.Status.APPROVED)
        self.assertEqual(leave.steps.get(assignee=self.observer).status, LeaveStep.Status.QUEUED)

        self.decide(self.second, leave, "approved")
        self.assertEqual(leave.steps.get(assignee=self.observer).status, LeaveStep.Status.DELIVERED)
        self.assertEqual(leave.steps.get(assignee=self.final).status, LeaveStep.Status.PENDING)
        self.decide(self.observer, leave, "approved", 404)
        self.assertContains(self.client.get(self.inbox, secure=True), detail)
        self.assertNotContains(self.client.get(detail, secure=True), "تأیید درخواست")

        self.decide(self.final, leave, "approved")
        leave.refresh_from_db()
        self.assertEqual(leave.status, LeaveRequest.Status.APPROVED)
        self.client.force_login(self.owner)
        endpoint = reverse("attendance:leave_delete", args=[leave.pk])
        self.assertNotContains(self.client.get(detail, secure=True), endpoint)
        self.assertRedirects(self.client.post(endpoint, secure=True), detail)
        leave.refresh_from_db()
        self.assertEqual(leave.status, LeaveRequest.Status.APPROVED)

    def test_owner_can_delete_pending_leave_after_partial_approval(self):
        leave, detail = self.submit()
        endpoint = reverse("attendance:leave_delete", args=[leave.pk])
        leave_list = reverse("attendance:leave_list")
        self.assertContains(self.client.get(detail, secure=True), endpoint)

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        self.assertEqual(client.get(endpoint, secure=True).status_code, 405)
        self.assertEqual(client.post(endpoint, secure=True).status_code, 403)

        self.client.force_login(self.first)
        self.assertNotContains(self.client.get(detail, secure=True), endpoint)
        self.assertEqual(self.client.post(endpoint, secure=True).status_code, 404)
        self.decide(self.first, leave, "approved")

        self.client.force_login(self.owner)
        self.assertRedirects(self.client.post(endpoint, secure=True), leave_list)
        self.assertNotContains(self.client.get(leave_list, secure=True), detail)
        self.assertFalse(LeaveRequest.objects.filter(pk=leave.pk).exists())
        self.assertFalse(LeaveStep.objects.filter(leave_id=leave.pk).exists())

        self.client.force_login(self.second)
        self.assertNotContains(self.client.get(self.inbox, secure=True), detail)

    def test_reject_stops_remaining_steps_and_actions_require_csrf(self):
        self.data["start_date"] = "2026-12-22"
        leave, detail = self.submit()
        step = leave.steps.get(assignee=self.first)
        endpoint = reverse("attendance:leave_decide", args=[leave.pk, step.pk])
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.first)
        self.assertEqual(client.get(endpoint, secure=True).status_code, 405)
        self.assertEqual(client.post(endpoint, {"decision": "rejected"}, secure=True).status_code, 403)

        self.decide(self.first, leave, "rejected")
        leave.refresh_from_db()
        self.assertEqual(leave.status, LeaveRequest.Status.REJECTED)
        self.assertTrue(all(step.status == LeaveStep.Status.SKIPPED for step in leave.steps.exclude(pk=step.pk)))
        self.client.force_login(self.owner)
        endpoint = reverse("attendance:leave_delete", args=[leave.pk])
        self.assertNotContains(self.client.get(detail, secure=True), endpoint)
        self.assertRedirects(self.client.post(endpoint, secure=True), detail)
        leave.refresh_from_db()
        self.assertEqual(leave.status, LeaveRequest.Status.REJECTED)
        self.client.force_login(self.observer)
        self.assertEqual(self.client.get(detail, secure=True).status_code, 404)

    def test_invalid_date_and_unconfigured_leave_type_cannot_create_a_request(self):
        invalid = self.client.post(self.create, {
            **self.data, "start_date": "۱۴۰۵/۰۷/۳۱", "days": "۰", "action": "confirm",
        }, secure=True)
        self.assertIn("start_date", invalid.context["form"].errors)
        self.assertIn("days", invalid.context["form"].errors)
        unavailable = self.client.post(self.create, {
            **self.data, "leave_type": LeaveType.SICK, "action": "confirm",
        }, secure=True)
        self.assertIn("leave_type", unavailable.context["form"].errors)
        self.assertFalse(LeaveRequest.objects.exists())

    def test_quota_form_accepts_default_and_personal_limits(self):
        quota_form = modelform_factory(LeaveQuota, fields=("user", "monthly_days", "yearly_days"))
        default = quota_form({"monthly_days": 2, "yearly_days": 20})
        self.assertTrue(default.is_valid(), default.errors)
        default.save()
        duplicate = quota_form({"monthly_days": 3})
        self.assertFalse(duplicate.is_valid())
        self.assertIn("سهمیهٔ پیش‌فرض قبلاً تعریف شده است.", duplicate.non_field_errors()[0])

        personal = quota_form({"user": self.owner.pk, "monthly_days": 0})
        self.assertTrue(personal.is_valid(), personal.errors)
        quota = personal.save()
        self.assertEqual(quota.monthly_days, 0)
        self.assertIsNone(quota.yearly_days)

    def test_personal_monthly_quota_overrides_default_and_inherits_yearly_quota(self):
        LeaveQuota.objects.create(monthly_days=1, yearly_days=3)
        for action in ("preview", "confirm"):
            result = self.client.post(self.create, {**self.data, "action": action}, secure=True)
            self.assertFormError(result.context["form"], "days", [
                "سهمیهٔ ماهانه شما در 1405/10 برای این درخواست کافی نیست. ماندهٔ این دوره 1 روز است.",
            ])
        self.assertFalse(LeaveRequest.objects.exists())
        self.assertFalse(LeaveStep.objects.exists())

        personal_quota = LeaveQuota.objects.create(user=self.owner, monthly_days=3)
        self.submit()
        sick_workflow = LeaveWorkflow.objects.create(leave_type=LeaveType.SICK)
        LeaveWorkflowAssignment.objects.create(
            workflow=sick_workflow, layer=1, assignee=self.first, role=LeaveRole.APPROVER,
        )
        next_month = {
            **self.data, "submission_id": uuid4(), "start_date": "1405/11/01", "days": 1,
            "leave_type": LeaveType.SICK,
        }
        result = self.client.post(self.create, {**next_month, "action": "confirm"}, secure=True)
        self.assertContains(result, "سهمیهٔ سالانه شما در 1405")
        self.assertEqual(LeaveRequest.objects.count(), 1)

        personal_quota.monthly_days = 0
        personal_quota.save(update_fields=["monthly_days"])
        result = self.client.post(self.create, {**next_month, "action": "confirm"}, secure=True)
        self.assertContains(result, "سهمیهٔ ماهانه شما در 1405/11")

    def test_quota_splits_leave_across_jalali_months_and_years(self):
        LeaveQuota.objects.create(monthly_days=1, yearly_days=1)
        across_new_year = {**self.data, "start_date": "1405/12/29", "days": 2, "action": "confirm"}
        response = self.client.post(self.create, across_new_year, secure=True)
        leave = LeaveRequest.objects.get()
        self.assertRedirects(response, reverse("attendance:leave_detail", args=[leave.pk]))
        for approver in (self.first, self.second, self.final):
            self.decide(approver, leave, "approved")

        self.client.force_login(self.owner)
        for start_date, year in (("1405/11/01", 1405), ("1406/02/01", 1406)):
            result = self.client.post(self.create, {
                **self.data, "submission_id": uuid4(), "start_date": start_date, "days": 1, "action": "confirm",
            }, secure=True)
            self.assertContains(result, f"سهمیهٔ سالانه شما در {year}")

    def test_quota_is_rechecked_after_preview_and_released_after_reject_or_delete(self):
        LeaveQuota.objects.create(monthly_days=3)
        preview = self.client.post(self.create, {**self.data, "action": "preview"}, secure=True)
        self.assertIsNotNone(preview.context["preview"])
        other_request = {
            **self.data, "submission_id": uuid4(), "start_date": "1405/10/15", "action": "confirm",
        }
        self.assertEqual(self.client.post(self.create, other_request, secure=True).status_code, 302)
        competing = LeaveRequest.objects.get()
        confirmation = {**self.data, "action": "confirm"}
        response = self.client.post(self.create, confirmation, secure=True)
        self.assertContains(response, "ماندهٔ این دوره 0 روز است.")

        self.decide(self.first, competing, "rejected")
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(self.create, confirmation, secure=True).status_code, 302)
        endpoint = reverse("attendance:leave_delete", args=[self.data["submission_id"]])
        self.assertEqual(self.client.post(endpoint, secure=True).status_code, 302)
        replacement = {**other_request, "submission_id": uuid4()}
        self.assertEqual(self.client.post(self.create, replacement, secure=True).status_code, 302)
