import logging
from datetime import datetime
from pathlib import Path

import reflex as rx
from httpx2 import RequestError
from stocksense.config import Settings, get_settings

from webapp.state.shared import CommonMixin

settings = get_settings()
logger = logging.getLogger("stocksense")


def _provider_rows(mapping: dict[str, str] | None) -> list[dict[str, str]]:
    if not mapping:
        return []
    return [{"provider": provider, "url": url} for provider, url in mapping.items()]


def _provider_mapping(rows: list[dict[str, str]]) -> dict[str, str] | None:
    mapping = {
        row.get("provider", "").strip(): row.get("url", "").strip()
        for row in rows
        if row.get("provider", "").strip()
    }
    return mapping or None


class ConfigurationState(rx.State):
    """Application configuration state aligned with stocksense.config.Settings."""

    # Common
    common_base_url: str = settings.common.base_url
    common_sqlite_path: str = settings.common.sqlite_path
    common_qdrant_url: str = settings.common.qdrant_url
    common_model_root_dir: str = settings.common.model_root_dir

    # AI service
    ai_url: str = settings.ai.ai_url
    ai_port: int = settings.ai.port
    ai_provider_base_url: list[dict[str, str]] = _provider_rows(
        settings.ai.provider_base_url
    )

    # AI API keys
    ai_GROQ_API_KEY: str = settings.ai.GROQ_API_KEY
    ai_OPENAI_API_KEY: str = settings.ai.OPENAI_API_KEY
    ai_ANTHROPIC_API_KEY: str = settings.ai.ANTHROPIC_API_KEY
    ai_GOOGLE_API_KEY: str = settings.ai.GOOGLE_API_KEY
    ai_OPENROUTER_API_KEY: str = settings.ai.OPENROUTER_API_KEY
    ai_NVIDIA_API_KEY: str = settings.ai.NVIDIA_API_KEY
    ai_INCEPTION_API_KEY: str = settings.ai.INCEPTION_API_KEY
    ai_SARVAM_API_KEY: str = settings.ai.SARVAM_API_KEY
    ai_ICA_API_KEY: str = settings.ai.ICA_API_KEY
    ai_JINA_API_KEY: str = settings.ai.JINA_API_KEY
    ai_TINYFISH_API_KEY: str = settings.ai.TINYFISH_API_KEY
    ai_FIRECRAWL_API_KEY: str = settings.ai.FIRECRAWL_API_KEY
    ai_TAVILY_API_KEY: str = settings.ai.TAVILY_API_KEY

    # AI models
    ai_text_to_sql_model: str = settings.ai.text_to_sql_model
    ai_strategy_selector_model: str = settings.ai.strategy_selector_model
    ai_company_research_leader_model: str = settings.ai.company_research_leader_model
    ai_company_research_member_model: str = settings.ai.company_research_member_model
    ai_dataset_description_model: str = settings.ai.dataset_description_model
    ai_session_title_model: str = settings.ai.session_title_model
    ai_dataset_resolver_model: str = settings.ai.dataset_resolver_model
    ai_embedder_model: str = settings.ai.embedder_model

    # App
    app_ui_url: str = settings.app.ui_url
    app_port: int = settings.app.port
    app_backend_port: int = settings.app.backend_port

    # StockDB
    stockdb_url: str = settings.stockdb.stockdb_url
    stockdb_port: int = settings.stockdb.port
    stockdb_data_base_path: str = str(settings.stockdb.data_base_path)
    stockdb_download_batch_size: int = settings.stockdb.download_batch_size

    last_saved: str = ""
    save_error: str = ""

    def _apply_to_settings(self, target: Settings) -> None:
        target.common.base_url = self.common_base_url
        target.common.sqlite_path = self.common_sqlite_path
        target.common.qdrant_url = self.common_qdrant_url
        target.common.model_root_dir = self.common_model_root_dir

        target.ai.ai_url = self.ai_url
        target.ai.port = int(self.ai_port)
        target.ai.provider_base_url = _provider_mapping(self.ai_provider_base_url)
        target.ai.GROQ_API_KEY = self.ai_GROQ_API_KEY
        target.ai.OPENAI_API_KEY = self.ai_OPENAI_API_KEY
        target.ai.ANTHROPIC_API_KEY = self.ai_ANTHROPIC_API_KEY
        target.ai.GOOGLE_API_KEY = self.ai_GOOGLE_API_KEY
        target.ai.OPENROUTER_API_KEY = self.ai_OPENROUTER_API_KEY
        target.ai.NVIDIA_API_KEY = self.ai_NVIDIA_API_KEY
        target.ai.INCEPTION_API_KEY = self.ai_INCEPTION_API_KEY
        target.ai.SARVAM_API_KEY = self.ai_SARVAM_API_KEY
        target.ai.ICA_API_KEY = self.ai_ICA_API_KEY
        target.ai.JINA_API_KEY = self.ai_JINA_API_KEY
        target.ai.TINYFISH_API_KEY = self.ai_TINYFISH_API_KEY
        target.ai.FIRECRAWL_API_KEY = self.ai_FIRECRAWL_API_KEY
        target.ai.TAVILY_API_KEY = self.ai_TAVILY_API_KEY
        target.ai.text_to_sql_model = self.ai_text_to_sql_model
        target.ai.strategy_selector_model = self.ai_strategy_selector_model
        target.ai.company_research_leader_model = self.ai_company_research_leader_model
        target.ai.company_research_member_model = self.ai_company_research_member_model
        target.ai.dataset_description_model = self.ai_dataset_description_model
        target.ai.session_title_model = self.ai_session_title_model
        target.ai.dataset_resolver_model = self.ai_dataset_resolver_model
        target.ai.embedder_model = self.ai_embedder_model

        target.app.ui_url = self.app_ui_url
        target.app.port = int(self.app_port)
        target.app.backend_port = int(self.app_backend_port)

        target.stockdb.stockdb_url = self.stockdb_url
        target.stockdb.port = int(self.stockdb_port)
        target.stockdb.data_base_path = Path(self.stockdb_data_base_path)
        target.stockdb.download_batch_size = int(self.stockdb_download_batch_size)

    @rx.event
    def load_from_settings(self) -> None:
        current = get_settings()
        self.common_base_url = current.common.base_url
        self.common_sqlite_path = current.common.sqlite_path
        self.common_qdrant_url = current.common.qdrant_url
        self.common_model_root_dir = current.common.model_root_dir

        self.ai_url = current.ai.ai_url
        self.ai_port = current.ai.port
        self.ai_provider_base_url = _provider_rows(current.ai.provider_base_url)
        self.ai_GROQ_API_KEY = current.ai.GROQ_API_KEY
        self.ai_OPENAI_API_KEY = current.ai.OPENAI_API_KEY
        self.ai_ANTHROPIC_API_KEY = current.ai.ANTHROPIC_API_KEY
        self.ai_GOOGLE_API_KEY = current.ai.GOOGLE_API_KEY
        self.ai_OPENROUTER_API_KEY = current.ai.OPENROUTER_API_KEY
        self.ai_NVIDIA_API_KEY = current.ai.NVIDIA_API_KEY
        self.ai_INCEPTION_API_KEY = current.ai.INCEPTION_API_KEY
        self.ai_SARVAM_API_KEY = current.ai.SARVAM_API_KEY
        self.ai_ICA_API_KEY = current.ai.ICA_API_KEY
        self.ai_JINA_API_KEY = current.ai.JINA_API_KEY
        self.ai_TINYFISH_API_KEY = current.ai.TINYFISH_API_KEY
        self.ai_FIRECRAWL_API_KEY = current.ai.FIRECRAWL_API_KEY
        self.ai_TAVILY_API_KEY = current.ai.TAVILY_API_KEY
        self.ai_text_to_sql_model = current.ai.text_to_sql_model
        self.ai_strategy_selector_model = current.ai.strategy_selector_model
        self.ai_company_research_leader_model = current.ai.company_research_leader_model
        self.ai_company_research_member_model = (
            settings.ai.company_research_member_model
        )
        self.ai_dataset_description_model = current.ai.dataset_description_model
        self.ai_session_title_model = current.ai.session_title_model
        self.ai_dataset_resolver_model = current.ai.dataset_resolver_model
        self.ai_embedder_model = current.ai.embedder_model

        self.app_ui_url = current.app.ui_url
        self.app_port = current.app.port
        self.app_backend_port = current.app.backend_port

        self.stockdb_url = current.stockdb.stockdb_url
        self.stockdb_port = current.stockdb.port
        self.stockdb_data_base_path = str(current.stockdb.data_base_path)
        self.stockdb_download_batch_size = current.stockdb.download_batch_size
        self.save_error = ""

    @rx.event
    def set_str_field(self, field: str, value: str) -> None:
        setattr(self, field, value)

    @rx.event
    def set_int_field(self, field: str, value: int | str) -> None:
        setattr(self, field, int(value))

    @rx.event
    def add_provider_row(self) -> None:
        self.ai_provider_base_url = [
            *self.ai_provider_base_url,
            {"provider": "", "url": ""},
        ]

    @rx.event
    def remove_provider_row(self, index: int) -> None:
        self.ai_provider_base_url = [
            row for i, row in enumerate(self.ai_provider_base_url) if i != index
        ]

    @rx.event
    def update_provider_key(self, index: int, value: str) -> None:
        rows = [dict(row) for row in self.ai_provider_base_url]
        rows[index]["provider"] = value
        self.ai_provider_base_url = rows

    @rx.event
    def update_provider_url(self, index: int, value: str) -> None:
        rows = [dict(row) for row in self.ai_provider_base_url]
        rows[index]["url"] = value
        self.ai_provider_base_url = rows

    @rx.event
    def apply_to_current_session(self) -> None:
        """Apply form values to runtime settings for the current session."""
        global settings
        settings = get_settings()
        self._apply_to_settings(settings)
        self.save_error = ""

    @rx.event
    def update_config_toml(self) -> None:
        """Persist the current form values to config.toml."""
        global settings
        try:
            settings = get_settings()
            self._apply_to_settings(settings)
            settings.save_as_toml()
            self.last_saved = datetime.now().isoformat(timespec="seconds")
            self.save_error = ""
        except Exception as exc:  # pragma: no cover
            self.save_error = str(exc)
            self.last_saved = ""


