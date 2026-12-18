"""Root URL configuration for SpeakerScore."""
from django.contrib import admin
from django.urls import include, path, re_path

from api import views as api_views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("api.urls")),
    re_path(r"^api$", api_views.api_not_found),
]

# JSON error pages for anything outside the DRF views (e.g. unknown /api/ paths
# when DEBUG is off). The API views normalise their own errors.
handler404 = "api.views.handler404"
handler500 = "api.views.handler500"
