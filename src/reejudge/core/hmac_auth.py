from __future__ import annotations

import hashlib
import hmac

from reejudge.core.constants import DEFAULT_HMAC_MAX_SKEW_SECONDS
from reejudge.core.errors.exceptions import InvalidHmacSignatureError

_BEARER_PREFIX = "Bearer "


def build_canonical_string(method: str, path: str, timestamp: int) -> str:
    if not path.endswith("/"):
        raise InvalidHmacSignatureError(
            "Canonical worker request path must include a trailing slash.",
            details={"path": path},
        )
    return f"{method.upper()}\n{path}\n{timestamp}"


def sign_worker_request(
    method: str,
    path: str,
    timestamp: int,
    hmac_secret: str,
) -> str:
    canonical = build_canonical_string(method, path, timestamp)
    return hmac.new(
        hmac_secret.encode("utf-8"),
        canonical.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def verify_worker_hmac(
    *,
    auth_header: str,
    timestamp_header: str,
    signature_header: str,
    method: str,
    path: str,
    expected_api_key: str,
    hmac_secret: str,
    now_epoch_sec: int,
    max_skew_seconds: int = DEFAULT_HMAC_MAX_SKEW_SECONDS,
) -> None:
    if not expected_api_key or not hmac_secret:
        raise InvalidHmacSignatureError("Worker authentication secrets are not configured.")

    if not auth_header.startswith(_BEARER_PREFIX):
        raise InvalidHmacSignatureError("Missing or malformed Bearer authorization header.")

    provided_key = auth_header[len(_BEARER_PREFIX) :]
    if not hmac.compare_digest(provided_key, expected_api_key):
        raise InvalidHmacSignatureError("Invalid worker API key.")

    raw_ts = timestamp_header.strip()
    try:
        timestamp = int(raw_ts)
    except ValueError as exc:
        raise InvalidHmacSignatureError("Invalid worker timestamp header.") from exc

    if abs(now_epoch_sec - timestamp) > max_skew_seconds:
        raise InvalidHmacSignatureError(
            "Worker request timestamp is outside the allowed replay window.",
            details={"max_skew_seconds": max_skew_seconds},
        )

    expected_signature = sign_worker_request(method, path, timestamp, hmac_secret)
    provided_signature = signature_header.strip().lower()
    if not provided_signature or not hmac.compare_digest(provided_signature, expected_signature):
        raise InvalidHmacSignatureError("Invalid worker HMAC signature.")
