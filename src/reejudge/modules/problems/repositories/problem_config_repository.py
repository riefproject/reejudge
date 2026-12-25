from __future__ import annotations

from collections.abc import Sequence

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
from reejudge.modules.problems.models.problem_config_model import ProblemConfig

_UNKNOWN_COURSE_ID = "course-v1:unknown+unknown+unknown"

_UPDATABLE_FIELDS = frozenset(
    {
        "slug",
        "title",
        "chapter",
        "statement_usage_key",
        "mode",
        "grading_type",
        "scoring_style",
        "grading_policy",
        "checker_type",
        "float_epsilon",
        "time_limit_ms",
        "memory_limit_kb",
        "allowed_languages",
        "starter_code",
        "max_score",
        "completion_threshold",
        "max_attempts",
        "allow_custom_run",
        "show_correctness",
        "due_date",
        "reject_late_submissions",
    }
)


def _to_dto(instance: ProblemConfig) -> ProblemConfigDTO:
    return ProblemConfigDTO(
        id=instance.id,
        usage_key=instance.usage_key,
        course_id=instance.course_id,
        slug=instance.slug,
        title=instance.title or instance.slug,
        chapter=instance.chapter,
        statement_usage_key=instance.statement_usage_key,
        active_bundle_id=instance.active_bundle_id,
        mode=instance.mode,
        grading_type=instance.grading_type,
        scoring_style=instance.scoring_style,
        grading_policy=instance.grading_policy,
        checker_type=instance.checker_type,
        float_epsilon=instance.float_epsilon,
        time_limit_ms=instance.time_limit_ms,
        memory_limit_kb=instance.memory_limit_kb,
        allowed_languages=tuple(instance.allowed_languages),
        starter_code=dict(instance.starter_code or {}),
        max_score=instance.max_score,
        completion_threshold=instance.completion_threshold,
        max_attempts=instance.max_attempts,
        allow_custom_run=instance.allow_custom_run,
        show_correctness=instance.show_correctness,
        due_date=instance.due_date,
        reject_late_submissions=instance.reject_late_submissions,
        created_at=instance.created_at,
        updated_at=instance.updated_at,
    )


class ProblemConfigRepository:
    def get_by_id(self, problem_id: int) -> ProblemConfigDTO | None:
        instance = ProblemConfig.objects.with_active_bundle().filter(id=problem_id).first()
        return _to_dto(instance) if instance is not None else None

    def get_by_usage_key(self, usage_key: str) -> ProblemConfigDTO | None:
        instance = ProblemConfig.objects.with_active_bundle().by_usage_key(usage_key).first()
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
        resolved_title = title.strip() or slug
        resolved_chapter = chapter.strip()
        instance, created = ProblemConfig.objects.get_or_create(
            usage_key=usage_key,
            defaults={
                "course_id": course_id,
                "slug": slug,
                "title": resolved_title,
                "chapter": resolved_chapter,
            },
        )
        if not created:
            update_fields: list[str] = []
            if (
                course_id
                and course_id != _UNKNOWN_COURSE_ID
                and instance.course_id == _UNKNOWN_COURSE_ID
            ):
                instance.course_id = course_id
                update_fields.append("course_id")
            if resolved_title and not instance.title:
                instance.title = resolved_title
                update_fields.append("title")
            if resolved_chapter and not instance.chapter:
                instance.chapter = resolved_chapter
                update_fields.append("chapter")
            if update_fields:
                update_fields.append("updated_at")
                instance.save(update_fields=update_fields)
        return _to_dto(instance), created

    def list_by_course(self, course_id: str) -> list[ProblemConfigDTO]:
        queryset = ProblemConfig.objects.with_active_bundle().for_course(course_id).order_by("id")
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
                title=row.title or row.slug,
                course_id=row.course_id,
                chapter=row.chapter,
                slug=row.slug,
                usage_key=row.usage_key,
                has_active_bundle=row.active_bundle_id is not None,
                active_bundle_id=row.active_bundle_id,
                mode=row.mode,
                grading_type=row.grading_type,
                scoring_style=row.scoring_style,
                updated_at=row.updated_at,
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
        instance, created = ProblemConfig.objects.get_or_create(
            usage_key=block.usage_key,
            defaults={
                "course_id": block.course_id,
                "slug": resolved_slug,
                "title": resolved_title,
                "chapter": resolved_chapter,
            },
        )
        updated = False
        if not created:
            update_fields: list[str] = []
            if (
                block.course_id
                and block.course_id != _UNKNOWN_COURSE_ID
                and instance.course_id != block.course_id
            ):
                instance.course_id = block.course_id
                update_fields.append("course_id")
            if resolved_title and instance.title != resolved_title:
                instance.title = resolved_title
                update_fields.append("title")
            if resolved_chapter != instance.chapter:
                instance.chapter = resolved_chapter
                update_fields.append("chapter")
            if update_fields:
                update_fields.append("updated_at")
                instance.save(update_fields=update_fields)
                updated = True
        return _to_dto(instance), created, updated

    def get_by_course_and_statement_usage_key(
        self,
        course_id: str,
        statement_usage_key: str,
    ) -> ProblemConfigDTO | None:
        instance = (
            ProblemConfig.objects.with_active_bundle()
            .for_course(course_id)
            .filter(statement_usage_key=statement_usage_key)
            .first()
        )
        return _to_dto(instance) if instance is not None else None

    def update_config(
        self,
        problem_id: int,
        dto: UpdateProblemConfigDTO,
    ) -> ProblemConfigDTO | None:
        instance = ProblemConfig.objects.filter(id=problem_id).first()
        if instance is None:
            return None

        changed_fields: list[str] = []
        for field_name, value in dto.provided_changes().items():
            if field_name not in _UPDATABLE_FIELDS:
                continue
            if field_name == "allowed_languages" and isinstance(value, tuple):
                value = list(value)
            elif field_name == "starter_code" and isinstance(value, dict):
                value = dict(value)
            setattr(instance, field_name, value)
            changed_fields.append(field_name)

        if changed_fields:
            changed_fields.append("updated_at")
            instance.save(update_fields=changed_fields)
        return _to_dto(instance)

    def set_active_bundle(self, problem_id: int, bundle_id: int) -> None:
        ProblemConfig.objects.filter(id=problem_id).update(active_bundle_id=bundle_id)
