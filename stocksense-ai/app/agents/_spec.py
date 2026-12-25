from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.prompt import PromptManager
from app.skills.tools.sql import (
    verify_duckdb_sql_query_syntax,
    verify_sql_query_returns_data,
    verify_table_name,
)
from app.skills.tools.strategy import (
    StockDBTools,
    StrategyDiscoveryTools,
)
from app.skills.tools.web import WeightedWebSearchTool
from app.utils import async_sqlite_db
from pydantic import BaseModel

from ._helpers import (
    dataset_description_input_validation,
    get_dataset_description_instruction,
    get_history_table_columns,
    get_strategy_resolution_instruction,
    get_strategy_selection_instruction,
)
from ._schema import (
    DatasetDescriptionOutput,
    DatasetSelection,
    SessionTitleOutput,
    StrategyParamSelection,
    StrategySelection,
    TextToSQLOutput,
)

pm = PromptManager()


@dataclass(frozen=True)
class AgentSpec:
    id: str
    name: str
    model_setting: str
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


AGENT_SPECS = {
    "session-title": AgentSpec(
        id="session-title",
        name="Session title agent",
        model_setting="session_title_model",
        description=lambda: pm.get_prompt("session_title", "description"),
        instructions_builder=lambda: pm.get_prompt("session_title", "instructions"),
        output_schema=SessionTitleOutput,
        options={
            "use_instruction_tags": True,
            "stream": False,
            "debug_mode": True,
        },
    ),
    "text-to-sql": AgentSpec(
        id="text-to-sql",
        name="Natural language to SQL agent",
        model_setting="text_to_sql_model",
        description=lambda: pm.get_prompt("text_to_sql", "description"),
        instructions_builder=lambda: pm.get_prompt(
            "text_to_sql",
            "instructions",
            columns=get_history_table_columns(),
        ),
        tools=lambda: [
            verify_duckdb_sql_query_syntax,
            verify_table_name,
            verify_sql_query_returns_data,
        ],
        output_schema=TextToSQLOutput,
        db=async_sqlite_db,
        options={
            "add_history_to_context": True,
            "tool_call_limit": 9,
            "dependencies": {"exchange": "nse"},
            "add_dependencies_to_context": True,
            "use_instruction_tags": True,
            "debug_mode": True,
        },
    ),
    "dataset-description": AgentSpec(
        id="dataset-description",
        name="Dataset description agent",
        model_setting="dataset_description_model",
        description=lambda: pm.get_prompt("dataset_description", "description"),
        # NOTE - Agno itself will inspect its signature and invoke it at run time. So no lambda is needed here.
        instructions=get_dataset_description_instruction,
        output_schema=DatasetDescriptionOutput,
        db=async_sqlite_db,
        options={
            "use_instruction_tags": True,
            "use_json_mode": True,
            "stream": False,
            "debug_mode": True,
            "pre_hooks": [dataset_description_input_validation],
        },
    ),
    "dataset-resolver": AgentSpec(
        id="dataset-resolver",
        name="Dataset Resolver agent",
        model_setting="dataset_resolver_model",
        description=lambda: pm.get_prompt("dataset_resolver", "description"),
        instructions_builder=lambda: pm.get_prompt("dataset_resolver", "instructions"),
        output_schema=DatasetSelection,
        db=async_sqlite_db,
        tools=lambda: [StockDBTools(include_tools=["list_registered_datasets"])],
        options={
            "use_instruction_tags": True,
            "stream": False,
            "debug_mode": True,
        },
    ),
    "strategy-selector": AgentSpec(
        id="strategy-selector",
        name="Strategy Chat agent",
        model_setting="strategy_selector_model",
        description=lambda: pm.get_prompt("strategy_selector", "description"),
        # NOTE - Agno itself will inspect its signature and invoke it at run time. So no lambda is needed here.
        instructions=get_strategy_selection_instruction,
        db=async_sqlite_db,
        tools=lambda: [
            StrategyDiscoveryTools(
                include_tools=["list_strategies", "get_strategy_details"]
            )
        ],
        options={
            "use_instruction_tags": True,
            "add_history_to_context": True,
            "num_history_runs": 3,
            "tool_call_limit": 4,
            "markdown": True,
            "stream": True,
            "debug_mode": True,
        },
    ),
    "strategy-resolver": AgentSpec(
        id="strategy-resolver",
        name="Strategy resolver agent",
        model_setting="strategy_selector_model",
        description=lambda: pm.get_prompt("strategy_selector", "description"),
        # NOTE - Agno itself will inspect its signature and invoke it at run time. So no lambda is needed here.
        instructions=get_strategy_resolution_instruction,
        output_schema=StrategySelection,
        tools=lambda: [
            StrategyDiscoveryTools(
                include_tools=["list_strategies", "get_strategy_details"]
            )
        ],
        options={
            "use_instruction_tags": True,
            "tool_call_limit": 4,
            "stream": False,
            "debug_mode": True,
        },
    ),
    "strategy-param-resolver": AgentSpec(
        id="strategy-param-resolver",
        name="Strategy param agent",
        description=None,
        db=async_sqlite_db,
        model_setting="strategy_selector_model",
        instructions_builder=lambda: pm.get_prompt(
            "strategy_selector", "parameter_resolution"
        ),
        tools=lambda: [
            StrategyDiscoveryTools(include_tools=["get_strategy_parameters"])
        ],
        output_schema=StrategyParamSelection,
        options={
            "use_instruction_tags": True,
            "tool_call_limit": 3,
            "stream": False,
            "debug_mode": True,
        },
    ),
    # NOTE - below agent are used for teams but can be also used as standalone agents
    # TODO - Add ability for profile support for standalone agents
    "company-summary": AgentSpec(
        id="company-summary",
        name="company summary",
        model_setting="company_research_member_model",
        description=lambda: pm.get_prompt("company_summary", "description"),
        instructions_builder=lambda: pm.get_prompt("company_summary", "instructions"),
        db=async_sqlite_db,
        tools=lambda: [
            StockDBTools(
                include_tools=[
                    "current_company_context",
                    "get_company_information",
                    "get_company_exchange_and_ticker",
                ]
            ),
        ],
        options={
            "role": "Provide initial company brief or explicit summary requests ONLY from internal record. Never handle financial analysis or web research",
            "use_instruction_tags": True,
            "add_history_to_context": True,
            "add_session_state_to_context": True,
            "num_history_runs": 5,
            "tool_call_limit": 8,
            "stream": True,
            "markdown": True,
            "debug_mode": True,
        },
    ),
    "company-web-research": AgentSpec(
        id="company-web-research",
        name="company web research",
        model_setting="company_research_member_model",
        description=lambda: pm.get_prompt("company_web_research", "description"),
        instructions_builder=lambda: pm.get_prompt(
            "company_web_research", "instructions"
        ),
        db=async_sqlite_db,
        tools=lambda: [WeightedWebSearchTool()],
        options={
            "role": "Research external/web claims with citations. Never provide initial brief. Only handle delegated web tasks",
            "use_instruction_tags": True,
            "add_history_to_context": True,
            "add_session_state_to_context": True,
            "add_datetime_to_context": True,
            "timezone_identifier": "Asia/Kolkata",
            "num_history_runs": 5,
            "tool_call_limit": 8,
            "stream": True,
            "markdown": True,
            "debug_mode": True,
        },
    ),
    "company-financial-health": AgentSpec(
        id="company-financial-health",
        name="company financial health",
        model_setting="company_research_member_model",
        description=lambda: pm.get_prompt("company_financial_health", "description"),
        instructions_builder=lambda: pm.get_prompt(
            "company_financial_health", "instructions"
        ),
        db=async_sqlite_db,
        tools=lambda: [
            StockDBTools(
                include_tools=[
                    "current_company_context",
                    "get_historic_data",
                    "get_historic_data_using_sql",
                    "get_company_information",
                    "get_market_digest",
                    "get_analyst_price_targets",
                    "get_dividends",
                    "get_balance_sheet",
                    "get_income_statement",
                    "get_cash_flow",
                ]
            ),
        ],
        options={
            "role": "Analyze financial health: initial bullet summary + Analyst Takeaway, and all finance/stock follow-ups with metrics",
            "use_instruction_tags": True,
            "add_datetime_to_context": True,
            "timezone_identifier": "Asia/Kolkata",
            "add_history_to_context": True,
            "add_session_state_to_context": True,
            "num_history_runs": 5,
            "tool_call_limit": 8,
            "stream": True,
            "markdown": True,
            "debug_mode": True,
        },
    ),
}
