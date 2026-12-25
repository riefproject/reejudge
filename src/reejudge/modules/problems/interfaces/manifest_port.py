from __future__ import annotations

from typing import Protocol

from reejudge.modules.problems.dtos.bank_problem_dto import BankProblemDTO
from reejudge.modules.problems.dtos.problem_config_dto import (
    AutoPopulatePlanDTO,
    ProblemConfigDTO,
    ProblemGradingPlanDTO,
    UpdateGradingPlanDTO,
)


class ProblemBundleManifestPort(Protocol):
    """Port decoupling problems module from bundles storage/manifest persistence."""

    def get_grading_plan(self, problem: ProblemConfigDTO) -> ProblemGradingPlanDTO: ...

    def apply_grading_plan(
        self,
        problem: ProblemConfigDTO,
        plan: UpdateGradingPlanDTO,
        *,
        actor_user_id: int,
    ) -> tuple[int | None, ProblemGradingPlanDTO]: ...

    def auto_populate_plan(
        self,
        problem: ProblemConfigDTO,
        *,
        grading_type: str | None = None,
        scoring_style: str | None = None,
    ) -> AutoPopulatePlanDTO: ...

    def get_grading_plan_for_bank(self, bank_problem: BankProblemDTO) -> ProblemGradingPlanDTO: ...

    def apply_grading_plan_for_bank(
        self,
        bank_problem: BankProblemDTO,
        plan: UpdateGradingPlanDTO,
        *,
        actor_user_id: int,
    ) -> tuple[int | None, ProblemGradingPlanDTO]: ...

    def auto_populate_plan_for_bank(
        self,
        bank_problem: BankProblemDTO,
        *,
        grading_type: str | None = None,
        scoring_style: str | None = None,
    ) -> AutoPopulatePlanDTO: ...
