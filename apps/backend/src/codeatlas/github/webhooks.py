"""Verifying and reducing GitHub webhook deliveries (threat model T-GH-1).

GitHub signs the raw body with HMAC-SHA256 under the webhook secret and sends
``X-Hub-Signature-256: sha256=<hex>``; the comparison is constant-time. A delivery is identified by
``X-GitHub-Delivery``, which GitHub keeps on redelivery, so storing it uniquely processes each
event once however often it arrives. Only the fields CodeAtlas acts on are kept.
"""

import hashlib
import hmac
import re
from typing import Any

from codeatlas.github.client import GitHubError, pull_request_from

MAX_BODY_BYTES = 5 * 1024 * 1024  # pull request payloads can be large; GitHub caps at 25 MB
EVENTS = frozenset({"ping", "installation", "installation_repositories", "push", "pull_request"})
PULL_ACTIONS = frozenset({"opened", "reopened", "synchronize", "closed", "edited"})
_DELIVERY = re.compile(r"^[A-Za-z0-9-]{1,64}$")
_SHA = re.compile(r"^[0-9a-f]{40,64}$")


def signature_valid(secret: str, body: bytes, header: str | None) -> bool:
    if not header or not header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.strip())


def delivery_id_valid(value: str | None) -> bool:
    return value is not None and bool(_DELIVERY.match(value))


def summarize(event: str, payload: Any) -> tuple[int | None, dict[str, Any]] | None:
    """The installation and the few fields to act on, or None to ignore the delivery."""
    if event not in EVENTS or not isinstance(payload, dict):
        return None
    installation = payload.get("installation")
    installation_id = installation.get("id") if isinstance(installation, dict) else None
    if not isinstance(installation_id, int) or installation_id < 1:
        return None
    action = str(payload.get("action") or "")[:40]
    repository = payload.get("repository")
    repository_id = repository.get("id") if isinstance(repository, dict) else None
    summary: dict[str, Any] = {"action": action}
    if isinstance(repository_id, int):
        summary["repository_id"] = repository_id
    if event == "installation_repositories":
        removed = payload.get("repositories_removed") or []
        summary["removed"] = [
            item["id"]
            for item in removed[:500]
            if isinstance(item, dict) and isinstance(item.get("id"), int)
        ]
    elif event == "push":
        after, ref = payload.get("after"), payload.get("ref")
        if not isinstance(after, str) or not _SHA.match(after) or not isinstance(ref, str):
            return None
        summary.update({"ref": ref[:300], "after": after})
    elif event == "pull_request":
        if action not in PULL_ACTIONS or not isinstance(repository_id, int):
            return None
        try:
            pull = pull_request_from(payload.get("pull_request"))
        except GitHubError:
            return None
        summary["pull_request"] = {
            "number": pull.number,
            "title": pull.title,
            "author_login": pull.author_login,
            "state": pull.state,
            "base_ref": pull.base_ref,
            "head_ref": pull.head_ref,
            "head_sha": pull.head_sha,
        }
    return installation_id, summary
