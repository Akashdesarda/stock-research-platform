import logging

from agno.agent import Agent, AgentFactory
from agno.factory import RequestContext
from app.agents._schema import SessionTitleOutput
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
from app.types import AgentFactoryInput
from app.utils import async_sqlite_db, get_model, resolve_model
from stocksense.config import get_settings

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
    StrategyParamSelection,
    StrategySelection,
    TextToSQLOutput,
)
from ._spec import AGENT_SPECS

logger = logging.getLogger("stocksense")
settings = get_settings()
pm = PromptManager()

# session_title = Agent(
#     id="session-title",
#     name="Session title agent",
#     description=pm.get_prompt("session_title", "description"),
#     model=get_model(
#         settings.ai.session_title_model,
#         settings.get_model_api_keys(settings.ai.session_title_model),
#         settings.get_model_base_url(settings.ai.session_title_model),
#     ),
#     instructions=pm.get_prompt("session_title", "instructions"),
#     use_instruction_tags=True,
#     output_schema=SessionTitleOutput,
#     stream=False,
#     debug_mode=True,
# )

# text_to_sql = Agent(
#     name="Natural language to SQL agent",
#     id="text-to-sql",
#     description=pm.get_prompt("text_to_sql", "description"),
#     model=get_model(
#         settings.ai.text_to_sql_model,
#         settings.get_model_api_keys(settings.ai.text_to_sql_model),
#         settings.get_model_base_url(settings.ai.text_to_sql_model),
#     ),
#     instructions=pm.get_prompt(
#         "text_to_sql", "instructions", columns=get_history_table_columns()
#     ),
#     use_instruction_tags=True,
#     db=async_sqlite_db,
#     add_history_to_context=True,
#     dependencies={"exchange": "nse"},  # default dependency
#     add_dependencies_to_context=True,
#     output_schema=TextToSQLOutput,
#     tools=[
#         verify_duckdb_sql_query_syntax,
#         verify_table_name,
#         verify_sql_query_returns_data,
#     ],
#     tool_call_limit=9,
#     debug_mode=True,
# )

# dataset_description = Agent(
#     id="dataset-description",
#     name="Dataset description agent",
#     description=pm.get_prompt("dataset_description", "description"),
#     model=get_model(
#         settings.ai.dataset_description_model,
#         settings.get_model_api_keys(settings.ai.dataset_description_model),
#         settings.get_model_base_url(settings.ai.dataset_description_model),
#     ),
#     instructions=get_dataset_description_instruction,
#     use_instruction_tags=True,
#     output_schema=DatasetDescriptionOutput,
#     use_json_mode=True,
#     pre_hooks=[dataset_description_input_validation],
#     stream=False,
#     debug_mode=True,
# )

# dataset_resolver = Agent(
#     id="dataset-resolver",
#     name="Dataset Resolver agent",
#     description=pm.get_prompt("dataset_resolver", "description"),
#     db=async_sqlite_db,
#     model=get_model(
#         settings.ai.dataset_resolver_model,
#         settings.get_model_api_keys(settings.ai.dataset_resolver_model),
#         settings.get_model_base_url(settings.ai.dataset_resolver_model),
#     ),
#     instructions=pm.get_prompt("dataset_resolver", "instructions"),
#     use_instruction_tags=True,
#     tools=[StockDBTools(include_tools=["list_registered_datasets"])],
#     output_schema=DatasetSelection,
#     stream=False,
#     debug_mode=True,
# )

# strategy_selector = Agent(
#     name="Strategy Chat agent",
#     id="strategy-selector",
#     description=pm.get_prompt("strategy_selector", "description"),
#     model=get_model(
#         settings.ai.strategy_selector_model,
#         settings.get_model_api_keys(settings.ai.strategy_selector_model),
#         settings.get_model_base_url(settings.ai.strategy_selector_model),
#     ),
#     instructions=get_strategy_selection_instruction,
#     use_instruction_tags=True,
#     db=async_sqlite_db,
#     add_history_to_context=True,
#     # Cap history so older fully-formatted answers stop acting as few-shot
#     # examples that make the agent repeat the report structure every turn.
#     num_history_runs=3,
#     tools=[
#         StrategyDiscoveryTools(
#             include_tools=["list_strategies", "get_strategy_details"]
#         )
#     ],
#     tool_call_limit=4,
#     markdown=True,
#     stream=True,
#     debug_mode=True,
# )

# strategy_resolver = Agent(
#     name="Strategy resolver agent",
#     id="strategy-resolver",
#     description=pm.get_prompt("strategy_selector", "description"),
#     model=get_model(
#         settings.ai.strategy_selector_model,
#         settings.get_model_api_keys(settings.ai.strategy_selector_model),
#         settings.get_model_base_url(settings.ai.strategy_selector_model),
#     ),
#     instructions=get_strategy_resolution_instruction,
#     use_instruction_tags=True,
#     tools=[
#         StrategyDiscoveryTools(
#             include_tools=["list_strategies", "get_strategy_details"]
#         )
#     ],
#     tool_call_limit=4,
#     output_schema=StrategySelection,
#     stream=False,
#     debug_mode=True,
# )

