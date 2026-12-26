"""A small client for the GitHub App and REST APIs CodeAtlas uses (Milestone 9).

Checked against GitHub's documentation on 2026-12-16 (docs/integrations/GITHUB.md):

- The app authenticates with an RS256 JWT (``iat`` 60 s in the past, ``exp`` at most 10 minutes,
  ``iss`` the client ID) and exchanges it for an installation token that expires after an hour;
  CodeAtlas asks for read-only permissions explicitly and never stores the token.
- Repositories are addressed by the IDs and names GitHub returned, never by a URL someone typed
  (threat model T-GH-3), and every request goes to the configured API host.
- Archives are fetched through the API's zipball redirect. The redirect may only point at an
  allowed host over HTTPS, the download carries no credentials, and its size is capped while it
  streams. Nothing from the repository is run (T-GH-4).
- Errors become fixed codes; response bodies are never logged or shown (they can echo input).
"""

import base64
import hashlib
import re
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

import httpx2
import jwt

from codeatlas.core.config import Settings

API_VERSION = "2026-03-10"
USER_AGENT = "CodeAtlas-GitHub-App"
READ_ONLY = {"contents": "read", "metadata": "read", "pull_requests": "read"}
MAX_PAGES = 30  # 3,000 pull request files is GitHub's own cap; 3,000 repositories is plenty
_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
_SHA = re.compile(r"^[0-9a-f]{40,64}$")


