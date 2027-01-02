import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager
from typing import Any, Literal

import polars as pl
import reflex as rx
from agno.client import AgentOSClient
from agno.run import agent as agent_event
from agno.run import team as team_event
from agno.run import workflow as workflow_event
from httpx2 import AsyncClient, Timeout
from stocksense.config import get_settings

from webapp.types import Message, RunState, TraceStep

logger = logging.getLogger("stocksense")
settings = get_settings()


class CommonMixin(rx.State, mixin=True):
    """A mixin state for common StockDB data."""

    selected_exchange: str = ""
    selected_ticker: list[str] = []
    trace_steps: list[TraceStep] = []
    steps_open: bool = False

    @rx.var
    async def available_exchanges(self) -> pl.DataFrame:
        """Get the available stock exchanges from StockDB.

        Returns:
            A DataFrame of available stock exchanges.
        """
        async with self._stockdb_client() as client:
            response = await client.get("/per-security")
            response.raise_for_status()
            # NOTE - response --> [exchange_symbol: exchange_name]
            exch_response = response.json()
            # NOTE - df --> | exch_symbol | exch_name | exch_name (exch_symbol) |
            return pl.DataFrame({
                "symbol": exch_response.keys(),
                "name": exch_response.values(),
            }).with_columns(dropdown=pl.col("name") + " (" + pl.col("symbol") + ")")

    @rx.var
    async def exchange_dropdown_list(self) -> list[str]:
        """Get the list of available exchanges for the dropdown."""
        df = await self.available_exchanges
        return df.select("dropdown").to_series().to_list()

    @rx.var
    async def available_tickers(self) -> dict[str, pl.DataFrame]:
        """Get the available tickers for each exchange"""
        async with self._stockdb_client() as client:
            response = await client.get("/bulk/list-tickers")
            # NOTE - response --> {exchange_symbol: [{ticker, company},...]}
            tickers_wrt_exchange = response.json()
            available_tickers = dict.fromkeys(
                tickers_wrt_exchange.keys(), pl.DataFrame()
            )

            for exch in available_tickers:
                if not tickers_wrt_exchange[exch]:
                    available_tickers[exch] = pl.DataFrame({
                        "ticker": [],
                        "company": [],
                    }).with_columns(dropdown=pl.lit(""))
                else:
                    available_tickers[exch] = pl.DataFrame(tickers_wrt_exchange[exch])
                    available_tickers[exch] = available_tickers[exch].with_columns(
                        dropdown=pl.col("ticker") + " - " + pl.col("company")
                    )
            # NOTE - available_tickers --> {exchange_symbol: df(ticker, company, ticker - company)}
            return available_tickers

    @rx.var
    async def ticker_dropdown_list(self) -> list[str]:
        """Get the list of available tickers for the selected exchange."""
        _ = await self.available_tickers
        if not self.selected_exchange or self.selected_exchange not in _:
            return []
        df = _[self.selected_exchange]
        return df.select("dropdown").to_series().to_list()

    @rx.var
    async def ticker_history_columns(self) -> list[str]:
        """Fetch column names for the stock history table."""
        async with self._stockdb_client() as client:
            response = await client.get(
                url="/per-security/nse/tcs/history",
                params={"interval": "1d", "period": "1d"},
            )
            if response.status_code != 200:
                return []
            payload = response.json()
            return list(payload[0].keys()) if payload else []

    @rx.event
    async def get_exchange_symbol(self, dropdown_value: str):
        """Extract the exchange symbol from the dropdown value.

        Args:
            dropdown_value: The selected dropdown value.
        Returns:
            The exchange symbol.
        """
        _ = await self.available_exchanges
        self.selected_exchange = (
            _.filter(pl.col("dropdown") == dropdown_value).select("symbol").item()
        )

    @rx.event
    async def get_ticker_symbols(self, dropdown_values: list[str]):
        """Extract the ticker symbols from the dropdown values.

        Args:
            dropdown_values: The selected dropdown values.
        Returns:
            The list of ticker symbols.
        """
        _ = await self.available_tickers
        df = _[self.selected_exchange]
        self.selected_ticker = (
            df
            .filter(pl.col("dropdown").is_in(dropdown_values))
            .select("ticker")
            .to_series()
            .to_list()
        )

    @rx.event
    async def toggle_steps(self):
        """Toggle the collapse state of the ticker selection form."""
        self.steps_open = not self.steps_open

    def _record_step(self, step: TraceStep):
        """Append to the flat trace log used by workflow_steps.

        CommonMixin, ChatMixin, and AgentRunMixin each define _record_step.
        Python MRO picks the first matching implementation in the state class
        bases. Chat states must list ChatMixin before TickerSelectionMixin
        (which inherits CommonMixin) so steps also attach to msg.steps for
        inline_steps — otherwise only trace_steps is updated and the chat
        timeline stays empty.
        """
        self.trace_steps = [*self.trace_steps, step]

    def _reset_steps(self):
        self.trace_steps = []
        self.steps_open = True

    @asynccontextmanager
    async def _stockdb_client(
        self, *, read_timeout: float | None = 120
    ) -> AsyncGenerator[AsyncClient]:
        """Create and close a configured httpx2 AsyncClient."""
        client = await asyncio.to_thread(
            AsyncClient,
            timeout=Timeout(connect=5, read=read_timeout, write=120, pool=10),
            follow_redirects=True,
            base_url=f"{settings.stockdb.stockdb_url}:{settings.stockdb.port}/api",
        )
        async with client:
            yield client


