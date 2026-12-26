"""Domain errors.

Raised by domain modules without any knowledge of HTTP; the API layer maps each class to a
status code and a problem+json response. ``code`` is the stable machine-readable identifier.
"""


class DomainError(Exception):
    code = "error"
    default_message = "The request could not be completed."

    def __init__(self, message: str | None = None) -> None:
        self.message = message or self.default_message
        super().__init__(self.message)


class NotFoundError(DomainError):
    code = "not_found"
    default_message = "The resource was not found."


class PermissionDeniedError(DomainError):
    code = "forbidden"
    default_message = "Your role doesn't allow this action."


class ConflictError(DomainError):
    code = "conflict"
    default_message = "The request conflicts with the current state."


class EmailTakenError(ConflictError):
    code = "email_taken"
    default_message = "An account with this email address already exists."


class LastOwnerError(ConflictError):
    code = "last_owner"
    default_message = "A workspace must keep at least one owner."


class AlreadyMemberError(ConflictError):
    code = "already_member"
    default_message = "This person is already a member of the workspace."


class EmailNotVerifiedError(ConflictError):
    code = "email_not_verified"
    default_message = "Confirm your own email address before inviting people."


class InvitationEmailMismatchError(ConflictError):
    code = "invitation_email_mismatch"
    default_message = "This invitation was sent to a different email address."


class ValidationFailedError(DomainError):
    code = "validation_error"
    default_message = "The request is invalid."

    def __init__(self, message: str | None = None, *, field: str, problems: list[str]) -> None:
        super().__init__(message)
        self.field = field
        self.problems = problems


class WeakPasswordError(ValidationFailedError):
    code = "weak_password"
    default_message = "The password doesn't meet the password policy."


class IncorrectPasswordError(ValidationFailedError):
    """The current password, re-entered to confirm a change, is wrong.

    A validation error rather than an authentication failure: the session is still valid, and a
    401 would tell the client it had been signed out.
    """

    code = "incorrect_password"
    default_message = "The current password is incorrect."

    def __init__(self) -> None:
        super().__init__(field="current_password", problems=["incorrect"])


class InvalidCredentialsError(DomainError):
    code = "invalid_credentials"
    default_message = "The email address or password is incorrect."


class InvalidTokenError(DomainError):
    code = "invalid_token"
    default_message = "The link is invalid or has expired."


class SignInLockedError(DomainError):
    """Too many consecutive failed sign-ins: only a password reset unlocks sign-in."""

    code = "sign_in_locked"
    default_message = "Too many failed sign-in attempts. Reset your password to sign in again."


class RateLimitedError(DomainError):
    code = "rate_limited"
    default_message = "Too many attempts. Try again later."

    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__()
        self.retry_after_seconds = retry_after_seconds


# ---------------------------------------------------------------- projects, uploads and jobs


class ProjectExistsError(ConflictError):
    code = "project_exists"
    default_message = "A project with this name already exists in the workspace."


class UploadTooLargeError(DomainError):
    code = "upload_too_large"
    default_message = "The upload is larger than the limit."


class UnsupportedMediaTypeError(DomainError):
    code = "unsupported_media_type"
    default_message = "Upload the archive as application/zip."


class UploadRejectedError(DomainError):
    """The archive breaks an upload rule (PRD §9); ``code`` names the rule."""

    code = "upload_rejected"

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class IdempotencyKeyReusedError(DomainError):
    code = "idempotency_key_reused"
    default_message = "This Idempotency-Key was already used for a different upload."


class StorageUnavailableError(DomainError):
    code = "storage_unavailable"
    default_message = "File storage is unavailable. Try again later."


class JobNotCancellableError(ConflictError):
    code = "job_not_cancellable"
    default_message = "Only queued or running jobs can be cancelled."


class JobNotRetryableError(ConflictError):
    code = "job_not_retryable"
    default_message = "This job can't be retried."


# ---------------------------------------------------------------- snapshots


class SnapshotNotReadyError(ConflictError):
    code = "snapshot_not_ready"
    default_message = "The snapshot has no results to explore: its analysis hasn't succeeded."


class QueryTimeoutError(DomainError):
    code = "query_timeout"
    default_message = "The query took too long. Narrow it (a focus node, a lower depth) and retry."


# ---------------------------------------------------------------- AI explanations (ADR-0014)


class AiUnavailableError(ConflictError):
    """AI can't run for this request; subclasses say why. Every one leaves the product usable."""

    code = "ai_unavailable"
    default_message = "AI explanations aren't available."


class AiNotConfiguredError(AiUnavailableError):
    code = "ai_not_configured"
    default_message = "This deployment has no AI provider configured."


class AiKeyMissingError(AiUnavailableError):
    code = "ai_key_missing"
    default_message = "The AI provider is selected but its API key isn't set on the server."


class AiDisabledError(AiUnavailableError):
    code = "ai_disabled"
    default_message = "A workspace owner hasn't enabled AI explanations here."


class DisclosureOutdatedError(AiUnavailableError):
    code = "disclosure_outdated"
    default_message = "The AI disclosure has changed; an owner has to review and accept it again."


class AiBudgetExhaustedError(ConflictError):
    code = "ai_budget_exhausted"
    default_message = "This workspace has used its AI token budget for the month."


class NotExplainableError(ConflictError):
    code = "not_explainable"
    default_message = "Only files that were parsed can be explained."


# ---------------------------------------------------------------- GitHub integration (Milestone 9)


class GitHubNotConfiguredError(ConflictError):
    code = "github_not_configured"
    default_message = "This deployment has no GitHub App configured."


class GitHubInstallationInactiveError(ConflictError):
    code = "github_installation_inactive"
    default_message = "The GitHub App was suspended or uninstalled for this account."


class GitHubRepositoryUnavailableError(ConflictError):
    code = "github_repository_unavailable"
    default_message = "The GitHub App can't access this repository."


class GitHubAlreadyConnectedError(ConflictError):
    code = "github_already_connected"
    default_message = "This project already imports a repository."


class GitHubNotConnectedError(ConflictError):
    code = "github_not_connected"
    default_message = "This project doesn't import a GitHub repository."


class GitHubUnavailableError(DomainError):
    code = "github_unavailable"
    default_message = "GitHub couldn't be reached or refused the request. Try again later."
