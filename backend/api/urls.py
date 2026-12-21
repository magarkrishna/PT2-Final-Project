
from django.urls import re_path

from . import views

urlpatterns = [
    re_path(r"^health/?$", views.HealthView.as_view(), name="health"),
    re_path(r"^auth/register/?$", views.RegisterView.as_view(), name="register"),
    re_path(r"^auth/login/?$", views.LoginView.as_view(), name="login"),
    re_path(r"^sessions/?$", views.SessionListCreateView.as_view(), name="session-list"),

    # Retrieve the original uploaded recording.
    re_path(
        r"^sessions/(?P<pk>[0-9]+)/media/?$",
        views.SessionMediaView.as_view(),
        name="session-media",
    ),

    re_path(
        r"^sessions/(?P<pk>[0-9]+)/?$",
        views.SessionDetailView.as_view(),
        name="session-detail",
    ),
    re_path(
        r"^dashboard/stats/?$",
        views.DashboardStatsView.as_view(),
        name="dashboard-stats",
    ),

    # Anything else under /api/ is a JSON 404, even with DEBUG on.
    re_path(r"^.*$", views.api_not_found, name="api-not-found"),
]
