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


def get_company_data(exchange: str, ticker: str) -> dict:
    with httpx2.Client(
        base_url=f"{settings.stockdb.stockdb_url}:{settings.stockdb.port}/api/per-security/{exchange}/{ticker}"
    ) as client:
        summary_info = client.get(
            "/info",
            params={
                "sections": [
                    "profile",
                    "leadership",
                    "profitability",
                    "financial_strength",
                    "growth",
                    "valuation",
                    "market",
                ]
            },
        ).json()
        financial_info = client.get(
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
        ).json()
        company_name = summary_info["profile"]["longName"]
        market_digest = client.get("/market-digest").json()
        analyst_price_targets = client.get("/analyst-price-targets").json()
        dividends = client.get("/dividends", params={"period": "5y"}).json()
        balance_sheet = client.get("/balance-sheet", params={"period": "yearly"}).json()
        income_statement = client.get(
            "/income-statement", params={"period": "yearly"}
        ).json()
        cash_flow = client.get("/cash-flow").json()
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
