"""Explanation providers behind one interface (ADR-0014; Prompt 8).

``DisabledProvider`` is the default and never sends anything. ``MockProvider`` answers
deterministically from the evidence, for tests and demos, without any network access.
``AnthropicProvider`` calls the Claude API through the official SDK: structured output against
``ModelAnswer``, the input counted before sending, an explicit output cap, a timeout well below
the SDK's 10-minute default, the SDK's own retries (no loop of ours) and refusals as their own
outcome. Nothing here logs prompts, answers or code; failures are reported as fixed codes.
"""

import logging
import time
from typing import TYPE_CHECKING, Protocol

from pydantic import ValidationError

from codeatlas.ai.contracts import (
    EvidenceKind,
    EvidencePack,
    ModelAnswer,
    ModelClaim,
    ProviderError,
    ProviderRequest,
    ProviderResult,
    Usage,
)
from codeatlas.core.config import Settings

if TYPE_CHECKING:  # the SDK is imported only when the Anthropic provider is used: it's large
    import anthropic

logger = logging.getLogger(__name__)

REFUSAL_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class ExplanationProvider(Protocol):
    name: str
    model: str

    def count_tokens(self, request: ProviderRequest) -> int: ...

    def explain(self, request: ProviderRequest, pack: EvidencePack) -> ProviderResult: ...


class DisabledProvider:
    name = "disabled"
    model = "none"

    def count_tokens(self, request: ProviderRequest) -> int:
        raise ProviderError("ai_not_configured", transient=False)

    def explain(self, request: ProviderRequest, pack: EvidencePack) -> ProviderResult:
        raise ProviderError("ai_not_configured", transient=False)