class TickerSelectionMixin(CommonMixin, mixin=True):
    """Mixin for interactive ticker selection state logic."""

    # Form fields
    selected_exchange_dropdown: str = ""
    allow_ticker_choice: bool = True
    ticker_choice: str = "Index Based"
    selected_ticker_dropdown: str = ""
    selected_ticker_dropdowns: list[str] = []
    index_choice: str = ""
    desired_choice_as_multi_select: bool = True

    @rx.var
    async def exchange_wise_index(self) -> dict:
        try:
            async with self._stockdb_client() as client:
                response = await client.get("/bulk/list-indexes")
                response.raise_for_status()
                if not response.content:
                    logger.warning("StockDB /bulk/list-indexes returned an empty body")
                    return {}
                payload = response.json()
        except Exception:
            logger.exception("Failed to fetch exchange-wise indexes from StockDB")
            return {}
        return payload if isinstance(payload, dict) else {}

    @rx.var
    async def available_index(self) -> list[str]:
        indexes = await self.exchange_wise_index
        # NOTE: self.selected_exchange comes from CommonMixin
        return indexes.get(self.selected_exchange) or []

    @rx.event
    async def set_exchange_dropdown(self, value: str):
        self.selected_exchange_dropdown = value
        self.selected_ticker_dropdown = ""
        self.selected_ticker_dropdowns = []
        self.selected_ticker = []
        self.index_choice = ""
        # NOTE: get_exchange_symbol comes from CommonMixin
        await self.get_exchange_symbol(value)

    @rx.event
    async def set_ticker_choice(self, value: str):
        self.ticker_choice = value

        # NOTE - for "All" committing right away
        if value == "All":
            # NOTE: available_tickers comes from CommonMixin
            _ = await self.available_tickers
            df = _[self.selected_exchange]
            self.selected_ticker = df.select("ticker").to_series().to_list()
        else:
            self.selected_ticker = []

    @rx.event
    async def set_index_choice(self, value: str):
        self.index_choice = value
        await self.get_tickers_for_index()

    @rx.event
    async def get_tickers_for_index(self):
        async with self._stockdb_client() as client:
            # NOTE - response --> [{ticker, company},...]
            response = await client.get(
                f"/per-security/{self.selected_exchange}/{self.index_choice}"
            )
        self.selected_ticker = [i["ticker"] for i in response.json()]

    @rx.event
    async def get_tickers_for_desired(self, values: list[str] | str):
        if isinstance(values, str):
            normalized_values = [values] if values else []
            self.selected_ticker_dropdown = values
        else:
            normalized_values = values
            self.selected_ticker_dropdown = values[0] if values else ""

        self.selected_ticker_dropdowns = normalized_values
        # NOTE: get_ticker_symbols comes from CommonMixin
        await self.get_ticker_symbols(normalized_values)


