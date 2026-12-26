from __future__ import annotations

import html
import importlib.resources
import json
import math
from typing import Any

from django.conf import settings
from web_fragments.fragment import Fragment
from webob import Response
from xblock.completable import CompletableXBlockMixin
from xblock.core import XBlock
from xblock.exceptions import JsonHandlerError
from xblock.fields import Boolean, Float, Scope, String
from xblock.scorable import ScorableXBlockMixin, Score
from xblock.utils.studio_editable import StudioEditableXBlockMixin

from reejudge.core.constants import API_V1_PREFIX
from reejudge.core.errors.exception_handler import build_error_payload
from reejudge.core.errors.exceptions import (
    InvalidPayloadError,
    PermissionDeniedError,
    ReejudgeError,
)
from reejudge.edx_bridge.problem_directory_store import OpenEdxProblemDirectoryStore
from reejudge.edx_bridge.subsection_sync_store import OpenEdxSubsectionSyncStore
from reejudge.edx_bridge.xblock.fields import SafeScoreField
from reejudge.modules.contests.repositories.contest_repository import ContestRepository
from reejudge.modules.problems.services.problem_config_service import ProblemConfigService
from reejudge.modules.submissions.dtos.submission_dto import SubmitCodeInputDTO
from reejudge.modules.submissions.services.submission_service import SubmissionService


def _load_package_text(relative_path: str) -> str:
    return (
        importlib.resources.files("reejudge.edx_bridge.xblock")
        .joinpath(relative_path)
        .read_text(encoding="utf-8")
    )


