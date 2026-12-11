from django.urls import path

from .event_leads import EventLeadAssignment, EventLeadList
from .views import DashboardView, UserActivityView

urlpatterns = [
    path("dashboard/", DashboardView.as_view(), name="admin_dashboard"),
    path("user-activity/", UserActivityView.as_view(), name="admin_user_activity"),
    path("events/<int:event_id>/leads/", EventLeadList.as_view(), name="admin_event_leads"),
    path(
        "events/<int:event_id>/leads/<uuid:lead_id>/assignment/",
        EventLeadAssignment.as_view(),
        name="admin_event_lead_assignment",
    ),
]
