from __future__ import annotations

from collections.abc import Callable
from typing import TypeAlias

from reejudge.modules.grading.dtos.grading_result_dto import GradePublishPayloadDTO
from reejudge.modules.grading.interfaces.grade_publisher_interface import (
    GradeSyncTargetNotFoundError,
)

UserLoader: TypeAlias = Callable[[int], object]
BlockLoader: TypeAlias = Callable[[str, object], object]
ScoreSignalSender: TypeAlias = Callable[..., object]
CompletionEmitter: TypeAlias = Callable[[int, str, str], None]


def _default_load_user(user_id: int) -> object:
    from django.contrib.auth import get_user_model
    from django.core.exceptions import ObjectDoesNotExist

    user_model = get_user_model()
    try:
        return user_model.objects.get(id=user_id)
    except ObjectDoesNotExist as exc:
        raise GradeSyncTargetNotFoundError(f"Host user {user_id} not found.") from exc


def _default_load_block(usage_key: str, user: object) -> object:
    from django.http import Http404
    from opaque_keys.edx.keys import UsageKey  # type: ignore[import-not-found]

    try:
        from xmodule.modulestore.exceptions import (  # type: ignore[import-not-found]
            ItemNotFoundError,
        )
    except ImportError:
        ItemNotFoundError = ()  # type: ignore[misc,assignment]

    parsed_key = UsageKey.from_string(usage_key)
    user_id = getattr(user, "id", None)
    if user_id is not None:
        try:
            from lms.djangoapps.courseware.block_render import (  # type: ignore[import-not-found]
                load_single_xblock,
            )

            return load_single_xblock(
                None,
                int(user_id),
                str(parsed_key.course_key),
                usage_key,
                will_recheck_access=False,
            )
        except ImportError:
            pass
        except (Http404, ItemNotFoundError) as exc:
            raise GradeSyncTargetNotFoundError(f"Host block {usage_key} not found.") from exc

    from xmodule.modulestore.django import modulestore  # type: ignore[import-not-found]

    try:
        block = modulestore().get_item(parsed_key)
    except ItemNotFoundError as exc:
        raise GradeSyncTargetNotFoundError(f"Host block {usage_key} not found.") from exc
    if block is None:
        raise GradeSyncTargetNotFoundError(f"Host block {usage_key} not found.")
    if hasattr(block, "bind_for_student"):
        bound = block.bind_for_student(user_id if user_id is not None else user)
        return bound if bound is not None else block
    return block


def _default_send_score_published(**kwargs: object) -> object:
    from lms.djangoapps.grades.signals.signals import (  # type: ignore[import-not-found]
        SCORE_PUBLISHED,
    )

    return SCORE_PUBLISHED.send(sender=None, **kwargs)


def _default_emit_completion(user_id: int, course_id: str, usage_key: str) -> None:
    del course_id
    from completion.models import BlockCompletion  # type: ignore[import-not-found]
    from opaque_keys.edx.keys import UsageKey  # type: ignore[import-not-found]

    user = _default_load_user(user_id)
    BlockCompletion.objects.submit_completion(
        user=user,
        block_key=UsageKey.from_string(usage_key),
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
        save_fn = getattr(block, "save", None)
        if callable(save_fn):
            save_fn()

    def emit_completion(self, user_id: int, course_id: str, usage_key: str) -> None:
        self._emit_completion(user_id, course_id, usage_key)
