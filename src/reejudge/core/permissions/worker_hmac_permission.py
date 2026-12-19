from __future__ import annotations

from django.conf import settings
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from reejudge.core.constants import DEFAULT_HMAC_MAX_SKEW_SECONDS
from reejudge.core.helpers.time_helper import utc_now
from reejudge.core.hmac_auth import verify_worker_hmac


class IsAuthenticatedWorkerHMAC(BasePermission):
    def has_permission(self, request: Request, view: APIView) -> bool:
        expected_api_key = str(getattr(settings, "REEJUDGE_WORKER_API_KEY", ""))
        hmac_secret = str(getattr(settings, "REEJUDGE_WORKER_HMAC_SECRET", ""))
        max_skew_seconds = int(
            getattr(settings, "REEJUDGE_HMAC_MAX_SKEW_SECONDS", DEFAULT_HMAC_MAX_SKEW_SECONDS)
        )

        verify_worker_hmac(
            auth_header=request.headers.get("Authorization", ""),
            timestamp_header=request.headers.get("X-Reejudge-Timestamp", ""),
            signature_header=request.headers.get("X-Reejudge-Signature", ""),
            method=request.method or "GET",
            path=request.path,
            expected_api_key=expected_api_key,
            hmac_secret=hmac_secret,
            now_epoch_sec=int(utc_now().timestamp()),
            max_skew_seconds=max_skew_seconds,
        )
        return True