@XBlock.wants("i18n", "user")
class ReejudgeXBlock(
    ScorableXBlockMixin,
    CompletableXBlockMixin,
    StudioEditableXBlockMixin,
    XBlock,
):
    """Thin Open edX XBlock bridge delegating all OJ logic to domain services."""

    has_score = True

    display_name = String(
        display_name="Display Name",
        default="Online Judge Problem",
        scope=Scope.settings,
        enforce_type=True,
    )
    problem_slug = String(
        display_name="Problem Slug",
        default="problem",
        scope=Scope.settings,
        enforce_type=True,
    )
    weight = Float(
        display_name="Max Score",
        default=100.0,
        scope=Scope.settings,
        enforce_type=True,
    )
    raw_score = SafeScoreField(
        default=None,
        scope=Scope.user_state,
        enforce_type=True,
    )
    has_submitted = Boolean(
        default=False,
        scope=Scope.user_state,
        enforce_type=True,
    )

    editable_fields = ("display_name", "problem_slug", "weight")

    def max_score(self) -> float:
        return float(self.weight)

    def has_submitted_answer(self) -> bool:
        return bool(self.has_submitted)

    def get_score(self) -> Score | None:
        return self.raw_score

    def set_score(self, score: Score) -> None:
        self.raw_score = score
        self.has_submitted = True

    def calculate_score(self) -> Score:
        if self.raw_score is not None:
            return self.raw_score
        return Score(raw_earned=0.0, raw_possible=self.max_score())

    def student_view(self, context: dict[str, Any] | None = None) -> Fragment:
        del context
        usage_key = self._resolve_usage_key()
        course_id = self._resolve_course_id()
        problem_id = self._resolve_or_register_problem_id(usage_key, course_id)

        template = _load_package_text("templates/student_shell.html")
        is_staff = self._resolve_is_staff()
        body = template.format(
            problem_id=problem_id if problem_id is not None else "",
            usage_key=html.escape(usage_key),
            course_id=html.escape(course_id),
            api_base=f"/{API_V1_PREFIX}",
            is_staff="true" if is_staff else "false",
            display_name=html.escape(str(self.display_name)),
        )
        fragment = Fragment(body)
        fragment.add_css_url("/oj-assets/reejudge-xblock.css")
        fragment.add_javascript(_load_package_text("public/reejudge_xblock.js"))
        fragment.initialize_js(
            "ReejudgeXBlockInit",
            json_args={
                "problem_id": problem_id,
                "usage_key": usage_key,
                "course_id": course_id,
                "api_base_url": f"/{API_V1_PREFIX}",
                "app_base": "/oj/",
                "is_staff": is_staff,
                "submit_handler_url": self.runtime.handler_url(self, "submit_code"),
            },
        )
        return fragment

    def author_view(self, context: dict[str, Any] | None = None) -> Fragment:
        del context
        return self._render_studio_fragment("author")

    def studio_view(self, context: dict[str, Any] | None = None) -> Fragment:
        del context
        return self._render_studio_fragment("studio")

    def _render_studio_fragment(self, view_mode: str) -> Fragment:
        usage_key = self._resolve_usage_key()
        course_id = self._resolve_course_id()
        problem_id = self._resolve_or_register_problem_id(usage_key, course_id)
        lms_oj_base = self._resolve_lms_oj_base()
        update_fields_url = self.runtime.handler_url(self, "update_studio_fields")
        subsection_context = self._resolve_subsection_context(usage_key)

        template = _load_package_text("templates/studio_shell.html")
        body = template.format(
            view_mode=html.escape(view_mode),
            problem_id=problem_id if problem_id is not None else "",
            usage_key=html.escape(usage_key),
            course_id=html.escape(course_id),
            api_base=f"/{API_V1_PREFIX}",
            lms_oj_base=html.escape(lms_oj_base),
            display_name=html.escape(str(self.display_name)),
            problem_slug=html.escape(str(self.problem_slug)),
            weight=html.escape(str(float(self.weight))),
            update_fields_url=html.escape(str(update_fields_url)),
        )
        fragment = Fragment(body)
        fragment.add_css_url("/oj-assets/reejudge-studio.css")
        fragment.add_javascript(_load_package_text("public/reejudge_studio.js"))
        fragment.initialize_js(
            "ReejudgeStudioInit",
            json_args={
                "view_mode": view_mode,
                "problem_id": problem_id,
                "usage_key": usage_key,
                "course_id": course_id,
                "api_base_url": f"/{API_V1_PREFIX}",
                "lms_oj_base": lms_oj_base,
                "display_name": str(self.display_name),
                "problem_slug": str(self.problem_slug),
                "weight": float(self.weight),
                "update_fields_url": update_fields_url,
                "subsection_context": subsection_context,
            },
        )
        return fragment

    def _resolve_subsection_context(self, usage_key: str) -> dict[str, Any] | None:
        if not usage_key:
            return None
        try:
            snap = OpenEdxSubsectionSyncStore().get_subsection_for_problem(usage_key)
            if snap is None:
                return None
            bound = ContestRepository().get_by_bound_subsection(snap.usage_key)
            return {
                "subsection_usage_key": snap.usage_key,
                "subsection_title": snap.display_name,
                "chapter_title": snap.chapter_title,
                "format": snap.format,
                "graded": snap.graded,
                "is_exam_like": snap.is_exam_like,
                "exam_signals": list(snap.exam_signals),
                "start": snap.start.isoformat() if snap.start is not None else None,
                "due": snap.due.isoformat() if snap.due is not None else None,
                "bound_contest_id": bound.id if bound is not None else None,
                "bound_contest_title": bound.title if bound is not None else None,
            }
        except Exception:
            return None

    def public_view(self, context: dict[str, Any] | None = None) -> Fragment:
        del context
        title = html.escape(str(self.display_name))
        fragment = Fragment(
            f'<div class="reejudge-public-view">'
            f"<h3>{title}</h3>"
            f"<p>Sign in and enroll in this course to submit solutions.</p>"
            f"</div>"
        )
        fragment.add_javascript(_load_package_text("public/reejudge_xblock.js"))
        fragment.initialize_js("ReejudgeXBlockInit", json_args={"is_public": True})
        return fragment

    @XBlock.json_handler
    def submit_code(self, data: dict[str, Any], suffix: str = "") -> Response:
        del suffix
        try:
            user_id = self._resolve_user_id()
            if user_id is None:
                raise PermissionDeniedError("Authentication is required to submit code.")

            language = data.get("language")
            source_code = data.get("source_code")
            if not isinstance(language, str) or not isinstance(source_code, str):
                raise InvalidPayloadError(
                    "Both 'language' and 'source_code' strings are required.",
                    details={"required_fields": ["language", "source_code"]},
                )

            usage_key = self._resolve_usage_key()
            course_id = self._resolve_course_id()
            problem_id = self._resolve_or_register_problem_id(usage_key, course_id)
            if problem_id is None:
                raise InvalidPayloadError("Problem configuration could not be resolved.")

            service = self._get_submission_service()
            result = service.submit_code(
                SubmitCodeInputDTO(
                    problem_id=problem_id,
                    course_id=course_id,
                    user_id=user_id,
                    language=language,
                    source_code=source_code,
                    is_staff=self._resolve_is_staff(),
                    xblock_due_date=getattr(self, "due", None),
                )
            )
            self.has_submitted = True
            body = json.dumps(
                {
                    "submission_id": result.submission_id,
                    "grading_run_id": result.grading_run_id,
                    "job_id": result.job_id,
                    "status": result.status,
                    "is_late": result.is_late,
                    "submitted_at": result.submitted_at.isoformat(),
                }
            )
            return Response(
                body=body,
                status=202,
                content_type="application/json",
                charset="utf-8",
            )
        except ReejudgeError as exc:
            envelope = build_error_payload(
                code=exc.code,
                message=exc.message,
                details=exc.details,
            )
            raise JsonHandlerError(exc.http_status, envelope["error"]) from exc

    @XBlock.json_handler
    def update_studio_fields(self, data: dict[str, Any], suffix: str = "") -> Response:
        del suffix
        try:
            if not isinstance(data, dict):
                raise InvalidPayloadError("Request payload must be a JSON object.")

            if "display_name" in data:
                raw_name = data["display_name"]
                if not isinstance(raw_name, str) or not raw_name.strip():
                    raise InvalidPayloadError(
                        "display_name must be a non-empty string.",
                        details={"field": "display_name"},
                    )
                self.display_name = raw_name.strip()[:255]

            if "problem_slug" in data:
                raw_slug = data["problem_slug"]
                if not isinstance(raw_slug, str) or not raw_slug.strip():
                    raise InvalidPayloadError(
                        "problem_slug must be a non-empty string.",
                        details={"field": "problem_slug"},
                    )
                self.problem_slug = raw_slug.strip()[:128]

            if "weight" in data:
                raw_weight = data["weight"]
                try:
                    parsed_weight = float(raw_weight)
                except (TypeError, ValueError) as exc:
                    raise InvalidPayloadError(
                        "weight must be a positive number.",
                        details={"field": "weight"},
                    ) from exc
                if not math.isfinite(parsed_weight) or parsed_weight <= 0.0:
                    raise InvalidPayloadError(
                        "weight must be greater than 0.",
                        details={"field": "weight"},
                    )
                self.weight = parsed_weight

            body = json.dumps(
                {
                    "display_name": str(self.display_name),
                    "problem_slug": str(self.problem_slug),
                    "weight": float(self.weight),
                }
            )
            return Response(
                body=body,
                status=200,
                content_type="application/json",
                charset="utf-8",
            )
        except ReejudgeError as exc:
            envelope = build_error_payload(
                code=exc.code,
                message=exc.message,
                details=exc.details,
            )
            raise JsonHandlerError(exc.http_status, envelope["error"]) from exc

    @staticmethod
    def _resolve_lms_oj_base() -> str:
        lms_root = str(getattr(settings, "LMS_ROOT_URL", "") or "").strip().rstrip("/")
        if lms_root:
            return f"{lms_root}/oj/"
        return "/oj/"

    def _get_problem_service(self) -> ProblemConfigService:
        return ProblemConfigService()

    def _get_submission_service(self) -> SubmissionService:
        return SubmissionService()

    def _resolve_usage_key(self) -> str:
        location = getattr(self, "location", None)
        if location is not None:
            return str(location)
        return str(self.scope_ids.usage_id)

    def _resolve_course_id(self) -> str:
        course_id = getattr(self, "course_id", None)
        if course_id is not None:
            return str(course_id)
        location = getattr(self, "location", None)
        course_key = getattr(location, "course_key", None)
        if course_key is not None:
            return str(course_key)
        return "course-v1:unknown+unknown+unknown"

    def _resolve_or_register_problem_id(self, usage_key: str, course_id: str) -> int | None:
        problem_service = self._get_problem_service()
        meta = OpenEdxProblemDirectoryStore().get_problem_block_metadata(usage_key)
        resolved_course = meta.course_id if meta is not None and meta.course_id else course_id
        resolved_title = (
            str(self.display_name or "").strip()
            or (meta.title if meta is not None else "")
            or str(self.problem_slug or "problem")
        )
        resolved_chapter = meta.chapter if meta is not None else ""
        resolved_subchapter = meta.subchapter if meta is not None else ""
        dto = problem_service.ensure_problem_for_usage_key(
            usage_key=usage_key,
            course_id=resolved_course,
            slug=str(self.problem_slug or "problem"),
            title=resolved_title,
            chapter=resolved_chapter,
            subchapter=resolved_subchapter,
        )
        return dto.id

    def _resolve_user_id(self) -> int | None:
        user_service = self.runtime.service(self, "user")
        if user_service is not None:
            current_user = user_service.get_current_user()
            opt_attrs = getattr(current_user, "opt_attrs", {}) or {}
            raw_id = opt_attrs.get("edx-platform.user_id")
            if raw_id is not None:
                return int(raw_id)
        scope_user = getattr(self.scope_ids, "user_id", None)
        if scope_user is not None and str(scope_user).isdigit():
            return int(scope_user)
        return None

    def _resolve_is_staff(self) -> bool:
        return bool(getattr(self.runtime, "user_is_staff", False))
