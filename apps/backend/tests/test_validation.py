import pytest

from codeatlas.core.errors import ValidationFailedError
from codeatlas.identity.validation import clean_display_name, normalize_email
from codeatlas.tenancy.service import clean_workspace_name, slugify


def test_emails_are_trimmed_and_lower_cased() -> None:
    assert normalize_email("  Jane.Doe@Example.TEST ") == "jane.doe@example.test"


@pytest.mark.parametrize(
    "email",
    [
        "",
        "no-at-sign",
        "a@b",
        "two@@example.test",
        "spa ce@example.test",
        "a@exa\nmple.test",
        "x" * 250 + "@e.io",
    ],
)
def test_invalid_emails_are_rejected(email: str) -> None:
    with pytest.raises(ValidationFailedError) as raised:
        normalize_email(email)
    assert raised.value.problems == ["invalid_email"]


def test_display_names_collapse_whitespace() -> None:
    assert clean_display_name("  Jane \t  Doe ") == "Jane Doe"


@pytest.mark.parametrize("name", ["", "   ", "x" * 101, "Mallory‮gnp.exe", "tab\x00null"])
def test_display_names_reject_empty_long_and_invisible_characters(name: str) -> None:
    with pytest.raises(ValidationFailedError):
        clean_display_name(name)


def test_workspace_names_follow_the_same_rules() -> None:
    assert clean_workspace_name(" Acme   Platform ") == "Acme Platform"
    with pytest.raises(ValidationFailedError):
        clean_workspace_name("‮evil")


@pytest.mark.parametrize(
    ("name", "prefix"),
    [
        ("Acme Platform", "acme-platform-"),
        ("Ünïcödé Team!", "unicode-team-"),
        ("!!!", "workspace-"),
    ],
)
def test_slugs_are_url_friendly_with_a_random_suffix(name: str, prefix: str) -> None:
    slug = slugify(name)

    assert slug.startswith(prefix)
    assert len(slug) == len(prefix) + 6
    assert slugify(name) != slug
