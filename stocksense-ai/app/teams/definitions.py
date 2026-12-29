from agno.factory import RequestContext
from agno.team import Team, TeamFactory
from app.agents.definitions import build_agent
from app.teams._spec import TEAM_SPECS
from app.types import TeamFactoryInput
from app.utils import async_sqlite_db, resolve_model


def build_team(
    team_id: str,
    *,
    leader_model_override: str | None = None,
    member_model_override: str | None = None,
    additional_context: str | None = None,
) -> Team:
    spec = TEAM_SPECS[team_id]

    description = spec.description() if callable(spec.description) else spec.description
    instructions = (
        spec.instructions_builder()
        if spec.instructions_builder is not None
        else spec.instructions
    )
    # TODO: Support separate agent profiles for standalone and team-member usage.
    members = [
        build_agent(member_id, model_override=member_model_override)
        for member_id in spec.member_ids
    ]

    return Team(
        id=team_id,
        name=spec.name,
        description=description,
        instructions=instructions,
        members=members,
        model=resolve_model(
            spec.model_setting,
            leader_model_override,
        ),
        db=spec.db,
        tools=spec.tools(),
        output_schema=spec.output_schema,
        additional_context=additional_context,
        **spec.options,
    )


def build_team_factory(team_id: str) -> TeamFactory:
    spec = TEAM_SPECS[team_id]

    def factory(ctx: RequestContext) -> Team:
        options = ctx.input
        return build_team(
            team_id,
            leader_model_override=options.leader_model if options else None,
            member_model_override=options.member_model if options else None,
            additional_context=options.additional_context if options else None,
        )

    return TeamFactory(
        id=team_id,
        db=async_sqlite_db,
        name=spec.name,
        description=spec.description()
        if callable(spec.description)
        else spec.description,
        input_schema=TeamFactoryInput,
        factory=factory,
    )


TEAM_FACTORIES = [build_team_factory(team_id) for team_id in TEAM_SPECS]
