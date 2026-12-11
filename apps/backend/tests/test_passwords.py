import pytest

from codeatlas.identity.passwords import (
    MAX_PASSWORD_LENGTH,
    PasswordHasher,
    PasswordProblem,
    password_problems,
)

EMAIL = "jane.doe@example.test"
NAME = "Jane Doe"


def problems(password: str) -> list[PasswordProblem]:
    return password_problems(password, email=EMAIL, display_name=NAME)


def test_accepts_a_long_unremarkable_passphrase() -> None:
    assert problems("violet-anchor-planet-river-42") == []


@pytest.mark.parametrize(
    ("password", "expected"),
    [
        ("short-pass-1", PasswordProblem.TOO_SHORT),
        ("x" * (MAX_PASSWORD_LENGTH + 1), PasswordProblem.TOO_LONG),
    ],
)
def test_length_limits(password: str, expected: PasswordProblem) -> None:
    assert problems(password) == [expected]


@pytest.mark.parametrize(
    "password",
    [
        "PasswordPassword",
        "iloveyouiloveyou",
        "correct horse battery staple",
        "CorrectHorseBatteryStaple",
    ],
)
def test_rejects_listed_common_passwords_case_insensitively(password: str) -> None:
    assert PasswordProblem.COMMON in problems(password)


@pytest.mark.parametrize(
    "password",
    [
        "aaaaaaaaaaaaaaaa",
        "abcabcabcabcabcabc",
        "1234567890123456",
        "qwertyuiopasdfgh",
        "zyxwvutsrqponmlk",
    ],
)
def test_rejects_repetition_and_sequences(password: str) -> None:
    assert PasswordProblem.REPETITIVE in problems(password)


@pytest.mark.parametrize(
    "password", ["codeatlas2026!!!!!", "JaneDoe123456789!", "jane.doe20262026!"]
)
def test_rejects_passwords_derived_from_account_details(password: str) -> None:
    assert PasswordProblem.CONTEXT in problems(password)


def test_a_context_word_inside_a_longer_passphrase_is_fine() -> None:
    assert problems("jane likes walking the violet river") == []


def test_hashing_round_trip_and_rejection() -> None:
    hasher = PasswordHasher(time_cost=1, memory_kib=64, parallelism=1)
    hashed = hasher.hash("violet-anchor-planet-river-42")

    assert hashed.startswith("$argon2id$")
    assert hasher.verify(hashed, "violet-anchor-planet-river-42")
    assert not hasher.verify(hashed, "violet-anchor-planet-river-43")
    assert not hasher.verify("not-a-hash", "anything")


def test_passwords_are_nfkc_normalized_before_hashing() -> None:
    hasher = PasswordHasher(time_cost=1, memory_kib=64, parallelism=1)
    hashed = hasher.hash(
        "\uff56\uff49\uff4f\uff4c\uff45\uff54-anchor-planet-river"
    )  # full-width letters

    assert hasher.verify(hashed, "violet-anchor-planet-river")


def test_hashes_are_upgraded_when_parameters_change() -> None:
    old = PasswordHasher(time_cost=1, memory_kib=64, parallelism=1)
    new = PasswordHasher(time_cost=2, memory_kib=128, parallelism=1)
    hashed = old.hash("violet-anchor-planet-river-42")

    assert not old.needs_rehash(hashed)
    assert new.needs_rehash(hashed)
    assert new.verify(hashed, "violet-anchor-planet-river-42")
