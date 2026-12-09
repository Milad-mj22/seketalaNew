import json
from datetime import datetime
from io import BytesIO
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404
from django.test import RequestFactory, TestCase
from django.urls import resolve, reverse
from openpyxl import Workbook
from requests.exceptions import ReadTimeout

from users.models import Profile, jobs

from .models import BulkSMS, BulkSMSRecipient, SMS_Service


class BulkSMSFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.owner, cls.other = user_model.objects.bulk_create([
            user_model(username='bulk-sms-owner'),
            user_model(username='bulk-sms-other'),
        ])
        manager = jobs.objects.create(name='Manager', short_name='BST')
        Profile.objects.bulk_create([
            Profile(user=cls.owner, job_position=manager),
            Profile(user=cls.other, job_position=manager),
        ])
        cls.service = SMS_Service.objects.create(sms_panel='SMS.IR', api_key='test-key', line_number='3000000')

    def request(self, method, url, data=None, user=None, headers=None):
        request = getattr(RequestFactory(), method)(url, data or {}, headers=headers)
        request.user = user or self.owner
        route = resolve(request.path)
        return route.func(request, **route.kwargs)

    def upload(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.append(['شماره همراه', 'نام'])
        sheet.append(['۰۹۱۲۳۴۵۶۷۸۹', 'First'])
        sheet.append(['+989123456789', 'Duplicate'])
        sheet.append(['02188765432', 'Landline'])
        for index in range(100):
            sheet.append([9120000000 + index, f'Contact {index}'])
        file = BytesIO()
        workbook.save(file)
        upload = SimpleUploadedFile('contacts.xlsx', file.getvalue())
        response = self.request('post', reverse('bulk_sms'), {'workbook': upload})
        self.assertEqual(response.status_code, 302)
        return BulkSMS.objects.get(owner=self.owner)

    @patch('otp_manager.service.requests.post')
    def test_preview_confirmation_batches_and_recipient_audit(self, post):
        batch = self.upload()
        BulkSMS.objects.filter(pk=batch.pk).update(created_at=datetime(2024, 3, 20, 10, 30))
        history = self.request('get', reverse('bulk_sms'))
        self.assertContains(history, '1403/01/01 10:30')
        detail = reverse('bulk_sms_detail', args=[batch.pk])
        process = reverse('bulk_sms_process', args=[batch.pk])
        self.assertContains(self.request('get', detail), 'First')
        self.assertContains(self.request('get', f'{detail}?rows=invalid'), 'Duplicate')
        self.assertContains(self.request('get', f'{detail}?step=compose'), 'id_message')
        with self.assertRaises(Http404):
            self.request('get', detail, user=self.other)
        with self.assertRaises(Http404):
            self.request('post', process)
        post.assert_not_called()

        confirmation = self.request('post', detail, {'service': self.service.pk, 'message': 'Sample SMS'})
        self.assertEqual(confirmation.url, f'{detail}?run=1')
        batch.refresh_from_db()
        self.assertEqual(batch.message, 'Sample SMS')
        self.assertContains(self.request('get', f'{detail}?run=1'), 'data-auto="yes"')
        accepted = Mock(status_code=200)
        accepted.json.return_value = {
            'status': 1,
            'data': {'packId': 'test-pack', 'messageIds': [1000, 0, None] + [1001] * 97},
        }
        post.side_effect = [accepted, ReadTimeout()]
        headers = {'Accept': 'application/json'}
        for remaining in (1, 0, 0):
            response = self.request('post', process, headers=headers)
            self.assertEqual(json.loads(response.content), {'remaining': remaining})
        self.assertEqual([len(call.kwargs['json']['mobiles']) for call in post.call_args_list], [100, 1])
        self.assertEqual(post.call_args_list[0].kwargs['json']['mobiles'][0], '09123456789')
        self.assertEqual(post.call_args_list[0].kwargs['json']['messageText'], batch.message)

        statuses = dict(batch.recipients.values_list('row_number', 'status'))
        status = BulkSMSRecipient.Status
        self.assertEqual([statuses[number] for number in (2, 3, 4, 5, 6, 104)], [
            status.ACCEPTED, status.INVALID, status.INVALID, status.BLOCKED, status.REJECTED, status.UNKNOWN,
        ])
        self.assertEqual(batch.recipients.get(row_number=2).provider_id, 1000)
        self.assertEqual(batch.recipients.get(row_number=2).pack_id, 'test-pack')
        self.assertContains(self.request('get', detail), 'Sample SMS')
