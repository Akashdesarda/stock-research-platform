import inspect

from agno.team import Team

from . import _definitions


def _discover_teams() -> list[Team]:
    return [
        obj
        for name, obj in inspect.getmembers(_definitions)
        if isinstance(obj, Team) and not name.startswith("_")
    ]


ALL_TEAMS = _discover_teams()
TEAMS_BY_ID = {team.id: team for team in ALL_TEAMS if team.id is not None}

__all__ = ["ALL_TEAMS", "TEAMS_BY_ID"]
