from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from tests.fakes import InMemoryStreamsBroker

from reejudge.core.enums import LanguageCode, ScoreboardVisibility, ScoringStyle
from reejudge.core.helpers.time_helper import utc_now
from reejudge.edx_bridge.subsection_sync_signals import handle_course_published
from reejudge.edx_bridge.subsection_sync_store import (
    OpenEdxSubsectionSyncStore,
    suppress_course_sync,
)
from reejudge.modules.bundles.models import TestcaseBundle
from reejudge.modules.contests.interfaces import (
    SubsectionSnapshotDTO,
    get_subsection_sync_store,
    register_subsection_sync_store,
)
from reejudge.modules.problems.models import ProblemConfig

User = get_user_model()


class FakeSubsectionSyncStore:
    def __init__(self, snapshots: list[SubsectionSnapshotDTO]) -> None:
        self.by_key: dict[str, SubsectionSnapshotDTO] = {s.usage_key: s for s in snapshots}
        self.pushed_updates: list[tuple[str, datetime, datetime, int | None]] = []

    def list_course_subsections(self, course_id: str) -> list[SubsectionSnapshotDTO]:
        return [s for s in self.by_key.values() if s.course_id == course_id]

    def get_subsection_snapshot(
        self,
        subsection_usage_key: str,
    ) -> SubsectionSnapshotDTO | None:
        return self.by_key.get(subsection_usage_key)

    def get_subsection_for_problem(
        self,
        problem_usage_key: str,
    ) -> SubsectionSnapshotDTO | None:
        for snap in self.by_key.values():
            if problem_usage_key in snap.problem_usage_keys:
                return snap
        return None

    def update_subsection_schedule(
        self,
        subsection_usage_key: str,
        *,
        start: datetime,
        due: datetime,
        user_id: int | None = None,
    ) -> bool:
        snap = self.by_key.get(subsection_usage_key)
        if snap is None:
            return False
        self.pushed_updates.append((subsection_usage_key, start, due, user_id))
        self.by_key[subsection_usage_key] = replace(snap, start=start, due=due)
        return True


def _make_problem(course_id: str, slug: str) -> ProblemConfig:
    problem = ProblemConfig.objects.create(
        usage_key=f"block-v1:{course_id}+type@reejudge+block@{slug}",
        course_id=course_id,
        slug=slug,
        title=f"Title {slug}",
        allowed_languages=[LanguageCode.CPP20.value, LanguageCode.PY312.value],
        allow_custom_run=True,
    )
    bundle = TestcaseBundle.objects.create(
        problem=problem,
        sha256=slug.encode().hex().ljust(64, "b")[:64],
        storage_path=f"reejudge/bundles/{slug}.zip",
        archive_size_bytes=128,
        file_count=2,
        manifest_json={"schema_version": 1, "mode": "BATCH", "subtasks": [], "test_groups": []},
        uploaded_by_user_id=1,
    )
    problem.bank_problem.active_bundle = bundle
    problem.bank_problem.save(update_fields=["active_bundle"])
    return problem