class ChatMixin(rx.State, mixin=True):
    """A mixin state for common chat data."""

    prompt: str = ""
    messages: list[Message] = []
    run_state: str = RunState.idle.value
    trace_steps: list[TraceStep] = []
    # Optional Agno session id used by multi-turn chat pages.
    current_session_id: str = ""

    @rx.event
    def set_prompt(self, value: str):
        self.prompt = value

    @rx.event
    def reset_prompt(self):
        self.prompt = ""
        # self.is_loading = True

    @rx.event
    def reset_chat(self):
        """Clear the conversation so the next message starts a fresh session."""
        if self.run_state == RunState.generating.value:
            return
        self.current_session_id = ""
        self.messages = []
        self.prompt = ""
        self.run_state = RunState.idle.value
        self._reset_steps()
        # AgentRunMixin fields (present when this mixin is composed with it).
        self.agent_error = ""
        self.agent_status_message = ""
        self.agent_run_id = ""
        self._active_agent_id = ""
        self.workflow_run_id = ""
        self._active_workflow_id = ""
        self.workflow_error = ""

    @rx.event
    async def append_message(self, role: Literal["user", "assistant"], content: str):
        if not content.strip():
            return

        self.messages.append(Message(role=role, content=content))

        # Reset the prompt only if the message is from the user
        if role == "user":
            yield type(self).reset_prompt

    @rx.event
    def toggle_message_steps(self, index: int):
        msg = self.messages[index]
        self.messages[index] = Message(
            role=msg.role,
            content=msg.content,
            steps=msg.steps,
            steps_open=not msg.steps_open,
            run_state=msg.run_state,
        )

    def _record_step(self, step: TraceStep):
        """Record a trace step for chat UIs (inline_steps + workflow_steps).

        Writes to trace_steps and, when the last message is an assistant
        bubble, appends the same step to msg.steps. This method must win MRO
        over CommonMixin (via TickerSelectionMixin) and AgentRunMixin on chat
        state classes — put ChatMixin first in their base list.
        """
        self.trace_steps = [*self.trace_steps, step]
        if self.messages and self.messages[-1].role == "assistant":
            last = self.messages[-1]
            self.messages[-1] = Message(
                role="assistant",
                content=last.content,
                steps=[*last.steps, step],
                steps_open=True if not last.steps else last.steps_open,
                run_state=last.run_state,
            )

    def _reset_steps(self):
        self.trace_steps = []

    def _update_last_assistant(
        self,
        *,
        content: str | None = None,
        append_content: str | None = None,
    ):
        """Update the streaming assistant message while preserving steps."""
        if not (self.messages and self.messages[-1].role == "assistant"):
            return
        last = self.messages[-1]
        new_content = last.content
        # appending text delta for streaming assistant
        if append_content is not None:
            new_content = last.content + append_content
        # replacing the entire message content for non-streaming assistant
        if content is not None:
            new_content = content
        self.messages[-1] = Message(
            role="assistant",
            content=new_content,
            # preserve steps and state
            steps=last.steps,
            steps_open=last.steps_open,
            run_state=last.run_state,
        )


