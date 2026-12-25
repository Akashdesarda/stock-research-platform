from agno.agent import Agent, AgentFactory
from agno.factory import RequestContext
from app.types import AgentFactoryInput
from app.utils import async_sqlite_db, resolve_model

from ._spec import AGENT_SPECS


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
