from __future__ import annotations

from reejudge.modules.problems.interfaces.directory_port import ProblemDirectoryStorePort

_problem_directory_store: ProblemDirectoryStorePort | None = None


def register_problem_directory_store(store: ProblemDirectoryStorePort | None) -> None:
    global _problem_directory_store
    _problem_directory_store = store


def get_problem_directory_store() -> ProblemDirectoryStorePort | None:
    return _problem_directory_store
