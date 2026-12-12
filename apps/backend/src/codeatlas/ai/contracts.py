"""Provider-independent contracts for AI explanations (ADR-0014; Prompt 8).

The evidence pack is everything a provider may see: indexed facts and bounded code excerpts, each
with a short ID. The provider must answer with structured claims that cite those IDs; the server
then keeps only claims it can check (``codeatlas.ai.validation``). No provider type leaks past
this module and ``providers``.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_CLAIMS = 12
MAX_CLAIM_CHARS = 600
MAX_EVIDENCE_PER_CLAIM = 8
MAX_LIMITATIONS = 5


class EvidenceKind(StrEnum):
    MODULE = "module"
    SYMBOL = "symbol"
    IMPORT = "import"
    IMPORTER = "importer"
    DIAGNOSTIC = "diagnostic"
    CODE = "code"


@dataclass(frozen=True, slots=True)
class EvidenceItem:
    """One citable fact. ``id`` is short and local to the pack (``S3``); ``ref`` is the stable
    reference stored with the answer (``sym:<uuid>``, ``code:<file uuid>#L3-9``)."""

    id: str
    kind: EvidenceKind
    ref: str
    label: str
    path: str
    line_start: int | None
    line_end: int | None
    text: str

    def mentions(self) -> str:
        """Everything a claim citing this item may name."""
        return f"{self.label}\n{self.path}\n{self.text}"


@dataclass(frozen=True, slots=True)
class EvidencePack:
    subject_path: str
    subject_file_id: str
    items: tuple[EvidenceItem, ...]
    redactions: int = 0  # secrets replaced in code excerpts before anything was sent
    omitted: dict[str, int] = field(default_factory=dict)  # items left out by the size caps

    def by_id(self) -> dict[str, EvidenceItem]:
        return {item.id: item for item in self.items}


# ---------------------------------------------------------------- what the model must return


class ModelClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(description="One statement about the module, in one or two sentences.")
    evidence: list[str] = Field(description="IDs of the evidence items this statement relies on.")


class ModelAnswer(BaseModel):
    """The JSON schema the provider must follow. No field asks for reasoning: thinking stays
    with the model, and a request for it can be refused (reasoning_extraction)."""

    model_config = ConfigDict(extra="forbid")

    claims: list[ModelClaim] = Field(description="Statements about the module, each cited.")
    limitations: list[str] = Field(
        description="What the evidence doesn't show that a reader might expect to learn."
    )


# ---------------------------------------------------------------- provider exchange


@dataclass(frozen=True, slots=True)
class ProviderRequest:
    system: str
    user: str
    max_output_tokens: int


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0


ProviderOutcome = Literal["answered", "refused", "truncated"]


@dataclass(frozen=True, slots=True)
class ProviderResult:
    outcome: ProviderOutcome
    answer: ModelAnswer | None  # set when answered and the output matched the schema
    usage: Usage
    model: str  # the model that answered (a refusal fallback can differ from the one asked)


class ProviderError(Exception):
    """The provider failed. ``transient`` failures may be retried by the job queue."""

    def __init__(self, code: str, *, transient: bool) -> None:
        super().__init__(code)
        self.code = code
        self.transient = transient


# ---------------------------------------------------------------- after validation


@dataclass(frozen=True, slots=True)
class AcceptedClaim:
    text: str
    evidence: tuple[EvidenceItem, ...]


@dataclass(frozen=True, slots=True)
class RejectedClaim:
    reason: str  # a fixed code: no_evidence, unknown_evidence, unsupported_name, empty, too_long


@dataclass(frozen=True, slots=True)
class GroundedAnswer:
    accepted: tuple[AcceptedClaim, ...]
    rejected: tuple[RejectedClaim, ...]
    limitations: tuple[str, ...]
