import asyncio
import hashlib
import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx2
import pymupdf
from agno.knowledge.chunking.strategy import ChunkingStrategyType
from agno.knowledge.document import Document
from agno.knowledge.reader.base import Reader
from agno.knowledge.types import ContentType

logger = logging.getLogger("stocksense-ai")

PROCESSING_VERSION = "pymupdf-layout-v1"
_FILTER_TYPES = (str, int, float, bool)


def _filterable(data: Mapping[str, Any] | None) -> dict[str, Any]:
    return {
        key: value
        for key, value in (data or {}).items()
        if isinstance(value, _FILTER_TYPES)
    }


def _attr(meta: Any, key: str, default=None):
    if meta is None:
        return default
    if isinstance(meta, Mapping):
        return meta.get(key, default)
    return getattr(meta, key, default)


def _chunk_filters(meta: Any) -> dict[str, Any]:
    types = list(_attr(meta, "types") or [])
    section_path = list(_attr(meta, "section_path") or [])
    filters: dict[str, Any] = {
        "has_table": "table" in types,
        "has_figure": "figure" in types,
    }
    page_start = _attr(meta, "page_start")
    page_end = _attr(meta, "page_end")
    if isinstance(page_start, int):
        filters["page_start"] = page_start
    if isinstance(page_end, int):
        filters["page_end"] = page_end
    if section_path:
        filters["section"] = str(section_path[-1])
    return filters


class PyMuPDFReader(Reader):
    def __init__(
        self,
        *,
        extra_metadata: dict[str, Any] | None = None,
        chunk_options: dict | None = None,
    ):
        super().__init__(
            chunk=True,
            name="PyMuPDF PDF Reader",
            description=(
                "Layout-aware PDF reader using PyMuPDF to_chunks "
                "(sections, tables, headers/footers)"
            ),
        )
        self.extra_metadata = _filterable(extra_metadata)
        self.chunk_options = {
            "max_tokens": 500,
            "min_tokens": 120,
            "merge_small_chunks": True,
            "table_mode": "preserve",
            "respect_section_starts": True,
            "header_footer_mode": "auto",
            **(chunk_options or {}),
        }

    @classmethod
    def get_supported_content_types(cls) -> list[ContentType]:
        # PDF only so Knowledge.insert(url=...) downloads bytes instead of
        # passing the URL string into read().
        return [ContentType.PDF]

    @classmethod
    def get_supported_chunking_strategies(cls) -> list[ChunkingStrategyType]:
        # Chunking is owned by pymupdf.to_chunks, not Agno chunkers.
        return []

    def read(
        self, obj: Any, name: str | None = None, password: str | None = None
    ) -> list[Document]:
        if self.chunking_strategy is not None:
            logger.debug(
                "Ignoring Agno chunking strategy on PyMuPDFReader; "
                "using pymupdf.to_chunks instead"
            )
        pdf_bytes, document_name = self._load(obj, name)
        file_hash = hashlib.sha256(pdf_bytes).hexdigest()
        common = {"source": document_name, **self.extra_metadata}

        with pymupdf.open(stream=pdf_bytes, filetype="pdf") as pdf:
            if pdf.needs_pass and not (
                (password is not None and pdf.authenticate(password))
                or pdf.authenticate("")
            ):
                raise ValueError("A valid PDF password is required")

            chunked = pdf.to_chunks(**self.chunk_options)
            for key in (
                "pages_without_chunks",
                "figures_without_text",
                "degenerate_tables",
            ):
                if chunked.diagnostics.get(key):
                    logger.warning(
                        f"{document_name}: {key}={chunked.diagnostics[key]}",
                    )

            documents = [
                Document(
                    id=f"{file_hash}:{PROCESSING_VERSION}:{chunk.id}",
                    name=document_name,
                    content=chunk.text,
                    meta_data={**common, **_chunk_filters(chunk.metadata)},
                )
                for chunk in chunked
                if chunk.text.strip()
            ]

        if not documents:
            raise ValueError("PDF extraction returned no usable chunks")
        return documents

    async def async_read(self, obj, name=None, password=None) -> list[Document]:
        return await asyncio.to_thread(self.read, obj, name, password)

    def _load(self, obj, name: str | None) -> tuple[bytes, str]:
        # Read from URL
        if isinstance(obj, str) and urlparse(obj).scheme in {"http", "https"}:
            response = httpx2.get(obj, follow_redirects=True, timeout=60.0)
            response.raise_for_status()
            filename = name or Path(urlparse(obj).path).name or "downloaded.pdf"
            return response.content, filename
        # Read from local file
        if isinstance(obj, (str, Path)):
            path = Path(obj).resolve()
            return path.read_bytes(), name or path.name
        if hasattr(obj, "read") and not isinstance(obj, (str, Path)):
            if hasattr(obj, "seek"):
                try:
                    obj.seek(0)
                except Exception:
                    pass
            data = obj.read()
            if isinstance(data, str):
                data = data.encode("utf-8")
            raw_name = name or getattr(obj, "name", None) or "uploaded.pdf"
            return data, Path(str(raw_name)).name

        raise TypeError("Expected a PDF path, URL, or binary file object")
