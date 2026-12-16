"""List local persona/emotion WAV fixtures without storing them in tests."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Iterator


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_ROOT = REPOSITORY_ROOT / "personas"


def list_fixtures(root: Path = REPOSITORY_ROOT, persona: str | None = None) -> Iterator[tuple[str, Path]]:
    fixture_root = root / "personas"
    catalog = json.loads((fixture_root / "catalog.json").read_text(encoding="utf-8"))
    allowed_emotions = set(catalog.get("emotion_ids", []))
    for directory in sorted(path for path in fixture_root.iterdir() if path.is_dir()):
        if persona and directory.name != persona:
            continue
        for path in sorted(directory.glob("*.wav")):
            if not allowed_emotions or path.stem in allowed_emotions:
                yield directory.name, path


def main(argv: list[str] | None = None) -> int:
    catalog = json.loads((FIXTURE_ROOT / "catalog.json").read_text(encoding="utf-8"))
    personas = sorted(path.name for path in FIXTURE_ROOT.iterdir()
                      if path.is_dir() and path.name != "default")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--persona", choices=personas, help="limit output to one persona directory")
    parser.add_argument("--paths-only", action="store_true", help="print paths for shell use")
    args = parser.parse_args(argv)
    found = list(list_fixtures(persona=args.persona))
    if not found:
        print("No persona WAV files found. See personas/README.md.")
        return 1
    for persona_id, path in found:
        print(path.relative_to(REPOSITORY_ROOT) if args.paths_only else
              f"{persona_id}\t{path.stem}\t{path.relative_to(REPOSITORY_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
