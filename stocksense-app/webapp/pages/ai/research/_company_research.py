import reflex as rx

from webapp.components.inputs import submit_button
from webapp.components.layout import bordered_container
from webapp.pages.shared_components import (
    chat_input,
    chat_window,
    ticker_selector,
)
from webapp.state.ai import CompanyResearchState
from webapp.types import RunState


def company_research_component() -> rx.Component:
    return rx.vstack(
        bordered_container(
            rx.vstack(
                #  ticker selection form
                ticker_selector(CompanyResearchState),
                rx.separator(size="4", width="100%"),
                submit_button(
                    on_click=CompanyResearchState.generate_summary,
                    disabled=(
                        CompanyResearchState.run_state == RunState.generating.value
                    )
                    | (CompanyResearchState.selected_ticker == []),
                ),
                # Error callout (only when not actively generating)
                rx.cond(
                    (
                        (CompanyResearchState.agent_error != "")
                        | (CompanyResearchState.workflow_error != "")
                    )
                    & (CompanyResearchState.run_state != RunState.generating.value),
                    rx.callout(
                        rx.cond(
                            CompanyResearchState.workflow_error != "",
                            CompanyResearchState.workflow_error,
                            CompanyResearchState.agent_error,
                        ),
                        icon="triangle_alert",
                        color_scheme="red",
                        width="100%",
                    ),
                    rx.fragment(),
                ),
                spacing="4",
                width="100%",
            )
        ),
        # chat area (messages + inline steps, or empty-state purpose)
        chat_window(
            CompanyResearchState,
            session_agent_id="company-research",
            session_type="team",
            empty_title="Company Research",
            empty_description=(
                "Select a ticker and start research, then ask follow-up questions here."
            ),
        ),
        # chat input
        rx.cond(
            (CompanyResearchState.summary_result != "")
            | (CompanyResearchState.run_state == RunState.generating.value),
            chat_input(
                CompanyResearchState,
                on_submit=CompanyResearchState.generate_answer,
                on_cancel=CompanyResearchState.cancel_research_run,
            ),
            rx.fragment(),
        ),
        width="100%",
        height="100%",
        spacing="4",
    )
