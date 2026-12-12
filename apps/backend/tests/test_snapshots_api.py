"""Snapshot persistence and exploration (PRD FR-EXP-1 to 3, FR-SRCH-1, FR-GRAPH-1, FR-IMP-1,
AC-10; SYSTEM_DESIGN §10; threat model T-TEN-4, T-WEB-3). Archives are analyzed by the real
worker and sandbox, then explored through the API."""

import io
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import Engine, text

from codeatlas.core.errors import QueryTimeoutError
from codeatlas.snapshots import queries

pytestmark = pytest.mark.db

REPOSITORIES = (
    Path(__file__).resolve().parents[3] / "analysis" / "tests" / "fixtures" / "repositories"
)
FIXED_TIME = (2026, 1, 1, 0, 0, 0)


def zip_files(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, files[name])
    return buffer.getvalue()


def zip_repository(name: str) -> bytes:
    root = REPOSITORIES / name
    return zip_files(
        {
            path.relative_to(root).as_posix(): path.read_bytes()
            for path in root.rglob("*")
            if path.is_file()
        }
    )


@dataclass(frozen=True)
class Analyzed:
    workspace: Any
    project: str
    snapshot: str
    client: Any

    def get(self, suffix: str = "", **params: Any) -> Any:
        response = self.client.get(
            f"/api/v1/orgs/{self.workspace}/snapshots/{self.snapshot}{suffix}", params=params
        )
        assert response.status_code == 200, response.text
        return response.json()


def analyze(
    tenants: Any, make_worker: Any, content: bytes, name: str, *, owner: str = "alice"
) -> Analyzed:
    client = getattr(tenants, owner)
    workspace = tenants.workspace_a if owner == "alice" else tenants.workspace_b
    project = client.create_project(workspace, name)
    accepted = client.upload(workspace, project, content)
    assert accepted.status_code == 202, accepted.text
    worker = make_worker()
    job = worker.claim()
    assert job is not None
    assert worker.run_job(job) == "succeeded"
    return Analyzed(workspace, str(project), accepted.json()["snapshot_id"], client)


@pytest.fixture
def monorepo(tenants: Any, make_worker: Any) -> Analyzed:
    return analyze(tenants, make_worker, zip_repository("ts_monorepo"), "Monorepo")


def file_id(analyzed: Analyzed, path: str) -> str:
    folder = path.rsplit("/", 1)[0] if "/" in path else ""
    entries = analyzed.get("/tree", path=folder, limit=200)["entries"]
    (match,) = [entry for entry in entries if entry["path"] == path]
    return str(match["id"])


def symbol_id(analyzed: Analyzed, qualified: str, path: str) -> str:
    hits = analyzed.get("/symbols", q=qualified.rsplit(".", 1)[-1], limit=200)["items"]
    (match,) = [
        hit for hit in hits if hit["qualified_name"] == qualified and hit["file"]["path"] == path
    ]
    return str(match["id"])


# ---------------------------------------------------------------- persistence


def test_a_finished_analysis_is_stored_as_rows(monorepo: Analyzed, admin_engine: Engine) -> None:
    stats = monorepo.get()["snapshot"]["stats"]
    counts = {}
    with admin_engine.connect() as connection:
        for table in (
            "snapshot_files",
            "symbols",
            "dependency_edges",
            "symbol_references",
            "diagnostics",
        ):
            counts[table] = connection.execute(
                text(f"SELECT count(*) FROM {table} WHERE snapshot_id = :id"),  # noqa: S608 - fixed names
                {"id": monorepo.snapshot},
            ).scalar_one()
        root = connection.execute(
            text(
                "SELECT file_count FROM snapshot_directories WHERE snapshot_id = :id AND path = ''"
            ),
            {"id": monorepo.snapshot},
        ).scalar_one()
        stored = connection.execute(
            text("SELECT count(*) FROM snapshot_files WHERE snapshot_id = :id AND has_content"),
            {"id": monorepo.snapshot},
        ).scalar_one()

    assert counts == {
        "snapshot_files": stats["files"],
        "symbols": stats["symbols"],
        "dependency_edges": stats["edges"],
        "symbol_references": stats["references"],
        "diagnostics": stats["diagnostics"],
    }
    assert root == stats["files"]
    assert stored == stats["statuses"]["analyzed"] + stats["statuses"].get("parse_error", 0)


