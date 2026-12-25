from __future__ import annotations

from collections.abc import Sequence

from django.db import transaction

from reejudge.core.pagination import paginate_queryset
from reejudge.modules.problems.dtos.directory_dto import (
    CourseProblemBlockDTO,
    ProblemDirectoryFilterDTO,
    ProblemDirectoryItemDTO,
    ProblemDirectoryPageDTO,
)
from reejudge.modules.problems.dtos.problem_config_dto import (
    ProblemConfigDTO,
    UpdateProblemConfigDTO,
)
from reejudge.modules.problems.models.bank_problem_model import BankProblem
from reejudge.modules.problems.models.grading_spec_model import GradingSpec
from reejudge.modules.problems.models.problem_config_model import ProblemConfig

_UNKNOWN_COURSE_ID = "course-v1:unknown+unknown+unknown"

_PLACEMENT_UPDATABLE_FIELDS = frozenset(
    {
        "slug",
        "title",
        "chapter",
        "mode",
        "grading_policy",
        "max_score",
        "completion_threshold",
        "max_attempts",
        "allow_custom_run",
        "show_correctness",
        "due_date",
        "reject_late_submissions",
        "is_setup_completed",
    }
)

_GRADING_SPEC_UPDATABLE_FIELDS = frozenset(
    {
        "grading_type",
        "scoring_style",
        "checker_type",
        "float_epsilon",
        "time_limit_ms",
        "memory_limit_kb",
        "allowed_languages",
        "starter_code",
    }
)


def _to_dto(instance: ProblemConfig) -> ProblemConfigDTO:
    bank = instance.bank_problem
    spec = instance.effective_grading_spec
    shared_count = getattr(instance, "shared_placement_count", None)
    if shared_count is None:
        shared_count = ProblemConfig.objects.filter(
            bank_problem_id=instance.bank_problem_id
        ).count()
    return ProblemConfigDTO(
        id=instance.id,
        usage_key=instance.usage_key,
        course_id=instance.course_id,
        slug=instance.slug or bank.slug,
        title=instance.title or bank.title or instance.slug,
        chapter=instance.chapter,
        bank_problem_id=bank.id,
        default_grading_spec_id=bank.default_grading_spec_id,
        effective_grading_spec_id=spec.id,
        is_grading_overridden=instance.grading_spec_override_id is not None,
        shared_placement_count=int(shared_count),
        statement_format=bank.statement_format,
        statement_source=bank.statement_source,
        statement_html=bank.statement_html,
        active_bundle_id=spec.active_bundle_id,
        mode=instance.mode,
        grading_type=spec.grading_type,
        scoring_style=spec.scoring_style,
        grading_policy=instance.grading_policy,
        checker_type=spec.checker_type,
        float_epsilon=spec.float_epsilon,
        time_limit_ms=spec.time_limit_ms,
        memory_limit_kb=spec.memory_limit_kb,
        allowed_languages=tuple(spec.allowed_languages or ()),
        starter_code=dict(spec.starter_code or {}),
        max_score=instance.max_score,
        completion_threshold=instance.completion_threshold,
        max_attempts=instance.max_attempts,
        allow_custom_run=instance.allow_custom_run,
        show_correctness=instance.show_correctness,
        due_date=instance.due_date,
        reject_late_submissions=instance.reject_late_submissions,
        is_setup_completed=bool(instance.is_setup_completed),
        created_at=instance.created_at,
        updated_at=max(instance.updated_at, bank.updated_at, spec.updated_at),
    )


