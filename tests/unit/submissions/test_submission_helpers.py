from __future__ import annotations

from datetime import UTC, datetime

import pytest

from reejudge.core.enums import (
    CheckerType,
    GradingPolicy,
    JobKind,
    JobPriority,
    LanguageCode,
    ProblemMode,
    ScoringStyle,
    ShowCorrectness,
)
from reejudge.core.errors.exceptions import (
    InvalidLanguageError,
    InvalidPayloadError,
    PayloadTooLargeError,
)
from reejudge.modules.problems.dtos import ProblemConfigDTO
from reejudge.modules.submissions.helpers import (
    build_custom_run_job_message,
    build_submit_job_message,
    compute_source_sha256,
    determine_submit_priority,
    validate_allowed_language,
    validate_custom_input,
    validate_source_code,
)


def _sample_problem(time_limit_ms: int = 4000) -> ProblemConfigDTO:
    now = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
    return ProblemConfigDTO(
        id=107,
        usage_key="block-v1:Org+CS101+2026+type@reejudge+block@p1",
        course_id="course-v1:Org+CS101+2026",
        slug="a-plus-b",
        active_bundle_id=12,
        mode=ProblemMode.EXAM.value,
        scoring_style=ScoringStyle.IOI.value,
        grading_policy=GradingPolicy.BEST_SCORE.value,
        checker_type=CheckerType.DIFF.value,
        float_epsilon=None,
        time_limit_ms=time_limit_ms,
        memory_limit_kb=262_144,
        allowed_languages=(LanguageCode.C.value, LanguageCode.CPP20.value),
        max_score=100.0,
        completion_threshold=0.6,
        max_attempts=5,
        allow_custom_run=True,
        show_correctness=ShowCorrectness.ALWAYS.value,
        due_date=None,
        reject_late_submissions=False,
        created_at=now,
        updated_at=now,
    )


def test_validate_source_code_and_custom_input_utf8_byte_limits() -> None:
    assert validate_source_code("int main(){}") == 12
    assert len(compute_source_sha256("int main(){}")) == 64

    with pytest.raises(InvalidPayloadError):
        validate_source_code("   \n\t ")

    # Multi-byte UTF-8 character ('é' = 2 bytes) must be measured in bytes, not len(str).
    utf8_text = "é" * 25_601
    assert len(utf8_text) == 25_601
    with pytest.raises(PayloadTooLargeError):
        validate_source_code(utf8_text, max_bytes=51_200)

    assert validate_custom_input("1 2\n") == 4
    with pytest.raises(PayloadTooLargeError):
        validate_custom_input("a" * 65_537, max_bytes=65_536)


def test_validate_allowed_language_and_priority_mapping() -> None:
    assert validate_allowed_language("CPP20", ("C", "CPP20")) == "CPP20"
    for lang in ("JAVA21", "NODE22", "GO124", "RUST"):
        assert validate_allowed_language(lang, ("JAVA21", "NODE22", "GO124", "RUST")) == lang

    with pytest.raises(InvalidLanguageError):
        validate_allowed_language("PY312", ("C", "CPP20"))

    with pytest.raises(InvalidLanguageError):
        validate_allowed_language("JAVA", ("C", "CPP20"))

    assert determine_submit_priority(problem_mode=ProblemMode.EXAM.value) == JobPriority.HIGH
    assert determine_submit_priority(problem_mode=ProblemMode.CONTEST.value) == JobPriority.HIGH
    assert determine_submit_priority(problem_mode=ProblemMode.PRACTICE.value) == JobPriority.NORMAL
    assert (
        determine_submit_priority(problem_mode=ProblemMode.EXAM.value, is_rejudge=True)
        == JobPriority.LOW
    )
    assert (
        determine_submit_priority(problem_mode=ProblemMode.EXAM.value, is_custom_run=True)
        == JobPriority.LOW
    )


def test_job_messages_match_contract_and_contain_zero_pii() -> None:
    problem = _sample_problem(time_limit_ms=4000)

    submit_msg = build_submit_job_message(
        job_id="job-uuid-1",
        submission_id=45012,
        grading_run_id=98421,
        problem=problem,
        bundle_sha256="a" * 64,
        checker_language=None,
        language=LanguageCode.CPP20.value,
        source_code="int main(){return 0;}",
        enqueued_at_ms=1766078400120,
    )
    assert submit_msg["schema_version"] == 1
    assert submit_msg["job_kind"] == JobKind.SUBMIT.value
    assert submit_msg["grading_type"] == "BLACKBOX_BATCH"
    assert submit_msg["bundle_sha256"] == "a" * 64
    assert submit_msg["limits"]["time_limit_ms"] == 4000
    assert submit_msg["limits"]["wall_time_limit_ms"] == 9000
    for forbidden_pii in ("user_id", "username", "email", "course_id"):
        assert forbidden_pii not in submit_msg

    custom_msg = build_custom_run_job_message(
        job_id="job-uuid-2",
        custom_run_id=77,
        problem=problem,
        language=LanguageCode.CPP20.value,
        source_code="int main(){return 0;}",
        custom_input="1 2\n",
        enqueued_at_ms=1766078400200,
    )
    assert custom_msg["schema_version"] == 1
    assert custom_msg["job_kind"] == JobKind.CUSTOM_RUN.value
    assert custom_msg["bundle_sha256"] is None
    assert custom_msg["custom_input"] == "1 2\n"
    assert custom_msg["limits"]["time_limit_ms"] == 2000
    for forbidden_pii in ("user_id", "username", "email", "course_id"):
        assert forbidden_pii not in custom_msg
