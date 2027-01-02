import asyncio
import contextlib
import logging
import uuid
from typing import Any

import polars as pl
import reflex as rx
from agno.run.agent import RunCompletedEvent, RunContentEvent
from stocksense.strategy.catalog import (
    AnalysisDomainIndex,
    AnalysisDomainTypes,
    StrategyCategoryTypes,
    StrategyDescriptor,
    get_strategy_by_id,
)
from stocksense.strategy.catalog.registry import (
    StrategyRegistry,
    filter_strategies,
    get_registry,
)

from webapp.state.playground._data import POLARS_AG_GRID_FILTER_MAP
from webapp.state.shared import AgentRunMixin, ChatMixin, TickerSelectionMixin, settings
from webapp.types import Message, RunState, TraceStep

logger = logging.getLogger("stocksense")
_NUMERIC_PARAM_TYPES = ("int", "float")


def _api_detail(response) -> str:
    """Pull FastAPI's ``{"detail": ...}`` message out of an error response."""
    with contextlib.suppress(Exception):
        detail = response.json().get("detail")
        if detail:
            return str(detail)
    return response.text


# Try multiple ways to parse domain keys since they can come from different sources
# (enum names, enum values, or raw strings from the UI)
def _resolve_analysis_domain(domain_key: str) -> AnalysisDomainTypes | None:
    if not domain_key:
        return None
    try:
        return AnalysisDomainTypes[domain_key]
    except KeyError:
        try:
            return AnalysisDomainTypes(domain_key)
        except ValueError:
            return None


def _parameter_specs(parameters: dict[str, Any]) -> list[dict[str, str]]:
    """Flatten a strategy's ``parameters`` blob into render-ready string rows.

    The catalog types ``parameters`` as ``dict[str, Any]``, so every field is
    optional and the value may not even be a mapping. Everything is coerced to
    ``str`` here to keep the rows friendly to Reflex vars and tables.
    """
    specs: list[dict[str, str]] = []
    for name, meta in parameters.items():
        # Handle both full parameter definitions and shorthand notation where
        # the value itself is the default (e.g., "period: 14" instead of "period: {default: 14}")
        if not isinstance(meta, dict):
            meta = {"default": meta}

        param_type = str(meta.get("type", "") or "")
        min_v, max_v = meta.get("min"), meta.get("max")
        default = meta.get("default")
        specs.append({
            "name": name,
            "type": param_type,
            "default": "" if default is None else str(default),
            "min": "" if min_v is None else str(min_v),
            "max": "" if max_v is None else str(max_v),
            "range": (
                f"{min_v}–{max_v}" if min_v is not None and max_v is not None else ""
            ),
            "description": str(meta.get("description", "") or ""),
        })
    return specs


# Convert user input strings to their proper types with friendly error messages
# Returns a tuple of (converted_value, error_message) for flexible error handling
def _cast_param(value: str, param_type: str) -> tuple[Any, str]:
    """Cast a raw input string to ``param_type``, returning ``(value, error)``."""
    if param_type == "bool":
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes"}:
            return True, ""
        return (
            (False, "")
            if normalized in {"false", "0", "no"}
            else (None, "Must be true or false")
        )
    elif param_type == "float":
        try:
            return float(value), ""
        except ValueError:
            return None, "Must be a number"
    elif param_type == "int":
        try:
            return int(value), ""
        except ValueError:
            return None, "Must be a whole number"
    return value, ""


def _validate_param(value: str, spec: dict[str, str]) -> str:
    """Return a human readable error for ``value``, or an empty string if valid."""
    param_type = spec["type"]
    # Empty inputs are always valid - they tell the backend to use strategy defaults
    # This lets users override only what they need without filling every field
    if not value.strip():
        return ""

    casted, error = _cast_param(value, param_type)
    if error:
        return error
    if param_type not in _NUMERIC_PARAM_TYPES:
        return ""

    if spec["min"]:
        minimum, _ = _cast_param(spec["min"], param_type)
        if minimum is not None and casted < minimum:
            return f"Must be ≥ {spec['min']}"
    if spec["max"]:
        maximum, _ = _cast_param(spec["max"], param_type)
        if maximum is not None and casted > maximum:
            return f"Must be ≤ {spec['max']}"
    return ""


