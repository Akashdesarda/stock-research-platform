from enum import Enum

from app.agents._schema import UnitStrategyParameters
from pydantic import BaseModel
from stocksense.config import get_settings

settings = get_settings()


# SECTION - Strategy Apply
class StrategyApplyFactoryInput(BaseModel):
    dataset_resolver_model: str | None = settings.ai.dataset_resolver_model
    strategy_selector_model: str | None = settings.ai.strategy_selector_model


class StrategyApplyLabel(Enum):
    dataset = "Dataset Selection"
    strategy = "Strategy Selection"
    parallel = "Parallel Run"
    verify_parallel = "Verify Dataset and Strategy Step"
    parameters = "Parameters Selection"
    draft_apply = "Draft Strategy Apply"
    workflow = "Strategy Application"


class StrategyApplyFinalDraft(BaseModel):
    dataset_id: str
    dataset_name: str
    dataset_explanation: str
    strategies: list[UnitStrategyParameters]
    strategies_explanation: str


# SECTION - Initial Company Research
class InitialCompanyResearchFactoryInput(BaseModel):
    exchange: str
    ticker: str
    summary_model: str | None = settings.ai.company_research_member_model
    financial_health_model: str | None = settings.ai.company_research_member_model
    red_flags_model: str | None = settings.ai.company_research_member_model


class InitialCompanyResearchLabel(Enum):
    summary = "Company Summary"
    financial_health = "Financial Health"
    red_flags = "Red Flags"
    workflow = "Initial Company Research"
    get_data = "Get Company Data"
    parallel = "Parallel Run"
    compile = "Compile Output"
