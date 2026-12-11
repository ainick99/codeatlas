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
