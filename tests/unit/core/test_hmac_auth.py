from __future__ import annotations

import pytest
from django.test import override_settings
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory
from rest_framework.views import APIView

from reejudge.core.errors.exceptions import InvalidHmacSignatureError
from reejudge.core.helpers.time_helper import utc_now
from reejudge.core.hmac_auth import (
    build_canonical_string,
    sign_worker_request,
    verify_worker_hmac,
)
from reejudge.core.permissions import IsAuthenticatedWorkerHMAC

_API_KEY = "worker-api-key-secret"
_HMAC_SECRET = "worker-hmac-signing-secret"
_CANONICAL_PATH = "/api/reejudge/v1/worker/problems/107/bundle/" + ("a" * 64) + "/"


def test_build_canonical_string_requires_trailing_slash() -> None:
    assert build_canonical_string("get", _CANONICAL_PATH, 1700000000) == (
        f"GET\n{_CANONICAL_PATH}\n1700000000"
    )

    with pytest.raises(InvalidHmacSignatureError):
        build_canonical_string("GET", _CANONICAL_PATH.rstrip("/"), 1700000000)


@pytest.mark.parametrize("skew", [-60, 0, 60])
def test_verify_worker_hmac_accepts_valid_signature_within_window(skew: int) -> None:
    now = 1700000100
    ts = now + skew
    sig = sign_worker_request("GET", _CANONICAL_PATH, ts, _HMAC_SECRET)

    verify_worker_hmac(
        auth_header=f"Bearer {_API_KEY}",
        timestamp_header=str(ts),
        signature_header=sig,
        method="GET",
        path=_CANONICAL_PATH,
        expected_api_key=_API_KEY,
        hmac_secret=_HMAC_SECRET,
        now_epoch_sec=now,
    )


@pytest.mark.parametrize("skew", [-61, 61])
def test_verify_worker_hmac_rejects_expired_or_future_timestamp(skew: int) -> None:
    now = 1700000100
    ts = now + skew
    sig = sign_worker_request("GET", _CANONICAL_PATH, ts, _HMAC_SECRET)

    with pytest.raises(InvalidHmacSignatureError):
        verify_worker_hmac(
            auth_header=f"Bearer {_API_KEY}",
            timestamp_header=str(ts),
            signature_header=sig,
            method="GET",
            path=_CANONICAL_PATH,
            expected_api_key=_API_KEY,
            hmac_secret=_HMAC_SECRET,
            now_epoch_sec=now,
        )


def test_verify_worker_hmac_rejects_bad_bearer_signature_path_and_timestamp() -> None:
    now = 1700000100
    sig = sign_worker_request("GET", _CANONICAL_PATH, now, _HMAC_SECRET)

    with pytest.raises(InvalidHmacSignatureError):
        verify_worker_hmac(
            auth_header="Bearer wrong-key",
            timestamp_header=str(now),
            signature_header=sig,
            method="GET",
            path=_CANONICAL_PATH,
            expected_api_key=_API_KEY,
            hmac_secret=_HMAC_SECRET,
            now_epoch_sec=now,
        )

    with pytest.raises(InvalidHmacSignatureError):
        verify_worker_hmac(
            auth_header=f"Bearer {_API_KEY}",
            timestamp_header=str(now),
            signature_header="0" * 64,
            method="GET",
            path=_CANONICAL_PATH,
            expected_api_key=_API_KEY,
            hmac_secret=_HMAC_SECRET,
            now_epoch_sec=now,
        )

    with pytest.raises(InvalidHmacSignatureError):
        verify_worker_hmac(
            auth_header=f"Bearer {_API_KEY}",
            timestamp_header="not-an-int",
            signature_header=sig,
            method="GET",
            path=_CANONICAL_PATH,
            expected_api_key=_API_KEY,
            hmac_secret=_HMAC_SECRET,
            now_epoch_sec=now,
        )

    with pytest.raises(InvalidHmacSignatureError):
        verify_worker_hmac(
            auth_header=f"Bearer {_API_KEY}",
            timestamp_header=str(now),
            signature_header=sig,
            method="GET",
            path=_CANONICAL_PATH.rstrip("/"),
            expected_api_key=_API_KEY,
            hmac_secret=_HMAC_SECRET,
            now_epoch_sec=now,
        )


@override_settings(
    REEJUDGE_WORKER_API_KEY=_API_KEY,
    REEJUDGE_WORKER_HMAC_SECRET=_HMAC_SECRET,
    REEJUDGE_HMAC_MAX_SKEW_SECONDS=60,
)
def test_worker_hmac_drf_permission_allows_valid_and_rejects_tampered() -> None:
    factory = APIRequestFactory()
    now = int(utc_now().timestamp())
    sig = sign_worker_request("GET", _CANONICAL_PATH, now, _HMAC_SECRET)

    django_req = factory.get(
        _CANONICAL_PATH,
        HTTP_AUTHORIZATION=f"Bearer {_API_KEY}",
        HTTP_X_REEJUDGE_TIMESTAMP=str(now),
        HTTP_X_REEJUDGE_SIGNATURE=sig,
    )
    perm = IsAuthenticatedWorkerHMAC()
    assert perm.has_permission(Request(django_req), APIView()) is True

    bad_req = factory.get(
        _CANONICAL_PATH,
        HTTP_AUTHORIZATION=f"Bearer {_API_KEY}",
        HTTP_X_REEJUDGE_TIMESTAMP=str(now),
        HTTP_X_REEJUDGE_SIGNATURE="deadbeef",
    )
    with pytest.raises(InvalidHmacSignatureError):
        perm.has_permission(Request(bad_req), APIView())
