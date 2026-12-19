from __future__ import annotations

from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from reejudge.core.constants import API_V1_PREFIX

SCHEMA_URL_NAME = "reejudge-schema"
DOCS_URL_NAME = "reejudge-swagger-ui"

api_v1_patterns = [
    path("schema/", SpectacularAPIView.as_view(), name=SCHEMA_URL_NAME),
    path(
        "docs/",
        SpectacularSwaggerView.as_view(url_name=SCHEMA_URL_NAME),
        name=DOCS_URL_NAME,
    ),
    path("", include("reejudge.modules.problems.urls")),
    path("", include("reejudge.modules.bundles.urls")),
    path("", include("reejudge.modules.submissions.urls")),
    path("", include("reejudge.modules.contests.urls")),
]

urlpatterns = [
    path(API_V1_PREFIX, include(api_v1_patterns)),
]
