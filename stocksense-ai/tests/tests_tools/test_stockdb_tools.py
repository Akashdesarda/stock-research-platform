import json
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from agno.exceptions import RetryAgentRun
from agno.run import RunContext
from agno.session.agent import AgentSession
from app.skills.tools.strategy import COMPANY_DATA_KEY, StockDBTools
from httpx2 import Request, Response


def context(state=None, run_id="run"):
    return RunContext(
        run_id=run_id,
        session_id="session",
        session_state=state,
    )


@pytest_asyncio.fixture
async def stockdb_tools():
    tools = StockDBTools()
    yield tools
    await tools._aclient.aclose()


@pytest.mark.asyncio
async def test_set_and_get_company_context(stockdb_tools):
    run_context = context({})

    assert stockdb_tools.set_company_context("nse", "tcs", run_context) == (
        "Company context set to TCS on NSE"
    )
    assert stockdb_tools.current_company_context(run_context) == (
        "Current company context: Exchange=nse, Ticker=tcs"
    )

    dependency_context = context({})
    dependency_context.dependencies = {"exchange": "NYSE", "ticker": "ABC"}
    assert stockdb_tools.current_company_context(dependency_context) == (
        "Current company context: Exchange=NYSE, Ticker=ABC"
    )
    assert dependency_context.session_state == {
        "exchange": "nyse",
        "ticker": "abc",
    }


@pytest.mark.integration
@pytest.mark.asyncio
async def test_list_exchanges(stockdb_tools):
    exchanges = await stockdb_tools.list_exchanges()

    assert exchanges["nse"] == "National Stock Exchange of India"
    assert exchanges["bse"] == "Bombay Stock Exchange"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_get_company_exchange_and_ticker(stockdb_tools):
    result = await stockdb_tools.get_company_exchange_and_ticker("Tata Consultancy")

    assert result["exchange"] == "nse"
    assert result["ticker"] == "TCS"
    assert result["company_name"] == "Tata Consultancy Services Limited"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_get_company_information(stockdb_tools):
    run_context = context(
        {"exchange": "nse", "ticker": "tcs"},
        run_id="company-information",
    )

    first = await stockdb_tools.get_company_information(
        run_context,
        sections=["profile"],
    )
    second = await stockdb_tools.get_company_information(
        run_context,
        sections=["profile"],
    )

    assert "Tata Consultancy" in first
    assert "_cached: true" in second


@pytest.mark.integration
@pytest.mark.asyncio
async def test_get_market_digest(stockdb_tools):
    run_context = context(
        {"exchange": "nse", "ticker": "tcs"},
        run_id="market-digest",
    )

    first = await stockdb_tools.get_market_digest(run_context)
    second = await stockdb_tools.get_market_digest(run_context)

    assert "stored_daily_observations:" in first
    assert "_cached: true" in second


@pytest.mark.integration
@pytest.mark.asyncio
async def test_get_analyst_price_targets(stockdb_tools):
    run_context = context(
        {"exchange": "nse", "ticker": "tcs"},
        run_id="analyst-price-targets",
    )

    first = await stockdb_tools.get_analyst_price_targets(run_context)
    second = await stockdb_tools.get_analyst_price_targets(run_context)

    assert "TCS" in first
    assert "_cached: true" in second


@pytest.mark.integration
@pytest.mark.asyncio
async def test_get_dividends(stockdb_tools):
    run_context = context(
        {"exchange": "nse", "ticker": "tcs"},
        run_id="dividends",
    )

    first = await stockdb_tools.get_dividends(run_context, period="5y")
    second = await stockdb_tools.get_dividends(run_context, period="5y")

    assert "Dividends" in first
    assert "_cached: true" in second


@pytest.mark.integration
@pytest.mark.asyncio
async def test_get_balance_sheet(stockdb_tools):
    run_context = context(
        {"exchange": "nse", "ticker": "tcs"},
        run_id="balance-sheet",
    )

    first = await stockdb_tools.get_balance_sheet(
        run_context,
        period="quarterly",
    )
    second = await stockdb_tools.get_balance_sheet(
        run_context,
        period="quarterly",
    )

    assert "Ordinary Shares Number" in first
    assert "_cached: true" in second


@pytest.mark.integration
@pytest.mark.asyncio
async def test_get_income_statement(stockdb_tools):
    run_context = context(
        {"exchange": "nse", "ticker": "tcs"},
        run_id="income-statement",
    )

    first = await stockdb_tools.get_income_statement(
        run_context,
        period="yearly",
    )
    second = await stockdb_tools.get_income_statement(
        run_context,
        period="yearly",
    )

    assert "Normalized EBITDA" in first
    assert "_cached: true" in second