class AgentRunMixin(rx.State, mixin=True):
    """A mixin state for common agent run data."""

    run_state: str = RunState.idle.value
    trace_steps: list[TraceStep] = []
    messages: list[Message] = []

    agent_run_id: str = ""
    agent_error: str = ""
    agent_status_message: str = ""

    workflow_run_id: str = ""
    workflow_error: str = ""

    _active_agent_id: str = ""
    _active_team_id: str = ""
    _active_workflow_id: str = ""

    @property
    def ai_client(self) -> AgentOSClient:
        return AgentOSClient(f"{settings.ai.ai_url}:{settings.ai.port}")

    @rx.var
    def has_resumable_run(self) -> bool:
        """True when the last run was cancelled/errored and could be resumed (future)."""
        return self.run_state in (RunState.cancelled.value, RunState.error.value)

    async def agent_run(self, **kwargs) -> agent_event.RunOutput:
        async with self:
            self._active_agent_id = kwargs["agent_id"]
            self._record_step(
                TraceStep(name=f"Running agent {kwargs['agent_id']}", icon="bot")
            )
        try:
            run_output = await self.ai_client.run_agent(**kwargs)
            async with self:
                self.agent_run_id = run_output.run_id
                self._record_step(
                    TraceStep(
                        name=f"Agent {kwargs['agent_id']} completed run", icon="bot"
                    )
                )
            return run_output

        except Exception as e:
            logger.exception("Agent stream failed", exc_info=e)
            async with self:
                self._record_step(
                    TraceStep(
                        name=f"Agent {kwargs['agent_id']} failed to generate",
                        icon="bot",
                        detail=str(e),
                        passed=False,
                    )
                )
                self.agent_error = f"Failed to generate due to error: {e}."
            # Re-raise to preserve return type contract
            raise

    async def workflow_run(self, **kwargs) -> workflow_event.WorkflowRunOutput:
        async with self:
            self._active_workflow_id = kwargs["workflow_id"]
            self._record_step(
                TraceStep(
                    name=f"Running workflow {kwargs['workflow_id']}", icon="workflow"
                )
            )
        try:
            run_output = await self.ai_client.run_workflow(**kwargs)
            async with self:
                self.workflow_run_id = run_output.run_id
                self._record_step(
                    TraceStep(
                        name=f"Workflow {kwargs['workflow_id']} completed run",
                        icon="workflow",
                    )
                )
            return run_output

        except Exception as e:
            logger.exception("Workflow run failed", exc_info=e)
            async with self:
                self._record_step(
                    TraceStep(
                        name=f"Workflow {kwargs['workflow_id']} failed to generate",
                        icon="workflow",
                        detail=str(e),
                        passed=False,
                    )
                )
                self.workflow_error = f"Failed to generate due to error: {e}."
            raise

    @staticmethod
    def _step_attr(step: Any, name: str, default: Any = None) -> Any:
        if isinstance(step, dict):
            return step.get(name, default)
        return getattr(step, name, default)

    @classmethod
    def _iter_step_outputs(cls, step_results: Any) -> Iterator[Any]:
        """Yield step outputs depth-first, including Parallel nested children."""
        for step in step_results or []:
            yield step
            if nested := cls._step_attr(step, "steps") or []:
                yield from cls._iter_step_outputs(nested)

    def _workflow_failure_message(
        self,
        run_output: workflow_event.WorkflowRunOutput,
        *,
        default_summary: str = "Workflow failed.",
    ) -> str:
        """Build a UI error string from a failed workflow run.

        Agno returns a string ``content`` summary on logical failure, while
        ``step_results`` (including nested Parallel children) hold the
        actionable per-step ``error`` / content strings.
        """
        content = run_output.content
        summary = (
            content.strip()
            if isinstance(content, str) and content.strip()
            else default_summary
        )

        failures: list[str] = []
        for step in self._iter_step_outputs(run_output.step_results):
            if self._step_attr(step, "success", True):
                continue
            # Prefer leaf failures; Parallel wrappers usually have a markdown
            # rollup that is noisier than the child step errors.
            if self._step_attr(step, "steps"):
                continue

            step_name = self._step_attr(step, "step_name") or "Unknown step"
            detail = self._step_attr(step, "error") or ""
            if not detail:
                step_content = self._step_attr(step, "content")
                if isinstance(step_content, str) and step_content.strip():
                    detail = step_content.strip()
            if not detail or detail == summary:
                continue
            failures.append(f"{step_name}: {detail}")

        return f"{summary}\n" + "\n".join(failures) if failures else summary

    async def stream_workflow_run(
        self,
        on_content: Callable[
            [
                workflow_event.StepOutputEvent
                | agent_event.RunContentEvent
                | team_event.RunContentEvent
            ],
            Awaitable[None],
        ]
        | None = None,
        on_complete: Callable[
            [workflow_event.WorkflowCompletedEvent], Awaitable[None]
        ]
        | None = None,
        on_event: Callable[
            [
                workflow_event.BaseWorkflowRunOutputEvent
                | agent_event.BaseAgentRunEvent
                | team_event.BaseTeamRunEvent
            ],
            Awaitable[None],
        ]
        | None = None,
        manage_lifecycle: bool = True,
        **kwargs,
    ):
        """Stream a workflow, including intermediate step and executor output.

        Content callbacks receive individual step outputs or executor content
        chunks, not necessarily the final workflow answer. Use on_complete for
        the final output and on_event for other workflow or executor events.
        Set manage_lifecycle=False when the caller already owns the busy window;
        terminal states and errors are still recorded by this method.
        """
        workflow_id = kwargs["workflow_id"]
        async with self:
            if manage_lifecycle and self.run_state == RunState.generating.value:
                return
            self._active_workflow_id = workflow_id
            self.workflow_run_id = ""
            if manage_lifecycle:
                self.run_state = RunState.generating.value
                self.workflow_error = ""
                self._reset_steps()
                self._set_last_assistant_run_state(RunState.generating)
            self._record_step(
                TraceStep(name=f"Running workflow {workflow_id}", icon="workflow")
            )

        try:
            completed = None
            async for event in self.ai_client.run_workflow_stream(**kwargs):
                # Nested workflows have their own run IDs and terminal events.
                is_root = isinstance(
                    event, workflow_event.BaseWorkflowRunOutputEvent
                ) and (
                    not event.parent_step_id
                    and not event.nested_depth
                    and (not event.workflow_id or event.workflow_id == workflow_id)
                    and (
                        not self.workflow_run_id
                        or not event.run_id
                        or event.run_id == self.workflow_run_id
                    )
                )
                if (
                    is_root
                    and isinstance(event, workflow_event.WorkflowStartedEvent)
                    and not self.workflow_run_id
                ):
                    async with self:
                        self.workflow_run_id = event.run_id or ""
                if on_event:
                    await on_event(event)

                if isinstance(
                    event,
                    (
                        workflow_event.StepOutputEvent,
                        agent_event.RunContentEvent,
                        team_event.RunContentEvent,
                    ),
                ):
                    if on_content:
                        await on_content(event)
                elif isinstance(event, workflow_event.StepStartedEvent):
                    async with self:
                        self._record_step(
                            TraceStep(
                                name=f"Running step {event.step_name or 'Unknown'}",
                                icon="workflow",
                            )
                        )
                elif isinstance(event, workflow_event.StepCompletedEvent):
                    async with self:
                        self._record_step(
                            TraceStep(
                                name=f"Step {event.step_name or 'Unknown'} completed",
                                icon="circle_check_big",
                            )
                        )
                elif isinstance(event, workflow_event.StepErrorEvent):
                    async with self:
                        self._record_step(
                            TraceStep(
                                name=f"Step {event.step_name or 'Unknown'} failed",
                                icon="circle_x",
                                detail=event.error or "",
                                passed=False,
                            )
                        )
                elif is_root and isinstance(
                    event, workflow_event.WorkflowCompletedEvent
                ):
                    completed = event
                elif is_root and isinstance(
                    event, workflow_event.WorkflowCancelledEvent
                ):
                    async with self:
                        self._record_step(
                            TraceStep(
                                name="Workflow cancelled",
                                icon="circle_minus",
                                detail=event.reason or event.content or "",
                                passed=False,
                            )
                        )
                        self.run_state = RunState.cancelled.value
                        self._set_last_assistant_run_state(RunState.cancelled)
                    return
                elif is_root and isinstance(
                    event,
                    (
                        workflow_event.WorkflowErrorEvent,
                        workflow_event.WorkflowPausedEvent,
                    ),
                ):
                    error = (
                        event.error or "Workflow failed."
                        if isinstance(event, workflow_event.WorkflowErrorEvent)
                        else "Workflow paused and requires intervention."
                    )
                    async with self:
                        self._record_step(
                            TraceStep(
                                name=f"Workflow {workflow_id} did not complete",
                                icon="circle_x",
                                detail=error,
                                passed=False,
                            )
                        )
                        self.workflow_error = error
                        self.run_state = RunState.error.value
                        self._set_last_assistant_run_state(RunState.error)
                    return

            if completed is None:
                async with self:
                    self.workflow_error = "Workflow ended without a completion event"
                    self.run_state = RunState.error.value
                    self._set_last_assistant_run_state(RunState.error)
                return
            if on_complete:
                await on_complete(completed)
            async with self:
                self._record_step(
                    TraceStep(
                        name=f"Workflow {workflow_id} completed run", icon="workflow"
                    )
                )
                self.run_state = RunState.completed.value
                self._set_last_assistant_run_state(RunState.completed)
        except Exception as e:
            logger.exception("Workflow stream failed", exc_info=e)
            async with self:
                self._record_step(
                    TraceStep(
                        name=f"Workflow {workflow_id} failed to generate",
                        icon="workflow",
                        detail=str(e),
                        passed=False,
                    )
                )
                self.workflow_error = f"Failed to generate due to error: {e}."
                self.run_state = RunState.error.value
                self._set_last_assistant_run_state(RunState.error)

    async def stream_agent_run(
        self,
        on_content: Callable[
            [agent_event.RunContentEvent | team_event.RunContentEvent], Awaitable[None]
        ]
        | None = None,
        on_complete: Callable[
            [agent_event.RunCompletedEvent | team_event.RunCompletedEvent],
            Awaitable[None],
        ]
        | None = None,
        manage_lifecycle: bool = True,
        **kwargs,
    ):
        team_id = kwargs.get("team_id")
        agent_id = kwargs.get("agent_id")
        is_team = bool(team_id)
        component_id = team_id or agent_id or "unknown"
        stream_events = (
            self.ai_client.run_team_stream
            if is_team
            else self.ai_client.run_agent_stream
        )
        started_events = (
            team_event.RunStartedEvent,
            agent_event.RunStartedEvent,
        )
        tool_started_events = (
            team_event.ToolCallStartedEvent,
            agent_event.ToolCallStartedEvent,
        )
        tool_completed_events = (
            team_event.ToolCallCompletedEvent,
            agent_event.ToolCallCompletedEvent,
        )
        tool_error_events = (
            team_event.ToolCallErrorEvent,
            agent_event.ToolCallErrorEvent,
        )
        content_events = (
            team_event.RunContentEvent,
            agent_event.RunContentEvent,
        )
        cancelled_events = (
            team_event.RunCancelledEvent,
            agent_event.RunCancelledEvent,
        )
        error_events = (team_event.RunErrorEvent, agent_event.RunErrorEvent)
        completed_events = (
            team_event.RunCompletedEvent,
            agent_event.RunCompletedEvent,
        )

        async with self:
            # Record the active id up front so cancel can target the right run
            # even when manage_lifecycle=False.
            self._record_step(
                TraceStep(
                    name=f"Running {'team' if is_team else 'agent'} {component_id}",
                    icon="bot",
                )
            )
            if is_team:
                self._active_team_id = team_id
                self._active_agent_id = ""
            else:
                self._active_agent_id = agent_id or ""
                self._active_team_id = ""

            # manage_lifecycle=True: the mixin owns the generating state window (sets/resets + guards).
            # manage_lifecycle=False: the caller owns it (e.g. to wrap pre-stream work like cache lookup).
        if manage_lifecycle:
            # Guard: a run is already in flight, ignore the new request (prevents overlapping runs).
            if self.run_state == RunState.generating.value:
                return

            # Update UI state before starting the agent run
            async with self:
                # Mark busy: flips button to disabled + shows spinner in the UI.
                self.run_state = RunState.generating.value
                self.agent_error = ""
                self.agent_status_message = "Generating…"
                self.agent_run_id = ""
                self._reset_steps()
                self._set_last_assistant_run_state(RunState.generating)

        try:
            completed = None

            async for event in stream_events(**kwargs):
                is_member = is_team and (
                    not isinstance(event, team_event.BaseTeamRunEvent)
                    or event.team_id != team_id
                    or bool(event.parent_run_id)
                )
                member_name = (
                    getattr(event, "agent_name", None)
                    or getattr(event, "agent_id", None)
                    or getattr(event, "team_name", None)
                    or getattr(event, "team_id", None)
                    or "Unknown member"
                )
                trace_prefix = f"Member {member_name}: " if is_member else ""
                if is_member:
                    if isinstance(event, content_events):
                        continue
                    if isinstance(
                        event,
                        started_events
                        + completed_events
                        + cancelled_events
                        + error_events,
                    ):
                        failed = isinstance(event, cancelled_events + error_events)
                        async with self:
                            self._record_step(
                                TraceStep(
                                    name=f"{trace_prefix}{event.event}",
                                    icon="circle_x" if failed else "bot",
                                    detail=str(event.content or "") if failed else "",
                                    passed=not failed,
                                )
                            )
                        continue
                if isinstance(event, started_events):
                    async with self:
                        self.agent_run_id = event.run_id
                        self._record_step(
                            TraceStep(
                                name="Running model",
                                icon="brain",
                                detail=f"Model: {event.model}",
                            )
                        )
                        logger.debug(
                            f"using model {event.model} for {'team' if is_team else 'agent'}: {component_id} with run_id: {self.agent_run_id}"
                        )
                # Tool calling events - guard against None tool
                elif isinstance(event, tool_started_events):
                    if event.tool and event.tool.tool_name:
                        async with self:
                            self._record_step(
                                TraceStep(
                                    name=f"{trace_prefix}Tool calling",
                                    icon="hammer",
                                    detail=f"Tool: {event.tool.tool_name}",
                                )
                            )
                elif isinstance(event, tool_completed_events):
                    if event.tool and event.tool.tool_name:
                        async with self:
                            self._record_step(
                                TraceStep(
                                    name=f"{trace_prefix}Tool completed",
                                    icon="circle_check_big",
                                    detail=f"Tool: {event.tool.tool_name}",
                                )
                            )
                elif isinstance(event, tool_error_events):
                    if event.tool and event.tool.tool_name:
                        async with self:
                            self._record_step(
                                TraceStep(
                                    name=f"{trace_prefix}Tool error",
                                    icon="circle_x",
                                    detail=f"Tool: {event.tool.tool_name}",
                                    passed=False,
                                )
                            )
                elif isinstance(event, content_events):
                    if on_content:
                        await on_content(event)
                # Cancellation event
                elif isinstance(event, cancelled_events):
                    async with self:
                        self._record_step(
                            TraceStep(
                                name="Request cancelled",
                                icon="circle_minus",
                                passed=False,
                            )
                        )
                        self.agent_status_message = "Request cancelled"
                        # Mark both the global and per-message state as resumable.
                        self.run_state = RunState.cancelled.value
                        self._set_last_assistant_run_state(RunState.cancelled)
                    return
                # Error event
                elif isinstance(event, error_events):
                    async with self:
                        self._record_step(
                            TraceStep(
                                name=f"{'Team' if is_team else 'Agent'} {component_id} failed to generate",
                                icon="bot",
                                detail=f"Error: {event.content}",
                                passed=False,
                            )
                        )
                        self.agent_status_message = (
                            "Generation failed. Please try again later."
                        )
                        self.agent_error = event.content
                        self.run_state = RunState.error.value
                        self._set_last_assistant_run_state(RunState.error)
                        logger.error(f"Run error: {event.content}")
                    return
                # Completion event
                elif isinstance(event, completed_events):
                    completed = event
                    logger.debug(
                        f"{completed.run_id} {'team' if is_team else 'agent'} run completed successfully"
                    )

            # processing the completion event
            if completed is None:
                async with self:
                    self.agent_error = "Generation ended without a completion event"
                    self.agent_status_message = "Generation failed"
                    self.run_state = RunState.error.value
                    self._set_last_assistant_run_state(RunState.error)
                return
            if on_complete:
                await on_complete(completed)

            # Clean finish with LLM output
            async with self:
                self._record_step(
                    TraceStep(
                        name=f"{'Team' if is_team else 'Agent'} {component_id} completed run",
                        icon="bot",
                    )
                )
                self.run_state = RunState.completed.value
                self._set_last_assistant_run_state(RunState.completed)

        except Exception as e:
            logger.exception("Agent stream failed", exc_info=e)
            async with self:
                self._record_step(
                    TraceStep(
                        name=f"{'Team' if is_team else 'Agent'} {component_id} failed to generate",
                        icon="bot",
                        detail=f"Error: {e}",
                        passed=False,
                    )
                )
                self.agent_error = f"Failed to generate due to error: {e}."
                self.agent_status_message = ""
                self.run_state = RunState.error.value
                self._set_last_assistant_run_state(RunState.error)

        finally:
            if manage_lifecycle:
                async with self:
                    # Only reset to idle if we ended in a terminal *non-resumable*
                    # state. Preserve cancelled/error so resume UI stays available.
                    if self.run_state == RunState.generating.value:
                        # Safety net: stream ended without a terminal event.
                        self.run_state = RunState.completed.value
                        self._set_last_assistant_run_state(RunState.completed)

    @rx.event
    async def cancel_agent_run(self):
        """Request server-side cancellation of the active run."""
        if self.run_state != RunState.generating.value or not self.agent_run_id:
            return
        try:
            self._record_step(
                TraceStep(name="Canceling agent run", icon="circle_minus", passed=False)
            )
            if self._active_team_id:
                await self.ai_client.cancel_team_run(
                    team_id=self._active_team_id,
                    run_id=self.agent_run_id,
                )
            else:
                await self.ai_client.cancel_agent_run(
                    agent_id=self._active_agent_id,
                    run_id=self.agent_run_id,
                )
        except Exception as e:
            logger.error("Cancel request failed", exc_info=e)
            async with self:
                self.agent_error = f"Failed to cancel run: {e}"

    @rx.event
    async def cancel_workflow_run(self):
        """Request server-side cancellation of the active workflow run."""
        if self.run_state != RunState.generating.value or not self.workflow_run_id:
            return
        try:
            self._record_step(
                TraceStep(
                    name="Canceling workflow run", icon="circle_minus", passed=False
                )
            )
            await self.ai_client.cancel_workflow_run(
                workflow_id=self._active_workflow_id,
                run_id=self.workflow_run_id,
            )
        except Exception as e:
            logger.error("Cancel workflow request failed", exc_info=e)
            async with self:
                self.workflow_error = f"Failed to cancel run: {e}"

    @rx.event(background=True)
    async def resume_agent_run(self, message_index: int):
        """Resume a previously cancelled/interrupted run"""
        if not self.has_resumable_run:
            return
        # TODO - Agno's resume api
        raise NotImplementedError("Resume not yet implemented — pending Agno API.")

    def _set_last_assistant_run_state(self, state: RunState):
        """Stamp the run_state onto the streaming assistant message."""
        if self.messages and self.messages[-1].role == "assistant":
            last = self.messages[-1]
            self.messages[-1] = Message(
                role="assistant",
                content=last.content,
                steps=last.steps,
                steps_open=last.steps_open,
                run_state=state.value,
            )

    def _record_step(self, step: TraceStep):
        """Append to trace_steps only (workflow_steps on non-chat pages).

        On states that also use ChatMixin, this implementation is shadowed
        unless ChatMixin is listed earlier in the class bases. Non-chat states
        (e.g. DataState) should not include ChatMixin; AgentRunMixin order
        relative to TickerSelectionMixin only affects which flat-log variant runs.
        """
        self.trace_steps = [*self.trace_steps, step]

    def _reset_steps(self):
        """Clear the flat step log."""
        self.trace_steps = []
