from __future__ import annotations

from enum import StrEnum


class ProblemMode(StrEnum):
    PRACTICE = "PRACTICE"
    EXAM = "EXAM"
    CONTEST = "CONTEST"


class ProblemGradingType(StrEnum):
    BATCH = "BATCH"
    OUTPUT_ONLY = "OUTPUT_ONLY"
    FUNCTIONAL = "FUNCTIONAL"
    INTERACTIVE = "INTERACTIVE"


class ScoringStyle(StrEnum):
    ICPC = "ICPC"
    IOI = "IOI"


class GradingPolicy(StrEnum):
    BEST_SCORE = "BEST_SCORE"
    LAST_SUBMISSION = "LAST_SUBMISSION"


class CheckerType(StrEnum):
    DIFF = "DIFF"
    FLOAT_EPSILON = "FLOAT_EPSILON"
    CUSTOM_SCORER = "CUSTOM_SCORER"


class ShowCorrectness(StrEnum):
    ALWAYS = "ALWAYS"
    PAST_DUE = "PAST_DUE"
    NEVER = "NEVER"


class LanguageCode(StrEnum):
    C = "C"
    CPP20 = "CPP20"
    PY312 = "PY312"
    JAVA21 = "JAVA21"
    NODE22 = "NODE22"
    GO124 = "GO124"
    RUST = "RUST"


class JobKind(StrEnum):
    SUBMIT = "SUBMIT"
    CUSTOM_RUN = "CUSTOM_RUN"
    VERIFY_CHECKER = "VERIFY_CHECKER"
    VERIFY_COMMUNICATOR = "VERIFY_COMMUNICATOR"


class JobPriority(StrEnum):
    HIGH = "HIGH"
    NORMAL = "NORMAL"
    LOW = "LOW"


class GradingStatus(StrEnum):
    PENDING_ENQUEUE = "PENDING_ENQUEUE"
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    GRADED = "GRADED"
    SYSTEM_ERROR = "SYSTEM_ERROR"
    DEAD_LETTER = "DEAD_LETTER"

    @classmethod
    def is_terminal(cls, status: str) -> bool:
        return status in TERMINAL_GRADING_STATUSES


TERMINAL_GRADING_STATUSES: frozenset[str] = frozenset(
    {
        GradingStatus.GRADED.value,
        GradingStatus.SYSTEM_ERROR.value,
        GradingStatus.DEAD_LETTER.value,
    }
)


class Verdict(StrEnum):
    AC = "AC"
    OK = "OK"
    WA = "WA"
    TLE = "TLE"
    MLE = "MLE"
    RTE = "RTE"
    CE = "CE"
    SE = "SE"
    SKP = "SKP"


class GradeSyncStatus(StrEnum):
    NA = "NA"
    PENDING = "PENDING"
    SYNCED = "SYNCED"
    FAILED = "FAILED"


class BundleVerificationStatus(StrEnum):
    READY = "READY"
    VERIFYING = "VERIFYING"
    FAILED = "FAILED"


class TriggerKind(StrEnum):
    INITIAL = "INITIAL"
    REJUDGE = "REJUDGE"


class ScoreboardView(StrEnum):
    OFFICIAL = "OFFICIAL"
    FROZEN = "FROZEN"


class ScoreboardVisibility(StrEnum):
    PUBLIC = "PUBLIC"
    AFTER_END = "AFTER_END"
    STAFF_ONLY = "STAFF_ONLY"


class StatementFormat(StrEnum):
    MARKDOWN = "MARKDOWN"
    HTML = "HTML"


class BankProblemVisibility(StrEnum):
    SHARED_STAFF = "SHARED_STAFF"
    PRIVATE = "PRIVATE"


class GradingEditScope(StrEnum):
    AUTO = "AUTO"
    UPDATE_BANK = "UPDATE_BANK"


class AttachBankProblemMode(StrEnum):
    LINK = "LINK"
    FORK = "FORK"
