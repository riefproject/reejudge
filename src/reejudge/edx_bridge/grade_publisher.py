from __future__ import annotations

from collections.abc import Callable
from typing import TypeAlias

from reejudge.modules.grading.dtos.grading_result_dto import GradePublishPayloadDTO

UserLoader: TypeAlias = Callable[[int], object]
BlockLoader: TypeAlias = Callable[[str, object], object]
ScoreSignalSender: TypeAlias = Callable[..., object]
CompletionEmitter: TypeAlias = Callable[[int, str, str], None]


def _default_load_user(user_id: int) -> object:
    from django.contrib.auth import get_user_model

    user_model = get_user_model()
    return user_model.objects.get(id=user_id)


def _default_load_block(usage_key: str, user: object) -> object:
    from opaque_keys.edx.keys import UsageKey
    from xmodule.modulestore.django import modulestore  # type: ignore[import-not-found]

    parsed_key = UsageKey.from_string(usage_key)
    block = modulestore().get_item(parsed_key)
    if hasattr(block, "bind_for_student"):
        return block.bind_for_student(user)
    return block


def _default_send_score_published(**kwargs: object) -> object:
    from lms.djangoapps.grades.signals.signals import (  # type: ignore[import-not-found]
        SCORE_PUBLISHED,
    )

    return SCORE_PUBLISHED.send(sender=None, **kwargs)


def _default_emit_completion(user_id: int, course_id: str, usage_key: str) -> None:
    from completion.models import BlockCompletion  # type: ignore[import-not-found]
    from opaque_keys.edx.keys import CourseKey, UsageKey

    user = _default_load_user(user_id)
    BlockCompletion.objects.submit_completion(
        user=user,
        block_key=UsageKey.from_string(usage_key),
        course_key=CourseKey.from_string(course_id),
        completion=1.0,
    )


class OpenEdxGradePublisher:
    """GradePublisherPort adapter bridging reejudge-consumer to Open edX Gradebook & Completion."""

    def __init__(
        self,
        *,
        user_loader: UserLoader | None = None,
        block_loader: BlockLoader | None = None,
        score_signal_sender: ScoreSignalSender | None = None,
        completion_emitter: CompletionEmitter | None = None,
    ) -> None:
        self._load_user = user_loader or _default_load_user
        self._load_block = block_loader or _default_load_block
        self._send_score_signal = score_signal_sender or _default_send_score_published
        self._emit_completion = completion_emitter or _default_emit_completion

    def publish_score(self, payload: GradePublishPayloadDTO) -> None:
        user = self._load_user(payload.user_id)
        block = self._load_block(payload.usage_key, user)
        self._send_score_signal(
            block=block,
            user=user,
            raw_earned=payload.raw_earned,
            raw_possible=payload.raw_possible,
            only_if_higher=payload.only_if_higher,
            event_transaction_id=payload.event_transaction_id,
            event_transaction_type=payload.event_transaction_type,
        )

    def emit_completion(self, user_id: int, course_id: str, usage_key: str) -> None:
        self._emit_completion(user_id, course_id, usage_key)
