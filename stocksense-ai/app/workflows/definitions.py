from agno.factory import RequestContext
from agno.workflow import Workflow, WorkflowFactory
from app.utils import async_sqlite_db

from ._initial_company_research import (
    build_initial_company_research_workflow,
)
from ._schema import (
    InitialCompanyResearchFactoryInput,
    InitialCompanyResearchLabel,
    StrategyApplyFactoryInput,
    StrategyApplyLabel,
)
from ._strategy_apply import build_strategy_apply_workflow


def _strategy_apply_factory(ctx: RequestContext) -> Workflow:
    return build_strategy_apply_workflow(ctx.input)


def _initial_company_research_factory(ctx: RequestContext) -> Workflow:
    return build_initial_company_research_workflow(ctx.input)


strategy_apply_workflow = WorkflowFactory(
    id="strategy-application",
    name=StrategyApplyLabel.workflow.value,
    db=async_sqlite_db,
    input_schema=StrategyApplyFactoryInput,
    factory=_strategy_apply_factory,
)
initial_company_research_workflow = WorkflowFactory(
    id="initial-company-research",
    name=InitialCompanyResearchLabel.workflow.value,
    db=async_sqlite_db,
    input_schema=InitialCompanyResearchFactoryInput,
    factory=_initial_company_research_factory,
)

# NOTE - This list should be kept in sync with the workflows defined above.
WORKFLOWS_FACTORIES = [strategy_apply_workflow, initial_company_research_workflow]