@pytest.mark.django_db
def test_exam_subsection_binding_two_way_sync_and_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    course_id = "course-v1:Polban+EXAM101+2026"
    staff = User.objects.create_user(username="exam_staff", password="pw", is_staff=True)
    p1 = _make_problem(course_id, "uts-1")
    p2 = _make_problem(course_id, "uts-2")
    p3 = _make_problem(course_id, "uts-3")

    now = utc_now()
    seq_exam_key = f"block-v1:{course_id}+type@sequential+block@uts_seq"
    seq_nodue_key = f"block-v1:{course_id}+type@sequential+block@nodue_seq"

    fake_store = FakeSubsectionSyncStore(
        [
            SubsectionSnapshotDTO(
                usage_key=seq_exam_key,
                course_id=course_id,
                chapter_title="UTS",
                display_name="Soal UTS",
                format="Midterm Exam",
                graded=True,
                start=now + timedelta(hours=1),
                due=now + timedelta(hours=3),
                is_time_limited=True,
                default_time_limit_minutes=120,
                is_exam_like=True,
                exam_signals=("TIMED_EXAM", "FORMAT_EXAM"),
                problem_usage_keys=(p1.usage_key, p2.usage_key),
            ),
            SubsectionSnapshotDTO(
                usage_key=seq_nodue_key,
                course_id=course_id,
                chapter_title="Latihan",
                display_name="Tanpa Due",
                format="Homework",
                graded=False,
                start=now,
                due=None,
                is_exam_like=False,
                exam_signals=(),
                problem_usage_keys=(p3.usage_key,),
            ),
        ]
    )

    orig_store = get_subsection_sync_store()
    register_subsection_sync_store(fake_store)
    cache = InMemoryStreamsBroker()
    monkeypatch.setattr(
        "reejudge.modules.contests.services.contest_service.RedisStreamsBrokerClient",
        lambda: cache,
    )
    try:
        client = APIClient()
        client.force_authenticate(user=staff)

        # 1) List subsections dropdown endpoint shows exam signals & problem IDs.
        subs_resp = client.get(f"/api/reejudge/v1/admin/courses/{course_id}/subsections/")
        assert subs_resp.status_code == 200
        subs_items = subs_resp.json()["results"]
        assert len(subs_items) == 2
        exam_item = next(s for s in subs_items if s["usage_key"] == seq_exam_key)
        assert exam_item["is_exam_like"] is True
        assert exam_item["exam_signals"] == ["TIMED_EXAM", "FORMAT_EXAM"]
        assert exam_item["problem_ids"] == [p1.id, p2.id]
        assert exam_item["bound_contest_id"] is None

        # 2) Binding to subsection without due (and without explicit end_time) -> 400.
        no_due_resp = client.post(
            f"/api/reejudge/v1/admin/courses/{course_id}/contests/",
            {
                "title": "Invalid No Due",
                "style": ScoringStyle.IOI.value,
                "bound_subsection_usage_key": seq_nodue_key,
            },
            format="json",
        )
        assert no_due_resp.status_code == 400

        # 3) allow_virtual=True with bound exam window -> 400.
        virtual_err = client.post(
            f"/api/reejudge/v1/admin/courses/{course_id}/contests/",
            {
                "title": "Virtual Exam Invalid",
                "style": ScoringStyle.IOI.value,
                "bound_subsection_usage_key": seq_exam_key,
                "allow_virtual": True,
            },
            format="json",
        )
        assert virtual_err.status_code == 400

        # 4) Bind contest pulling start/due & problems automatically from Studio.
        created = client.post(
            f"/api/reejudge/v1/admin/courses/{course_id}/contests/",
            {
                "title": "UTS Pemrograman",
                "style": ScoringStyle.IOI.value,
                "bound_subsection_usage_key": seq_exam_key,
                "scoreboard_visibility": ScoreboardVisibility.STAFF_ONLY.value,
            },
            format="json",
        )
        assert created.status_code == 201
        c_data = created.json()
        contest_id = c_data["id"]
        assert c_data["bound_subsection_usage_key"] == seq_exam_key
        assert c_data["enforce_exam_window"] is True
        assert c_data["scoreboard_visibility"] == ScoreboardVisibility.STAFF_ONLY.value
        assert [(p["problem_id"], p["alias"]) for p in c_data["problems"]] == [
            (p1.id, "A"),
            (p2.id, "B"),
        ]
        # Schedule matched Studio exactly -> no redundant push needed.
        assert fake_store.pushed_updates == []

        # 5) Duplicate bind to same subsection -> 409 CONFLICT.
        dup = client.post(
            f"/api/reejudge/v1/admin/courses/{course_id}/contests/",
            {
                "title": "Duplicate Bind",
                "style": ScoringStyle.IOI.value,
                "bound_subsection_usage_key": seq_exam_key,
            },
            format="json",
        )
        assert dup.status_code == 409
        assert dup.json()["error"]["code"] == "CONFLICT"

        # 6) OJ Contest -> Studio 2-way push when schedule is updated via PATCH.
        new_start = now + timedelta(hours=2)
        new_end = now + timedelta(hours=4)
        patched = client.patch(
            f"/api/reejudge/v1/admin/contests/{contest_id}/",
            {"start_time": new_start.isoformat(), "end_time": new_end.isoformat()},
            format="json",
        )
        assert patched.status_code == 200
        assert len(fake_store.pushed_updates) == 1
        assert fake_store.pushed_updates[0][0] == seq_exam_key
        assert fake_store.pushed_updates[0][3] == staff.id

        # 7) Studio -> OJ Contest sync via course_published signal:
        #    update Studio due + replace p2 with p3 -> p1 keeps 'A', p3 gets 'B'.
        studio_new_due = now + timedelta(hours=5)
        fake_store.by_key[seq_exam_key] = replace(
            fake_store.by_key[seq_exam_key],
            due=studio_new_due,
            problem_usage_keys=(p1.usage_key, p3.usage_key),
        )

        # Suppressed course_published does NOT re-enter sync.
        with suppress_course_sync(course_id):
            handle_course_published(sender=None, course_key=course_id)
        detail_before = client.get(f"/api/reejudge/v1/admin/contests/{contest_id}/").json()
        assert [p["problem_id"] for p in detail_before["problems"]] == [p1.id, p2.id]

        # Manual sync endpoint pulls both updated due and problem list.
        synced = client.post(f"/api/reejudge/v1/admin/contests/{contest_id}/sync-subsection/")
        assert synced.status_code == 200
        synced_data = synced.json()
        assert [(p["problem_id"], p["alias"]) for p in synced_data["problems"]] == [
            (p1.id, "A"),
            (p3.id, "B"),
        ]

        # 8) If Studio due is cleared to None, schedule is preserved while problems still sync.
        prev_end = synced_data["end_time"]
        fake_store.by_key[seq_exam_key] = replace(
            fake_store.by_key[seq_exam_key],
            due=None,
            problem_usage_keys=(p1.usage_key, p2.usage_key, p3.usage_key),
        )
        synced2 = client.post(f"/api/reejudge/v1/admin/contests/{contest_id}/sync-subsection/")
        assert synced2.status_code == 200
        assert synced2.json()["end_time"] == prev_end
        assert [p["problem_id"] for p in synced2.json()["problems"]] == [p1.id, p2.id, p3.id]
    finally:
        register_subsection_sync_store(orig_store)


