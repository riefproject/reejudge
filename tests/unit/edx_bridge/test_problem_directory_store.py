from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace

from reejudge.edx_bridge.problem_directory_store import OpenEdxProblemDirectoryStore


class FakeDirectoryModulestore:
    def __init__(self) -> None:
        self.chapter = SimpleNamespace(
            location="block-v1:Org+CS101+2026+type@chapter+block@ch1",
            display_name="Modul 1: Pengantar",
            category="chapter",
        )
        self.seq = SimpleNamespace(
            location="block-v1:Org+CS101+2026+type@sequential+block@seq1",
            display_name="Praktikum 1",
            category="sequential",
        )
        self.unit = SimpleNamespace(
            location="block-v1:Org+CS101+2026+type@vertical+block@u1",
            display_name="Unit 1",
            category="vertical",
        )
        self.oj_block = SimpleNamespace(
            location="block-v1:Org+CS101+2026+type@reejudge+block@oj1",
            display_name="Lab 1 - A + B",
            problem_slug="a-plus-b",
            category="reejudge",
        )

    def branch_setting(self, branch: object, course_key: object) -> object:
        del branch, course_key
        return nullcontext()

    def get_items(
        self,
        course_key: object,
        qualifiers: dict[str, str] | None = None,
    ) -> list[object]:
        del course_key
        assert qualifiers == {"category": "reejudge"}
        return [self.oj_block]

    def get_parent_location(self, location: str) -> str | None:
        parents = {
            self.oj_block.location: self.unit.location,
            self.unit.location: self.seq.location,
            self.seq.location: self.chapter.location,
        }
        return parents.get(location)

    def get_item(self, key: str) -> object:
        items = {
            self.chapter.location: self.chapter,
            self.seq.location: self.seq,
            self.unit.location: self.unit,
            self.oj_block.location: self.oj_block,
        }
        if key in items:
            return items[key]
        raise KeyError(key)


def test_problem_directory_store_standalone_fallback() -> None:
    store = OpenEdxProblemDirectoryStore(store_provider=lambda: None)
    assert store.list_course_problem_blocks("course-v1:Org+CS101+2026") == []
    assert (
        store.get_problem_block_metadata("block-v1:Org+CS101+2026+type@reejudge+block@oj1") is None
    )


def test_problem_directory_store_discovers_title_slug_and_chapter() -> None:
    fake = FakeDirectoryModulestore()
    store = OpenEdxProblemDirectoryStore(
        store_provider=lambda: fake,
        course_key_parser=lambda raw: raw,
        usage_key_parser=lambda raw: raw,
    )

    blocks = store.list_course_problem_blocks("course-v1:Org+CS101+2026")
    assert len(blocks) == 1
    assert blocks[0].usage_key == fake.oj_block.location
    assert blocks[0].title == "Lab 1 - A + B"
    assert blocks[0].slug == "a-plus-b"
    assert blocks[0].chapter == "Modul 1: Pengantar"
    assert blocks[0].subchapter == "Praktikum 1"

    single = store.get_problem_block_metadata(fake.oj_block.location)
    assert single is not None
    assert single.title == "Lab 1 - A + B"
    assert single.chapter == "Modul 1: Pengantar"
    assert single.subchapter == "Praktikum 1"