def _rows_for_strategy(
    strategy_id: str,
    specs: list[dict[str, str]],
    inputs: dict[str, str],
    errors: dict[str, str],
) -> list[dict[str, str]]:
    """Merge one strategy's specs with its current input state, for `rx.foreach`."""
    rows: list[dict[str, str]] = []
    for spec in specs:
        name, param_type, default = spec["name"], spec["type"], spec["default"]
        rows.append({
            **spec,
            "strategy_id": strategy_id,
            "value": inputs.get(name, ""),
            "error": errors.get(name, ""),
            "placeholder": default or "value",
            # Smart input types: numeric fields get number inputs with steppers,
            # everything else stays text for maximum flexibility (like column names)
            "input_type": ("number" if param_type in _NUMERIC_PARAM_TYPES else "text"),
            "step": "1" if param_type == "int" else "any",
            "hint": (
                f"Default: {default}" if default else "Blank uses the strategy default"
            ),
        })
    return rows


def _resolved_params_for_strategy(
    specs: list[dict[str, str]], inputs: dict[str, str]
) -> dict[str, Any]:
    """Cast, validated payload for one strategy's parameters."""
    payload: dict[str, Any] = {}
    for spec in specs:
        raw = inputs.get(spec["name"], "")
        if not raw.strip() or _validate_param(raw, spec):
            continue
        value, error = _cast_param(raw, spec["type"])
        if error:
            continue
        payload[spec["name"]] = value
    return payload


def _lookup_id(df: pl.DataFrame, dropdown_value: str) -> str:
    """Resolve a "Name (ID)" dropdown label back to its raw ID."""
    return df.filter(pl.col("dropdown") == dropdown_value).select("id").item()


def _dropdown_for_id(df: pl.DataFrame, id_value: str) -> str:
    """Resolve a raw ID to its "Name (ID)" dropdown label."""
    return df.filter(pl.col("id") == id_value).select("dropdown").item()


class StrategyDiscoveryState(TickerSelectionMixin, AgentRunMixin, rx.State):
    # Manages the hierarchical selection flow: Domain → Category → Strategy

    # selection
    selected_domain: str = ""
    selected_strategy_category: str = ""
    selected_strategy: str = ""
    strategy: StrategyDescriptor | None = None

    # Run metadata
    run_state: str = RunState.idle.value
    trace_steps: list[TraceStep] = []

    # backend state
    _registry: StrategyRegistry = get_registry()

    @rx.var(cache=True)
    def analysis_domain(self) -> AnalysisDomainIndex:
        return self._registry.domains

    @rx.var(cache=True)
    def available_domain(self) -> list[str]:
        return list(self._registry.domains.domains.keys())

    @rx.var(cache=True)
    def available_strategy_category(self) -> dict[str, StrategyCategoryTypes]:
        domain = _resolve_analysis_domain(self.selected_domain)
        if domain is None:
            return {}
        # Build a map of category names to their types by peeking at the first strategy
        # in each category (all strategies in a category share the same type)
        return {
            i.name: i.strategies[next(iter(i.strategies))].category
            for i in self._registry.by_domain.get(domain, ())
        }

    @rx.var(cache=True)
    def available_strategy(self) -> dict[str, str]:
        if not self.selected_strategy_category:
            return {}
        domain = _resolve_analysis_domain(self.selected_domain)
        if domain is None:
            return {}
        category = self.available_strategy_category.get(self.selected_strategy_category)
        if category is None:
            return {}
        strategy = filter_strategies(domain=domain, category=category)

        return {i.name: i.id for i in strategy}

    @rx.var(cache=True)
    def strategy_json(self) -> str:
        return "" if self.strategy is None else self.strategy.model_dump_json(indent=2)

    @rx.var(cache=True)
    def strategy_category_label(self) -> str:
        if self.strategy is None:
            return ""
        category = self.strategy.category
        return category.value if hasattr(category, "value") else str(category)

    @rx.var(cache=True)
    def domain_id_labels(self) -> dict[str, str]:
        # Convert domain IDs to human-readable labels, handling both enum values
        # and plain strings for flexible display in the UI
        labels: dict[str, str] = {}
        for key, domain in self._registry.domains.domains.items():
            domain_id = domain.id
            labels[key] = (
                domain_id.value.title()
                if hasattr(domain_id, "value")
                else str(domain_id)
            )
        return labels

    @rx.var(cache=True)
    def strategy_market_regimes(self) -> list[str]:
        if self.strategy is None:
            return []
        return [
            r.value if hasattr(r, "value") else str(r)
            for r in self.strategy.market_regimes
        ]

    @rx.var(cache=True)
    def strategy_time_horizons(self) -> list[str]:
        if self.strategy is None:
            return []
        return [
            h.value if hasattr(h, "value") else str(h)
            for h in self.strategy.time_horizons
        ]

    @rx.var(cache=True)
    def strategy_parameter_rows(self) -> list[dict[str, str]]:
        if self.strategy is None:
            return []
        return _parameter_specs(self.strategy.parameters)

    @rx.event
    def set_domain(self, value: str) -> None:
        self.selected_domain = value
        # Cascade reset: changing domain invalidates category and strategy selections
        # to prevent showing incompatible options
        self.selected_strategy_category = ""
        self.selected_strategy = ""
        self.strategy = None

    @rx.event
    def set_strategy_category(self, value: str) -> None:
        self.selected_strategy_category = value
        self.selected_strategy = ""
        self.strategy = None

    @rx.event
    def set_strategy(self, value: str) -> None:
        self.selected_strategy = value
        strategy_id = self.available_strategy.get(value)
        self.strategy = (
            get_strategy_by_id(strategy_id) if strategy_id is not None else None
        )