# strategy_param_resolver = Agent(
#     name="Strategy param agent",
#     id="strategy-param-resolver",
#     db=async_sqlite_db,
#     model=get_model(
#         settings.ai.strategy_selector_model,
#         settings.get_model_api_keys(settings.ai.strategy_selector_model),
#         settings.get_model_base_url(settings.ai.strategy_selector_model),
#     ),
#     instructions=pm.get_prompt("strategy_selector", "parameter_resolution"),
#     use_instruction_tags=True,
#     tools=[StrategyDiscoveryTools(include_tools=["get_strategy_parameters"])],
#     tool_call_limit=3,
#     output_schema=StrategyParamSelection,
#     stream=False,
#     debug_mode=True,
# )

# # NOTE - below agent are used for teams but can be also used as standalone agents
# company_summary_member = Agent(
#     id="company-summary-member",
#     name="company summary member",
#     role="Provide initial company brief or explicit summary requests ONLY from internal record. Never handle financial analysis or web research",
#     description=pm.get_prompt("company_summary", "description"),
#     model=get_model(
#         model_name=settings.ai.company_research_member_model,
#         api_key=settings.get_model_api_keys(settings.ai.company_research_member_model),
#         base_url=settings.get_model_base_url(settings.ai.company_research_member_model),
#         prompt_cache=True,
#         prompt_cache_key="company-summary",
#     ),
#     instructions=pm.get_prompt("company_summary", "instructions"),
#     use_instruction_tags=True,
#     db=async_sqlite_db,
#     add_history_to_context=True,
#     add_session_state_to_context=True,
#     tools=[
#         StockDBTools(
#             include_tools=[
#                 "current_company_context",
#                 "get_company_information",
#                 "get_company_exchange_and_ticker",
#             ]
#         ),
#     ],
#     num_history_runs=5,
#     tool_call_limit=8,
#     stream=True,
#     markdown=True,
#     debug_mode=True,
# )

# company_web_research_member = Agent(
#     id="company-web-research-member",
#     name="company web research member",
#     role="Research external/web claims with citations. Never provide initial brief. Only handle delegated web tasks",
#     description=pm.get_prompt("company_web_research", "description"),
#     model=get_model(
#         model_name=settings.ai.company_research_member_model,
#         api_key=settings.get_model_api_keys(settings.ai.company_research_member_model),
#         base_url=settings.get_model_base_url(settings.ai.company_research_member_model),
#         prompt_cache=True,
#         prompt_cache_key="company-web-research",
#     ),
#     instructions=pm.get_prompt("company_web_research", "instructions"),
#     use_instruction_tags=True,
#     db=async_sqlite_db,
#     add_history_to_context=True,
#     add_session_state_to_context=True,
#     add_datetime_to_context=True,
#     timezone_identifier="Asia/Kolkata",
#     tools=[WeightedWebSearchTool()],
#     num_history_runs=5,
#     tool_call_limit=8,
#     stream=True,
#     markdown=True,
#     debug_mode=True,
# )

# company_financial_health_member = Agent(
#     id="company-financial-health-member",
#     name="company financial health member",
#     role="Analyze financial health: initial bullet summary + Analyst Takeaway, and all finance/stock follow-ups with metrics",
#     description=pm.get_prompt("company_financial_health", "description"),
#     model=get_model(
#         model_name=settings.ai.company_research_member_model,
#         api_key=settings.get_model_api_keys(settings.ai.company_research_member_model),
#         base_url=settings.get_model_base_url(settings.ai.company_research_member_model),
#         prompt_cache=True,
#         prompt_cache_key="company-financial-health",
#     ),
#     instructions=pm.get_prompt("company_financial_health", "instructions"),
#     use_instruction_tags=True,
#     db=async_sqlite_db,
#     add_history_to_context=True,
#     add_session_state_to_context=True,
#     num_history_runs=5,
#     tool_call_limit=8,
#     tools=[
#         StockDBTools(
#             include_tools=[
#                 "current_company_context",
#                 "get_historic_data",
#                 "get_company_information",
#                 "get_market_digest",
#                 "get_analyst_price_targets",
#                 "get_dividends",
#                 "get_balance_sheet",
#                 "get_income_statement",
#                 "get_cash_flow",
#             ]
#         ),
#     ],
#     add_datetime_to_context=True,
#     timezone_identifier="Asia/Kolkata",
#     stream=True,
#     markdown=True,
#     debug_mode=True,
# )


def build_agent(
    agent_id: str,
    *,
    model_override: str | None = None,
) -> Agent:
    spec = AGENT_SPECS[agent_id]
    description = spec.description() if callable(spec.description) else spec.description
    instructions = (
        spec.instructions_builder()
        if spec.instructions_builder is not None
        else spec.instructions
    )

    return Agent(
        id=spec.id,
        name=spec.name,
        description=description,
        instructions=instructions,
        model=resolve_model(spec.model_setting, model_override),
        tools=spec.tools(),
        output_schema=spec.output_schema,
        db=spec.db,
        **spec.options,
    )


def build_agent_factory(agent_id: str) -> AgentFactory:
    spec = AGENT_SPECS[agent_id]

    def _factory(ctx: RequestContext) -> Agent:
        options = ctx.input
        return build_agent(
            agent_id,
            model_override=options.model if options else None,
        )

    return AgentFactory(
        id=agent_id,
        db=async_sqlite_db,
        name=spec.name,
        description=spec.description()
        if callable(spec.description)
        else spec.description,
        input_schema=AgentFactoryInput,
        factory=_factory,
    )


AGENT_FACTORIES = [build_agent_factory(agent_id) for agent_id in AGENT_SPECS]
