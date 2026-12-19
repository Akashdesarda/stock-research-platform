import reflex as rx

from webapp.components.layout import page_layout

from ._company_research import company_research_component


def research() -> rx.Component:
    return page_layout(company_research_component())
