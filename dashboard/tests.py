from datetime import datetime, time, timedelta
from decimal import Decimal
from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from StoneFlow.models import PreInvoice, PreInvoiceItem, coops
from DataAnalysis.models import Invoice, InvoiceItem
from users.models import Buyer, BuyerActivity, raw_material

from .overview import overview_context
from .sales import sales_context, summarize_sales
from .sales_views import sales_ranking_view
from .views import mian_dashboard


@override_settings(USE_TZ=False)
class DashboardOverviewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.user, cls.other = user_model.objects.bulk_create([
            user_model(username='dashboard-owner'),
            user_model(username='dashboard-other'),
        ])
        today = datetime.now(timezone.get_current_timezone()).date()
        cls.start = datetime.combine(today - timedelta(days=6), time.min)
        buyer = Buyer.objects.create(first_name='Dashboard buyer', created_date=cls.start)
        item = coops.objects.create(user=cls.user, material=raw_material.objects.create(name='Stone'), quantity=1)
        cls.sold = PreInvoice.objects.create(created_by=cls.user, customer=buyer, is_sell=True)
        cls.open_invoice = PreInvoice.objects.create(created_by=cls.other, customer=buyer)
        old = PreInvoice.objects.create(created_by=cls.user, customer=buyer, is_sell=True)
        future = PreInvoice.objects.create(created_by=cls.user, customer=buyer)
        PreInvoice.objects.filter(pk=cls.sold.pk).update(created_at=cls.start)
        PreInvoice.objects.filter(pk=cls.open_invoice.pk).update(created_at=cls.start + timedelta(days=6))
        PreInvoice.objects.filter(pk=old.pk).update(created_at=cls.start - timedelta(seconds=1))
        PreInvoice.objects.filter(pk=future.pk).update(created_at=cls.start + timedelta(days=7))
        PreInvoiceItem.objects.bulk_create([
            PreInvoiceItem(pre_invoice=cls.sold, coop=item, unit_price=100, discount=10),
            PreInvoiceItem(pre_invoice=cls.sold, coop=item, unit_price=80, discount=0),
            PreInvoiceItem(pre_invoice=cls.open_invoice, coop=item, unit_price=900, discount=0),
        ])
        activity = BuyerActivity.objects.create(buyer=buyer, activity_type='call', title='Call')
        BuyerActivity.objects.filter(pk=activity.pk).update(timestamp=cls.start)

    def test_summary_is_bounded_and_counts_invoices_once(self):
        with self.assertNumQueries(5):
            context = overview_context('7', self.user.pk)
        self.assertEqual(context['total_invoices'], 2)
        self.assertEqual(context['sold_invoices'], 1)
        self.assertEqual(context['conversion_rate'], 50)
        self.assertEqual(context['converted_value'], Decimal(170))
        self.assertEqual(context['new_buyers'], 1)
        self.assertEqual(context['activity_total'], 1)
        self.assertEqual([bucket['total'] for bucket in context['trend']], [1, 0, 0, 0, 0, 0, 1])
        self.assertEqual(overview_context('invalid', self.user.pk)['selected_period'], 30)

    def test_overview_renders_and_links_only_to_accessible_invoice(self):
        request = RequestFactory().get(reverse('mian_dashboard'), {'days': '7'})
        request.user = self.user
        response = mian_dashboard(request)
        self.assertContains(response, reverse('preinvoice_detaaaail', args=[self.sold.pk]))
        self.assertNotContains(response, reverse('preinvoice_detaaaail', args=[self.open_invoice.pk]))
        self.assertContains(response, 'dashboard/overview.css')
        self.assertNotContains(response, 'cdn.jsdelivr.net')


