import asyncio
from typing import TypeVar

import httpx2
import toon_format
from agno.workflow import StepOutput
from stocksense.config import get_settings

T = TypeVar("T")
settings = get_settings()


def fail_step_output(message: str = "Step failed") -> StepOutput:
    return StepOutput(content=message, success=False, stop=True)


def step_content_check(output: StepOutput | None, expected_type: type[T]) -> T | None:
    if output is None or not output.success:
        return None
    content = output.content
    return content if isinstance(content, expected_type) else None


async def get_company_data(exchange: str, ticker: str) -> dict:
    exchange, ticker = exchange.lower(), ticker.lower()
    async with httpx2.AsyncClient(
        base_url=f"{settings.stockdb.stockdb_url}:{settings.stockdb.port}/api/per-security/{exchange}/{ticker}"
    ) as client:
        # using asyncio.TaskGroup to run all requests concurrently
        async with asyncio.TaskGroup() as group:
            summary_task = group.create_task(
                client.get(
                    "/info",
                    params={
                        "sections": [
                            "profile",
                            "profitability",
                            "financial_strength",
                            "growth",
                            "valuation",
                            "market",
                        ]
                    },
                )
            )
            financial_task = group.create_task(
                client.get(
                    "/info",
                    params={
                        "sections": [
                            "profitability",
                            "financial_strength",
                            "growth",
                            "valuation",
                            "market",
                        ]
                    },
                )
            )
            market_task = group.create_task(client.get("/market-digest"))
            analyst_price_targets_task = group.create_task(
                client.get("/analyst-price-targets")
            )
            dividends_task = group.create_task(
                client.get("/dividends", params={"period": "5y"})
            )
            balance_sheet_task = group.create_task(
                client.get("/balance-sheet", params={"period": "yearly"})
            )
            income_statement_task = group.create_task(
                client.get("/income-statement", params={"period": "yearly"})
            )
            cash_flow_task = group.create_task(client.get("/cash-flow"))
        # now getting the results from all the concurrent requests
        summary_info = summary_task.result().json()
        financial_info = financial_task.result().json()
        company_name = summary_info["profile"]["longName"]
        market_digest = market_task.result().json()
        analyst_price_targets = analyst_price_targets_task.result().json()
        dividends = dividends_task.result().json()
        balance_sheet = balance_sheet_task.result().json()
        income_statement = income_statement_task.result().json()
        cash_flow = cash_flow_task.result().json()

        return {
            "company_name": company_name,
            "summary_info": toon_format.dumps(summary_info),
            "financial_info": toon_format.dumps(financial_info),
            "market_digest": toon_format.dumps(market_digest),
            "analyst_price_targets": toon_format.dumps(analyst_price_targets),
            "dividends": toon_format.dumps(dividends),
            "balance_sheet": toon_format.dumps(balance_sheet),
            "income_statement": toon_format.dumps(income_statement),
            "cash_flow": toon_format.dumps(cash_flow),
        }
