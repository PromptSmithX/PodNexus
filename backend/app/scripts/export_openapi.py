import json
from pathlib import Path

from app.api.main import create_app


def main() -> None:
    output = Path(__file__).resolve().parents[2] / "openapi.json"
    output.write_text(
        json.dumps(create_app().openapi(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


if __name__ == "__main__":
    main()
