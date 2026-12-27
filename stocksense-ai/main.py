from pathlib import Path

from agno.client.os import AgentOSClient, SessionType
from agno.os import AgentOS
from agno.os.settings import AgnoAPISettings
from agno.run import RunStatus
from app.agents.definitions import AGENT_FACTORIES
from app.skills.knowledge import company_annual_reports_kb_ingest
from app.teams.definitions import TEAM_FACTORIES
from app.utils import async_sqlite_db
from app.workflows.definitions import WORKFLOWS_FACTORIES
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from scalar_fastapi import get_scalar_api_reference
from stocksense.config import get_settings

settings = get_settings()
STATIC_DIR = Path(__file__).parent / "static"


class SessionRenameRequest(BaseModel):
    """Request to rename a session"""

    session_id: str = Field(..., description="The ID of the session to rename")
    session_type: SessionType = Field(
        ..., description="The type of the session to rename"
    )
    content: list[str] = Field(
        ...,
        description="The content based on which the session name is to be generated",
    )


agent_os = AgentOS(
    name="StockSense AI API",
    version="0.7.0",
    agents=AGENT_FACTORIES,
    teams=TEAM_FACTORIES,
    workflows=WORKFLOWS_FACTORIES,
    knowledge=[company_annual_reports_kb_ingest],
    db=async_sqlite_db,
    tracing=True,
    settings=AgnoAPISettings(docs_enabled=False),
)

app = agent_os.get_app()
# Adding website icon
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# making the openapi spec available so that scalar docs can read it
@app.get("/openapi.json", include_in_schema=False)
async def _openapi():
    return app.openapi()


@app.get("/docs", include_in_schema=False)
async def _internal_scalar_html():
    return get_scalar_api_reference(
        openapi_url="/openapi.json",
        title=app.title,
        scalar_favicon_url="/static/chart-growth-invest.svg",
    )


@app.patch("/debug/session/rename", tags=["Debug"])
async def rename_session(request: SessionRenameRequest) -> dict[str, str]:
    """Rename a session"""
    client = AgentOSClient(f"{settings.ai.ai_url}:{settings.ai.port}")
    # generating the session title
    response = await client.run_agent(
        agent_id="session-title",
        message=f"Generate a title for the session based on the following user prompt: {', '.join(request.content)}",
    )
    if response.status != RunStatus.completed:
        return {"message": "Failed to generate session title"}
    await client.rename_session(
        session_id=request.session_id,
        session_name=response.content["title"],
        session_type=request.session_type,
    )
    return {"message": f"session renamed successfully as: {response.content['title']}"}


if __name__ == "__main__":
    agent_os.serve(app=app, host="0.0.0.0", port=settings.ai.port, access_log=True)
