from pathlib import Path

from agno.knowledge.reader.base import Reader

from ._pymupdf_reader import PyMuPDFReader

# NOTE - Keys must match Agno ReaderFactory ids so AgentOS UI/API use these instead of the built-in
# readers for the same content type.
pdf_reader = PyMuPDFReader()

KNOWLEDGE_READERS: dict[str, Reader] = {
    "pdf": pdf_reader,
}

_SUFFIX_TO_READER_ID = {
    ".pdf": "pdf",
}


def reader_for_path(path: str | Path) -> Reader | None:
    """Return a registered custom reader for this file, else None (Agno auto-select)."""
    reader_id = _SUFFIX_TO_READER_ID.get(Path(path).suffix.lower())
    return None if reader_id is None else KNOWLEDGE_READERS.get(reader_id)
