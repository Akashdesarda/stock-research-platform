import asyncio

import pytest
from agno.models.response import ToolExecution
from agno.run import agent as agent_event
from agno.run import team as team_event

from webapp.state.shared import AgentRunMixin, ChatMixin
from webapp.types import Message, RunState


class StreamState:
    _record_step = ChatMixin._record_step
    _reset_steps = ChatMixin._reset_steps
    _set_last_assistant_run_state = AgentRunMixin._set_last_assistant_run_state

    def __init__(self, events):
        self.events = events
        self.ai_client = self
        self.run_state = RunState.idle.value
        self.agent_run_id = ""
        self.agent_error = ""
        self.messages = [Message(role="assistant", content="")]
        self.trace_steps = []
        self.content = []
        self.completed = []
        self.cancelled = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def run_team_stream(self, **kwargs):
        for event in self.events:
            yield event

    run_agent_stream = run_team_stream

    async def cancel_team_run(self, **kwargs):
        self.cancelled.append(kwargs)

    async def on_content(self, event):
        self.content.append(event.content)

    async def on_complete(self, event):
        self.completed.append(event)

    async def run(self, **kwargs):
        await AgentRunMixin.stream_agent_run(
            self, on_content=self.on_content, on_complete=self.on_complete, **kwargs
        )


def test_team_members_do_not_replace_parent_run_or_answer():
    parent_completed = team_event.RunCompletedEvent(
        team_id="research", run_id="parent", content="Final answer"
    )
    state = StreamState([
        team_event.RunStartedEvent(team_id="research", run_id="parent"),
        agent_event.RunStartedEvent(
            agent_id="analyst", run_id="member", parent_run_id="parent"
        ),
        agent_event.RunContentEvent(
            agent_id="analyst", run_id="member", content="Member draft"
        ),
        agent_event.RunCompletedEvent(
            agent_id="analyst", run_id="member", content="Member answer"
        ),
        team_event.RunContentEvent(team_id="research", run_id="parent", content="Final"),
        parent_completed,
    ])

    async def check():
        await state.run(team_id="research", message="Research")
        assert state.agent_run_id == "parent"
        assert state.content == ["Final"]
        assert state.completed == [parent_completed]
        assert state.run_state == RunState.completed.value
        assert any("analyst" in step.name for step in state.trace_steps)
        state.run_state = RunState.generating.value
        await getattr(AgentRunMixin.cancel_agent_run, "fn")(state)
        assert state.cancelled == [{"team_id": "research", "run_id": "parent"}]

    asyncio.run(check())


@pytest.mark.parametrize(
    "member_event",
    [agent_event.RunErrorEvent(content="Member failed"), agent_event.RunCancelledEvent()],
)
def test_member_failure_does_not_terminate_team_stream(member_event):
    parent_completed = team_event.RunCompletedEvent(team_id="research", run_id="parent")
    state = StreamState([
        team_event.RunStartedEvent(team_id="research", run_id="parent"),
        member_event,
        parent_completed,
    ])

    asyncio.run(state.run(team_id="research", message="Research"))

    assert state.completed == [parent_completed]
    assert state.run_state == RunState.completed.value
    assert state.agent_error == ""
    assert any(not step.passed for step in state.trace_steps)


def test_member_completion_cannot_complete_parent_stream():
    state = StreamState([
        team_event.RunStartedEvent(team_id="research", run_id="parent"),
        agent_event.RunCompletedEvent(content="Member answer"),
        team_event.RunCompletedEvent(
            team_id="nested", run_id="nested-run", parent_run_id="parent"
        ),
    ])

    asyncio.run(state.run(team_id="research", message="Research"))

    assert state.completed == []
    assert state.run_state == RunState.error.value
    assert state.agent_error == "Generation ended without a completion event"


@pytest.mark.parametrize(
    ("terminal_event", "expected_state"),
    [
        (team_event.RunErrorEvent, RunState.error),
        (team_event.RunCancelledEvent, RunState.cancelled),
    ],
)
def test_parent_terminal_events_stop_team_stream(terminal_event, expected_state):
    state = StreamState([
        team_event.RunStartedEvent(team_id="research", run_id="parent"),
        terminal_event(team_id="research", run_id="parent", content="Stopped"),
        team_event.RunCompletedEvent(team_id="research", run_id="parent"),
    ])

    asyncio.run(state.run(team_id="research", message="Research"))

    assert state.run_state == expected_state.value
    assert state.messages[-1].run_state == expected_state.value
    assert state.completed == []


def test_member_tool_events_remain_visible_with_member_identity():
    state = StreamState([
        team_event.RunStartedEvent(team_id="research", run_id="parent"),
        agent_event.ToolCallStartedEvent(
            agent_id="analyst", tool=ToolExecution(tool_name="lookup")
        ),
        agent_event.ToolCallCompletedEvent(
            agent_id="analyst", tool=ToolExecution(tool_name="lookup")
        ),
        agent_event.ToolCallErrorEvent(
            agent_id="analyst", tool=ToolExecution(tool_name="lookup")
        ),
        team_event.RunCompletedEvent(team_id="research", run_id="parent"),
    ])

    asyncio.run(state.run(team_id="research", message="Research"))

    tool_steps = [step for step in state.trace_steps if step.detail == "Tool: lookup"]
    assert [step.name for step in tool_steps] == [
        "Member analyst: Tool calling",
        "Member analyst: Tool completed",
        "Member analyst: Tool error",
    ]
    assert state.run_state == RunState.completed.value


@pytest.mark.parametrize(
    ("event_module", "run_kwargs"),
    [(agent_event, {"agent_id": "analyst"}), (team_event, {"team_id": "research"})],
)
def test_root_agent_and_team_streams_deliver_content_and_completion(event_module, run_kwargs):
    completed = event_module.RunCompletedEvent(**run_kwargs, run_id="root", content="Answer")
    state = StreamState([
        event_module.RunStartedEvent(**run_kwargs, run_id="root"),
        event_module.RunContentEvent(**run_kwargs, run_id="root", content="Answer"),
        completed,
    ])

    asyncio.run(state.run(**run_kwargs, message="Research"))

    assert state.agent_run_id == "root"
    assert state.content == ["Answer"]
    assert state.completed == [completed]
    assert state.messages[-1].run_state == RunState.completed.value