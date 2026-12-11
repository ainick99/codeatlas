import json
from pathlib import Path

from codeatlas.api.openapi_export import main, render_openapi


def test_export_is_deterministic_and_lists_operations_endpoints(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "openapi.json"

    assert main([str(target)]) == 0

    text = target.read_text(encoding="utf-8")
    assert text == render_openapi()
    schema = json.loads(text)
    assert schema["info"]["title"] == "CodeAtlas Cloud Studio API"
    assert {"/api/healthz", "/api/readyz"} <= set(schema["paths"])
