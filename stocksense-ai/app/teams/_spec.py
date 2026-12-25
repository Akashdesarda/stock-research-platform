from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from agno.team import TeamMode
from app.prompt import PromptManager
from app.skills.tools.strategy import (
    StockDBTools,
)
from app.teams._helpers import seed_company_context
from app.utils import async_sqlite_db
from pydantic import BaseModel

pm = PromptManager()


@dataclass(frozen=True)
class TeamSpec:
    id: str
    name: str
    model_setting: str
    member_ids: tuple[str, ...]
    description: str | Callable[[], str] | None
    instructions: str | list[str] | Callable[..., str | list[str]] | None = None
    instructions_builder: Callable[[], str | list[str]] | None = None
    db: Any | None = None
    tools: Callable[[], list[Any]] = field(default_factory=lambda: list)
    output_schema: type[BaseModel] | None = None
    options: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.instructions is not None and self.instructions_builder is not None:
            raise ValueError("Specify instructions or instructions_builder, not both")


TEAM_SPECS: dict[str, TeamSpec] = {
    "company-research": TeamSpec(
        id="company-research",
        name="Company research team",
        model_setting="company_research_leader_model",
        member_ids=(
            "company-summary",
            "company-web-research",
            "company-financial-health",
        ),
        description=lambda: pm.get_prompt("company_research", "description"),
        instructions_builder=lambda: pm.get_prompt("company_research", "instructions"),
        db=async_sqlite_db,
        tools=lambda: [
            StockDBTools(
                include_tools=[
                    "set_company_context",
                    "current_company_context",
                    "get_company_exchange_and_ticker",
                ]
            ),
        ],
        options={
            "use_instruction_tags": True,
            "pre_hooks": [seed_company_context],
            "add_session_state_to_context": True,
            "add_history_to_context": True,
            "num_history_runs": 5,
            "add_member_tools_to_context": True,
            "add_team_history_to_members": False,
            "share_member_interactions": False,
            "read_chat_history": True,
            "stream_member_events": True,
            "mode": TeamMode.coordinate,
            "tool_call_limit": 12,
            "add_datetime_to_context": True,
            "timezone_identifier": "Asia/Kolkata",
            "stream": True,
            "markdown": True,
            "debug_mode": True,
        },
    )
}