def test_blobs_are_shared_within_a_workspace_and_removed_with_their_last_project(
    app: FastAPI, tenants: Any, make_worker: Any, admin_engine: Engine
) -> None:
    content = zip_files({"a.py": b"def a():\n    return 1\n", "b.py": b"import a\n"})
    first = analyze(tenants, make_worker, content, "First")
    second = analyze(tenants, make_worker, content, "Second")
    foreign = analyze(tenants, make_worker, content, "Foreign", owner="eve")

    def blob_rows() -> dict[str, int]:
        with admin_engine.connect() as connection:
            rows = connection.execute(
                text("SELECT organization_id::text, count(*) FROM blobs GROUP BY organization_id")
            ).all()
        return {row[0]: row[1] for row in rows}

    assert blob_rows() == {str(first.workspace): 2, str(foreign.workspace): 2}  # T-TEN-4
    root = app.state.settings.blob_store_root
    assert len(list((root / "orgs" / str(first.workspace) / "blobs").iterdir())) == 2

    for analyzed in (first, second):
        deleted = tenants.alice.delete(
            f"/api/v1/orgs/{first.workspace}/projects/{analyzed.project}"
        )
        assert deleted.status_code == 204
        worker = make_worker()
        job = worker.claim()
        assert job is not None
        assert worker.run_job(job) == "succeeded"
        remaining = blob_rows().get(str(first.workspace), 0)
        assert remaining == (2 if analyzed is first else 0)  # still used by the second project
    assert list((root / "orgs" / str(first.workspace) / "blobs").iterdir()) == []
    assert blob_rows() == {str(foreign.workspace): 2}


# ---------------------------------------------------------------- history, summary, tree


def test_history_and_summary(monorepo: Analyzed, tenants: Any, make_worker: Any) -> None:
    again = monorepo.client.upload(
        monorepo.workspace, monorepo.project, zip_repository("ts_monorepo")
    )
    assert again.status_code == 202, again.text
    base = f"/api/v1/orgs/{monorepo.workspace}/projects/{monorepo.project}/snapshots"

    first_page = tenants.carol.get(base, params={"limit": 1}).json()  # a viewer may read
    second_page = tenants.carol.get(
        base, params={"limit": 1, "cursor": first_page["next_cursor"]}
    ).json()

    assert [item["status"] for item in first_page["items"]] == ["pending"]
    assert [item["id"] for item in second_page["items"]] == [monorepo.snapshot]
    assert second_page["next_cursor"] is None
    detail = monorepo.get()
    summary = detail["summary"]
    assert summary["most_depended_on"][0]["path"] == "src/utils/math.ts"
    assert summary["most_depended_on"][0]["value"] == 4
    assert {item["name"] for item in summary["external_packages"]} == {
        "fs",
        "path",
        "react",
        "lodash",
    }
    assert {(item["code"], item["count"]) for item in summary["diagnostics"]} == {
        ("config_unreadable", 1),
        ("syntax_error", 1),
        ("minified_file", 1),
    }


def test_a_snapshot_without_results_cant_be_explored(tenants: Any) -> None:
    project = tenants.alice.create_project(tenants.workspace_a, "Waiting")
    accepted = tenants.alice.upload(tenants.workspace_a, project, zip_files({"a.py": b"x = 1\n"}))
    snapshot = accepted.json()["snapshot_id"]
    base = f"/api/v1/orgs/{tenants.workspace_a}/snapshots/{snapshot}"

    assert tenants.alice.get(base).json()["summary"] is None
    refused = tenants.alice.get(base + "/tree")
    assert refused.status_code == 409
    assert refused.json()["code"] == "snapshot_not_ready"


