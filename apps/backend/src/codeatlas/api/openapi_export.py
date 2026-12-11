"""Write the API's OpenAPI document to a file: ``codeatlas-openapi <path>``.

The web app generates its TypeScript types from this file, and CI fails if either drifts from
the code. The app is built with throwaway settings; no database connection is made.
"""

import argparse
import json
from pathlib import Path

from pydantic import SecretStr

from codeatlas.api.app import create_app
from codeatlas.core.config import Environment, settings_from_values

_UNUSED_DATABASE_URL = "postgresql+psycopg://openapi-export@127.0.0.1:1/unused"


def render_openapi() -> str:
    # Explicit settings: the document must not depend on the environment it's generated in.
    settings = settings_from_values(
        {
            "env": Environment.TEST,
            "database_url": SecretStr(_UNUSED_DATABASE_URL),
            "csrf_secret": SecretStr("openapi-export-only-" + "x" * 32),
            "password_hash_memory_kib": 64,
        }
    )
    schema = create_app(settings).openapi()
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="codeatlas-openapi", description=__doc__)
    parser.add_argument("output", type=Path, help="where to write openapi.json")
    args = parser.parse_args(argv)
    output: Path = args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render_openapi(), encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