@pytest.mark.integration
@pytest.mark.asyncio
async def test_get_cash_flow(stockdb_tools):
    run_context = context(
        {"exchange": "nse", "ticker": "tcs"},
        run_id="cash-flow",
    )

    first = await stockdb_tools.get_cash_flow(run_context)
    second = await stockdb_tools.get_cash_flow(run_context)

    assert "Free Cash Flow" in first
    assert "_cached: true" in second


@pytest.mark.integration
@pytest.mark.asyncio
async def test_list_registered_datasets(stockdb_tools):
    datasets = await stockdb_tools.list_registered_datasets()

    assert isinstance(datasets, list)
    assert any(dataset["dataset_id"] for dataset in datasets)
    assert all(
        set(dataset) == {"dataset_id", "name", "description"} for dataset in datasets
    )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_get_historic_data(stockdb_tools):
    run_context = context(
        {"exchange": "nse", "ticker": "tcs"},
        run_id="historic-data",
    )

    first = await stockdb_tools.get_historic_data(
        run_context,
        start_date="2026-01-01",
        end_date="2026-01-31",
        interval="1wk",
    )
    second = await stockdb_tools.get_historic_data(
        run_context,
        start_date="2026-01-01",
        end_date="2026-01-31",
        interval="1wk",
    )

    assert "TCS" in first
    assert "_cached: true" in second


@pytest.mark.asyncio
async def test_get_historic_data_using_sql(stockdb_tools):
    query = (
        "SELECT date, ticker, close, volume FROM stockdb "
        "WHERE ticker = 'TCS' LIMIT 2"
    )
    response = Response(
        200,
        request=Request("POST", "http://test/api/bulk/ticker/query"),
        json=[
            {
                "date": "2026-01-05T00:00:00",
                "ticker": "TCS",
                "close": 123.456,
                "volume": 1000,
            }
        ],
    )
    stockdb_tools._aclient.post = AsyncMock(return_value=response)

    result = await stockdb_tools.get_historic_data_using_sql(
        context({"exchange": "nse"}),
        query=query,
    )

    stockdb_tools._aclient.post.assert_awaited_once_with(
        "/bulk/ticker/query",
        json={"exchange": "nse", "sql_query": query},
    )
    assert "TCS" in result
    assert "123.46" in result
    assert "2026-01-05" in result


@pytest.mark.asyncio
async def test_get_historic_data_using_sql_rejects_wrong_table(stockdb_tools):
    with pytest.raises(
        RetryAgentRun,
        match="Table name 'stockdb' not found",
    ):
        await stockdb_tools.get_historic_data_using_sql(
            context({"exchange": "nse"}),
            query="SELECT close FROM prices LIMIT 1",
        )


@pytest.mark.asyncio
async def test_get_historic_data_using_sql_rejects_large_result(stockdb_tools):
    query = "SELECT close FROM stockdb LIMIT 301"
    rows = [{"close": float(index)} for index in range(301)]
    response = Response(
        200,
        request=Request("POST", "http://test/api/bulk/ticker/query"),
        json=rows,
    )
    stockdb_tools._aclient.post = AsyncMock(return_value=response)

    with pytest.raises(
        RetryAgentRun,
        match="Query returned more than 300 rows",
    ):
        await stockdb_tools.get_historic_data_using_sql(
            context({"exchange": "nse"}),
            query=query,
        )


@pytest.mark.asyncio
async def test_company_data_requires_company_context(stockdb_tools):
    with pytest.raises(
        RetryAgentRun,
        match="Exchange and ticker are required",
    ):
        await stockdb_tools.get_cash_flow(context())


@pytest.mark.asyncio
async def test_invalid_cache_state_is_reported(stockdb_tools):
    run_context = context({
        "exchange": "nse",
        "ticker": "tcs",
        COMPANY_DATA_KEY: None,
    })

    with pytest.raises(RetryAgentRun, match="Invalid company data cache"):
        await stockdb_tools.get_cash_flow(run_context)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_cache_survives_session_serialization_not_new_run(stockdb_tools):
    state = {"exchange": "nse", "ticker": "tcs"}

    await stockdb_tools.get_cash_flow(context(state, run_id="first"))
    session = AgentSession(
        session_id="session",
        session_data={"session_state": state},
    )
    restored = AgentSession.from_dict(json.loads(json.dumps(session.to_dict())))
    restored_state = restored.session_data["session_state"]

    same_run = await stockdb_tools.get_cash_flow(
        context(restored_state, run_id="first")
    )
    later_run = await stockdb_tools.get_cash_flow(
        context(restored_state, run_id="later")
    )

    assert "_cached: true" in same_run
    assert "_cached: true" not in later_run
