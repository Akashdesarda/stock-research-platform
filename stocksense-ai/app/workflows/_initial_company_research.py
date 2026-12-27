import logging
from dataclasses import dataclass

from agno.agent import Agent
from agno.workflow import (
    HumanReview,
    OnError,
    Parallel,
    Step,
    StepInput,
    StepOutput,
    Workflow,
)
from app.prompt import PromptManager
from app.utils import async_sqlite_db, resolve_model

from ._helpers import fail_step_output, get_company_data, step_content_check
from ._schema import InitialCompanyResearchFactoryInput, InitialCompanyResearchLabel

logger = logging.getLogger("stocksense")
pm = PromptManager()


@dataclass
class _RedFlagStep:
    options: InitialCompanyResearchFactoryInput

    async def __call__(self, step_input: StepInput) -> StepOutput:
        # getting outputs from previous steps to pass to red flag agent
        summary_output = step_content_check(
            step_input.get_step_output(InitialCompanyResearchLabel.summary.value),
            expected_type=str,
        )
        financial_health_output = step_content_check(
            step_input.get_step_output(
                InitialCompanyResearchLabel.financial_health.value
            ),
            expected_type=str,
        )
        if not summary_output or not financial_health_output:
            return fail_step_output("Summary or financial health output is missing.")

        # creating & running the red flag identification agent
        agent = Agent(
            name="red-flag-identification",
            model=resolve_model(
                default_setting="company_research_member_model",
                override=self.options.red_flags_model,
            ),
            description="You are an Financial Analyst responsible for identifying red flags in the company's information, financial health and overall performance if there are any",
            instructions=[
                "You should focus on identifying any potential risks or issues that could negatively impact the company's performance or financial health. You do not need to flag something for just for the sake of it; only flag genuine concerns that could have a material impact.",
                "Provide a detailed analysis with citations for each red flag identified.",
                "You have been provided with the company's summary and financial health information to identify any red flags present",
                f"Company Summary: {summary_output}\nFinancial Health: {financial_health_output}",
            ],
            markdown=True,
            stream=False,
            debug_mode=True,
        )
        response = await agent.arun("Identify any red flags if present")
        if not response.content:
            return fail_step_output(
                "Red flag identification agent did not return any content."
            )
        return StepOutput(content=response.content, success=True)


async def output_compile_step(step_input: StepInput) -> StepOutput:
    summary_output = step_content_check(
        step_input.get_step_output(InitialCompanyResearchLabel.summary.value),
        expected_type=str,
    )
    financial_health_output = step_content_check(
        step_input.get_step_output(InitialCompanyResearchLabel.financial_health.value),
        expected_type=str,
    )
    red_flag_output = step_content_check(
        step_input.get_step_output(InitialCompanyResearchLabel.red_flags.value),
        expected_type=str,
    )
    if not summary_output or not financial_health_output or not red_flag_output:
        return fail_step_output("One or more required outputs are missing.")

    compiled_output = f"## Company Summary:\n{summary_output}\n\n## Financial Health:\n{financial_health_output}\n\n## Red Flags:\n{red_flag_output}"
    return StepOutput(content=compiled_output, success=True)


def build_initial_company_research_workflow(
    options: InitialCompanyResearchFactoryInput,
) -> Workflow:
    company_data = get_company_data(options.exchange, options.ticker)

    summary_agent = Agent(
        name="summary",
        model=resolve_model(
            default_setting="company_research_member_model",
            override=options.summary_model,
        ),
        description=pm.get_prompt("company_summary", "description_workflow"),
        instructions=pm.get_prompt(
            agent_name="company_summary",
            prompt_key="instructions_workflow",
            exchange=options.exchange,
            ticker=options.ticker,
            company=company_data["company_name"],
            company_information=company_data["summary_info"],
        ),
        use_instruction_tags=True,
        stream=False,
        markdown=True,
    )
    financial_health_agent = Agent(
        name="financial-health",
        model=resolve_model(
            default_setting="company_research_member_model",
            override=options.financial_health_model,
        ),
        description=pm.get_prompt("company_financial_health", "description_workflow"),
        instructions=pm.get_prompt(
            agent_name="company_financial_health",
            prompt_key="instructions_workflow",
            exchange=options.exchange,
            ticker=options.ticker,
            company=company_data["company_name"],
            company_information=company_data["financial_info"],
            market_digest=company_data["market_digest"],
            analyst_price_targets=company_data["analyst_price_targets"],
            dividends=company_data["dividends"],
            balance_sheet=company_data["balance_sheet"],
            income_statement=company_data["income_statement"],
            cash_flow=company_data["cash_flow"],
        ),
        use_instruction_tags=True,
        stream=False,
        markdown=True,
    )

    summary_step = Step(
        name=InitialCompanyResearchLabel.summary.value,
        agent=summary_agent,
        human_review=HumanReview(on_error=OnError.pause),
    )
    financial_health_step = Step(
        name=InitialCompanyResearchLabel.financial_health.value,
        agent=financial_health_agent,
        human_review=HumanReview(on_error=OnError.pause),
    )

    return Workflow(
        id="initial-company-research",
        name=InitialCompanyResearchLabel.workflow.value,
        db=async_sqlite_db,
        steps=[
            Parallel(
                summary_step,
                financial_health_step,
                name=InitialCompanyResearchLabel.parallel.value,
            ),
            Step(
                name=InitialCompanyResearchLabel.red_flags.value,
                executor=_RedFlagStep(options=options),
                human_review=HumanReview(on_error=OnError.pause),
            ),
            Step(
                name=InitialCompanyResearchLabel.compile.value,
                executor=output_compile_step,
                human_review=HumanReview(on_error=OnError.pause),
            ),
        ],
        stream=False,
        debug_mode=True,
    )
