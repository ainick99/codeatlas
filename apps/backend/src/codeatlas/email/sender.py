"""Email senders: SMTP for real delivery (Mailpit in development), in-memory for tests."""

import smtplib
import ssl
from email.message import EmailMessage
from typing import Protocol

from codeatlas.core.config import Settings

# Failures worth retrying later: network problems, timeouts and SMTP errors.
DELIVERY_ERRORS: tuple[type[Exception], ...] = (OSError, smtplib.SMTPException)


class EmailSender(Protocol):
    def send(self, message: EmailMessage) -> None: ...


class SmtpEmailSender:
    def __init__(self, settings: Settings) -> None:
        self._host = settings.smtp_host
        self._port = settings.smtp_port
        self._starttls = settings.smtp_starttls
        self._username = settings.smtp_username
        self._password = settings.smtp_password
        self._timeout = settings.smtp_timeout_seconds

    def send(self, message: EmailMessage) -> None:
        with smtplib.SMTP(self._host, self._port, timeout=self._timeout) as smtp:
            if self._starttls:
                smtp.starttls(context=ssl.create_default_context())
            if self._username and self._password:
                smtp.login(self._username, self._password.get_secret_value())
            smtp.send_message(message)


class InMemoryEmailSender:
    """Keeps messages in a list; optionally fails, to exercise retries."""

    def __init__(self, *, fail_with: Exception | None = None) -> None:
        self.messages: list[EmailMessage] = []
        self.fail_with = fail_with

    def send(self, message: EmailMessage) -> None:
        if self.fail_with is not None:
            raise self.fail_with
        self.messages.append(message)
