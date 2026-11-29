from pathlib import Path

from agno.knowledge.reader.base import Reader
from agno.knowledge.reader.csv_reader import CSVReader
from agno.knowledge.reader.docx_reader import DocxReader
from agno.knowledge.reader.json_reader import JSONReader
from agno.knowledge.reader.llms_txt_reader import LLMsTxtReader
from agno.knowledge.reader.markdown_reader import MarkdownReader
from agno.knowledge.reader.pptx_reader import PPTXReader

from ._pymupdf_reader import PyMuPDFReader

# NOTE - Keys must match Agno ReaderFactory ids so AgentOS UI/API use these instead of the built-in
# readers for the same content type.
# TODO - Configure all of the readers' parameters, settings, chunking strategies, etc.
pdf_reader = PyMuPDFReader()
docx_reader = DocxReader()
csv_reader = CSVReader()
json_reader = JSONReader()
llms_txt_reader = LLMsTxtReader()
markdown_reader = MarkdownReader()
pptx_reader = PPTXReader()

KNOWLEDGE_READERS: dict[str, Reader] = {
    "pdf": pdf_reader,
    "docx": docx_reader,
    "csv": csv_reader,
    "json": json_reader,
    "llms_txt": llms_txt_reader,
    "markdown": markdown_reader,
    "pptx": pptx_reader,
}

_SUFFIX_TO_READER_ID = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".csv": "csv",
    ".json": "json",
    ".llms_txt": "llms_txt",
    ".markdown": "markdown",
    ".pptx": "pptx",
}


def reader_for_path(path: str | Path) -> Reader | None:
    """Return a registered custom reader for this file, else None (Agno auto-select)."""
    reader_id = _SUFFIX_TO_READER_ID.get(Path(path).suffix.lower())
    return None if reader_id is None else KNOWLEDGE_READERS.get(reader_id)
