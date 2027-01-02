import contextlib
import logging
import uuid

import reflex as rx
from agno.db.base import SessionType
from agno.run.agent import RunCompletedEvent as AgentRunCompletedEvent
from agno.run.agent import RunContentEvent as AgentRunContentEvent
from agno.run.team import RunCompletedEvent as TeamRunCompletedEvent
from agno.run.team import RunContentEvent as TeamRunContentEvent
from agno.run.workflow import WorkflowCompletedEvent

from webapp.state.shared import (
    AgentRunMixin,
    ChatMixin,
    Message,
    TickerSelectionMixin,
    settings,
)
from webapp.types import RunState, TickerChoice, TraceStep

logger = logging.getLogger("stocksense")


# NOTE - ChatMixin must be first so _record_step attaches agent trace steps to the assistant message
# (inline_steps). TickerSelectionMixin brings in CommonMixin._record_step via inheritance; listing
# it before ChatMixin would shadow ChatMixin and break the per-message timeline
class CompanyResearchState(ChatMixin, TickerSelectionMixin, AgentRunMixin, rx.State):
    """State for the company summary research tool"""

    trace_steps: list[TraceStep] = []
    messages: list[Message] = []
    summary_result: str = ""
    run_state: str = RunState.idle.value
    # since the research work for single company, allowing only single ticker to be selected.
    allow_ticker_choice: bool = False
    ticker_choice: str = TickerChoice.desired.value
    desired_choice_as_multi_select: bool = False
    # Agno team session used for follow-up QA.
    current_session_id: str = ""
    _is_summary_run: bool = False
    # Last (exchange, ticker) the active session was created for — used to
    # decide whether a new Generate Summary click reuses the session.
    last_summary_exchange: str = ""
    last_summary_ticker: str = ""

    @rx.event
    def reset_chat(self):
        """Clear the summary conversation and allow a fresh Generate Summary run."""
        if self.run_state == RunState.generating.value:
            return
        # ChatMixin.reset_chat clears messages, session, prompt, and agent-run fields.
        super().reset_chat()
        # Page-specific bootstrap state so "New chat" unlocks Generate Summary again.
        self.summary_result = ""
        self.last_summary_exchange = ""
        self.last_summary_ticker = ""

    @rx.event(background=True)
    async def generate_summary(self):
        if (self.run_state == RunState.generating.value) or not self.selected_ticker:
            return

        prompt = f"Research {self.selected_ticker[0]} on the {self.selected_exchange} exchange"
        exchange, ticker = self.selected_exchange, self.selected_ticker[0]
        new_session = (exchange != self.last_summary_exchange) or (
            ticker != self.last_summary_ticker
        )

        async with self:
            if new_session:
                # Different company (or first run): create a fresh team session.
                self.current_session_id = str(uuid.uuid4())
                self.last_summary_exchange = exchange
                self.last_summary_ticker = ticker
                self.messages = []
                self.run_state = RunState.idle.value

            # else: same company -> reuse current_session_id and keep messages.
            self.summary_result = ""
            self.agent_error = ""
            self.agent_status_message = "Generating summary..."
            self._is_summary_run = True
            self.messages.append(Message(role="user", content=prompt))
            self.messages.append(Message(role="assistant", content=""))

        await self.stream_workflow_run(
            workflow_id="initial-company-research",
            message=prompt,
            factory_input={
                "exchange": exchange,
                "ticker": ticker,
                "summary_model": settings.ai.company_research_member_model,
                "financial_health_model": settings.ai.company_research_member_model,
                "red_flags_model": settings.ai.company_research_member_model,
            },
            session_id=str(uuid.uuid4()),
            on_complete=self._on_summary_completed,
            manage_lifecycle=True,
        )

    @rx.event(background=True)
    async def rename_session(self, session_id: str, session_name: str):
        """Best-effort team session rename."""
        with contextlib.suppress(Exception):
            await self.ai_client.rename_session(
                session_id=session_id,
                session_name=session_name,
                session_type=SessionType.TEAM,
            )
            logger.debug(f"renamed company summary session {session_id}")

    @rx.event(background=True)
    async def generate_answer(self):
        if (
            self.run_state == RunState.generating.value
            or not self.current_session_id
            or not self.summary_result
        ):
            return

        prompt = self.prompt.strip()
        if not prompt:
            return

        async with self:
            # Do not set run_state=generating here — stream_agent_run(manage_lifecycle=True)
            # owns the busy window and will no-op if we mark generating first.
            self.messages.append(Message(role="user", content=prompt))
            self.prompt = ""  # rest the user prompt input field.
            self.messages.append(Message(role="assistant", content=""))
            session_id = self.current_session_id
            exchange, ticker = self.last_summary_exchange, self.last_summary_ticker
            self.workflow_error = ""
            self._is_summary_run = False

        await self.stream_agent_run(
            team_id="company-research",
            message=prompt,
            factory_input={
                "leader_model": settings.ai.company_research_leader_model,
                "member_model": settings.ai.company_research_member_model,
                "additional_context": (
                    f"Initial company research summary:\n{self.summary_result}"
                    if self.summary_result
                    else None
                ),
            },
            session_id=session_id,
            dependencies={"exchange": exchange, "ticker": ticker},
            session_state={"exchange": exchange, "ticker": ticker},
            on_content=self._on_content,
            on_complete=self._on_qa_completed,
            manage_lifecycle=True,
        )
        if self.run_state == RunState.completed.value:
            return CompanyResearchState.rename_session(
                session_id, f"Company Research: {ticker} on {exchange}"
            )

    @rx.event
    async def cancel_research_run(self):
        if self._is_summary_run:
            await self.cancel_workflow_run()
        else:
            await self.cancel_agent_run()

    async def _on_content(self, event: AgentRunContentEvent | TeamRunContentEvent):
        """Append each text delta to the streaming assistant message."""
        async with self:
            # assigning inline steps to last assistant message
            self._update_last_assistant(append_content=event.content or "")

    async def _on_summary_completed(self, completed: WorkflowCompletedEvent):
        if not isinstance(completed.content, str) or not completed.content.strip():
            raise ValueError("Initial company research returned an empty summary.")
        async with self:
            final = completed.content
            self._update_last_assistant(content=final)
            self.summary_result = final
            self.agent_status_message = "Company research ready"

    async def _on_qa_completed(
        self, completed: AgentRunCompletedEvent | TeamRunCompletedEvent
    ):
        async with self:
            # RunCompletedEvent.content is the full accumulated text; use it as the
            # authoritative final value for the streaming assistant message.
            self._update_last_assistant(content=completed.content or "")
            self.agent_status_message = ""
