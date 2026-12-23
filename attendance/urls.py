from django.urls import path

from . import activation, personal, reports


app_name = "attendance"
urlpatterns = [
    path("", reports.dashboard, name="dashboard"),
    path("activate/", activation.activate, name="activate"),
    path("me/", personal.history, name="personal"),
    path("me/leave/", personal.leave_list, name="leave_list"),
    path("me/leave/new/", personal.leave_create, name="leave_create"),
    path("me/leave/inbox/", personal.inbox, name="leave_inbox"),
    path("me/leave/<uuid:leave_id>/", personal.leave_detail, name="leave_detail"),
    path("me/leave/<uuid:leave_id>/delete/", personal.leave_delete, name="leave_delete"),
    path("me/leave/<uuid:leave_id>/steps/<int:step_id>/", personal.leave_decide, name="leave_decide"),
    path("employees/<uuid:employee_id>/", reports.employee, name="employee"),
    path("employees/<uuid:employee_id>/invite/", activation.invite_employee, name="invite_employee"),
    path("employees/<uuid:employee_id>/name/", reports.update_name, name="update_name"),
]
