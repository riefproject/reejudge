from __future__ import annotations

from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from reejudge.core.enums import StatementLinkStatus
from reejudge.modules.problems.dtos import CourseHtmlBlockDTO, ResolvedStatementDTO
from reejudge.modules.problems.models import ProblemConfig

COURSE_ID = "course-v1:Polban+CS101+2026"
HTML_KEY_1 = "block-v1:Polban+CS101+2026+type@html+block@stmt1"
HTML_KEY_2 = "block-v1:Polban+CS101+2026+type@html+block@stmt2"


class _InMemoryStatementStore:
    def __init__(self) -> None:
        self.blocks: dict[str, ResolvedStatementDTO] = {
            HTML_KEY_1: ResolvedStatementDTO(
                usage_key=HTML_KEY_1,
                display_name="A + B Statement",
                html_content="<p>Compute A + B.</p>",
                visible_to_staff_only=False,
            ),
            HTML_KEY_2: ResolvedStatementDTO(
                usage_key=HTML_KEY_2,
                display_name="Sorting Statement",
                html_content="<p>Sort N numbers.</p>",
                visible_to_staff_only=False,
            ),
        }

    def list_course_html_blocks(
        self,
        course_id: str,
        *,
        problem_usage_key: str | None = None,
    ) -> list[CourseHtmlBlockDTO]:
        del course_id
        items = (
            [self.blocks[HTML_KEY_1]]
            if problem_usage_key == "block-v1:Polban+CS101+2026+type@reejudge+block@p1"
            else list(self.blocks.values())
        )
        return [
            CourseHtmlBlockDTO(
                usage_key=item.usage_key,
                display_name=item.display_name,
                parent_display_name="Unit 1",
                visible_to_staff_only=item.visible_to_staff_only,
            )
            for item in items
        ]

    def get_html_block(self, usage_key: str) -> ResolvedStatementDTO | None:
        return self.blocks.get(usage_key)

    def set_staff_only_visibility(
        self,
        usage_key: str,
        *,
        visible_to_staff_only: bool,
        actor_user_id: int,
    ) -> bool:
        del actor_user_id
        item = self.blocks.get(usage_key)
        if item is None:
            return False
        self.blocks[usage_key] = ResolvedStatementDTO(
            usage_key=item.usage_key,
            display_name=item.display_name,
            html_content=item.html_content,
            visible_to_staff_only=visible_to_staff_only,
        )
        return True


