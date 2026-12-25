from django.conf import settings
from django.conf.urls.static import static
from django.urls import path

from dashboard.customer_views import campaign_phones, customers
from dashboard.views import dashboard_employ_activity, mian_dashboard, preinvoice_ration_sell_user_report, preinvoice_user_report
from dashboard.sales_views import sales_ranking_view



urlpatterns = [


    path('', mian_dashboard, name='mian_dashboard'),
    path('customers/', customers, name='dashboard_customers'),
    path('customers/campaigns/<uuid:batch_id>/mobiles/', campaign_phones, name='dashboard_campaign_phones'),
    path('sales/<slug:slug>/', sales_ranking_view, name='dashboard_sales_ranking'),
    path('dashboard_employ_activity/', dashboard_employ_activity, name='dashboard_employ_activity'),
    path('dashboard_preinvoice/', preinvoice_user_report, name='preinvoice_user_report'),
    path('dashboard_ratio_sell_preinvoice/', preinvoice_ration_sell_user_report, name='preinvoice_ration_sell_user_report'),




]+ static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
