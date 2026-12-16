"""Webhook signatures and event reduction (threat model T-GH-1). Pure functions; no database."""

import hashlib
import hmac
from typing import Any

import pytest

from codeatlas.github.webhooks import delivery_id_valid, signature_valid, summarize

SHA = "a" * 40


def test_githubs_published_test_vector_validates() -> None:
    """From GitHub's "Validating webhook deliveries" page."""
    assert signature_valid(
        "It's a Secret to Everybody",
        b"Hello, World!",
        "sha256=757107ea0eb2509fc211221cce984b8a37570b6d7586c22c46f4379c8b043e17",
    )


@pytest.mark.parametrize(
    "header",
    [
        None,
        "",
        "sha256=",
        "sha256=" + "0" * 64,
        "sha1=" + hmac.new(b"secret", b"{}", hashlib.sha1).hexdigest(),  # legacy header format
    ],
)
def test_missing_wrong_or_legacy_signatures_are_refused(header: str | None) -> None:
    assert not signature_valid("secret", b"{}", header)


def test_a_signature_covers_the_exact_bytes() -> None:
    good = "sha256=" + hmac.new(b"secret", b'{"a": 1}', hashlib.sha256).hexdigest()

    assert signature_valid("secret", b'{"a": 1}', good)
    assert not signature_valid("secret", b'{"a":1}', good)  # re-serialized JSON doesn't match
    assert not signature_valid("other", b'{"a": 1}', good)


@pytest.mark.parametrize(
    ("value", "valid"),
    [("72d3162e-cc78-11e3-81ab-4c9367dc0958", True), (None, False), ("", False), ("../x", False)],
)
def test_delivery_ids(value: str | None, valid: bool) -> None:
    assert delivery_id_valid(value) is valid


def pull_payload(action: str = "opened") -> dict[str, Any]:
    return {
        "action": action,
        "installation": {"id": 7},
        "repository": {"id": 99},
        "pull_request": {
            "number": 3,
            "title": "Add a calculator",
            "user": {"login": "octocat"},
            "state": "open",
            "merged_at": None,
            "base": {"ref": "main"},
            "head": {"ref": "feature", "sha": SHA},
        },
        "sender": {"login": "octocat", "email": "kept out"},
    }


def test_only_the_fields_acted_on_are_kept() -> None:
    reduced = summarize("pull_request", pull_payload())

    assert reduced == (
        7,
        {
            "action": "opened",
            "repository_id": 99,
            "pull_request": {
                "number": 3,
                "title": "Add a calculator",
                "author_login": "octocat",
                "state": "open",
                "base_ref": "main",
                "head_ref": "feature",
                "head_sha": SHA,
            },
        },
    )


@pytest.mark.parametrize(
    ("event", "payload"),
    [
        ("issues", {"installation": {"id": 7}}),  # not an event CodeAtlas uses
        ("push", {"repository": {"id": 1}, "after": SHA, "ref": "refs/heads/main"}),  # no install
        ("push", {"installation": {"id": 7}, "after": "not-a-sha", "ref": "refs/heads/main"}),
        ("pull_request", {**pull_payload(), "action": "labeled"}),
        ("pull_request", {**pull_payload(), "pull_request": {"number": "x"}}),
        ("push", ["not", "an", "object"]),
    ],
)
def test_other_events_and_malformed_payloads_are_ignored(event: str, payload: Any) -> None:
    assert summarize(event, payload) is None


def test_push_and_installation_events() -> None:
    push = summarize(
        "push",
        {
            "installation": {"id": 7},
            "repository": {"id": 99},
            "ref": "refs/heads/main",
            "after": SHA,
        },
    )
    removed = summarize(
        "installation_repositories",
        {"installation": {"id": 7}, "action": "removed", "repositories_removed": [{"id": 99}]},
    )

    assert push == (7, {"action": "", "repository_id": 99, "ref": "refs/heads/main", "after": SHA})
    assert removed == (7, {"action": "removed", "removed": [99]})