# NOTE - ChatMixin must be first so _record_step attaches agent trace steps to the assistant message (inline_steps)
class StrategyAIState(ChatMixin, TickerSelectionMixin, AgentRunMixin, rx.State):
    """State for multi-turn strategy-selector chat (no pre-chat bootstrap step)"""

    trace_steps: list[TraceStep] = []
    messages: list[Message] = []

    # Conversational AI interface for strategy discovery - maintains session state
    # across multiple turns so the agent remembers context from previous questions
    run_state: str = RunState.idle.value
    # Agno session for the conversation; minted on the first user message.
    # (Also declared on ChatMixin — kept here for clarity of this page's contract.)
    current_session_id: str = ""

    @rx.event
    def submit_example(self, text: str):
        """Fill the prompt from an empty-state chip and submit (click = send)."""
        # Quick-start from example prompts: populate input and auto-submit
        # Prevents double-submission if a generation is already running
        if self.run_state == RunState.generating.value:
            return
        self.prompt = text
        yield StrategyAIState.generate_answer

    @rx.event(background=True)
    async def generate_answer(self):
        if self.run_state == RunState.generating.value:
            return

        prompt = self.prompt.strip()
        if not prompt:
            return

        async with self:
            # Session lifecycle: create once on first message, reuse for follow-ups
            # This enables multi-turn conversations where the AI remembers prior context
            first_turn = not self.current_session_id
            if first_turn:
                self.current_session_id = str(uuid.uuid4())
            # Do not set run_state=generating here — stream_agent_run(manage_lifecycle=True)
            # owns the busy window and will no-op if we mark generating first.
            self.messages.append(Message(role="user", content=prompt))
            self.prompt = ""  # rest the user prompt input field.
            self.messages.append(Message(role="assistant", content=""))
            session_id = self.current_session_id

        # Stream the AI response in real-time while managing the busy state automatically
        # The lifecycle manager prevents race conditions during concurrent requests
        await self.stream_agent_run(
            agent_id="strategy-selector",
            message=prompt,
            factory_input={"model": settings.ai.strategy_selector_model},
            session_id=session_id,
            on_content=self._on_content,
            on_complete=self._on_answer_completed,
            manage_lifecycle=True,
        )
        if first_turn:
            # Give the session a meaningful name based on the first question
            # Fire-and-forget pattern: don't block the response on this cosmetic update
            return StrategyAIState.rename_session(session_id, prompt)

    @rx.event(background=True)
    async def rename_session(self, session_id: str, prompt: str):
        """Best-effort session rename; fire-and-forget from generate_answer."""
        # Best-effort rename - if it fails, no big deal, the session still works
        # Suppressing exceptions keeps the main flow clean and responsive
        with contextlib.suppress(Exception):
            await self.ai_client._apatch(
                endpoint="/debug/session/rename",
                data={
                    "session_id": session_id,
                    "session_type": "agent",
                    "content": [prompt],
                },
            )
            logger.debug(f"renamed strategy-selector session: {session_id}")

    async def _on_content(self, event: RunContentEvent):
        """Append each text delta to the streaming assistant message."""
        async with self:
            self._update_last_assistant(append_content=event.content or "")

    async def _on_answer_completed(self, completed: RunCompletedEvent):
        async with self:
            self._update_last_assistant(content=completed.content or "")
            self.agent_status_message = ""


