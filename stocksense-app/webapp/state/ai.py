import contextlib
import logging
import uuid

import reflex as rx
from agno.db.base import SessionType
from agno.run.agent import RunCompletedEvent as AgentRunCompletedEvent
from agno.run.agent import RunContentEvent as AgentRunContentEvent
from agno.run.team import RunCompletedEvent as TeamRunCompletedEvent
from agno.run.team import RunContentEvent as TeamRunContentEvent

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
    # Agno session used for the (summary + follow-up QA) conversation.
    current_session_id: str = ""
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
                # Different company (or first run): mint a fresh Agno session and
                # reset the UI conversation. Dependencies populate session_state.
                self.current_session_id = str(uuid.uuid4())
                self.last_summary_exchange = exchange
                self.last_summary_ticker = ticker
                self.messages = []
                self.summary_result = ""
                self.run_state = RunState.idle.value

            # else: same company -> reuse current_session_id and keep messages.
            self.messages.append(Message(role="user", content=prompt))
            self.messages.append(Message(role="assistant", content=""))
            session_id = self.current_session_id

        # manage_lifecycle=True: AgentRunMixin owns busy flag, status, steps, error handling, UI reset
        await self.stream_agent_run(
            team_id="company-research",
            message=prompt,
            factory_input={
                "leader_model": settings.ai.company_research_leader_model,
                "member_model": settings.ai.company_research_member_model,
            },
            session_id=session_id,
            dependencies=(
                {"exchange": exchange, "ticker": ticker} if new_session else {}
            ),
            on_content=self._on_content,
            on_complete=self._on_summary_completed,
            manage_lifecycle=True,
        )

        if new_session:
            # rename the session in the background with best effort fire-and-forget
            return CompanyResearchState.rename_session(
                session_id,
                f"Company Research: {ticker} on {exchange}",
            )

    @rx.event(background=True)
    async def rename_session(self, session_id: str, session_name: str):
        """Best-effort session rename; fire-and-forget from generate_summary."""
        with contextlib.suppress(Exception):
            await self.ai_client.rename_session(
                session_id=session_id,
                session_name=session_name,
                session_type=SessionType.TEAM,
            )
            logger.debug(f"renamed company summary session {session_id}")

    @rx.event(background=True)
    async def generate_answer(self):
        if (self.run_state == RunState.generating.value) or not self.current_session_id:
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

        # Reuse the exact session generate_summary created earlier (no dependencies:
        # exchange/ticker already live in the agent's session_state).
        await self.stream_agent_run(
            team_id="company-research",
            message=prompt,
            factory_input={
                "leader_model": settings.ai.company_research_leader_model,
                "member_model": settings.ai.company_research_member_model,
            },
            session_id=session_id,
            on_content=self._on_content,
            on_complete=self._on_qa_completed,
            manage_lifecycle=True,
        )

    async def _on_content(self, event: AgentRunContentEvent | TeamRunContentEvent):
        """Append each text delta to the streaming assistant message."""
        async with self:
            # assigning inline steps to last assistant message
            self._update_last_assistant(append_content=event.content or "")

    async def _on_summary_completed(
        self, completed: AgentRunCompletedEvent | TeamRunCompletedEvent
    ):
        async with self:
            # RunCompletedEvent.content is the full accumulated text; use it as the
            # authoritative final value for the streaming assistant message.
            final = completed.content or ""
            # assigning inline steps to last assistant message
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
