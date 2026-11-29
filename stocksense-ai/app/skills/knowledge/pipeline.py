import logging
from pathlib import Path

from app.skills.knowledge import company_annual_reports_kb_ingest
from app.skills.knowledge.readers import reader_for_path

logger = logging.getLogger("stocksense-ai")

SUPPORTED_SUFFIXES = {".pdf", ".docx", ".txt", ".md"}


def ingest_file(
    path: str | Path,
    *,
    metadata: dict | None = None,
    upsert: bool = True,
    skip_if_exists: bool = False,
):
    path = Path(path).resolve()

    if not path.is_file():
        raise FileNotFoundError(path)

    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ValueError(f"Unsupported format: {path.suffix}")

    company_annual_reports_kb_ingest.insert(
        path=str(path),
        reader=reader_for_path(path),
        metadata=metadata or {},
        upsert=upsert,
        skip_if_exists=skip_if_exists,
    )


def ingest_folder(folder: str | Path, *, metadata: dict | None = None):
    for path in sorted(Path(folder).rglob("*")):
        if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES:
            ingest_file(path, metadata=metadata)