@pytest.mark.django_db
def test_statement_pairing_end_to_end_api() -> None:
    user_model = get_user_model()
    staff = user_model.objects.create_user(username="staff_stmt", password="pw", is_staff=True)
    learner = user_model.objects.create_user(username="learner_stmt", password="pw", is_staff=False)

    p1 = ProblemConfig.objects.create(
        usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@p1",
        course_id=COURSE_ID,
        slug="p1",
    )
    p2 = ProblemConfig.objects.create(
        usage_key="block-v1:Polban+CS101+2026+type@reejudge+block@p2",
        course_id=COURSE_ID,
        slug="p2",
    )

    fake_store = _InMemoryStatementStore()
    staff_client = APIClient()
    staff_client.force_authenticate(user=staff)
    learner_client = APIClient()
    learner_client.force_authenticate(user=learner)

    with (
        patch(
            "reejudge.modules.problems.controllers.problem_config_controller.OpenEdxStatementStore",
            return_value=fake_store,
        ),
        patch(
            "reejudge.modules.problems.controllers.problem_statement_controller.OpenEdxStatementStore",
            return_value=fake_store,
        ),
        patch(
            "reejudge.modules.submissions.controllers.submission_student_controller.OpenEdxStatementStore",
            return_value=fake_store,
        ),
    ):
        # Learner cannot list admin HTML blocks
        forbidden = learner_client.get(f"/api/reejudge/v1/admin/courses/{COURSE_ID}/html-blocks/")
        assert forbidden.status_code == 403

        # Staff lists available HTML blocks (course-wide and scoped to problem sequence)
        list_resp = staff_client.get(f"/api/reejudge/v1/admin/courses/{COURSE_ID}/html-blocks/")
        assert list_resp.status_code == 200
        assert len(list_resp.data["blocks"]) == 2
        assert all(b["linked_problem_id"] is None for b in list_resp.data["blocks"])

        scoped_resp = staff_client.get(
            f"/api/reejudge/v1/admin/courses/{COURSE_ID}/html-blocks/",
            {"problem_id": p1.id},
        )
        assert scoped_resp.status_code == 200
        assert [b["usage_key"] for b in scoped_resp.data["blocks"]] == [HTML_KEY_1]

        missing_scoped = staff_client.get(
            f"/api/reejudge/v1/admin/courses/{COURSE_ID}/html-blocks/",
            {"problem_id": 999999},
        )
        assert missing_scoped.status_code == 404

        # Pair HTML_KEY_1 to p1
        patch_resp = staff_client.patch(
            f"/api/reejudge/v1/admin/problems/{p1.id}/config/",
            data={"statement_usage_key": HTML_KEY_1},
            format="json",
        )
        assert patch_resp.status_code == 200
        assert patch_resp.data["statement_usage_key"] == HTML_KEY_1
        assert patch_resp.data["statement_status"] == StatementLinkStatus.LINKED.value
        assert patch_resp.data["statement_html"] == "<p>Compute A + B.</p>"
        assert fake_store.blocks[HTML_KEY_1].visible_to_staff_only is True

        # Linking same HTML_KEY_1 to p2 is rejected
        dup_resp = staff_client.patch(
            f"/api/reejudge/v1/admin/problems/{p2.id}/config/",
            data={"statement_usage_key": HTML_KEY_1},
            format="json",
        )
        assert dup_resp.status_code == 400
        assert dup_resp.data["error"]["code"] == "INVALID_PAYLOAD"

        # Problem summary & editor-state expose linked statement to learner
        summary_resp = learner_client.get(
            "/api/reejudge/v1/problems/by-usage-key/",
            {"usage_key": p1.usage_key},
        )
        assert summary_resp.status_code == 200
        assert summary_resp.data["statement_usage_key"] == HTML_KEY_1
        assert summary_resp.data["statement_status"] == StatementLinkStatus.LINKED.value
        assert summary_resp.data["statement_html"] == "<p>Compute A + B.</p>"

        editor_resp = learner_client.get(f"/api/reejudge/v1/problems/{p1.id}/editor-state/")
        assert editor_resp.status_code == 200
        assert editor_resp.data["statement_usage_key"] == HTML_KEY_1
        assert editor_resp.data["statement_status"] == StatementLinkStatus.LINKED.value
        assert editor_resp.data["statement_html"] == "<p>Compute A + B.</p>"

        # HTML blocks list now annotates HTML_KEY_1 as linked to p1
        list_after = staff_client.get(f"/api/reejudge/v1/admin/courses/{COURSE_ID}/html-blocks/")
        linked_entry = next(b for b in list_after.data["blocks"] if b["usage_key"] == HTML_KEY_1)
        assert linked_entry["linked_problem_id"] == p1.id
        assert linked_entry["linked_problem_slug"] == "p1"
        assert linked_entry["visible_to_staff_only"] is True

        # Unlink with restore_statement_visibility=True
        unlink_resp = staff_client.patch(
            f"/api/reejudge/v1/admin/problems/{p1.id}/config/",
            data={"statement_usage_key": None, "restore_statement_visibility": True},
            format="json",
        )
        assert unlink_resp.status_code == 200
        assert unlink_resp.data["statement_usage_key"] is None
        assert unlink_resp.data["statement_status"] == StatementLinkStatus.UNLINKED.value
        assert unlink_resp.data["statement_html"] is None
        assert fake_store.blocks[HTML_KEY_1].visible_to_staff_only is False
