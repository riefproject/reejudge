from __future__ import annotations

from datetime import UTC, datetime, timedelta

from reejudge.modules.submissions.dtos import LatestLanguageSubmissionDTO
from reejudge.modules.submissions.enums import EditorSourceOrigin
from reejudge.modules.submissions.helpers import resolve_editor_state


def test_resolve_editor_state_empty_when_no_submissions_or_starter() -> None:
    state = resolve_editor_state(
        problem_id=1,
        allowed_languages=("C", "CPP20", "PY312"),
        starter_code={},
        latest_submissions={},
    )
    assert state.default_language == "C"
    assert state.default_source_code == ""
    assert state.default_source_origin == EditorSourceOrigin.EMPTY.value
    assert state.last_submission_id is None
    assert state.last_submitted_at is None
    assert state.starter_code == {}
    assert state.initial_code_by_language["CPP20"].origin == EditorSourceOrigin.EMPTY.value
    assert state.initial_code_by_language["CPP20"].source_code == ""


def test_resolve_editor_state_falls_back_to_first_allowed_starter_code() -> None:
    state = resolve_editor_state(
        problem_id=2,
        allowed_languages=("C", "CPP20", "PY312"),
        starter_code={
            "CPP20": "// cpp starter\n",
            "PY312": "# py starter\n",
        },
        latest_submissions={},
    )
    assert state.default_language == "CPP20"
    assert state.default_source_code == "// cpp starter\n"
    assert state.default_source_origin == EditorSourceOrigin.STARTER_CODE.value
    assert state.last_submission_id is None
    assert state.starter_code == {
        "CPP20": "// cpp starter\n",
        "PY312": "# py starter\n",
    }
    assert state.initial_code_by_language["C"].origin == EditorSourceOrigin.EMPTY.value
    assert state.initial_code_by_language["CPP20"].origin == EditorSourceOrigin.STARTER_CODE.value
    assert state.initial_code_by_language["PY312"].origin == EditorSourceOrigin.STARTER_CODE.value


def test_resolve_editor_state_prefers_newest_last_submission_and_filters_disallowed() -> None:
    base_time = datetime(2026, 12, 20, 10, 0, 0, tzinfo=UTC)
    state = resolve_editor_state(
        problem_id=3,
        allowed_languages=("CPP20", "PY312"),
        starter_code={
            "C": "/* ignored */",
            "CPP20": "// cpp starter\n",
            "PY312": "# py starter\n",
        },
        latest_submissions={
            "C": LatestLanguageSubmissionDTO(
                language="C",
                submission_id=99,
                source_code="/* old disallowed submission */",
                submitted_at=base_time + timedelta(minutes=10),
            ),
            "PY312": LatestLanguageSubmissionDTO(
                language="PY312",
                submission_id=10,
                source_code="print('py')\n",
                submitted_at=base_time,
            ),
            "CPP20": LatestLanguageSubmissionDTO(
                language="CPP20",
                submission_id=15,
                source_code="int main() { return 0; }\n",
                submitted_at=base_time,
            ),
        },
    )
    assert state.default_language == "CPP20"
    assert state.default_source_code == "int main() { return 0; }\n"
    assert state.default_source_origin == EditorSourceOrigin.LAST_SUBMISSION.value
    assert state.last_submission_id == 15
    assert state.last_submitted_at == base_time
    assert set(state.initial_code_by_language.keys()) == {"CPP20", "PY312"}
    assert state.initial_code_by_language["PY312"].source_code == "print('py')\n"
    assert (
        state.initial_code_by_language["PY312"].origin == EditorSourceOrigin.LAST_SUBMISSION.value
    )
    assert state.starter_code == {
        "CPP20": "// cpp starter\n",
        "PY312": "# py starter\n",
    }
