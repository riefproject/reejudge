from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace

from reejudge.edx_bridge.statement_store import OpenEdxStatementStore


class FakeModulestore:
    def __init__(self) -> None:
        self.seq1 = SimpleNamespace(
            location="block-v1:Org+CS101+2026+type@sequential+block@seq1",
            display_name="Praktikum 1",
            category="sequential",
            children=[
                "block-v1:Org+CS101+2026+type@vertical+block@u1",
                "block-v1:Org+CS101+2026+type@vertical+block@u2",
            ],
        )
        self.parent = SimpleNamespace(
            location="block-v1:Org+CS101+2026+type@vertical+block@u1",
            display_name="Unit 1: Warmup",
            category="vertical",
            children=[
                "block-v1:Org+CS101+2026+type@html+block@stmt1",
                "block-v1:Org+CS101+2026+type@reejudge+block@oj1",
            ],
        )
        self.sibling_unit = SimpleNamespace(
            location="block-v1:Org+CS101+2026+type@vertical+block@u2",
            display_name="Unit 2: Other Problem",
            category="vertical",
            children=["block-v1:Org+CS101+2026+type@html+block@stmt2"],
        )
        self.html_block = SimpleNamespace(
            location="block-v1:Org+CS101+2026+type@html+block@stmt1",
            display_name="A + B Statement",
            category="html",
            data="<p>Read A and B.</p>",
            visible_to_staff_only=False,
        )
        self.other_unit_html = SimpleNamespace(
            location="block-v1:Org+CS101+2026+type@html+block@stmt2",
            display_name="Other Unit Statement",
            category="html",
            data="<p>Different unit in same sequential.</p>",
            visible_to_staff_only=False,
        )
        self.oj_block = SimpleNamespace(
            location="block-v1:Org+CS101+2026+type@reejudge+block@oj1",
            display_name="OJ Problem 1",
            category="reejudge",
        )
        self.updated_calls: list[tuple[str, bool, int]] = []
        self.published_calls: list[tuple[str, int]] = []

    def branch_setting(self, branch: object, course_key: object) -> object:
        del branch, course_key
        return nullcontext()

    def get_items(
        self,
        course_key: object,
        qualifiers: dict[str, str] | None = None,
    ) -> list[object]:
        del course_key
        assert qualifiers == {"category": "html"}
        return [self.html_block, self.other_unit_html]

    def get_parent_location(self, location: str) -> str | None:
        if location in (self.html_block.location, self.oj_block.location):
            return self.parent.location
        if location == self.other_unit_html.location:
            return self.sibling_unit.location
        if location in (self.parent.location, self.sibling_unit.location):
            return self.seq1.location
        return None

    def get_item(self, key: str) -> object:
        by_key = {
            self.seq1.location: self.seq1,
            self.parent.location: self.parent,
            self.sibling_unit.location: self.sibling_unit,
            self.html_block.location: self.html_block,
            self.other_unit_html.location: self.other_unit_html,
            self.oj_block.location: self.oj_block,
        }
        if key in by_key:
            return by_key[key]
        raise KeyError(key)

    def update_item(self, item: SimpleNamespace, user_id: int) -> None:
        self.updated_calls.append((item.location, item.visible_to_staff_only, user_id))

    def publish(self, location: str, user_id: int) -> None:
        self.published_calls.append((location, user_id))


def test_open_edx_statement_store_standalone_fallback() -> None:
    store = OpenEdxStatementStore(store_provider=lambda: None)
    assert store.list_course_html_blocks("course-v1:Org+CS101+2026") == []
    assert store.get_html_block("block-v1:Org+CS101+2026+type@html+block@stmt1") is None
    assert (
        store.set_staff_only_visibility(
            "block-v1:Org+CS101+2026+type@html+block@stmt1",
            visible_to_staff_only=True,
            actor_user_id=1,
        )
        is False
    )


def test_open_edx_statement_store_reads_and_toggles_visibility() -> None:
    fake = FakeModulestore()
    store = OpenEdxStatementStore(
        store_provider=lambda: fake,
        course_key_parser=lambda raw: raw,
        usage_key_parser=lambda raw: raw,
    )

    blocks = store.list_course_html_blocks("course-v1:Org+CS101+2026")
    assert len(blocks) == 2

    seq_blocks = store.list_course_html_blocks(
        "course-v1:Org+CS101+2026",
        problem_usage_key=fake.oj_block.location,
    )
    assert len(seq_blocks) == 1
    assert seq_blocks[0].usage_key == fake.html_block.location
    assert seq_blocks[0].display_name == "A + B Statement"
    assert seq_blocks[0].parent_display_name == "Unit 1: Warmup"
    assert seq_blocks[0].visible_to_staff_only is False

    resolved = store.get_html_block(fake.html_block.location)
    assert resolved is not None
    assert resolved.html_content == "<p>Read A and B.</p>"
    assert store.get_html_block("block-v1:missing") is None

    ok = store.set_staff_only_visibility(
        fake.html_block.location,
        visible_to_staff_only=True,
        actor_user_id=42,
    )
    assert ok is True
    assert fake.html_block.visible_to_staff_only is True
    assert fake.updated_calls == [(fake.html_block.location, True, 42)]
    assert fake.published_calls == [(fake.html_block.location, 42)]
