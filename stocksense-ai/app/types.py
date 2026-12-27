from pydantic import BaseModel


class AgentFactoryInput(BaseModel):
    model: str | None = None


class TeamFactoryInput(BaseModel):
    leader_model: str | None = None
    member_model: str | None = None
    additional_context: str | None = None


class WorkflowFactoryInput(BaseModel):
    dataset_resolver_model: str | None = None
    strategy_selector_model: str | None = None
