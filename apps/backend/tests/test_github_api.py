"""The GitHub integration end to end against a fake GitHub (Milestone 9; threat model T-GH-1 to
T-GH-4): linking only installations the user can access, read-only tokens that are never stored,
archive downloads that can't be redirected elsewhere, signed and de-duplicated webhooks, pull
request impact, sync failures and tenant isolation. Nothing here contacts GitHub."""

import base64
import hashlib
import hmac
import io
import json
import logging
import uuid
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx2
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import SecretStr
from sqlalchemy import Engine, text

from codeatlas.core.config import Settings
from codeatlas.github import client as github_client

pytestmark = pytest.mark.db

APP_ID = 4242
CLIENT_ID = "Iv1.testclientid"
WEBHOOK_SECRET = "test-webhook-secret-for-tests-only"
REPO_ID, OTHER_REPO_ID = 501, 502
INSTALLATION, FOREIGN_INSTALLATION = 77, 88
SHA_1, SHA_2 = "1" * 40, "2" * 40


@pytest.fixture(scope="session")
def rsa_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _pem(key: rsa.RSAPrivateKey) -> str:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


def files_at(sha: str) -> dict[str, bytes]:
    """The repository at a commit; the second commit adds a file that imports math."""
    files = {
        "src/math.ts": b"export function add(a: number, b: number) {\n  return a + b;\n}\n",
        "src/index.ts": b'import { add } from "./math";\nexport const total = add(1, 2);\n',
    }
    if sha == SHA_2:
        files["src/report.ts"] = b'import { add } from "./math";\nexport const r = add(3, 4);\n'
    return files