class MockProvider:
    """Restates indexed facts as cited claims. ``behavior`` selects a failure to rehearse."""

    name = "mock"
    model = "mock"

    def __init__(self, behavior: str = "grounded") -> None:
        self.behavior = behavior

    def count_tokens(self, request: ProviderRequest) -> int:
        return (len(request.system) + len(request.user)) // 4 + 1

    def explain(self, request: ProviderRequest, pack: EvidencePack) -> ProviderResult:
        usage = Usage(input_tokens=self.count_tokens(request), output_tokens=200)
        if self.behavior == "fail":
            raise ProviderError("ai_provider_unavailable", transient=False)
        if self.behavior == "refuse":
            return ProviderResult("refused", None, Usage(usage.input_tokens, 0), self.model)
        if self.behavior == "truncate":
            return ProviderResult("truncated", None, usage, self.model)
        claims = self._claims(pack)
        if self.behavior == "uncited":
            claims = [ModelClaim(text=claim.text, evidence=[]) for claim in claims]
        elif self.behavior == "unknown_evidence":
            claims = [ModelClaim(text=claim.text, evidence=["Z99"]) for claim in claims]
        elif self.behavior == "unsupported_name":
            claims.append(ModelClaim(text="It calls `send_everything_to_mars`.", evidence=["M1"]))
        answer = ModelAnswer(
            claims=claims,
            limitations=["The mock provider restates indexed facts; it doesn't interpret code."],
        )
        return ProviderResult("answered", answer, usage, self.model)

    @staticmethod
    def _claims(pack: EvidencePack) -> list[ModelClaim]:
        claims = [
            ModelClaim(text=f"`{pack.subject_path}` is the module explained here.", evidence=["M1"])
        ]
        for item in pack.items:
            if item.kind is EvidenceKind.SYMBOL and len(claims) < 5:
                claims.append(ModelClaim(text=f"It defines `{item.label}`.", evidence=[item.id]))
            elif item.kind is EvidenceKind.IMPORTER and len(claims) < 7:
                claims.append(ModelClaim(text=f"`{item.label}` imports it.", evidence=[item.id]))
        return claims


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, settings: Settings, client: anthropic.Anthropic | None = None) -> None:
        import anthropic

        if settings.anthropic_api_key is None:
            raise ProviderError("ai_key_missing", transient=False)
        self.model = settings.ai_model
        self.effort = settings.ai_effort
        self.fallback = settings.ai_refusal_fallback
        # The key is passed explicitly, so no ambient credential (ANTHROPIC_API_KEY, a local
        # sign-in profile) can be picked up by accident.
        self.client = client or anthropic.Anthropic(
            api_key=settings.anthropic_api_key.get_secret_value(),
            timeout=settings.ai_timeout_seconds,
            max_retries=settings.ai_max_retries,
        )
        self.schema = anthropic.transform_schema(ModelAnswer)

    def count_tokens(self, request: ProviderRequest) -> int:
        import anthropic
        from anthropic.types import MessageParam, OutputConfigParam

        messages: list[MessageParam] = [{"role": "user", "content": request.user}]
        output: OutputConfigParam = {
            "format": {"type": "json_schema", "schema": self.schema},
            "effort": self.effort,
        }
        try:
            counted = self.client.messages.count_tokens(
                model=self.model, system=request.system, messages=messages, output_config=output
            )
        except anthropic.APIError as exc:
            raise _provider_error(exc) from exc
        return int(counted.input_tokens)

    def explain(self, request: ProviderRequest, pack: EvidencePack) -> ProviderResult:
        import anthropic
        from anthropic.types.beta import BetaMessageParam, BetaOutputConfigParam

        messages: list[BetaMessageParam] = [{"role": "user", "content": request.user}]
        output: BetaOutputConfigParam = {
            "format": {"type": "json_schema", "schema": self.schema},
            "effort": self.effort,
        }
        started = time.monotonic()
        try:
            response = self.client.beta.messages.create(
                model=self.model,
                max_tokens=request.max_output_tokens,
                system=request.system,
                messages=messages,
                output_config=output,
                betas=[REFUSAL_FALLBACK_BETA] if self.fallback else anthropic.omit,
                fallbacks="default" if self.fallback else anthropic.omit,
            )
        except anthropic.APIError as exc:
            raise _provider_error(exc) from exc
        usage = Usage(
            input_tokens=response.usage.input_tokens or 0,
            output_tokens=response.usage.output_tokens or 0,
            cache_read_tokens=response.usage.cache_read_input_tokens or 0,
        )
        logger.info(
            "ai_response",
            extra={
                "provider_request_id": getattr(response, "_request_id", None),
                "stop_reason": response.stop_reason,
                "model": response.model,
                "duration_ms": round((time.monotonic() - started) * 1000),
            },
        )
        if response.stop_reason == "refusal":  # before reading content: it may not match
            return ProviderResult("refused", None, usage, response.model)
        if response.stop_reason == "max_tokens":
            return ProviderResult("truncated", None, usage, response.model)
        text = next((block.text for block in response.content if block.type == "text"), "")
        try:
            answer = ModelAnswer.model_validate_json(text)
        except ValidationError:
            return ProviderResult("answered", None, usage, response.model)
        return ProviderResult("answered", answer, usage, response.model)


def _provider_error(exc: anthropic.APIError) -> ProviderError:
    """A fixed code for the failure; the SDK has already retried what retrying could help."""
    import anthropic

    match exc:
        case anthropic.AuthenticationError() | anthropic.PermissionDeniedError():
            return ProviderError("ai_provider_auth", transient=False)
        case anthropic.NotFoundError():
            return ProviderError("ai_model_unavailable", transient=False)
        case anthropic.RateLimitError():
            return ProviderError("ai_rate_limited", transient=True)
        case anthropic.BadRequestError():
            return ProviderError("ai_provider_rejected", transient=False)
        case anthropic.APIStatusError() if exc.status_code >= 500:
            return ProviderError("ai_provider_unavailable", transient=True)
        case anthropic.APITimeoutError():
            return ProviderError("ai_timeout", transient=True)
        case anthropic.APIConnectionError():
            return ProviderError("ai_unreachable", transient=True)
        case _:
            return ProviderError("ai_provider_error", transient=False)


def provider_for(settings: Settings) -> ExplanationProvider:
    """The deployment's provider; the disabled one whenever it isn't fully configured."""
    if settings.ai_unavailable_reason is not None:
        return DisabledProvider()
    if settings.ai_provider == "mock":
        return MockProvider(settings.ai_mock_behavior)
    return AnthropicProvider(settings)
