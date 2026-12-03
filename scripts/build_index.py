"""scripts/build_index.py — End-to-end ingestion and ChromaDB index build.

Usage::

    python scripts/build_index.py [--sources data/sources.yaml] [--chroma data/chroma_db]

Reads sources.yaml, parses every source with Docling, chunks and embeds with
ibm-granite/granite-embedding-278m-multilingual, stores in ChromaDB, and
writes data/index_manifest.json.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# Make the workspace root importable regardless of CWD
# ---------------------------------------------------------------------------
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.ingest.ingest import load_sources, ingest_sources  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("build_index")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Build the StayCovered ChromaDB index.")
    p.add_argument(
        "--sources",
        default="data/sources.yaml",
        help="Path to sources.yaml (default: data/sources.yaml)",
    )
    p.add_argument(
        "--chroma",
        default="data/chroma_db",
        help="ChromaDB persist directory (default: data/chroma_db)",
    )
    p.add_argument(
        "--manifest",
        default="data/index_manifest.json",
        help="Output path for index_manifest.json (default: data/index_manifest.json)",
    )
    return p.parse_args()


def main() -> None:
    args = parse_args()

    sources_path = _REPO_ROOT / args.sources
    chroma_path = _REPO_ROOT / args.chroma
    manifest_path = _REPO_ROOT / args.manifest

    logger.info("Loading sources from %s", sources_path)
    sources = load_sources(sources_path)
    logger.info("Found %d sources", len(sources))

    chroma_path.mkdir(parents=True, exist_ok=True)

    logger.info("Starting ingestion — this may take several minutes")
    counts = ingest_sources(sources, chroma_path, workspace_root=_REPO_ROOT)

    total = sum(counts.values())
    logger.info("Ingestion complete — total chunks: %d", total)

    # ----- report per-source -----
    logger.info("Chunk counts per source:")
    for src_id, count in counts.items():
        logger.info("  %-40s  %d", src_id, count)

    # ----- write manifest -----
    manifest = {
        "date_built": datetime.now(tz=timezone.utc).isoformat(),
        "embed_model": "ibm-granite/granite-embedding-278m-multilingual",
        "chroma_collection": "staycovered",
        "total_chunks": total,
        "sources": [
            {"source_id": src_id, "chunk_count": count}
            for src_id, count in counts.items()
        ],
    }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    logger.info("Manifest written to %s", manifest_path)


if __name__ == "__main__":
    main()