def zipball(sha: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        root = f"octo-demo-{sha[:7]}/"
        archive.writestr(root, b"")
        for name, data in files_at(sha).items():
            archive.writestr(root + name, data)
    return buffer.getvalue()


@dataclass
class FakeGitHub:
    """Just enough of GitHub's API, checking what CodeAtlas sends."""

    public_key: Any
    heads: dict[str, str] = field(default_factory=lambda: {"main": SHA_1})
    archive_host: str = "codeload.github.com"
    user_installations: list[int] = field(default_factory=lambda: [INSTALLATION])
    user_repositories: list[int] = field(default_factory=lambda: [REPO_ID, OTHER_REPO_ID])
    challenges: list[str] = field(default_factory=list)
    token_requests: list[dict[str, Any]] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    pulls: dict[int, dict[str, Any]] = field(default_factory=dict)
    fail_branch: int | None = None

    def repo(self, repository_id: int) -> dict[str, Any]:
        name = "octo/demo" if repository_id == REPO_ID else "octo/other"
        return {"id": repository_id, "full_name": name, "default_branch": "main", "private": True}

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        url = request.url
        path = url.path
        self.calls.append(f"{request.method} {url.host}{path}")
        if url.host == "github.com" and path == "/login/oauth/access_token":
            form = parse_qs(request.content.decode())
            verifier = form["code_verifier"][0]
            digest = hashlib.sha256(verifier.encode()).digest()
            challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
            ok = form["code"] == ["good-code"] and challenge in self.challenges
            ok = ok and form["client_secret"] == ["test-client-secret"]
            return httpx2.Response(
                200,
                json={"access_token": "ghu_user_token"}
                if ok
                else {"error": "bad_verification_code"},
            )
        if url.host == self.archive_host:
            assert "authorization" not in request.headers  # the temporary link needs no token
            return httpx2.Response(200, content=zipball(path.rsplit("/", 1)[-1]))
        auth = request.headers.get("authorization", "")
        if path == "/user/installations":
            assert auth == "Bearer ghu_user_token"
            items = [
                {
                    "id": number,
                    "app_id": APP_ID,
                    "target_type": "Organization",
                    "account": {"login": f"org{number}", "type": "Organization"},
                    "suspended_at": None,
                }
                for number in self.user_installations
            ]
            items.append({"id": 999, "app_id": 1, "account": {"login": "x"}, "target_type": "User"})
            return httpx2.Response(200, json={"total_count": len(items), "installations": items})
        if path.startswith("/user/installations/"):  # what this user can access themselves
            assert auth == "Bearer ghu_user_token"
            items = [self.repo(number) for number in self.user_repositories]
            return httpx2.Response(200, json={"repositories": items})
        if path.startswith("/app/installations/"):
            claims = jwt.decode(auth.removeprefix("Bearer "), self.public_key, algorithms=["RS256"])
            assert claims["iss"] == CLIENT_ID
            assert claims["exp"] - claims["iat"] <= 600
            installation = int(path.split("/")[3])
            self.token_requests.append(json.loads(request.content))
            return httpx2.Response(
                201, json={"token": f"ghs_secret_token_{installation}", "expires_at": "x"}
            )
        assert auth.startswith("Bearer ghs_secret_token_"), "an installation token is required"
        if path == "/installation/repositories":
            return httpx2.Response(
                200, json={"repositories": [self.repo(REPO_ID), self.repo(OTHER_REPO_ID)]}
            )
        if path.startswith("/repositories/"):
            return httpx2.Response(200, json=self.repo(int(path.rsplit("/", 1)[-1])))
        if path.startswith("/repos/octo/demo/commits/"):
            branch = path.rsplit("/", 1)[-1]
            return httpx2.Response(200, text=self.heads.get(branch, SHA_1))
        if path.startswith("/repos/octo/demo/zipball/"):
            sha = path.rsplit("/", 1)[-1]
            return httpx2.Response(
                302, headers={"location": f"https://{self.archive_host}/octo/demo/legacy.zip/{sha}"}
            )
        if path.startswith("/repos/octo/demo/pulls/"):
            parts = path.split("/")
            number = int(parts[5])
            if len(parts) == 7:  # .../files
                page = int(url.params.get("page", "1"))
                files = [{"filename": "src/math.ts", "status": "modified"}] if page == 1 else []
                return httpx2.Response(200, json=files)
            return httpx2.Response(200, json=self.pulls[number])
        return httpx2.Response(404, json={"message": "Not Found"})


def pull(number: int = 7, sha: str = SHA_2) -> dict[str, Any]:
    return {
        "number": number,
        "title": "Use add in the report",
        "user": {"login": "octocat"},
        "state": "open",
        "merged_at": None,
        "base": {"ref": "main"},
        "head": {"ref": "feature", "sha": sha},
    }


@pytest.fixture
def fake(rsa_key: rsa.RSAPrivateKey, monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    hub = FakeGitHub(public_key=rsa_key.public_key())
    transport = httpx2.MockTransport(hub.handle)
    real = github_client.GitHubApp

    def factory(settings: Settings) -> github_client.GitHubApp:
        return real(settings, transport=transport)

    import codeatlas.api.routes.github as routes
    import codeatlas.worker.jobs as jobs

    monkeypatch.setattr(routes, "GitHubApp", factory)
    monkeypatch.setattr(jobs, "GitHubApp", factory)
    original = github_client.GitHubApp.authorize_url

    def remember(self: Any, state: str, challenge: str, redirect_uri: str) -> str:
        hub.challenges.append(challenge)
        return original(self, state, challenge, redirect_uri)

    monkeypatch.setattr(github_client.GitHubApp, "authorize_url", remember)
    return hub


@pytest.fixture
def github_settings(rsa_key: rsa.RSAPrivateKey) -> dict[str, Any]:
    return {
        "github_app_id": APP_ID,
        "github_app_slug": "codeatlas-test",
        "github_client_id": CLIENT_ID,
        "github_client_secret": SecretStr("test-client-secret"),
        "github_private_key": SecretStr(_pem(rsa_key)),
        "github_webhook_secret": SecretStr(WEBHOOK_SECRET),
    }


@pytest.fixture
def db_settings(
    make_settings: Callable[..., Settings], database: Any, github_settings: dict[str, Any]
) -> Settings:
    return make_settings(database_url=SecretStr(database.app_url), **github_settings)


@pytest.fixture
def worker_for(make_worker: Any, github_settings: dict[str, Any]) -> Callable[..., Any]:
    def build(**overrides: Any) -> Any:
        return make_worker(**{**github_settings, **overrides})

    return build


def run_all(worker_for: Callable[..., Any]) -> list[tuple[str, str]]:
    """Run every queued job (and route deliveries); return (kind, outcome) pairs."""
    worker = worker_for()
    done: list[tuple[str, str]] = []
    for _ in range(20):
        worker.route_github_deliveries()
        job = worker.claim()
        if job is None:
            break
        done.append((job.kind, worker.run_job(job)))
    return done


def link(tenants: Any, client: Any = None, workspace: Any = None) -> str:
    client = client or tenants.alice
    workspace = workspace or tenants.workspace_a
    started = client.post(f"/api/v1/orgs/{workspace}/github/link")
    assert started.status_code == 200, started.text
    state: str = parse_qs(urlsplit(started.json()["authorize_url"]).query)["state"][0]
    return state


def callback(client: Any, state: str, code: str = "good-code") -> Any:
    return client.get(
        "/api/v1/github/callback", params={"state": state, "code": code}, follow_redirects=False
    )


def linked_installation(tenants: Any) -> str:
    callback(tenants.alice, link(tenants))
    status = tenants.alice.get(f"/api/v1/orgs/{tenants.workspace_a}/github").json()
    (installation,) = status["installations"]
    return str(installation["id"])


def signed(body: dict[str, Any], event: str, delivery: str | None = None) -> dict[str, Any]:
    raw = json.dumps(body).encode()
    signature = "sha256=" + hmac.new(WEBHOOK_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    return {
        "content": raw,
        "headers": {
            "X-GitHub-Event": event,
            "X-GitHub-Delivery": delivery or str(uuid.uuid4()),
            "X-Hub-Signature-256": signature,
            "Content-Type": "application/json",
        },
    }


# ---------------------------------------------------------------- not configured


@pytest.mark.parametrize("github_settings", [{}])
def test_without_an_app_the_integration_is_off(tenants: Any, fake: FakeGitHub) -> None:
    status = tenants.alice.get(f"/api/v1/orgs/{tenants.workspace_a}/github").json()
    started = tenants.alice.post(f"/api/v1/orgs/{tenants.workspace_a}/github/link")
    hook = tenants.alice.post("/api/v1/github/webhooks", **signed({}, "ping"))

    assert status == {
        "configured": False,
        "install_url": None,
        "installations": [],
        "can_manage": True,
    }
    assert started.status_code == 409
    assert started.json()["code"] == "github_not_configured"
    assert hook.status_code == 404
    assert fake.calls == []


# ---------------------------------------------------------------- linking


def test_linking_adds_only_installations_the_user_can_access(
    tenants: Any, fake: FakeGitHub
) -> None:
    started = tenants.alice.post(f"/api/v1/orgs/{tenants.workspace_a}/github/link").json()
    query = parse_qs(urlsplit(started["authorize_url"]).query)
    assert query["client_id"] == [CLIENT_ID]
    assert query["code_challenge_method"] == ["S256"]
    assert query["redirect_uri"][0].endswith("/api/v1/github/callback")

    done = callback(tenants.alice, query["state"][0])

    assert done.status_code == 303
    assert done.headers["location"] == f"/w/{tenants.workspace_a}/settings?github=linked"
    status = tenants.alice.get(f"/api/v1/orgs/{tenants.workspace_a}/github").json()
    assert [(i["installation_id"], i["account_login"]) for i in status["installations"]] == [
        (INSTALLATION, f"org{INSTALLATION}")
    ]  # the other app's installation (999) was ignored


def test_only_repositories_the_linking_user_can_access_are_offered(
    tenants: Any, fake: FakeGitHub
) -> None:
    """GitHub lists an installation to a collaborator on one repository, but the installation's
    token reads them all: the others must stay out of reach."""
    fake.user_repositories = [OTHER_REPO_ID]
    installation = linked_installation(tenants)
    base = f"/api/v1/orgs/{tenants.workspace_a}"
    project = tenants.alice.create_project(tenants.workspace_a, "Demo")

    listed = tenants.alice.get(f"{base}/github/installations/{installation}/repositories").json()
    refused = tenants.alice.put(
        f"{base}/projects/{project}/github",
        json={"installation_id": installation, "repository_id": REPO_ID},
    )

    assert [repo["id"] for repo in listed] == [OTHER_REPO_ID]
    assert (refused.status_code, refused.json()["code"]) == (409, "github_repository_unavailable")

    # Someone with more access links it too: the workspace gains what they can access.
    fake.user_repositories = [REPO_ID]
    assert callback(tenants.dave, link(tenants, tenants.dave)).status_code == 303
    allowed = tenants.alice.put(
        f"{base}/projects/{project}/github",
        json={"installation_id": installation, "repository_id": REPO_ID},
    )
    assert allowed.status_code == 201, allowed.text


@pytest.mark.parametrize("member", ["bob", "carol"])
def test_only_owners_and_admins_link(tenants: Any, fake: FakeGitHub, member: str) -> None:
    assert (
        getattr(tenants, member).post(f"/api/v1/orgs/{tenants.workspace_a}/github/link").status_code
        == 403
    )


def test_a_state_works_once_for_its_own_user_and_workspace(tenants: Any, fake: FakeGitHub) -> None:
    state = link(tenants)

    stolen = callback(tenants.dave, state)  # another admin of the same workspace
    forged = callback(tenants.alice, f"{tenants.workspace_a}.made-up-value")
    other_workspace = callback(tenants.eve, state)
    bad_code = callback(tenants.alice, link(tenants), code="wrong-code")
    first, again = callback(tenants.alice, state), callback(tenants.alice, state)

    assert stolen.headers["location"] == f"/w/{tenants.workspace_a}/settings?github=invalid_token"
    assert forged.headers["location"] == f"/w/{tenants.workspace_a}/settings?github=invalid_token"
    assert (
        other_workspace.headers["location"] == f"/w/{tenants.workspace_a}/settings?github=not_found"
    )
    assert (
        bad_code.headers["location"]
        == f"/w/{tenants.workspace_a}/settings?github=github_unavailable"
    )
    assert first.headers["location"].endswith("?github=linked")
    assert again.headers["location"] == f"/w/{tenants.workspace_a}/settings?github=invalid_token"


def test_signed_out_callbacks_go_to_sign_in(make_client: Any, fake: FakeGitHub) -> None:
    response = callback(make_client(), "x.y")

    assert response.headers["location"] == "/sign-in"


# ---------------------------------------------------------------- repositories and imports


def test_a_connected_repository_is_imported_and_analyzed(
    tenants: Any, fake: FakeGitHub, worker_for: Any, admin_engine: Engine, caplog: Any
) -> None:
    installation = linked_installation(tenants)
    project = tenants.bob.create_project(tenants.workspace_a, "Demo")
    base = f"/api/v1/orgs/{tenants.workspace_a}"

    repos = tenants.bob.get(f"{base}/github/installations/{installation}/repositories").json()
    connected = tenants.bob.put(
        f"{base}/projects/{project}/github",
        json={"installation_id": installation, "repository_id": REPO_ID},
    )
    with caplog.at_level(logging.DEBUG):
        outcomes = run_all(worker_for)

    assert [repo["full_name"] for repo in repos] == ["octo/demo", "octo/other"]
    assert connected.status_code == 201, connected.text
    assert outcomes == [("github_import", "succeeded"), ("analyze_upload", "succeeded")]
    assert all(
        request
        == {"permissions": {"contents": "read", "metadata": "read", "pull_requests": "read"}}
        for request in fake.token_requests
    )
    connection = tenants.bob.get(f"{base}/projects/{project}/github").json()["connection"]
    assert connection["last_sync_status"] == "succeeded"
    assert connection["last_synced_sha"] == SHA_1
    snapshot = tenants.bob.get(f"{base}/projects/{project}").json()["latest_snapshot"]
    tree = tenants.bob.get(f"{base}/snapshots/{snapshot['id']}/tree").json()["entries"]
    assert [entry["path"] for entry in tree] == ["src"]  # GitHub's "octo-demo-1111111/" is gone
    uploads = tenants.bob.get(f"{base}/projects/{project}/uploads").json()
    assert uploads[0]["original_filename"] == f"octo/demo@{SHA_1[:12]}.zip"

    # No token is stored anywhere or logged (T-GH-2).
    with admin_engine.connect() as conn:
        tables = (
            conn.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'"))
            .scalars()
            .all()
        )
        for table in tables:
            dump = conn.execute(
                text(f"SELECT coalesce(string_agg(t::text, ''), '') FROM \"{table}\" t")  # noqa: S608 - names from pg_tables
            ).scalar()
            assert "ghs_secret_token" not in str(dump), table
            assert "ghu_user_token" not in str(dump), table
    logged = "\n".join(f"{record.getMessage()} {record.__dict__}" for record in caplog.records)
    assert "ghs_secret_token" not in logged


def test_syncing_the_same_commit_imports_nothing(
    tenants: Any, fake: FakeGitHub, worker_for: Any
) -> None:
    installation = linked_installation(tenants)
    project = tenants.alice.create_project(tenants.workspace_a, "Demo")
    base = f"/api/v1/orgs/{tenants.workspace_a}/projects/{project}"
    tenants.alice.put(
        f"{base}/github", json={"installation_id": installation, "repository_id": REPO_ID}
    )
    run_all(worker_for)

    queued = tenants.alice.post(f"{base}/github/sync")
    outcomes = run_all(worker_for)

    assert queued.status_code == 202
    assert outcomes == [("github_import", "succeeded")]  # no new analysis
    assert len(tenants.alice.get(f"{base}/uploads").json()) == 1


def test_an_archive_redirect_to_another_host_is_refused(
    tenants: Any, fake: FakeGitHub, worker_for: Any
) -> None:
    fake.archive_host = "evil.example"
    installation = linked_installation(tenants)
    project = tenants.alice.create_project(tenants.workspace_a, "Demo")
    base = f"/api/v1/orgs/{tenants.workspace_a}/projects/{project}"
    tenants.alice.put(
        f"{base}/github", json={"installation_id": installation, "repository_id": REPO_ID}
    )

    outcomes = run_all(worker_for)

    assert outcomes == [("github_import", "failed")]
    connection = tenants.alice.get(f"{base}/github").json()["connection"]
    assert connection["last_sync_status"] == "failed"
    assert connection["last_sync_error"] == "github_archive_redirect_refused"
    assert not any("evil.example" in call for call in fake.calls)


def test_viewers_cant_connect_or_sync(tenants: Any, fake: FakeGitHub) -> None:
    installation = linked_installation(tenants)
    project = tenants.alice.create_project(tenants.workspace_a, "Demo")
    base = f"/api/v1/orgs/{tenants.workspace_a}/projects/{project}"

    connect = tenants.carol.put(
        f"{base}/github", json={"installation_id": installation, "repository_id": REPO_ID}
    )
    sync = tenants.carol.post(f"{base}/github/sync")

    assert connect.status_code == sync.status_code == 403


# ---------------------------------------------------------------- webhooks and pull requests


def connected_project(tenants: Any, worker_for: Any) -> tuple[str, str]:
    installation = linked_installation(tenants)
    project = tenants.alice.create_project(tenants.workspace_a, "Demo")
    base = f"/api/v1/orgs/{tenants.workspace_a}/projects/{project}"
    tenants.alice.put(
        f"{base}/github", json={"installation_id": installation, "repository_id": REPO_ID}
    )
    run_all(worker_for)
    return project, base


def test_webhooks_need_a_valid_signature(make_client: Any, fake: FakeGitHub) -> None:
    client = make_client()
    body = {"installation": {"id": INSTALLATION}}
    good = signed(body, "ping")
    tampered = {**good, "content": json.dumps({"installation": {"id": 1}}).encode()}
    unsigned = {**good, "headers": {**good["headers"], "X-Hub-Signature-256": ""}}

    assert client.post("/api/v1/github/webhooks", **tampered).status_code == 401
    assert client.post("/api/v1/github/webhooks", **unsigned).status_code == 401
    assert client.post("/api/v1/github/webhooks", **good).status_code == 202


def test_a_push_to_the_default_branch_imports_the_new_commit_once(
    tenants: Any, fake: FakeGitHub, worker_for: Any, make_client: Any
) -> None:
    _, base = connected_project(tenants, worker_for)
    hook = make_client()
    push = {
        "installation": {"id": INSTALLATION},
        "repository": {"id": REPO_ID},
        "ref": "refs/heads/main",
        "after": SHA_2,
    }
    other = {**push, "ref": "refs/heads/feature", "after": "3" * 40}
    fake.heads["main"] = SHA_2
    delivery = str(uuid.uuid4())

    first = hook.post("/api/v1/github/webhooks", **signed(push, "push", delivery))
    replay = hook.post("/api/v1/github/webhooks", **signed(push, "push", delivery))
    hook.post("/api/v1/github/webhooks", **signed(other, "push"))
    outcomes = run_all(worker_for)

    assert first.json() == {"status": "accepted"}
    assert replay.json() == {"status": "duplicate"}
    assert outcomes == [("github_import", "succeeded"), ("analyze_upload", "succeeded")]
    assert tenants.alice.get(f"{base}/github").json()["connection"]["last_synced_sha"] == SHA_2


def test_a_pull_request_shows_what_its_changes_affect(
    tenants: Any, fake: FakeGitHub, worker_for: Any, make_client: Any
) -> None:
    _, base = connected_project(tenants, worker_for)
    fake.pulls[7] = pull()
    event = {
        "action": "opened",
        "installation": {"id": INSTALLATION},
        "repository": {"id": REPO_ID},
        "pull_request": pull(),
    }

    make_client().post("/api/v1/github/webhooks", **signed(event, "pull_request"))
    outcomes = run_all(worker_for)

    assert outcomes == [("github_import", "succeeded"), ("analyze_upload", "succeeded")]
    (listed,) = tenants.carol.get(f"{base}/pull-requests").json()["items"]  # viewers read them
    assert (listed["number"], listed["title"], listed["status"]) == (
        7,
        "Use add in the report",
        "imported",
    )
    detail = tenants.carol.get(f"{base}/pull-requests/7").json()
    assert [item["path"] for item in detail["changed_files"]] == ["src/math.ts"]
    assert detail["impact_ready"] is True
    assert sorted(item["file"]["path"] for item in detail["dependents"]) == [
        "src/index.ts",
        "src/report.ts",
    ]
    assert detail["completeness"] in ("complete_for_static_imports", "may_be_incomplete")


def test_uninstalling_the_app_revokes_imports(
    tenants: Any, fake: FakeGitHub, worker_for: Any, make_client: Any
) -> None:
    _, base = connected_project(tenants, worker_for)
    event = {"action": "deleted", "installation": {"id": INSTALLATION}}

    make_client().post("/api/v1/github/webhooks", **signed(event, "installation"))
    run_all(worker_for)
    sync = tenants.alice.post(f"{base}/github/sync")
    outcomes = run_all(worker_for)

    status = tenants.alice.get(f"/api/v1/orgs/{tenants.workspace_a}/github").json()
    assert status["installations"][0]["status"] == "deleted"
    assert sync.status_code == 202
    assert outcomes == [("github_import", "failed")]
    connection = tenants.alice.get(f"{base}/github").json()["connection"]
    assert connection["last_sync_error"] == "github_installation_inactive"


def test_a_webhook_only_touches_workspaces_linked_to_its_installation(
    tenants: Any, fake: FakeGitHub, worker_for: Any, make_client: Any
) -> None:
    """Workspace B linked a different installation; A's push must not queue anything in B."""
    connected_project(tenants, worker_for)
    fake.user_installations = [FOREIGN_INSTALLATION]
    callback(tenants.eve, link(tenants, tenants.eve, tenants.workspace_b))
    b_project = tenants.eve.create_project(tenants.workspace_b, "B")
    b_installation = tenants.eve.get(f"/api/v1/orgs/{tenants.workspace_b}/github").json()[
        "installations"
    ][0]["id"]
    tenants.eve.put(
        f"/api/v1/orgs/{tenants.workspace_b}/projects/{b_project}/github",
        json={"installation_id": b_installation, "repository_id": REPO_ID},
    )
    run_all(worker_for)
    push = {
        "installation": {"id": INSTALLATION},
        "repository": {"id": REPO_ID},
        "ref": "refs/heads/main",
        "after": SHA_2,
    }
    fake.heads["main"] = SHA_2

    make_client().post("/api/v1/github/webhooks", **signed(push, "push"))
    run_all(worker_for)

    b_connection = tenants.eve.get(
        f"/api/v1/orgs/{tenants.workspace_b}/projects/{b_project}/github"
    ).json()["connection"]
    assert b_connection["last_synced_sha"] == SHA_1  # untouched by A's installation


def test_the_worker_sees_only_the_named_installations_rows(
    tenants: Any, fake: FakeGitHub, worker_for: Any, database: Any
) -> None:
    import psycopg

    from codeatlas.db.bootstrap import libpq_url

    linked_installation(tenants)
    with psycopg.connect(libpq_url(database.worker_url)) as conn:
        none = conn.execute("SELECT count(*) FROM github_installations").fetchone()
        conn.execute(
            "SELECT set_config('app.github_installation_id', %s, true)", (str(INSTALLATION),)
        )
        named = conn.execute("SELECT count(*) FROM github_installations").fetchone()
        conn.execute(
            "SELECT set_config('app.github_installation_id', %s, true)",
            (str(FOREIGN_INSTALLATION),),
        )
        other = conn.execute("SELECT count(*) FROM github_installations").fetchone()

    assert (none, named, other) == ((0,), (1,), (0,))
