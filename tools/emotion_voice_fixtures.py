"""List local premade emotion WAVs without storing them in the tests tree."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Iterator


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CATALOG = REPOSITORY_ROOT / "test-assets" / "voices" / "emotions" / "catalog.json"


def list_fixtures(root: Path = REPOSITORY_ROOT, dataset: str | None = None) -> Iterator[tuple[str, Path]]:
    catalog_path = root / "test-assets" / "voices" / "emotions" / "catalog.json"
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    for item in catalog.get("datasets", []):
        dataset_id = item["id"]
        if dataset and dataset_id != dataset:
            continue
        directory = root / "test-assets" / "voices" / "emotions" / item["directory"]
        for path in sorted(directory.glob("*.wav")):
            yield dataset_id, path


def main(argv: list[str] | None = None) -> int:
    catalog = json.loads(DEFAULT_CATALOG.read_text(encoding="utf-8"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", choices=[item["id"] for item in catalog["datasets"]])
    parser.add_argument("--paths-only", action="store_true", help="print paths for shell use")
    args = parser.parse_args(argv)
    found = list(list_fixtures(dataset=args.dataset))
    if not found:
        print("No local emotion WAV fixtures found. See test-assets/voices/emotions/README.md.")
        return 1
    for dataset_id, path in found:
        print(path.relative_to(REPOSITORY_ROOT) if args.paths_only else f"{dataset_id}\t{path.relative_to(REPOSITORY_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
