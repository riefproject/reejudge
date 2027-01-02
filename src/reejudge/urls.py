from __future__ import annotations

from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from reejudge.core.constants import API_V1_PREFIX
from reejudge.core.controllers import CourseAccessController, HostCapabilitiesController

app_name = "reejudge"

SCHEMA_URL_NAME = "reejudge-schema"
DOCS_URL_NAME = "reejudge-swagger-ui"

REEJUDGE_SPECTACULAR_SETTINGS: dict[str, object] = {
    "TITLE": "Reejudge Online Judge API",
    "DESCRIPTION": "External Online Judge plugin REST API for Open edX (release/ulmo.2).",
    "VERSION": "1.0.0",
    "COMPONENT_SPLIT_REQUEST": True,
    "ENUM_NAME_OVERRIDES": {
        "ScoringStyleEnum": "reejudge.core.enums.ScoringStyle",
    },
}

api_v1_patterns = [
    path(
        "schema/",
        SpectacularAPIView.as_view(
            urlconf="reejudge.urls",
            custom_settings=REEJUDGE_SPECTACULAR_SETTINGS,
        ),
        name=SCHEMA_URL_NAME,
    ),
    path(
        "docs/",
        SpectacularSwaggerView.as_view(url_name=f"{app_name}:{SCHEMA_URL_NAME}"),
        name=DOCS_URL_NAME,
    ),
    path(
        "host/capabilities/",
        HostCapabilitiesController.as_view(),
        name="reejudge-host-capabilities",
    ),
    path(
        "courses/<str:course_id>/access/",
        CourseAccessController.as_view(),
        name="reejudge-course-access",
    ),
    path("", include("reejudge.modules.problems.urls")),
    path("", include("reejudge.modules.bundles.urls")),
    path("", include("reejudge.modules.submissions.urls")),
    path("", include("reejudge.modules.contests.urls")),
]

urlpatterns = [
    path(API_V1_PREFIX, include(api_v1_patterns)),
]