def test_the_tree_lists_folders_then_files_page_by_page(monorepo: Analyzed) -> None:
    root = monorepo.get("/tree")
    assert root["directory"]["path"] == ""
    assert [(entry["kind"], entry["name"]) for entry in root["entries"]] == [
        ("directory", "packages"),
        ("directory", "src"),
        ("file", "package.json"),
        ("file", "tsconfig.json"),
    ]

    seen, cursor = [], None
    while True:
        page = monorepo.get("/tree", path="src/", limit=2, **({"cursor": cursor} if cursor else {}))
        seen += [entry["name"] for entry in page["entries"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert seen == [
        "components",
        "utils",
        "broken.ts",
        "index.ts",
        "legacy.cjs",
        "types.ts",
        "vendor.min.js",
    ]
    missing = monorepo.client.get(
        f"/api/v1/orgs/{monorepo.workspace}/snapshots/{monorepo.snapshot}/tree",
        params={"path": "nope"},
    )
    assert missing.status_code == 404


# ---------------------------------------------------------------- files and content


def test_module_detail_shows_imports_and_importers(monorepo: Analyzed) -> None:
    math = monorepo.get(f"/files/{file_id(monorepo, 'src/utils/math.ts')}")
    entry = monorepo.get(f"/files/{file_id(monorepo, 'src/index.ts')}")

    assert [item["qualified_name"] for item in math["symbols"]] == [
        "add",
        "square",
        "multiply",
        "Calculator",
        "Calculator.total",
        "Calculator.push",
    ]
    assert math["imports"] == []
    assert sorted(item["source"]["path"] for item in math["importers"]) == [
        "src/broken.ts",
        "src/components/Button.tsx",
        "src/index.ts",
        "src/legacy.cjs",
    ]
    assert math["importers_total"] == 4
    assert math["file"]["complexity"] == {"max": 1, "total": 4, "approximate": True}
    resolutions = {(item["specifier"], item["resolution"]) for item in entry["imports"]}
    assert ("./polyfills", "unresolved") in resolutions
    assert ("", "dynamic") in resolutions
    (polyfills,) = [item for item in entry["imports"] if item["specifier"] == "./polyfills"]
    assert polyfills["resolution_note"] == "No matching file in the archive."
    assert polyfills["target"] is None


def test_file_content_is_returned_as_text_inside_json(tenants: Any, make_worker: Any) -> None:
    big = "".join(f"v{index} = {index * 7919 % 100003}\n" for index in range(80_000)).encode()
    analyzed = analyze(
        tenants,
        make_worker,
        zip_files(
            {
                "latin.py": "# -*- coding: latin-1 -*-\nNAME = 'café'\r\n".encode("latin-1"),
                "page.tsx": b"export const Page = () => <script>alert(1)</script>;\n",
                "README.md": b"# Read me\n",
                "big.py": big,
            }
        ),
        "Contents",
    )

    latin = analyzed.client.get(
        f"/api/v1/orgs/{analyzed.workspace}/snapshots/{analyzed.snapshot}/files/"
        f"{file_id(analyzed, 'latin.py')}/content"
    )
    page = analyzed.get(f"/files/{file_id(analyzed, 'page.tsx')}/content")
    readme = analyzed.get(f"/files/{file_id(analyzed, 'README.md')}/content")
    oversized = analyzed.get(f"/files/{file_id(analyzed, 'big.py')}/content")

    assert latin.headers["content-type"].startswith("application/json")  # T-WEB-3
    assert latin.json()["text"] == "# -*- coding: latin-1 -*-\nNAME = 'café'\n"
    assert latin.json()["line_count"] == 2
    assert page["text"] == "export const Page = () => <script>alert(1)</script>;\n"
    assert (readme["available"], readme["reason"], readme["text"]) == (
        False,
        "skipped_unsupported",
        None,
    )
    assert (oversized["available"], oversized["reason"]) == (False, "skipped_size")


# ---------------------------------------------------------------- symbols


def test_symbol_search_orders_matches_and_filters(monorepo: Analyzed) -> None:
    def names(**params: Any) -> list[tuple[str, str]]:
        return [
            (hit["qualified_name"], hit["match"])
            for hit in monorepo.get("/symbols", **params)["items"]
        ]

    assert names(q="button") == [
        ("Button", "exact"),
        ("ButtonProps", "prefix"),
        ("IconButton", "substring"),
    ]
    # pg_trgm splits words at the dot, so "push" is similar enough to "calc.push".
    assert ("Calculator.push", "fuzzy") in names(q="calc.push")
    assert names(q="Calculator.p")[0] == ("Calculator.push", "qualified")
    assert ("Calculator", "fuzzy") in names(q="Calculatr")
    assert names(kind=["interface"]) == [("Polygon", "all"), ("Shape", "all")]
    assert names(path_prefix="packages/") == [("theme", "all")]
    assert names(language="javascript") == [("legacyTotal", "all"), ("lodash", "all")]
    assert names(q="a", exported=False) == [
        ("legacyTotal", "substring"),
        ("lodash", "substring"),
        ("Calculator.total", "substring"),
        ("Calculator.push", "qualified"),
    ]
    refused = monorepo.client.get(
        f"/api/v1/orgs/{monorepo.workspace}/snapshots/{monorepo.snapshot}/symbols",
        params={"cursor": "not-a-cursor"},
    )
    assert refused.status_code == 422


def test_paging_through_10000_symbols_returns_each_exactly_once(
    tenants: Any, make_worker: Any
) -> None:
    """PRD AC-10."""
    files = {
        f"module{index}.py": "".join(
            f"def f{index}_{number}():\n    pass\n" for number in range(1000)
        ).encode()
        for index in range(10)
    }
    analyzed = analyze(tenants, make_worker, zip_files(files), "Many symbols")

    seen: list[str] = []
    cursor = None
    pages = 0
    while True:
        params: dict[str, Any] = {"limit": 200}
        if cursor:
            params["cursor"] = cursor
        page = analyzed.get("/symbols", **params)
        seen += [hit["id"] for hit in page["items"]]
        pages += 1
        cursor = page["next_cursor"]
        if cursor is None:
            break

    assert len(seen) == 10_000
    assert len(set(seen)) == 10_000
    assert pages == 50


def test_symbol_detail_shows_approximate_references(monorepo: Analyzed) -> None:
    add = monorepo.get(f"/symbols/{symbol_id(monorepo, 'add', 'src/utils/math.ts')}")
    calculator = monorepo.get(f"/symbols/{symbol_id(monorepo, 'Calculator', 'src/utils/math.ts')}")
    push = monorepo.get(f"/symbols/{symbol_id(monorepo, 'Calculator.push', 'src/utils/math.ts')}")

    assert add["references_are_approximate"] is True
    callers = sorted(
        (item["symbol"]["file"]["path"], item["symbol"]["qualified_name"], item["confidence"])
        for item in add["references_in"]
    )
    assert callers == [
        ("src/broken.ts", "before", "import_match"),
        ("src/index.ts", "main", "import_match"),
        ("src/legacy.cjs", "legacyTotal", "import_match"),
        ("src/utils/math.ts", "Calculator.push", "name_match"),
    ]
    assert add["references_in_total"] == 4
    assert [item["qualified_name"] for item in calculator["children"]] == [
        "Calculator.total",
        "Calculator.push",
    ]
    assert push["parent"]["qualified_name"] == "Calculator"
    assert [
        (item["name"], item["symbol"]["qualified_name"]) for item in push["references_out"]
    ] == [("add", "add")]


def test_diagnostics_page_and_filter(monorepo: Analyzed) -> None:
    every = monorepo.get("/diagnostics")["items"]
    first = monorepo.get("/diagnostics", limit=1)
    rest = monorepo.get("/diagnostics", cursor=first["next_cursor"])["items"]
    errors = monorepo.get("/diagnostics", severity="error")["items"]

    assert [item["id"] for item in first["items"] + rest] == [item["id"] for item in every]
    assert [(item["file"]["path"], item["code"]) for item in errors] == [
        ("src/broken.ts", "syntax_error")
    ]


# ---------------------------------------------------------------- graph


MONOREPO_FILE_EDGES = {
    ("file:src/broken.ts", "file:src/utils/math.ts", 1),
    ("file:src/components/Button.tsx", "file:src/utils/math.ts", 1),
    ("file:src/components/index.ts", "file:src/components/Button.tsx", 1),
    ("file:src/index.ts", "file:src/utils/math.ts", 1),
    ("file:src/index.ts", "file:src/types.ts", 2),
    ("file:src/index.ts", "file:src/components/index.ts", 1),
    ("file:src/index.ts", "file:packages/ui/src/index.ts", 1),
    ("file:src/legacy.cjs", "file:src/utils/math.ts", 1),
}


def edges_of(graph: dict[str, Any]) -> set[tuple[str, str, int]]:
    return {(edge["source"], edge["target"], edge["weight"]) for edge in graph["edges"]}


def test_the_file_graph_holds_exactly_the_verified_edges(monorepo: Analyzed) -> None:
    """PRD AC-10: expected nodes and edges for a fixture."""
    graph = monorepo.get("/graph", level="file")

    assert graph["schema_version"] == "graph.v1"
    assert [node["id"] for node in graph["nodes"]] == [
        "file:packages/ui/src/index.ts",
        "file:src/broken.ts",
        "file:src/components/Button.tsx",
        "file:src/components/index.ts",
        "file:src/index.ts",
        "file:src/legacy.cjs",
        "file:src/types.ts",
        "file:src/utils/math.ts",
    ]
    assert edges_of(graph) == MONOREPO_FILE_EDGES
    (types_edge,) = [edge for edge in graph["edges"] if edge["target"] == "file:src/types.ts"]
    assert types_edge["import_kinds"] == ["reexport", "type_only_import"]
    assert graph["truncated"] is False
    assert {(item["code"], item["count"]) for item in graph["warnings"]} == {
        ("unresolved_imports_present", 1),
        ("dynamic_imports_present", 1),
        ("files_not_fully_parsed", 1),
        ("external_imports_hidden", 4),
    }
    math = next(node for node in graph["nodes"] if node["id"] == "file:src/utils/math.ts")
    assert (math["metrics"]["fan_in"], math["metrics"]["fan_out"]) == (4, 0)
    assert (
        next(node for node in graph["nodes"] if node["id"] == "file:src/broken.ts")["status"]
        == "parse_error"
    )


def test_the_directory_graph_rolls_file_edges_up(monorepo: Analyzed) -> None:
    graph = monorepo.get("/graph")

    assert [node["id"] for node in graph["nodes"]] == [
        "dir:packages/ui/src",
        "dir:src",
        "dir:src/components",
        "dir:src/utils",
    ]
    assert edges_of(graph) == {
        ("dir:src", "dir:src/utils", 3),
        ("dir:src", "dir:src/components", 1),
        ("dir:src", "dir:packages/ui/src", 1),
        ("dir:src/components", "dir:src/utils", 1),
    }
    folders = {node["id"]: node for node in graph["nodes"]}
    assert folders["dir:src"]["metrics"]["internal_edges"] == 2
    assert folders["dir:src/components"]["metrics"]["files"] == 2
    assert folders["dir:src"]["languages"] == {"javascript": 1, "typescript": 3}


def test_external_packages_focus_and_caps(monorepo: Analyzed) -> None:
    external = monorepo.get("/graph", level="file", include_external="true")
    focused = monorepo.get("/graph", level="file", focus="file:src/utils/math.ts", depth=1)
    capped = monorepo.get("/graph", level="file", max_nodes=3)

    assert {node["id"] for node in external["nodes"] if node["kind"] == "external"} == {
        "ext:fs",
        "ext:path",
        "ext:react",
        "ext:lodash",
    }
    assert ("file:src/legacy.cjs", "ext:lodash", 1) in edges_of(external)
    assert "external_imports_hidden" not in {item["code"] for item in external["warnings"]}
    assert [node["id"] for node in focused["nodes"]] == [
        "file:src/broken.ts",
        "file:src/components/Button.tsx",
        "file:src/index.ts",
        "file:src/legacy.cjs",
        "file:src/utils/math.ts",
    ]
    assert len(focused["edges"]) == 4
    assert [node["id"] for node in capped["nodes"]] == [
        "file:src/components/Button.tsx",
        "file:src/index.ts",
        "file:src/utils/math.ts",
    ]
    assert capped["truncated"] is True
    assert capped["counts"] == {"nodes": 3, "edges": 2, "omitted_nodes": 5, "omitted_edges": 6}
    unknown = monorepo.client.get(
        f"/api/v1/orgs/{monorepo.workspace}/snapshots/{monorepo.snapshot}/graph",
        params={"focus": "file:nope.ts"},
    )
    assert unknown.status_code == 422


# ---------------------------------------------------------------- impact


def test_impact_lists_dependents_with_evidence_and_caveats(monorepo: Analyzed) -> None:
    math_id = file_id(monorepo, "src/utils/math.ts")
    impact = monorepo.get("/impact", file=math_id)
    shallow = monorepo.get("/impact", file=math_id, depth=1)
    by_symbol = monorepo.get("/impact", symbol=symbol_id(monorepo, "add", "src/utils/math.ts"))

    assert impact["schema_version"] == "impact.v1"
    assert impact["granularity"] == "file"
    assert [(item["file"]["path"], item["distance"]) for item in impact["dependents"]] == [
        ("src/broken.ts", 1),
        ("src/components/Button.tsx", 1),
        ("src/index.ts", 1),
        ("src/legacy.cjs", 1),
        ("src/components/index.ts", 2),
    ]
    assert impact["dependents"][-1]["via"] == [
        "src/components/index.ts",
        "src/components/Button.tsx",
        "src/utils/math.ts",
    ]
    assert impact["completeness"] == "may_be_incomplete"
    assert {item["code"] for item in impact["reasons"]} == {
        "unresolved_imports_present",
        "dynamic_imports_present",
        "files_not_fully_parsed",
    }
    assert len(shallow["dependents"]) == 4
    assert ("depth_limit_reached", 1) in {
        (item["code"], item["count"]) for item in shallow["reasons"]
    }
    assert [target["path"] for target in by_symbol["targets"]] == ["src/utils/math.ts"]
    assert [
        (use["symbol"]["file"]["path"], use["symbol"]["qualified_name"], use["confidence"])
        for use in by_symbol["symbol_references"]
    ] == [
        ("src/broken.ts", "before", "import_match"),
        ("src/index.ts", "main", "import_match"),
        ("src/legacy.cjs", "legacyTotal", "import_match"),
        ("src/utils/math.ts", "Calculator.push", "name_match"),
    ]


def test_impact_on_a_clean_snapshot_is_complete_for_static_imports(
    tenants: Any, make_worker: Any
) -> None:
    analyzed = analyze(
        tenants,
        make_worker,
        zip_files(
            {
                "core.py": b"def run():\n    return 1\n",
                "service.py": b"from core import run\n",
                "api.py": b"import service\n",
            }
        ),
        "Clean",
    )

    impact = analyzed.get("/impact", file=file_id(analyzed, "core.py"))

    assert [(item["file"]["path"], item["distance"]) for item in impact["dependents"]] == [
        ("service.py", 1),
        ("api.py", 2),
    ]
    assert impact["completeness"] == "complete_for_static_imports"
    assert impact["reasons"] == []


def test_impact_input_is_validated(monorepo: Analyzed) -> None:
    base = f"/api/v1/orgs/{monorepo.workspace}/snapshots/{monorepo.snapshot}/impact"

    assert monorepo.client.get(base).status_code == 422
    unknown = monorepo.client.get(base, params={"file": "01939a6e-4c1b-7c3a-9a54-2f0d3f5b8e11"})
    assert unknown.status_code == 404


def test_slow_queries_are_stopped_and_reported(app: FastAPI) -> None:
    """Threat model T-API-4: exploration queries run under a statement timeout, and hitting it
    becomes a domain error the API answers with 503."""
    with app.state.session_factory() as db:
        queries.limit_queries(db, 100)
        with pytest.raises(QueryTimeoutError):
            queries.run_bounded(lambda: db.execute(text("SELECT pg_sleep(2)")).all())