class ProblemConfigRepository:
    def get_by_id(self, problem_id: int) -> ProblemConfigDTO | None:
        instance = ProblemConfig.objects.with_resolved_relations().filter(id=problem_id).first()
        return _to_dto(instance) if instance is not None else None

    def get_by_usage_key(self, usage_key: str) -> ProblemConfigDTO | None:
        instance = ProblemConfig.objects.with_resolved_relations().by_usage_key(usage_key).first()
        return _to_dto(instance) if instance is not None else None

    def get_or_create_for_usage_key(
        self,
        *,
        usage_key: str,
        course_id: str,
        slug: str,
        title: str = "",
        chapter: str = "",
    ) -> tuple[ProblemConfigDTO, bool]:
        resolved_slug = slug.strip() or "problem"
        resolved_title = title.strip() or resolved_slug
        resolved_chapter = chapter.strip()

        existing = ProblemConfig.objects.with_resolved_relations().by_usage_key(usage_key).first()
        if existing is not None:
            update_fields: list[str] = []
            if (
                course_id
                and course_id != _UNKNOWN_COURSE_ID
                and existing.course_id == _UNKNOWN_COURSE_ID
            ):
                existing.course_id = course_id
                update_fields.append("course_id")
            if resolved_title and not existing.title:
                existing.title = resolved_title
                update_fields.append("title")
            if resolved_chapter and not existing.chapter:
                existing.chapter = resolved_chapter
                update_fields.append("chapter")
            if update_fields:
                update_fields.append("updated_at")
                existing.save(update_fields=update_fields)
            return _to_dto(existing), False

        with transaction.atomic():
            spec = GradingSpec.objects.create(label="Default")
            bank = BankProblem.objects.create(
                slug=resolved_slug,
                title=resolved_title,
                default_grading_spec=spec,
            )
            created_instance = ProblemConfig.objects.create(
                usage_key=usage_key,
                course_id=course_id,
                slug=resolved_slug,
                title=resolved_title,
                chapter=resolved_chapter,
                bank_problem=bank,
            )
        reloaded = ProblemConfig.objects.with_resolved_relations().get(id=created_instance.id)
        return _to_dto(reloaded), True

    def list_by_course(self, course_id: str) -> list[ProblemConfigDTO]:
        queryset = (
            ProblemConfig.objects.with_resolved_relations().for_course(course_id).order_by("id")
        )
        return [_to_dto(item) for item in queryset]

    def count_by_course(self, course_id: str) -> int:
        return int(ProblemConfig.objects.for_course(course_id).count())

    def list_distinct_course_ids(self) -> list[str]:
        return list(
            ProblemConfig.objects.values_list("course_id", flat=True)
            .distinct()
            .order_by("course_id")
        )

    def search_directory(
        self,
        course_id: str,
        filters: ProblemDirectoryFilterDTO,
    ) -> ProblemDirectoryPageDTO:
        return self.search_directory_for_courses([course_id], filters)

    def search_directory_for_courses(
        self,
        course_ids: Sequence[str],
        filters: ProblemDirectoryFilterDTO,
    ) -> ProblemDirectoryPageDTO:
        if not course_ids:
            return ProblemDirectoryPageDTO(total_count=0, results=())
        base_qs = ProblemConfig.objects.filter(course_id__in=course_ids).filter_directory(
            problem_id=filters.problem_id,
            exclude_problem_id=filters.exclude_problem_id,
            has_active_bundle=filters.has_active_bundle,
            title=filters.title,
            course=filters.course,
            chapter=filters.chapter,
            slug=filters.slug,
            search=filters.search,
        )
        if filters.page_request is not None:
            total_count, rows = paginate_queryset(base_qs, filters.page_request)
        else:
            total_count = int(base_qs.count())
            rows = list(
                base_qs.order_by("chapter", "title", "id")[
                    filters.offset : filters.offset + filters.limit
                ]
            )
        items = tuple(
            ProblemDirectoryItemDTO(
                problem_id=row.id,
                title=row.title or row.bank_problem.title or row.slug,
                course_id=row.course_id,
                chapter=row.chapter,
                slug=row.slug,
                usage_key=row.usage_key,
                has_active_bundle=row.effective_grading_spec.active_bundle_id is not None,
                active_bundle_id=row.effective_grading_spec.active_bundle_id,
                mode=row.mode,
                grading_type=row.effective_grading_spec.grading_type,
                scoring_style=row.effective_grading_spec.scoring_style,
                updated_at=row.updated_at,
                bank_problem_id=row.bank_problem_id,
                is_grading_overridden=row.grading_spec_override_id is not None,
                shared_placement_count=int(getattr(row, "shared_placement_count", 1)),
                is_setup_completed=bool(row.is_setup_completed),
            )
            for row in rows
        )
        return ProblemDirectoryPageDTO(total_count=total_count, results=items)

    def upsert_directory_metadata(
        self,
        block: CourseProblemBlockDTO,
    ) -> tuple[ProblemConfigDTO, bool, bool]:
        resolved_slug = block.slug.strip() or "problem"
        resolved_title = block.title.strip() or resolved_slug
        resolved_chapter = block.chapter.strip()
        existing = (
            ProblemConfig.objects.with_resolved_relations().by_usage_key(block.usage_key).first()
        )
        if existing is None:
            dto, created = self.get_or_create_for_usage_key(
                usage_key=block.usage_key,
                course_id=block.course_id,
                slug=resolved_slug,
                title=resolved_title,
                chapter=resolved_chapter,
            )
            return dto, created, False

        updated = False
        update_fields: list[str] = []
        if (
            block.course_id
            and block.course_id != _UNKNOWN_COURSE_ID
            and existing.course_id != block.course_id
        ):
            existing.course_id = block.course_id
            update_fields.append("course_id")
        if resolved_title and existing.title != resolved_title:
            existing.title = resolved_title
            update_fields.append("title")
        if resolved_chapter != existing.chapter:
            existing.chapter = resolved_chapter
            update_fields.append("chapter")
        if update_fields:
            update_fields.append("updated_at")
            existing.save(update_fields=update_fields)
            updated = True
        return _to_dto(existing), False, updated

    def update_config(
        self,
        problem_id: int,
        dto: UpdateProblemConfigDTO,
        *,
        rendered_statement: tuple[str, str, str] | None = None,
    ) -> ProblemConfigDTO | None:
        instance = ProblemConfig.objects.with_resolved_relations().filter(id=problem_id).first()
        if instance is None:
            return None

        changes = dto.provided_changes()
        placement_changed: list[str] = []
        spec_changed: list[str] = []
        spec = instance.effective_grading_spec

        with transaction.atomic():
            for field_name, value in changes.items():
                if field_name in _PLACEMENT_UPDATABLE_FIELDS:
                    setattr(instance, field_name, value)
                    placement_changed.append(field_name)
                elif field_name in _GRADING_SPEC_UPDATABLE_FIELDS:
                    if field_name == "allowed_languages" and isinstance(value, tuple):
                        value = list(value)
                    elif field_name == "starter_code" and isinstance(value, dict):
                        value = dict(value)
                    setattr(spec, field_name, value)
                    spec_changed.append(field_name)

            if "is_setup_completed" not in changes and not instance.is_setup_completed:
                instance.is_setup_completed = True
                placement_changed.append("is_setup_completed")

            if placement_changed:
                placement_changed.append("updated_at")
                instance.save(update_fields=placement_changed)

            if spec_changed:
                spec_changed.append("updated_at")
                spec.save(update_fields=spec_changed)

            bank = instance.bank_problem
            bank_changed: list[str] = []
            if rendered_statement is not None:
                stmt_fmt, stmt_src, stmt_html = rendered_statement
                bank.statement_format = stmt_fmt
                bank.statement_source = stmt_src
                bank.statement_html = stmt_html
                bank_changed.extend(["statement_format", "statement_source", "statement_html"])
            if int(getattr(instance, "shared_placement_count", 1)) <= 1:
                if (
                    "title" in changes
                    and isinstance(changes["title"], str)
                    and changes["title"].strip()
                ):
                    bank.title = changes["title"].strip()
                    bank_changed.append("title")
                if (
                    "slug" in changes
                    and isinstance(changes["slug"], str)
                    and changes["slug"].strip()
                ):
                    bank.slug = changes["slug"].strip()
                    bank_changed.append("slug")
            if bank_changed:
                bank_changed.append("updated_at")
                bank.save(update_fields=bank_changed)

        reloaded = ProblemConfig.objects.with_resolved_relations().get(id=problem_id)
        return _to_dto(reloaded)

    def attach_to_bank_problem(
        self,
        problem_id: int,
        bank_problem_id: int,
        *,
        reset_override: bool = True,
    ) -> ProblemConfigDTO | None:
        instance = ProblemConfig.objects.filter(id=problem_id).first()
        if instance is None:
            return None
        update_fields = ["bank_problem_id", "is_setup_completed", "updated_at"]
        instance.bank_problem_id = bank_problem_id
        instance.is_setup_completed = True
        if reset_override and instance.grading_spec_override_id is not None:
            instance.grading_spec_override_id = None
            update_fields.append("grading_spec_override_id")
        instance.save(update_fields=update_fields)
        reloaded = ProblemConfig.objects.with_resolved_relations().get(id=problem_id)
        return _to_dto(reloaded)

    def set_grading_spec_override(
        self,
        problem_id: int,
        grading_spec_id: int | None,
    ) -> ProblemConfigDTO | None:
        instance = ProblemConfig.objects.filter(id=problem_id).first()
        if instance is None:
            return None
        instance.grading_spec_override_id = grading_spec_id
        instance.save(update_fields=["grading_spec_override_id", "updated_at"])
        reloaded = ProblemConfig.objects.with_resolved_relations().get(id=problem_id)
        return _to_dto(reloaded)

    def set_active_bundle(self, problem_id: int, bundle_id: int) -> None:
        instance = (
            ProblemConfig.objects.select_related(
                "bank_problem__default_grading_spec",
                "grading_spec_override",
            )
            .filter(id=problem_id)
            .first()
        )
        if instance is None:
            return
        GradingSpec.objects.filter(id=instance.effective_grading_spec.id).update(
            active_bundle_id=bundle_id
        )
        if not instance.is_setup_completed:
            instance.is_setup_completed = True
            instance.save(update_fields=["is_setup_completed", "updated_at"])

    def set_active_bundle_for_spec(self, grading_spec_id: int, bundle_id: int) -> None:
        GradingSpec.objects.filter(id=grading_spec_id).update(active_bundle_id=bundle_id)
