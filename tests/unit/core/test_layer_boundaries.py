from __future__ import annotations

import ast
from pathlib import Path

SRC_ROOT = Path(__file__).resolve().parents[3] / "src" / "reejudge"


def _collect_imports(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported.add(node.module)
    return imported


def _iter_python_files(directory: Path) -> list[Path]:
    if not directory.exists():
        return []
    return sorted(directory.rglob("*.py"))


def _assert_no_forbidden_imports(directory: Path, forbidden_prefixes: tuple[str, ...]) -> None:
    violations: list[str] = []
    for py_file in _iter_python_files(directory):
        for target in sorted(_collect_imports(py_file)):
            if any(
                target == prefix or target.startswith(f"{prefix}.") for prefix in forbidden_prefixes
            ):
                rel = py_file.relative_to(SRC_ROOT)
                violations.append(f"{rel} imports {target}")
    assert not violations, "Layer boundary violations:\n" + "\n".join(violations)


def test_core_does_not_import_modules_or_edx_bridge() -> None:
    _assert_no_forbidden_imports(
        SRC_ROOT / "core",
        ("reejudge.modules", "reejudge.edx_bridge"),
    )


def test_problems_does_not_import_contests() -> None:
    _assert_no_forbidden_imports(
        SRC_ROOT / "modules" / "problems",
        ("reejudge.modules.contests",),
    )


def test_problems_services_do_not_bypass_repositories() -> None:
    _assert_no_forbidden_imports(
        SRC_ROOT / "modules" / "problems" / "services",
        (
            "reejudge.modules.problems.models",
            "reejudge.modules.problems.builders",
        ),
    )


def test_problems_controllers_do_not_bypass_services() -> None:
    _assert_no_forbidden_imports(
        SRC_ROOT / "modules" / "problems" / "controllers",
        (
            "reejudge.modules.problems.models",
            "reejudge.modules.problems.builders",
            "reejudge.modules.problems.repositories",
        ),
    )


def test_bundles_services_do_not_bypass_repositories() -> None:
    _assert_no_forbidden_imports(
        SRC_ROOT / "modules" / "bundles" / "services",
        (
            "reejudge.modules.bundles.models",
            "reejudge.modules.bundles.builders",
            "reejudge.modules.problems.models",
        ),
    )


def test_bundles_controllers_do_not_bypass_services() -> None:
    _assert_no_forbidden_imports(
        SRC_ROOT / "modules" / "bundles" / "controllers",
        (
            "reejudge.modules.bundles.models",
            "reejudge.modules.bundles.builders",
            "reejudge.modules.bundles.repositories",
        ),
    )


def test_submissions_does_not_import_contests() -> None:
    _assert_no_forbidden_imports(
        SRC_ROOT / "modules" / "submissions",
        ("reejudge.modules.contests",),
    )


def test_submissions_services_do_not_bypass_repositories() -> None:
    _assert_no_forbidden_imports(
        SRC_ROOT / "modules" / "submissions" / "services",
        (
            "reejudge.modules.submissions.models",
            "reejudge.modules.submissions.builders",
            "reejudge.modules.problems.models",
            "reejudge.modules.bundles.models",
        ),
    )


def test_submissions_controllers_do_not_bypass_services() -> None:
    _assert_no_forbidden_imports(
        SRC_ROOT / "modules" / "submissions" / "controllers",
        (
            "reejudge.modules.submissions.models",
            "reejudge.modules.submissions.builders",
            "reejudge.modules.submissions.repositories",
        ),
    )


def test_grading_does_not_import_contests_or_edx_bridge() -> None:
    _assert_no_forbidden_imports(
        SRC_ROOT / "modules" / "grading",
        ("reejudge.modules.contests", "reejudge.edx_bridge"),
    )


def test_grading_processors_and_services_do_not_bypass_repositories() -> None:
    forbidden = (
        "reejudge.modules.grading.models",
        "reejudge.modules.grading.builders",
        "reejudge.modules.submissions.models",
        "reejudge.modules.problems.models",
        "reejudge.modules.bundles.models",
    )
    _assert_no_forbidden_imports(SRC_ROOT / "modules" / "grading" / "processors", forbidden)
    _assert_no_forbidden_imports(SRC_ROOT / "modules" / "grading" / "services", forbidden)


def test_edx_bridge_is_a_thin_adapter_without_direct_orm_or_deprecated_imports() -> None:
    _assert_no_forbidden_imports(
        SRC_ROOT / "edx_bridge",
        (
            "xblock.fragment",
            "pkg_resources",
            "reejudge.modules.problems.models",
            "reejudge.modules.problems.builders",
            "reejudge.modules.bundles.models",
            "reejudge.modules.submissions.models",
            "reejudge.modules.grading.models",
        ),
    )


def test_contests_controllers_and_services_do_not_bypass_repositories() -> None:
    _assert_no_forbidden_imports(
        SRC_ROOT / "modules" / "contests" / "services",
        ("reejudge.modules.contests.models", "reejudge.modules.contests.builders"),
    )
    _assert_no_forbidden_imports(
        SRC_ROOT / "modules" / "contests" / "controllers",
        (
            "reejudge.modules.contests.models",
            "reejudge.modules.contests.builders",
            "reejudge.modules.contests.repositories",
        ),
    )


def test_core_modules_and_management_do_not_import_edx_bridge() -> None:
    for subdir in ("core", "modules", "management"):
        _assert_no_forbidden_imports(SRC_ROOT / subdir, ("reejudge.edx_bridge",))


def test_core_modules_and_management_do_not_import_openedx_packages() -> None:
    forbidden = (
        "openedx",
        "xmodule",
        "lms",
        "cms",
        "common",
        "opaque_keys",
        "edx_django_utils",
    )
    for subdir in ("core", "modules", "management"):
        _assert_no_forbidden_imports(SRC_ROOT / subdir, forbidden)


def test_modules_do_not_import_django_auth_directly() -> None:
    _assert_no_forbidden_imports(
        SRC_ROOT / "modules",
        ("django.contrib.auth",),
    )