@pytest.mark.django_db
def test_exam_window_locks_and_scoreboard_visibility(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    broker = InMemoryStreamsBroker()
    monkeypatch.setattr(
        "reejudge.modules.submissions.services.submission_service.RedisStreamsBrokerClient",
        lambda: broker,
    )
    monkeypatch.setattr(
        "reejudge.modules.submissions.services.custom_run_service.RedisStreamsBrokerClient",
        lambda: broker,
    )
    monkeypatch.setattr(
        "reejudge.modules.contests.services.contest_service.RedisStreamsBrokerClient",
        lambda: broker,
    )

    course_id = "course-v1:Polban+EXAM202+2026"
    staff = User.objects.create_user(username="ex_staff", password="pw", is_staff=True)
    learner = User.objects.create_user(username="ex_learner", password="pw")
    problem = _make_problem(course_id, "exam-lock-p1")

    now = utc_now()
    client_staff = APIClient()
    client_staff.force_authenticate(user=staff)
    client_learner = APIClient()
    client_learner.force_authenticate(user=learner)

    # Create future exam contest with enforce_exam_window=True & STAFF_ONLY scoreboard.
    created = client_staff.post(
        f"/api/reejudge/v1/admin/courses/{course_id}/contests/",
        {
            "title": "UAS Terkunci",
            "style": ScoringStyle.ICPC.value,
            "start_time": (now + timedelta(hours=1)).isoformat(),
            "end_time": (now + timedelta(hours=3)).isoformat(),
            "enforce_exam_window": True,
            "scoreboard_visibility": ScoreboardVisibility.STAFF_ONLY.value,
            "problems": [{"problem_id": problem.id, "alias": "A", "sort_order": 0}],
        },
        format="json",
    )
    assert created.status_code == 201
    contest_id = created.json()["id"]

    # 1) Before start_time: learner blocked on editor-state, samples, submit, custom-run, & board.
    es_pre = client_learner.get(f"/api/reejudge/v1/problems/{problem.id}/editor-state/")
    assert es_pre.status_code == 403
    assert es_pre.json()["error"]["code"] == "CONTEST_NOT_STARTED"

    samples_pre = client_learner.get(f"/api/reejudge/v1/problems/{problem.id}/samples/")
    assert samples_pre.status_code == 403
    assert samples_pre.json()["error"]["code"] == "CONTEST_NOT_STARTED"

    sub_pre = client_learner.post(
        f"/api/reejudge/v1/problems/{problem.id}/submissions/",
        {"language": "CPP20", "source_code": "int main() {}\n"},
        format="json",
    )
    assert sub_pre.status_code == 403
    assert sub_pre.json()["error"]["code"] == "CONTEST_NOT_STARTED"

    cr_pre = client_learner.post(
        f"/api/reejudge/v1/problems/{problem.id}/custom-runs/",
        {"language": "CPP20", "source_code": "int main() {}\n", "custom_input": "1\n"},
        format="json",
    )
    assert cr_pre.status_code == 403
    assert cr_pre.json()["error"]["code"] == "CONTEST_NOT_STARTED"

    lb_url = f"/api/reejudge/v1/courses/{course_id}/contests/{contest_id}/leaderboard/"
    lb_pre = client_learner.get(lb_url)
    assert lb_pre.status_code == 403
    assert lb_pre.json()["error"]["code"] == "CONTEST_NOT_STARTED"

    # Staff can always preview editor-state and official leaderboard.
    assert (
        client_staff.get(f"/api/reejudge/v1/problems/{problem.id}/editor-state/").status_code == 200
    )
    assert client_staff.get(lb_url).status_code == 200

    # 2) Active window with AFTER_END visibility: learner can open/submit, scoreboard still hidden.
    client_staff.patch(
        f"/api/reejudge/v1/admin/contests/{contest_id}/",
        {
            "start_time": (now - timedelta(minutes=30)).isoformat(),
            "end_time": (now + timedelta(hours=1)).isoformat(),
            "scoreboard_visibility": ScoreboardVisibility.AFTER_END.value,
        },
        format="json",
    )
    assert (
        client_learner.get(f"/api/reejudge/v1/problems/{problem.id}/editor-state/").status_code
        == 200
    )
    assert (
        client_learner.post(
            f"/api/reejudge/v1/problems/{problem.id}/submissions/",
            {"language": "CPP20", "source_code": "int main() {}\n"},
            format="json",
        ).status_code
        == 202
    )
    lb_during = client_learner.get(lb_url)
    assert lb_during.status_code == 403
    assert lb_during.json()["error"]["code"] == "SCOREBOARD_HIDDEN"

    # 3) After end_time: submit & custom-run blocked (CONTEST_ENDED), editor-state read-only OK,
    #    and AFTER_END scoreboard becomes visible!
    client_staff.patch(
        f"/api/reejudge/v1/admin/contests/{contest_id}/",
        {
            "start_time": (now - timedelta(hours=3)).isoformat(),
            "end_time": (now - timedelta(minutes=5)).isoformat(),
        },
        format="json",
    )
    assert (
        client_learner.get(f"/api/reejudge/v1/problems/{problem.id}/editor-state/").status_code
        == 200
    )
    sub_post = client_learner.post(
        f"/api/reejudge/v1/problems/{problem.id}/submissions/",
        {"language": "CPP20", "source_code": "int main() {}\n"},
        format="json",
    )
    assert sub_post.status_code == 403
    assert sub_post.json()["error"]["code"] == "CONTEST_ENDED"

    cr_post = client_learner.post(
        f"/api/reejudge/v1/problems/{problem.id}/custom-runs/",
        {"language": "CPP20", "source_code": "int main() {}\n", "custom_input": "1\n"},
        format="json",
    )
    assert cr_post.status_code == 403
    assert cr_post.json()["error"]["code"] == "CONTEST_ENDED"

    lb_after = client_learner.get(lb_url)
    assert lb_after.status_code == 200


def test_open_edx_subsection_sync_store_walks_ancestors_and_pushes_schedule() -> None:
    class _FakeLoc:
        def __init__(self, key: str, block_type: str, course_key: str) -> None:
            self._key = key
            self.block_type = block_type
            self.course_key = course_key

        def __str__(self) -> str:
            return self._key

    class _FakeBlock:
        def __init__(
            self,
            loc: _FakeLoc,
            *,
            display_name: str = "",
            children: list[_FakeBlock] | None = None,
            fmt: str = "",
            graded: bool = False,
            start: datetime | None = None,
            due: datetime | None = None,
            is_time_limited: bool = False,
        ) -> None:
            self.location = loc
            self.display_name = display_name
            self._children = children or []
            self.format = fmt
            self.graded = graded
            self.start = start
            self.due = due
            self.is_time_limited = is_time_limited

        def get_children(self) -> list[_FakeBlock]:
            return self._children

    course_id = "course-v1:Org+C1+2026"
    p_loc = _FakeLoc(f"block-v1:{course_id}+type@reejudge+block@p1", "reejudge", course_id)
    v_loc = _FakeLoc(f"block-v1:{course_id}+type@vertical+block@v1", "vertical", course_id)
    s_loc = _FakeLoc(f"block-v1:{course_id}+type@sequential+block@s1", "sequential", course_id)
    c_loc = _FakeLoc(f"block-v1:{course_id}+type@chapter+block@c1", "chapter", course_id)
    root_loc = _FakeLoc(course_id, "course", course_id)

    now = utc_now()
    p_block = _FakeBlock(p_loc, display_name="P1")
    v_block = _FakeBlock(v_loc, display_name="Unit 1", children=[p_block])
    s_block = _FakeBlock(
        s_loc,
        display_name="UTS Exam",
        children=[v_block],
        fmt="Midterm Exam",
        graded=True,
        start=now,
        due=now + timedelta(hours=2),
        is_time_limited=True,
    )
    c_block = _FakeBlock(c_loc, display_name="Chapter UTS", children=[s_block])
    root_block = _FakeBlock(root_loc, display_name="Course", children=[c_block])

    parents = {str(p_loc): v_loc, str(v_loc): s_loc, str(s_loc): c_loc}
    items = {
        str(p_loc): p_block,
        str(v_loc): v_block,
        str(s_loc): s_block,
        str(c_loc): c_block,
    }

    class _FakeStore:
        def __init__(self) -> None:
            self.updated: list[object] = []
            self.published: list[object] = []

        def get_course(self, course_key: object) -> object | None:
            del course_key
            return root_block

        def get_item(self, usage_key: object) -> object:
            return items[str(usage_key)]

        def get_parent_location(self, usage_key: object) -> object | None:
            return parents.get(str(usage_key))

        def update_item(self, item: object, user_id: object) -> object:
            self.updated.append((item, user_id))
            return item

        def publish(self, usage_key: object, user_id: object) -> object:
            self.published.append((usage_key, user_id))
            return usage_key

    fake_ms = _FakeStore()
    store = OpenEdxSubsectionSyncStore(
        store_provider=lambda: fake_ms,
        course_key_parser=lambda cid: cid,
        usage_key_parser=lambda uk: items[uk].location if uk in items else None,
    )

    listed = store.list_course_subsections(course_id)
    assert len(listed) == 1
    assert listed[0].is_exam_like is True
    assert listed[0].exam_signals == ("TIMED_EXAM", "FORMAT_EXAM")
    assert listed[0].problem_usage_keys == (str(p_loc),)

    ancestor = store.get_subsection_for_problem(str(p_loc))
    assert ancestor is not None
    assert ancestor.usage_key == str(s_loc)
    assert ancestor.chapter_title == "Chapter UTS"

    changed = store.update_subsection_schedule(
        str(s_loc),
        start=now + timedelta(hours=1),
        due=now + timedelta(hours=4),
        user_id=7,
    )
    assert changed is True
    assert len(fake_ms.updated) == 1
    assert len(fake_ms.published) == 1
