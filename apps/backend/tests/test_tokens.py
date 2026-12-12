import uuid

import pytest

from codeatlas.identity.tokens import (
    csrf_token,
    csrf_token_matches,
    looks_like_token,
    new_token,
    token_digest,
)

SECRET = "unit-test-secret-" + "z" * 32


def test_new_tokens_are_random_and_stored_as_digests() -> None:
    raw_a, digest_a = new_token()
    raw_b, _ = new_token()

    assert raw_a != raw_b
    assert looks_like_token(raw_a)
    assert len(digest_a) == 32
    assert digest_a == token_digest(raw_a)
    assert raw_a.encode() not in digest_a


@pytest.mark.parametrize("raw", [None, "", "short", "has spaces" * 4, "<script>" * 5, "x" * 129])
def test_malformed_tokens_are_rejected_before_any_lookup(raw: str | None) -> None:
    assert not looks_like_token(raw)


def test_csrf_tokens_are_bound_to_the_session_and_the_secret() -> None:
    session_a, session_b = uuid.uuid4(), uuid.uuid4()
    token_a = csrf_token(SECRET, session_a)

    assert token_a == csrf_token(SECRET, session_a)
    assert token_a != csrf_token(SECRET, session_b)
    assert token_a != csrf_token(SECRET + "x", session_a)
    assert csrf_token_matches(SECRET, session_a, token_a)
    assert not csrf_token_matches(SECRET, session_b, token_a)
    assert not csrf_token_matches(SECRET, session_a, None)
    assert not csrf_token_matches(SECRET, session_a, "")
    # Tamper with the last character, choosing one it doesn't already have (it was "A" about
    # once in 64 runs, which left the token unchanged and made this test flaky).
    tampered = token_a[:-1] + ("B" if token_a.endswith("A") else "A")
    assert not csrf_token_matches(SECRET, session_a, tampered)