@override_settings(USE_TZ=False)
class InvoiceSalesTests(TestCase):
    def test_customer_groups_amounts_and_latest_available_period(self):
        day = datetime(2026, 7, 5, 12)
        first, second, single, unknown, old = Invoice.objects.bulk_create([
            Invoice(invoice_number=1, name='Old name', phone='09123456789', created_at=day - timedelta(days=1), total_price=100),
            Invoice(invoice_number=2, name='Updated name', phone='+98۹۱۲۳۴۵۶۷۸۹', created_at=day, total_price=300, discount=30),
            Invoice(invoice_number=3, name='Single', phone='09351234567', created_at=day, total_price=50),
            Invoice(invoice_number=4, name='Walk-in', phone='', created_at=day, total_price=75),
            Invoice(invoice_number=5, name='Single', phone='09351234567', created_at=day - timedelta(days=40), total_price=25),
        ])
        InvoiceItem.objects.bulk_create([
            InvoiceItem(invoice=first, food_name='Pizza', price=10, quantity=2, total=20),
            InvoiceItem(invoice=first, food_name='Pizza', price=10, quantity=1, total=10),
            InvoiceItem(invoice=second, food_name='Pizza', price=10, quantity=3, total=30),
        ])
        summary = summarize_sales('7')
        self.assertEqual(summary['end'], day)
        self.assertEqual((summary['order_count'], summary['amount'], summary['unknown_count']), (4, 525, 1))
        self.assertEqual(summary['net_amount'], 495)
        self.assertEqual((summary['customer_count'], summary['single_count'], summary['repeat_count']), (2, 1, 1))
        self.assertEqual(summary['top_amount'][0]['name'], 'Updated name')
        self.assertEqual(summary['top_amount'][0]['net_amount'], 370)
        self.assertEqual(summary['top_orders'][0]['orders'], 2)
        self.assertEqual(summary['low_amount'][0]['amount'], 50)
        self.assertEqual(summary['single_buyers'][0]['name'], 'Single')
        self.assertEqual(summary['products'][0], {'food_name': 'Pizza', 'units': 6, 'orders': 2})
        self.assertEqual(summarize_sales('all')['single_count'], 0)

    def test_ranking_pages_and_workbook_use_the_same_complete_data(self):
        key = 'dashboard:sales:v2:7'
        cache.delete(key)
        self.addCleanup(cache.delete, key)
        staff, member = get_user_model().objects.bulk_create([
            get_user_model()(username='ranking-staff', is_staff=True),
            get_user_model()(username='ranking-member'),
        ])
        Invoice.objects.bulk_create([
            Invoice(
                invoice_number=number, name=f'=Customer {number}', phone=f'09123456{number:03}',
                created_at=datetime(2026, 7, 5, 12), total_price=100,
            )
            for number in range(103)
        ])
        self.assertEqual(len(sales_context('7')['customer_reports'][3]['rows']), 8)
        url = reverse('dashboard_sales_ranking', args=['single-buyers'])
        request = RequestFactory().get(url, {'sales_period': '7', 'page': '2'})
        request.user = member
        with self.assertRaises(PermissionDenied):
            sales_ranking_view(request, 'single-buyers')
        request.user = staff
        with self.assertNumQueries(0):
            summary = sales_context('7')
        self.assertEqual(summary['single_count'], 103)
        page = sales_ranking_view(request, 'single-buyers')
        self.assertContains(page, '09123456000')
        self.assertNotContains(page, '09123456100')

        request = RequestFactory().get(url, {'sales_period': '7', 'page': '2', 'download': 'xlsx'})
        request.user = staff
        download = sales_ranking_view(request, 'single-buyers')
        workbook = load_workbook(BytesIO(b''.join(download.streaming_content)), read_only=True)
        try:
            rows = list(workbook.worksheets[0].iter_rows())
            self.assertEqual(len(rows), 104)
            self.assertEqual(rows[1][1].data_type, 's')
            self.assertEqual(rows[1][2].value, '09123456102')
            self.assertEqual(sum(row[3].value for row in rows[1:]), 103)
            self.assertEqual(sum(row[4].value for row in rows[1:]), 10300)
        finally:
            workbook.close()
            download.close()
