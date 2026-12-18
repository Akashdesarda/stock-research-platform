from agno.knowledge.embedder.openai_like import OpenAILikeEmbedder
from agno.knowledge.knowledge import Knowledge
from agno.vectordb.qdrant import Qdrant, SearchType
from app.skills.knowledge.readers import KNOWLEDGE_READERS
from app.utils import async_sqlite_db
from stocksense.config import get_settings

settings = get_settings()

COMPANY_ANNUAL_REPORTS_KB = "company-annual-reports"
COMPANY_ANNUAL_REPORTS_DESCRIPTION = (
    "Company information extracted from Annual Reports for StockSense research"
)

# SECTION - Embedder
passage_embedder = OpenAILikeEmbedder(
    base_url="https://integrate.api.nvidia.com/v1",
    api_key=settings.ai.NVIDIA_API_KEY,
    id=settings.ai.embedder_model,
    dimensions=2048,
    enable_batch=True,
    request_params={"extra_body": {"input_type": "passage"}},
)
query_embedder = OpenAILikeEmbedder(
    base_url="https://integrate.api.nvidia.com/v1",
    api_key=settings.ai.NVIDIA_API_KEY,
    id=settings.ai.embedder_model,
    dimensions=2048,
    enable_batch=True,
    request_params={"extra_body": {"input_type": "query"}},
)


def _company_annual_reports_knowledge(*, embedder: OpenAILikeEmbedder) -> Knowledge:
    return Knowledge(
        name=COMPANY_ANNUAL_REPORTS_KB,
        description=COMPANY_ANNUAL_REPORTS_DESCRIPTION,
        max_embedding_retries=6,
        embedding_retry_backoff=15.0,
        readers=dict(KNOWLEDGE_READERS),
        content_db=async_sqlite_db,
        vector_db=Qdrant(
            url=settings.common.qdrant_url,
            port=settings.common.qdrant_port,
            collection=f"stocksense-ai-{COMPANY_ANNUAL_REPORTS_KB}",
            description=COMPANY_ANNUAL_REPORTS_DESCRIPTION,
            embedder=embedder,
            search_type=SearchType.hybrid,
        ),
    )


# SECTION - Knowledge
# Register the ingest instance with AgentOS so UI/API uploads embed as passages.
company_annual_reports_kb_ingest = _company_annual_reports_knowledge(
    embedder=passage_embedder
)
# Query instance for agents / search (do not also register with AgentOS).
company_annual_reports_kb = _company_annual_reports_knowledge(embedder=query_embedder)