class ApplyStrategyState(TickerSelectionMixin, AgentRunMixin, rx.State):
    """State for apply strategy"""

    trace_steps: list[TraceStep] = []

    # Selection state
    select_dataset_dropdown: str = ""
    select_dataset_id: str = ""
    # Multiple strategies can now be applied in one go, so selection is a list.
    select_strategy_dropdown: list[str] = []
    select_strategy_ids: list[str] = []

    # Parameter state is split into per-strategy layers for clean separation of concerns.
    # Every mapping below is keyed by strategy_id so each selected strategy keeps its
    # own independent set of parameters.
    strategy_params: dict[str, dict[str, Any]] = {}  # raw API response
    strategy_param_specs: dict[
        str, list[dict[str, str]]
    ] = {}  # flattened, UI-ready rows with metadata
    param_inputs: dict[str, dict[str, str]] = {}  # user inputs
    param_errors: dict[str, dict[str, str]] = {}
    params_errors: dict[str, str] = {}  # load failures, keyed by strategy_id

    # Result of `POST /strategy/apply`, shaped for ag_grid.
    data: list[dict] = []
    columns_def: list[dict] = []
    apply_data_ready: bool = False
    apply_state: str = RunState.idle.value
    apply_error: str = ""
    _cancel_event: asyncio.Event = asyncio.Event()

    # AI workflow: natural-language strategy application (alternative to manual selection)
    ai_prompt: str = ""
    dataset_explanation: str = ""
    strategies_explanation: str = ""

    # LLM Agent / workflow state
    run_state: str = RunState.idle.value
    # Agno session for the conversation; minted on the first user message.
    current_session_id: str = ""

    @rx.var(cache=True)
    async def available_datasets(self) -> pl.DataFrame:
        async with self._stockdb_client() as client:
            response = await client.get("/operation/data")
            datasets = pl.DataFrame([
                {"id": i["dataset_id"], "name": i["name"]} for i in response.json()
            ])
            # Format dropdown labels as "Name (ID)" for easy identification
            # while keeping the actual ID separate for API calls
            datasets = datasets.with_columns(
                dropdown=pl.col("name") + " (" + pl.col("id") + ")"
            )
            return datasets

    @rx.var(cache=True)
    async def available_datasets_dropdown(self) -> list[str]:
        _ = await self.available_datasets
        return _.select("dropdown").to_series().to_list()

    @rx.var(cache=True)
    async def available_strategies(self) -> pl.DataFrame:
        async with self._stockdb_client() as client:
            response = await client.get("/strategy")
            strategies = pl.DataFrame([
                {"id": i["id"], "name": i["name"]} for i in response.json()
            ])
            strategies = strategies.with_columns(
                dropdown=pl.col("name") + " (" + pl.col("id") + ")"
            )
            return strategies

    @rx.var(cache=True)
    async def available_strategies_dropdown(self) -> list[str]:
        _ = await self.available_strategies
        return _.select("dropdown").to_series().to_list()

    @rx.var(cache=True)
    async def selected_strategies_info(self) -> list[dict[str, str]]:
        """Selected strategies as ``{"id", "name"}`` pairs, in selection order."""
        strategies = await self.available_strategies
        infos: list[dict[str, str]] = []
        for strategy_id in self.select_strategy_ids:
            match = strategies.filter(pl.col("id") == strategy_id)
            name = match.select("name").item() if match.height else strategy_id
            infos.append({"id": strategy_id, "name": name})
        return infos

    @rx.var(cache=True)
    def params_error(self) -> str:
        return "; ".join(self.params_errors.values())

    @rx.var(cache=True)
    def param_rows_by_strategy(self) -> dict[str, list[dict[str, str]]]:
        """Specs merged with the current input value and error, for `rx.foreach`."""
        return {
            strategy_id: _rows_for_strategy(
                strategy_id,
                specs,
                self.param_inputs.get(strategy_id, {}),
                self.param_errors.get(strategy_id, {}),
            )
            for strategy_id, specs in self.strategy_param_specs.items()
        }

    @rx.var(cache=True)
    def has_params(self) -> bool:
        return any(self.strategy_param_specs.values())

    @rx.var(cache=True)
    def has_param_errors(self) -> bool:
        return any(any(errors.values()) for errors in self.param_errors.values())

    @rx.var(cache=True)
    def resolved_params_by_strategy(self) -> dict[str, dict[str, Any]]:
        """Cast, validated payload per strategy for `POST /strategy/apply`."""
        return {
            strategy_id: _resolved_params_for_strategy(
                specs, self.param_inputs.get(strategy_id, {})
            )
            for strategy_id, specs in self.strategy_param_specs.items()
        }

    @rx.var(cache=True)
    def can_apply(self) -> bool:
        # All green lights: dataset selected, at least one strategy selected, and no
        # validation errors. This gates the "Apply" button to prevent incomplete submissions
        return bool(
            self.select_dataset_id
            and self.select_strategy_ids
            and not any(self.params_errors.values())
            and not self.has_param_errors
        )

    @rx.event
    def set_ai_prompt(self, value: str):
        self.ai_prompt = value

    @rx.event
    async def set_select_dataset_id(self, value: str):
        self.select_dataset_dropdown = value
        _ = await self.available_datasets
        self.select_dataset_id = _lookup_id(_, value)
        # clearing LLM explanation if any for manual selection
        self.dataset_explanation = ""

        self._clear_results()

    @rx.event
    async def set_select_strategy_ids(self, value: list[str]):
        """Multi-select on_change: resolve IDs, then load/drop params to match."""
        self.select_strategy_dropdown = value
        strategies = await self.available_strategies
        new_ids = [_lookup_id(strategies, v) for v in value]
        keep = set(new_ids)
        added_ids = keep - set(self.select_strategy_ids)
        self.select_strategy_ids = new_ids
        # clearing LLM explanation if any for manual selection
        self.strategies_explanation = ""

        # Drop parameter state for strategies that got deselected
        self.strategy_params = {
            k: v for k, v in self.strategy_params.items() if k in keep
        }
        self.strategy_param_specs = {
            k: v for k, v in self.strategy_param_specs.items() if k in keep
        }
        self.param_inputs = {k: v for k, v in self.param_inputs.items() if k in keep}
        self.param_errors = {k: v for k, v in self.param_errors.items() if k in keep}
        self.params_errors = {k: v for k, v in self.params_errors.items() if k in keep}

        # Auto-load parameters for newly selected strategies
        # This keeps the form in sync with the selected strategies' requirements
        for strategy_id in added_ids:
            await self.load_params(strategy_id)

        self._clear_results()

    @rx.event
    async def load_params(self, strategy_id: str):
        """Fetch one strategy's parameters and seed its input fields."""
        # Fetch parameter definitions from the API and initialize the input form
        self.params_errors = {
            k: v for k, v in self.params_errors.items() if k != strategy_id
        }
        try:
            async with self._stockdb_client() as client:
                response = await client.get(f"/strategy/id/{strategy_id}")
                response.raise_for_status()
                parameters = response.json().get("parameters", {}) or {}
        except Exception as e:
            logger.exception("failed to load strategy parameters", exc_info=e)
            self.params_errors = {
                **self.params_errors,
                strategy_id: f"Failed to load parameters: {e}",
            }
            return
        self.strategy_params = {**self.strategy_params, strategy_id: parameters}
        self.strategy_param_specs = {
            **self.strategy_param_specs,
            strategy_id: _parameter_specs(parameters),
        }
        self._reset_strategy_params(strategy_id)

    @rx.event
    def set_param_value(self, strategy_id: str, name: str, value: str):
        """Update a single parameter and re-validate just that field."""
        specs = self.strategy_param_specs.get(strategy_id, [])
        spec = next((s for s in specs if s["name"] == name), None)
        if spec is None:
            return
        # Live validation: check the input immediately as the user types
        # Keeps error messages in sync without waiting for form submission
        self.param_inputs = {
            **self.param_inputs,
            strategy_id: {
                **self.param_inputs.get(strategy_id, {}),
                name: value,
            },
        }
        self.param_errors = {
            **self.param_errors,
            strategy_id: {
                **self.param_errors.get(strategy_id, {}),
                name: _validate_param(value, spec),
            },
        }

    @rx.event(background=True)
    async def apply_strategy(self):
        """Apply the selected strategy to the selected dataset and preview the result."""
        async with self:
            if self.apply_state == RunState.generating.value:
                return
            self.apply_state = RunState.generating.value
            self.apply_data_ready = False
            self.apply_error = ""
            self.data = []
            self.columns_def = []
            self._cancel_event.clear()
            # Blank/invalid inputs are already omitted, so the backend falls back
            # to each strategy function's own default.
            resolved_params_by_strategy = self.resolved_params_by_strategy
            payload = {
                "registered_dataset_id": self.select_dataset_id,
                "strategies": [
                    {
                        "strategy_id": strategy_id,
                        "parameters": resolved_params_by_strategy.get(strategy_id, {}),
                    }
                    for strategy_id in self.select_strategy_ids
                ],
            }

        try:
            async with self._stockdb_client() as client:
                response = await client.post(url="/strategy/apply", json=payload)
            if response.is_error:
                async with self:
                    self.apply_error = (
                        f"Failed to apply strategy: {_api_detail(response)}"
                    )
                    self.apply_state = RunState.error.value
                return
            result = response.json()
        except Exception as e:
            logger.exception("failed to apply strategy", exc_info=e)
            async with self:
                self.apply_error = f"Failed to apply strategy: {e}"
                self.apply_state = RunState.error.value
            return

        if not result:
            async with self:
                self.apply_state = RunState.idle.value
            return rx.toast.warning(
                "Strategy applied but returned no rows.",
                position="bottom-right",
            )

        await self._process_results(pl.LazyFrame(result))

    @rx.event
    def cancel_applying(self):
        """Cancel the in-flight apply and drop any partial result."""
        self._cancel_event.set()
        self.apply_state = RunState.cancelled.value
        self._clear_results()

    async def _process_results(self, data: pl.LazyFrame):
        """Collect the result frame into ag_grid row data + column defs."""
        schema = data.collect_schema()
        column_def = [
            {
                "field": col,
                "filter": POLARS_AG_GRID_FILTER_MAP[schema[col]],
                "sortable": True,
            }
            for col in schema
        ]

        async with self:
            if not self._cancel_event.is_set():
                _ = await data.collect_async()
                self.data = _.to_dicts()
                self.columns_def = column_def
                self.apply_data_ready = True
                self.apply_state = RunState.idle.value

    @rx.event
    def reset_params(self):
        """Reset every selected strategy's parameters back to its catalog default."""
        # Restore all parameters to their catalog defaults
        # Useful when users want to start fresh after experimenting with values
        for strategy_id in self.strategy_param_specs:
            self._reset_strategy_params(strategy_id)

    @rx.event
    def clear_params(self):
        """Blank every parameter so the backend defaults are used."""
        # Blank out all inputs to let the backend apply its own defaults
        # Different from reset: this removes user overrides entirely
        self.param_inputs = {
            strategy_id: dict.fromkeys(inputs, "")
            for strategy_id, inputs in self.param_inputs.items()
        }
        self.param_errors = {
            strategy_id: dict.fromkeys(inputs, "")
            for strategy_id, inputs in self.param_errors.items()
        }

    @rx.event(background=True)
    async def submit_ai_prompt(self):
        """Run strategy-application workflow and hydrate the manual-selection UI."""
        if self.run_state == RunState.generating.value:
            return

        prompt = self.ai_prompt.strip()
        if not prompt:
            return

        async with self:
            self.run_state = RunState.generating.value
            self.workflow_error = ""
            self.dataset_explanation = ""
            self.strategies_explanation = ""
            if not self.current_session_id:
                self.current_session_id = str(uuid.uuid4())
            session_id = self.current_session_id

        try:
            run_output = await self.workflow_run(
                workflow_id="strategy-application",
                message=prompt,
                session_id=session_id,
            )
            draft = run_output.content

            if isinstance(draft, dict) and draft.get("needs_clarification"):
                async with self:
                    self.workflow_error = str(
                        draft.get("clarification_question")
                        or draft.get("explanation")
                        or "Clarification needed to continue."
                    )
                    self.run_state = RunState.idle.value
                return

            if not _is_strategy_apply_draft(draft):
                async with self:
                    self.workflow_error = self._workflow_failure_message(run_output)
                    self.run_state = RunState.error.value
                return

            async with self:
                await self._hydrate_from_ai_draft(draft)
                self.run_state = RunState.idle.value
        except Exception as e:
            logger.exception("strategy-application workflow failed", exc_info=e)
            async with self:
                self.workflow_error = (
                    self.workflow_error
                    or f"Failed to resolve strategy apply draft: {e}"
                )
                self.run_state = RunState.error.value

    @rx.event
    async def cancel_ai_workflow(self):
        """Cancel the in-flight strategy-application workflow."""
        await self.cancel_workflow_run()
        if self.run_state == RunState.generating.value:
            self.run_state = RunState.cancelled.value

    async def _hydrate_from_ai_draft(self, draft: dict[str, Any]) -> None:
        """Apply StrategyApplyFinalDraft through the same setters as the manual UI."""
        datasets = await self.available_datasets
        strategies = await self.available_strategies

        await self.set_select_dataset_id(
            _dropdown_for_id(datasets, draft["dataset_id"])
        )
        await self.set_select_strategy_ids([
            _dropdown_for_id(strategies, unit["strategy_id"])
            for unit in draft["strategies"]
        ])
        for unit in draft["strategies"]:
            for param in unit.get("parameters") or []:
                if param.get("value") is not None:
                    self.set_param_value(
                        unit["strategy_id"],
                        param["name"],
                        str(param["value"]),
                    )

        # Set after setters — they clear explanations on manual change
        self.dataset_explanation = draft.get("dataset_explanation") or ""
        self.strategies_explanation = draft.get("strategies_explanation") or ""

    def _clear_results(self):
        self.data = []
        self.columns_def = []
        self.apply_data_ready = False
        self.apply_error = ""
        self.apply_state = RunState.idle.value

    def _reset_strategy_params(self, strategy_id: str):
        specs = self.strategy_param_specs.get(strategy_id, [])
        inputs = {s["name"]: s["default"] for s in specs}
        self.param_inputs = {**self.param_inputs, strategy_id: inputs}
        self.param_errors = {
            **self.param_errors,
            strategy_id: dict.fromkeys(inputs, ""),
        }


def _is_strategy_apply_draft(content: Any) -> bool:
    """True when content looks like StrategyApplyFinalDraft."""
    if not isinstance(content, dict):
        return False
    required = (
        "dataset_id",
        "dataset_name",
        "dataset_explanation",
        "strategies",
        "strategies_explanation",
    )
    return all(key in content for key in required) and isinstance(
        content.get("strategies"), list
    )
