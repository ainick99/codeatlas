from fastapi import Query
from fastapi.testclient import TestClient

from codeatlas.api.app import create_app
from codeatlas.core.config import Settings

PROBLEM_JSON = "application/problem+json"


def test_unknown_route_returns_problem_json(client: TestClient) -> None:
    response = client.get("/api/does-not-exist")

    assert response.status_code == 404
    assert response.headers["content-type"] == PROBLEM_JSON
    body = response.json()
    assert body["code"] == "not_found"
    assert body["title"] == "Not Found"
    assert body["request_id"] == response.headers["x-request-id"]


def test_wrong_method_returns_problem_json(client: TestClient) -> None:
    response = client.post("/api/healthz")

    assert response.status_code == 405
    assert response.json()["code"] == "method_not_allowed"


def test_validation_errors_do_not_echo_submitted_values(settings: Settings) -> None:
    app = create_app(settings)

    @app.get("/api/test-validation")
    def validate(limit: int = Query(ge=1, le=10)) -> dict[str, int]:
        return {"limit": limit}

    with TestClient(app, base_url="http://localhost") as client:
        response = client.get("/api/test-validation", params={"limit": "secret-value"})

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert body["errors"][0]["location"] == ["query", "limit"]
    assert "secret-value" not in response.text


def test_unhandled_errors_return_a_generic_problem_with_request_id(settings: Settings) -> None:
    app = create_app(settings)

    @app.get("/api/test-crash")
    def crash() -> None:
        raise RuntimeError("internal detail that must not leak")

    with TestClient(app, base_url="http://localhost") as client:
        response = client.get("/api/test-crash")

    assert response.status_code == 500
    assert response.headers["content-type"] == PROBLEM_JSON
    body = response.json()
    assert body["code"] == "internal_error"
    assert body["request_id"] == response.headers["x-request-id"]
    assert "internal detail" not in response.text


def test_the_contract_documents_errors_as_problem_details(settings: Settings) -> None:
    schema = create_app(settings).openapi()
    problem = {PROBLEM_JSON: {"schema": {"$ref": "#/components/schemas/Problem"}}}
    errors = {
        (method.upper(), path, status): response
        for path, operations in schema["paths"].items()
        for method, operation in operations.items()
        for status, response in operation["responses"].items()
        if status.startswith("4")
    }

    assert len(errors) > 40  # the walk really covers the API
    assert [key for key, response in errors.items() if response.get("content") != problem] == []
    assert "HTTPValidationError" not in schema["components"]["schemas"]
    assert {"Problem", "FieldError"} <= set(schema["components"]["schemas"])
    # Readiness keeps its own body for 503: only problem responses are rewritten.
    readiness = schema["paths"]["/api/readyz"]["get"]["responses"]["503"]
    assert readiness["content"]["application/json"]["schema"]["$ref"].endswith("ReadinessResponse")


def test_each_route_lists_the_errors_it_can_return(settings: Settings) -> None:
    paths = create_app(settings).openapi()["paths"]

    def statuses(method: str, path: str) -> set[str]:
        return set(paths[path][method]["responses"])

    assert statuses("get", "/api/v1/me") == {"200", "401"}
    assert statuses("post", "/api/v1/auth/login") == {"200", "401", "403", "422", "429"}
    assert statuses("delete", "/api/v1/orgs/{workspace_id}/members/{user_id}") == {
        "204",
        "401",
        "403",
        "404",
        "409",
        "422",
    }
