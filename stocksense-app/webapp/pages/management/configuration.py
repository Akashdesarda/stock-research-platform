import reflex as rx

from webapp.components.inputs import (
    action_button,
    number_input,
    remove_button,
    save_button,
)
from webapp.components.layout import (
    bordered_container,
    form_field,
    page_layout,
    section_header,
    subsection_header,
)
from webapp.state.management import ConfigurationState


def _text_field(
    label: str,
    field: str,
    help_text: str,
    *,
    password: bool = False,
) -> rx.Component:
    return form_field(
        label=label,
        control=rx.input(
            value=getattr(ConfigurationState, field),
            on_change=lambda v: ConfigurationState.set_str_field(field, v),
            type="password" if password else "text",
            width="100%",
            radius="large",
        ),
        help_text=help_text,
    )


def _number_field(
    label: str,
    field: str,
    help_text: str,
    *,
    min_value: int | None = None,
    max_value: int | None = None,
    step: int | None = None,
) -> rx.Component:
    return form_field(
        label=label,
        control=number_input(
            value=getattr(ConfigurationState, field),
            on_change=lambda v: ConfigurationState.set_int_field(field, v),
            width="100%",
            min_value=min_value,
            max_value=max_value,
            step=step,
        ),
        help_text=help_text,
    )


def _provider_row(row: rx.Var[dict[str, str]], index: int) -> rx.Component:
    return rx.hstack(
        rx.input(
            value=row["provider"],
            placeholder="provider",
            on_change=lambda value: ConfigurationState.update_provider_key(
                index, value
            ),
            width="30%",
            radius="large",
        ),
        rx.input(
            value=row["url"],
            placeholder="https://api.example.com/v1",
            on_change=lambda value: ConfigurationState.update_provider_url(
                index, value
            ),
            width="100%",
            radius="large",
        ),
        remove_button(on_click=lambda: ConfigurationState.remove_provider_row(index)),
        width="100%",
        align="center",
        spacing="2",
    )


def _common_tab() -> rx.Component:
    return rx.tabs.content(
        rx.vstack(
            rx.spacer(spacing="3"),
            _text_field(
                "Base URL",
                "common_base_url",
                "Shared hostname used to compose service URLs.",
            ),
            _text_field(
                "Qdrant URL",
                "common_qdrant_url",
                "Qdrant host used by production services.",
            ),
            _text_field(
                "SQLite Path",
                "common_sqlite_path",
                "Path to the Agno SQLite database used in local/dev setups.",
            ),
            _text_field(
                "Model Root Directory",
                "common_model_root_dir",
                "Local directory for downloaded or cached models.",
            ),
        ),
        value="common",
        width="100%",
    )


def _ai_tab() -> rx.Component:
    return rx.tabs.content(
        rx.vstack(
            rx.spacer(spacing="3"),
            subsection_header("Service"),
            _text_field(
                "AI URL",
                "ai_url",
                "Base URL for the StockSense AI / AgentOS service.",
            ),
            _number_field(
                "AI Port",
                "ai_port",
                "Port for the StockSense AI / AgentOS service.",
                min_value=1,
                max_value=65535,
                step=1,
            ),
            subsection_header("API Keys"),
            _text_field(
                "GROQ API Key",
                "ai_GROQ_API_KEY",
                "API key for Groq.",
                password=True,
            ),
            _text_field(
                "OPENAI API Key",
                "ai_OPENAI_API_KEY",
                "API key for OpenAI.",
                password=True,
            ),
            _text_field(
                "ANTHROPIC API Key",
                "ai_ANTHROPIC_API_KEY",
                "API key for Anthropic.",
                password=True,
            ),
            _text_field(
                "GOOGLE API Key",
                "ai_GOOGLE_API_KEY",
                "API key for Google Gemini.",
                password=True,
            ),
            _text_field(
                "OPENROUTER API Key",
                "ai_OPENROUTER_API_KEY",
                "API key for OpenRouter.",
                password=True,
            ),
            _text_field(
                "NVIDIA API Key",
                "ai_NVIDIA_API_KEY",
                "API key for NVIDIA NIM / integrate API.",
                password=True,
            ),
            _text_field(
                "SARVAM API Key",
                "ai_SARVAM_API_KEY",
                "API key for Sarvam.",
                password=True,
            ),
            _text_field(
                "ICA API Key",
                "ai_ICA_API_KEY",
                "API key for IBM ICA.",
                password=True,
            ),
            _text_field(
                "JINA API Key",
                "ai_JINA_API_KEY",
                "API key for Jina.",
                password=True,
            ),
            _text_field(
                "TINYFISH API Key",
                "ai_TINYFISH_API_KEY",
                "API key for TinyFish.",
                password=True,
            ),
            _text_field(
                "FIRECRAWL API Key",
                "ai_FIRECRAWL_API_KEY",
                "API key for Firecrawl.",
                password=True,
            ),
            _text_field(
                "TAVILY API Key",
                "ai_TAVILY_API_KEY",
                "API key for Tavily search.",
                password=True,
            ),
            subsection_header("Models"),
            rx.text(
                "Applied model changes affect agent and team requests in this app "
                "process. Workflows continue to use the AI service configuration.",
                size="2",
                color=rx.color("gray", 11),
            ),
            _text_field(
                "Text to SQL Model",
                "ai_text_to_sql_model",
                "LLM used by the text-to-SQL agent.",
            ),
            _text_field(
                "Strategy Selector Model",
                "ai_strategy_selector_model",
                "LLM used by the strategy selection agent.",
            ),
            _text_field(
                "Company Research Leader Model",
                "ai_company_research_leader_model",
                "LLM used by the company research leader agent.",
            ),
            _text_field(
                "Company Research Member Model",
                "ai_company_research_member_model",
                "LLM used by the company research member agent.",
            ),
            _text_field(
                "Dataset Description Model",
                "ai_dataset_description_model",
                "LLM used to describe datasets.",
            ),
            _text_field(
                "Session Title Model",
                "ai_session_title_model",
                "LLM used to generate chat session titles.",
            ),
            _text_field(
                "Dataset Resolver Model",
                "ai_dataset_resolver_model",
                "LLM used to resolve which dataset to query.",
            ),
            _text_field(
                "Embedder Model",
                "ai_embedder_model",
                "Embedding model used for knowledge / RAG.",
            ),
            subsection_header("Provider Base URLs"),
            rx.text(
                "Optional OpenAI-compatible base URLs keyed by provider name.",
                size="2",
                color=rx.color("gray", 11),
            ),
            rx.foreach(ConfigurationState.ai_provider_base_url, _provider_row),
            action_button(
                "Add provider URL",
                kind="secondary",
                left_icon="plus",
                on_click=ConfigurationState.add_provider_row,
            ),
            spacing="4",
            width="100%",
        ),
        value="ai",
        width="100%",
    )


