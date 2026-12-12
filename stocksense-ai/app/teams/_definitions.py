from agno.team import Team
from agno.team.mode import TeamMode
from app.agents._definitions import (
    company_financial_health_member,
    company_summary_member,
    company_web_research_member,
)
from app.prompt import PromptManager
from app.skills.tools.strategy import (
    StockDBTools,
)
from app.teams._helpers import seed_company_context
from app.utils import async_sqlite_db, get_model
from stocksense.config import get_settings

pm = PromptManager()
settings = get_settings()

company_research = Team(
    id="company-research",
    name="Company research team",
    description=pm.get_prompt("company_research", "description"),
    members=[
        company_summary_member,
        company_web_research_member,
        company_financial_health_member,
    ],
    model=get_model(
        model_name=settings.ai.company_research_leader_model,
        api_key=settings.get_model_api_keys(settings.ai.company_research_leader_model),
        base_url=settings.get_model_base_url(settings.ai.company_research_leader_model),
        prompt_cache=True,
        prompt_cache_key="company-research",
    ),
    instructions=pm.get_prompt("company_research", "instructions"),
    db=async_sqlite_db,
    mode=TeamMode.coordinate,
    stream=True,
    markdown=True,
    use_instruction_tags=True,
    add_member_tools_to_context=True,
    add_datetime_to_context=True,
    timezone_identifier="Asia/Kolkata",
    tools=[
        StockDBTools(
            include_tools=[
                "set_company_context",
                "current_company_context",
                "get_company_exchange_and_ticker",
            ]
        ),
    ],
    add_session_state_to_context=True,
    pre_hooks=[seed_company_context],
    cache_session=True,
    add_history_to_context=True,
    num_history_runs=3,
    max_tool_calls_from_history=0,
    read_chat_history=True,
    add_team_history_to_members=False,
    share_member_interactions=False,
    stream_member_events=True,
    tool_call_limit=12,
    debug_mode=True,
)