class TaskState(CommonMixin, rx.State):
    """State for management task execution."""

    # SECTION -  Update Data Task Settings
    task_mode: str = "auto"
    download_mode: str = "incremental"
    selected_exchange_dropdown: str = ""
    selected_ticker_dropdowns: list[str] = []
    start_date: str = ""
    end_date: str = ""
    update_is_submitting: bool = False
    update_submit_success: str = ""
    update_submit_error: str = ""

    # SECTION - Optimize Table Task Settings
    compact: bool = True
    vacuum: bool = True
    optimize_is_submitting: bool = False
    optimize_submit_success: str = ""
    optimize_submit_error: str = ""

    # SECTION - LLM response cache management
    prompt: str
    agent: str
    cache_tier: str = "auto"
    prompt_search_is_submitting: bool = False
    prompt_response: str = ""
    prompt_thinking: str = ""
    prompt_search_error: str = ""

    # SECTION -  Update Data Task Settings Events
    @rx.event
    def set_task_mode(self, value: str):
        self.task_mode = value
        self.update_submit_success = ""
        self.update_submit_error = ""

        if value == "auto":
            self.selected_ticker_dropdowns = []
            self.selected_ticker = []
            self.start_date = ""
            self.end_date = ""

    @rx.event
    def set_download_mode(self, value: str):
        self.download_mode = value
        self.update_submit_success = ""
        self.update_submit_error = ""

    @rx.event
    async def set_exchange_dropdown(self, value: str):
        self.selected_exchange_dropdown = value
        await self.get_exchange_symbol(value)
        self.selected_ticker_dropdowns = []
        self.selected_ticker = []

    @rx.event
    async def set_ticker_dropdowns(self, values: list[str]):
        self.selected_ticker_dropdowns = values
        await self.get_ticker_symbols(values)

    @rx.event
    def set_start_date(self, value: str):
        self.start_date = value

    @rx.event
    def set_end_date(self, value: str):
        self.end_date = value

    @rx.event(background=True)
    async def submit_update_data_task(self):
        async with self:
            if self.update_is_submitting:
                return
            if not self.selected_exchange:
                self.update_submit_success = ""
                self.update_submit_error = "Select an exchange before submitting."
                return
            self.update_is_submitting = True
            self.update_submit_error = ""
            self.update_submit_success = ""
            payload = {
                "task_mode": self.task_mode,
                "download_mode": self.download_mode,
                "exchange": self.selected_exchange,
                "ticker": (
                    list(self.selected_ticker) if self.task_mode == "manual" else None
                ),
                "start_date": self.start_date if self.task_mode == "manual" else None,
                "end_date": self.end_date if self.task_mode == "manual" else None,
            }

        try:
            async with self._stockdb_client(read_timeout=None) as client:
                response = await client.post(
                    "/operation/download/ticker/history", json=payload
                )

            async with self:
                if response.status_code == 200:
                    result = response.json()
                    if not isinstance(result, dict):
                        raise ValueError("StockDB returned an invalid update response.")
                    message = result.get("message")
                    self.update_submit_success = (
                        message
                        if isinstance(message, str) and message
                        else "Data update task successfully completed!"
                    )
                else:
                    try:
                        error = response.json()
                    except ValueError:
                        error = None
                    detail = error.get("detail") if isinstance(error, dict) else None
                    self.update_submit_error = str(
                        detail
                        or response.text
                        or f"Request failed ({response.status_code})."
                    )
        except RequestError as exc:
            logger.exception("StockDB data update request failed")
            async with self:
                self.update_submit_error = (
                    f"Could not receive the data update result ({type(exc).__name__}). "
                    "Check StockDB logs before retrying; the update may still be running."
                )
        except Exception as exc:
            logger.exception("Data update failed")
            async with self:
                self.update_submit_error = str(exc)
        finally:
            async with self:
                self.update_is_submitting = False

    # SECTION - Optimize Table Task Settings Events
    @rx.event
    def set_compact(self, value: bool):
        self.compact = value

    @rx.event
    def set_vacuum(self, value: bool):
        self.vacuum = value

    @rx.event(background=True)
    async def submit_optimize_table_task(self):
        async with self:
            self.optimize_is_submitting = True
            self.optimize_submit_error = ""
            self.optimize_submit_success = ""

        try:
            async with self._stockdb_client() as client:
                response = await client.put(
                    f"/operation/optimize/{self.selected_exchange}/ticker/history",
                    params={
                        "compact": self.compact,
                        "vacuum": self.vacuum,
                    },
                )

            async with self:
                if response.status_code == 200:
                    self.optimize_submit_success = (
                        "Table optimization task successfully completed with below stats:\n"
                        f"{response.text}"
                    )
                else:
                    detail = "Request failed."
                    try:
                        payload = response.json()
                        detail = str(payload.get("detail", detail))
                    except Exception:
                        detail = response.text or detail
                    self.optimize_submit_error = detail
        except Exception as exc:
            async with self:
                self.optimize_submit_error = str(exc)
        finally:
            async with self:
                self.optimize_is_submitting = False

    # SECTION - LLM Response Cache Management Events
    @rx.event
    def set_prompt(self, value: str):
        self.prompt = value

    @rx.event
    def set_agent(self, value: str):
        self.agent = value

    @rx.event
    def set_cache_tier(self, value: str):
        self.cache_tier = value

    @rx.event(background=True)
    async def prompt_search(self):
        async with self:
            self.prompt_search_is_submitting = True
            self.prompt_response = ""
            self.prompt_thinking = ""
            self.prompt_search_error = ""

        try:
            async with self._stockdb_client() as client:
                response = await client.post(
                    url="/operation/prompt/search",
                    json={
                        "agent": self.agent,
                        "prompt": self.prompt,
                        "cache_tier": self.cache_tier,
                    },
                )

            async with self:
                if response.status_code == 200:
                    data = response.json()
                    self.prompt_response = data.get("response")
                    self.prompt_thinking = data.get("thinking")
                else:
                    self.prompt_search_error = f"Error: {response.text}"
        except Exception as e:
            async with self:
                self.prompt_search_error = str(e)
        finally:
            async with self:
                self.prompt_search_is_submitting = False
