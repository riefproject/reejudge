from __future__ import annotations

from django.urls import path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

urlpatterns = [
    path("api/reejudge/v1/schema/", SpectacularAPIView.as_view(), name="reejudge-schema"),
    path(
        "api/reejudge/v1/docs/",
        SpectacularSwaggerView.as_view(url_name="reejudge-schema"),
        name="reejudge-swagger-ui",
    ),
]