class GitHubError(Exception):
    """A failed GitHub call, as a fixed code. ``transient`` ones may be retried later."""

    def __init__(self, code: str, *, transient: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.transient = transient


@dataclass(frozen=True, slots=True)
class Installation:
    id: int
    account_login: str
    account_type: str
    suspended: bool


@dataclass(frozen=True, slots=True)
class Repository:
    id: int
    full_name: str
    default_branch: str
    private: bool


@dataclass(frozen=True, slots=True)
class PullRequest:
    number: int
    title: str
    author_login: str
    state: str  # open, closed or merged
    base_ref: str
    head_ref: str
    head_sha: str


@dataclass(frozen=True, slots=True)
class ChangedFile:
    path: str
    status: str
    previous_path: str | None


def pkce_pair() -> tuple[str, str]:
    """A PKCE verifier and its S256 challenge."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _text(value: Any, limit: int) -> str:
    return str(value or "")[:limit]


def _repository(data: Any) -> Repository:
    try:
        repository = Repository(
            id=int(data["id"]),
            full_name=str(data["full_name"]),
            default_branch=str(data["default_branch"]),
            private=bool(data["private"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise GitHubError("github_unexpected_response") from exc
    if not _NAME.match(repository.full_name):
        raise GitHubError("github_unexpected_response")
    return repository


class GitHubApp:
    def __init__(self, settings: Settings, transport: httpx2.BaseTransport | None = None) -> None:
        if settings.github_unavailable_reason is not None:
            raise GitHubError("github_not_configured")
        self.settings = settings
        key = settings.github_private_key.get_secret_value() if settings.github_private_key else ""
        self._private_key = key.replace("\\n", "\n")
        self._client = httpx2.Client(
            timeout=settings.github_timeout_seconds,
            follow_redirects=False,
            transport=transport,
            headers={"User-Agent": USER_AGENT},
        )
        self._api = str(settings.github_api_url).rstrip("/")
        self._web = str(settings.github_web_url).rstrip("/")

    def close(self) -> None:
        self._client.close()

    # ------------------------------------------------------------ requests

    def _request(
        self,
        method: str,
        path: str,
        *,
        token: str,
        json: Any = None,
        params: dict[str, Any] | None = None,
        accept: str = "application/vnd.github+json",
    ) -> httpx2.Response:
        try:
            response = self._client.request(
                method,
                self._api + path,
                json=json,
                params=params,
                headers={
                    "Accept": accept,
                    "Authorization": f"Bearer {token}",
                    "X-GitHub-Api-Version": API_VERSION,
                },
            )
        except httpx2.TimeoutException as exc:
            raise GitHubError("github_timeout", transient=True) from exc
        except httpx2.HTTPError as exc:
            raise GitHubError("github_unreachable", transient=True) from exc
        _raise_for_status(response)
        return response

    def _json(self, method: str, path: str, *, token: str, **kwargs: Any) -> Any:
        response = self._request(method, path, token=token, **kwargs)
        try:
            return response.json()
        except ValueError as exc:
            raise GitHubError("github_unexpected_response") from exc

    # ------------------------------------------------------------ app authentication

    def app_jwt(self, now: float | None = None) -> str:
        issued = int(now if now is not None else time.time()) - 60
        claims = {"iat": issued, "exp": issued + 600, "iss": self.settings.github_client_id}
        try:
            return jwt.encode(claims, self._private_key, algorithm="RS256")
        except (ValueError, TypeError, jwt.PyJWTError) as exc:
            raise GitHubError("github_private_key_invalid") from exc

    def installation_token(self, installation_id: int) -> str:
        """A one-hour token limited to read-only permissions. Never stored."""
        data = self._json(
            "POST",
            f"/app/installations/{int(installation_id)}/access_tokens",
            token=self.app_jwt(),
            json={"permissions": READ_ONLY},
        )
        token = data.get("token") if isinstance(data, dict) else None
        if not isinstance(token, str) or not token:
            raise GitHubError("github_unexpected_response")
        return token

    # ------------------------------------------------------------ repositories

    def installation_repositories(self, token: str) -> list[Repository]:
        """Every repository the installation covers, whoever is asking."""
        return self._repositories("/installation/repositories", token)

    def user_repositories(self, user_token: str, installation_id: int) -> list[Repository]:
        """The installation's repositories that this user can access themselves."""
        return self._repositories(
            f"/user/installations/{int(installation_id)}/repositories", user_token
        )

    def _repositories(self, path: str, token: str) -> list[Repository]:
        repositories: list[Repository] = []
        for page in range(1, MAX_PAGES + 1):
            data = self._json(
                "GET",
                path,
                token=token,
                params={"per_page": 100, "page": page},
            )
            items = data.get("repositories") if isinstance(data, dict) else None
            if not isinstance(items, list):
                raise GitHubError("github_unexpected_response")
            repositories.extend(_repository(item) for item in items)
            if len(items) < 100:
                break
        return repositories

    def repository(self, token: str, repository_id: int) -> Repository:
        return _repository(self._json("GET", f"/repositories/{int(repository_id)}", token=token))

    def branch_head(self, token: str, full_name: str, branch: str) -> str:
        """The commit a branch points at."""
        response = self._request(
            "GET",
            f"/repos/{_path(full_name)}/commits/{quote(branch, safe='')}",
            token=token,
            accept="application/vnd.github.sha",
        )
        sha = response.text.strip()
        if not _SHA.match(sha):
            raise GitHubError("github_unexpected_response")
        return sha

    def pull_request(self, token: str, full_name: str, number: int) -> PullRequest:
        data = self._json("GET", f"/repos/{_path(full_name)}/pulls/{int(number)}", token=token)
        return pull_request_from(data)

    def pull_request_files(
        self, token: str, full_name: str, number: int
    ) -> tuple[list[ChangedFile], bool]:
        """The changed files (at most 3,000, GitHub's cap) and whether the list was cut short."""
        files: list[ChangedFile] = []
        for page in range(1, MAX_PAGES + 1):
            items = self._json(
                "GET",
                f"/repos/{_path(full_name)}/pulls/{int(number)}/files",
                token=token,
                params={"per_page": 100, "page": page},
            )
            if not isinstance(items, list):
                raise GitHubError("github_unexpected_response")
            for item in items:
                if not isinstance(item, dict) or not isinstance(item.get("filename"), str):
                    raise GitHubError("github_unexpected_response")
                previous = item.get("previous_filename")
                files.append(
                    ChangedFile(
                        path=_text(item["filename"], 512),
                        status=_text(item.get("status"), 20),
                        previous_path=_text(previous, 512) if isinstance(previous, str) else None,
                    )
                )
            if len(items) < 100:
                return files, False
        return files, True

    def download_archive(
        self, token: str, full_name: str, sha: str, dest: Path, max_bytes: int
    ) -> int:
        """Stream the zipball of one commit into ``dest``; return its size."""
        if not _SHA.match(sha):
            raise GitHubError("github_unexpected_response")
        response = self._request("GET", f"/repos/{_path(full_name)}/zipball/{sha}", token=token)
        if response.status_code not in (301, 302, 307, 308):
            raise GitHubError("github_unexpected_response")
        location = response.headers.get("location", "")
        parts = urlsplit(location)
        if (
            parts.scheme != "https"
            or (parts.hostname or "").lower() not in self.settings.github_archive_hosts
        ):
            raise GitHubError("github_archive_redirect_refused")
        size = 0
        try:
            # No Authorization header: the temporary link carries its own access.
            with self._client.stream("GET", location) as download:
                _raise_for_status(download)
                declared = download.headers.get("content-length")
                if declared and declared.isdigit() and int(declared) > max_bytes:
                    raise GitHubError("github_archive_too_large")
                with dest.open("wb") as handle:
                    for chunk in download.iter_bytes():
                        size += len(chunk)
                        if size > max_bytes:
                            raise GitHubError("github_archive_too_large")
                        handle.write(chunk)
        except httpx2.TimeoutException as exc:
            raise GitHubError("github_timeout", transient=True) from exc
        except httpx2.HTTPError as exc:
            raise GitHubError("github_unreachable", transient=True) from exc
        if size == 0:
            raise GitHubError("github_empty_repository")
        return size

    # ------------------------------------------------------------ linking (user authorization)

    def authorize_url(self, state: str, challenge: str, redirect_uri: str) -> str:
        query = urlencode(
            {
                "client_id": self.settings.github_client_id,
                "redirect_uri": redirect_uri,
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
        )
        return f"{self._web}/login/oauth/authorize?{query}"

    def exchange_code(self, code: str, verifier: str, redirect_uri: str) -> str:
        """A user access token, used once to list the user's installations, then dropped."""
        secret = self.settings.github_client_secret
        try:
            response = self._client.post(
                f"{self._web}/login/oauth/access_token",
                data={
                    "client_id": self.settings.github_client_id,
                    "client_secret": secret.get_secret_value() if secret else "",
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "code_verifier": verifier,
                },
                headers={"Accept": "application/json"},
            )
        except httpx2.HTTPError as exc:
            raise GitHubError("github_unreachable", transient=True) from exc
        _raise_for_status(response)
        try:
            data = response.json()
        except ValueError as exc:
            raise GitHubError("github_unexpected_response") from exc
        token = data.get("access_token") if isinstance(data, dict) else None
        if not isinstance(token, str) or not token:
            raise GitHubError("github_authorization_failed")  # e.g. a used or expired code
        return token

    def user_installations(self, user_token: str) -> list[Installation]:
        """This app's installations the user can access: the documented ownership check."""
        installations: list[Installation] = []
        for page in range(1, MAX_PAGES + 1):
            data = self._json(
                "GET",
                "/user/installations",
                token=user_token,
                params={"per_page": 100, "page": page},
            )
            items = data.get("installations") if isinstance(data, dict) else None
            if not isinstance(items, list):
                raise GitHubError("github_unexpected_response")
            for item in items:
                try:
                    if int(item["app_id"]) != self.settings.github_app_id:
                        continue
                    account = item["account"]
                    installations.append(
                        Installation(
                            id=int(item["id"]),
                            account_login=_text(account["login"], 100),
                            account_type=str(item.get("target_type") or account.get("type")),
                            suspended=item.get("suspended_at") is not None,
                        )
                    )
                except (KeyError, TypeError, ValueError) as exc:
                    raise GitHubError("github_unexpected_response") from exc
            if len(items) < 100:
                break
        return installations


def pull_request_from(data: Any) -> PullRequest:
    """A pull request from the REST API or a webhook payload."""
    try:
        state = "merged" if data.get("merged_at") else str(data["state"])
        pull = PullRequest(
            number=int(data["number"]),
            title=_text(data.get("title"), 300),
            author_login=_text((data.get("user") or {}).get("login"), 100),
            state=state if state in ("open", "closed", "merged") else "closed",
            base_ref=_text(data["base"]["ref"], 255),
            head_ref=_text(data["head"]["ref"], 255),
            head_sha=str(data["head"]["sha"]),
        )
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise GitHubError("github_unexpected_response") from exc
    if not _SHA.match(pull.head_sha):
        raise GitHubError("github_unexpected_response")
    return pull


def _path(full_name: str) -> str:
    if not _NAME.match(full_name):
        raise GitHubError("github_unexpected_response")
    owner, name = full_name.split("/")
    return f"{quote(owner, safe='')}/{quote(name, safe='')}"


def _raise_for_status(response: httpx2.Response) -> None:
    status = response.status_code
    if status < 400:
        return
    if status == 401:
        raise GitHubError("github_auth_failed")
    if status in (403, 429) and (
        response.headers.get("x-ratelimit-remaining") == "0" or "retry-after" in response.headers
    ):
        raise GitHubError("github_rate_limited", transient=True)
    if status == 403:
        raise GitHubError("github_forbidden")
    if status == 404:
        raise GitHubError("github_not_found")
    if status == 409:
        raise GitHubError("github_empty_repository")
    if status >= 500:
        raise GitHubError("github_unavailable", transient=True)
    raise GitHubError("github_rejected")