def _app_tab() -> rx.Component:
    return rx.tabs.content(
        rx.vstack(
            rx.spacer(spacing="3"),
            _text_field(
                "UI URL",
                "app_ui_url",
                "Base URL for the StockSense web application.",
            ),
            _number_field(
                "Frontend Port",
                "app_port",
                "Port for the Reflex frontend.",
                min_value=1,
                max_value=65535,
                step=1,
            ),
            _number_field(
                "Backend Port",
                "app_backend_port",
                "Port for the Reflex backend.",
                min_value=1,
                max_value=65535,
                step=1,
            ),
        ),
        value="app",
        width="100%",
    )


def _stockdb_tab() -> rx.Component:
    return rx.tabs.content(
        rx.vstack(
            rx.spacer(spacing="3"),
            _text_field(
                "StockDB URL",
                "stockdb_url",
                "Base URL for the StockDB API.",
            ),
            _number_field(
                "StockDB Port",
                "stockdb_port",
                "Port for the StockDB API.",
                min_value=1,
                max_value=65535,
                step=1,
            ),
            _text_field(
                "Data Base Path",
                "stockdb_data_base_path",
                "Delta Lake data directory. Docker uses /shared/assets/stockdb.",
            ),
            _number_field(
                "Download Batch Size",
                "stockdb_download_batch_size",
                "Number of records to download in a single batch. Related to available RAM.",
                min_value=50,
                max_value=200,
                step=10,
            ),
        ),
        value="stockdb",
        width="100%",
    )


def configuration() -> rx.Component:
    config_tabs = rx.tabs.root(
        rx.tabs.list(
            rx.tabs.trigger("Common", value="common"),
            rx.tabs.trigger("AI", value="ai"),
            rx.tabs.trigger("App", value="app"),
            rx.tabs.trigger("StockDB", value="stockdb"),
        ),
        _common_tab(),
        _ai_tab(),
        _app_tab(),
        _stockdb_tab(),
        default_value="common",
        width="100%",
        justify="between",
    )

    return page_layout(
        rx.vstack(
            section_header(
                "Configuration",
                "Manage all configuration settings to run StockSense.",
            ),
            bordered_container(
                config_tabs,
                rx.hstack(
                    save_button(on_click=ConfigurationState.update_config_toml),
                    action_button(
                        "Apply to current session",
                        kind="secondary",
                        left_icon="redo_2",
                        on_click=ConfigurationState.apply_to_current_session,
                    ),
                    rx.spacer(),
                    rx.cond(
                        ConfigurationState.last_saved != "",
                        rx.badge(
                            rx.text("Saved: ", ConfigurationState.last_saved),
                            variant="soft",
                        ),
                        rx.fragment(),
                    ),
                    width="100%",
                    align="center",
                    wrap="wrap",
                ),
                rx.cond(
                    ConfigurationState.save_error != "",
                    rx.callout(
                        ConfigurationState.save_error,
                        icon="triangle_alert",
                        color_scheme="red",
                        width="100%",
                    ),
                    rx.fragment(),
                ),
                width="100%",
                max_width="900px",
                align="left",
            ),
            width="100%",
            spacing="5",
        ),
        on_mount=ConfigurationState.load_from_settings,
    )
