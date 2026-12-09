from datetime import date

import polars as pl
import pytest
from stocksense.data import YFStockData
from stocksense.types import (
    DataInterval,
    DataPeriod,
    StockExchangeYahooIdentifier,
)


# SECTION- NSE
@pytest.fixture(scope="module")
def nse_tickers() -> list[str]:
    tickers = ["INFY", "TCS", "ABB"]
    tickers.sort()
    return tickers


@pytest.fixture(scope="module")
def nse_ticker_data(nse_tickers) -> YFStockData:
    return YFStockData(nse_tickers[0], StockExchangeYahooIdentifier.nse)


@pytest.fixture(scope="module")
def nse_tickers_data(nse_tickers) -> YFStockData:
    return YFStockData(nse_tickers, StockExchangeYahooIdentifier.nse)


# SECTION - NASDAQ
@pytest.fixture(scope="module")
def nasdaq_tickers() -> list[str]:
    tickers = ["MSFT", "AAPL", "NVDA"]
    tickers.sort()
    return tickers


@pytest.fixture(scope="module")
def nasdaq_ticker_data(nasdaq_tickers) -> YFStockData:
    return YFStockData(nasdaq_tickers[0], StockExchangeYahooIdentifier.nse)


@pytest.fixture(scope="module")
def nasdaq_tickers_data(nasdaq_tickers) -> YFStockData:
    return YFStockData(nasdaq_tickers, StockExchangeYahooIdentifier.nse)


# SECTION - NSE


def test_nse_ticker_data(nse_tickers, nse_ticker_data):
    assert (
        not nse_ticker_data
        .get_ticker_history(
            period=DataPeriod.FIVE_DAYS, interval=DataInterval.NINETY_MINUTES
        )[nse_tickers[0]]
        .select("close")
        .is_empty()
    )


def test_nse_tickers_data(nse_tickers_data):
    data = nse_tickers_data.get_ticker_history(
        period=DataPeriod.FIVE_DAYS, interval=DataInterval.NINETY_MINUTES
    )
    for ticker in data:
        assert not data[ticker].select("close").is_empty()


def test_nse_ticker_info(nse_tickers, nse_ticker_data):
    assert (
        nse_ticker_data.yahoo_aware_ticker
        == f"{nse_tickers[0]}{StockExchangeYahooIdentifier.nse.value}"
    )

    info = nse_ticker_data.get_ticker_info()

    assert isinstance(info, dict)
    assert "marketCap" in info[nse_tickers[0]]
    assert "exchange" in info[nse_tickers[0]]
    assert "fiftyTwoWeekHigh" in info[nse_tickers[0]]


def test_nse_tickers_info(nse_tickers_data):
    info = nse_tickers_data.get_ticker_info()
    for ticker in info:
        assert isinstance(info[ticker], dict)
        assert "marketCap" in info[ticker]
        assert "exchange" in info[ticker]
        assert "fiftyTwoWeekHigh" in info[ticker]


def test_nse_ticker_date_range(nse_tickers: list[str], nse_ticker_data: YFStockData):
    sd = date(2025, 9, 10)
    ed = date(2025, 9, 12)
    data = nse_ticker_data.get_ticker_history(start=sd, end=ed)

    assert data[nse_tickers[0]].select(pl.col("date").min()).item().date() == sd, (
        "min date not correct"
    )
    assert data[nse_tickers[0]].select(pl.col("date").max()).item().date() == ed, (
        "max date not correct"
    )


def test_nse_tickers_date_range(nse_tickers_data: YFStockData):
    sd = date(2025, 9, 10)
    ed = date(2025, 9, 12)
    data = nse_tickers_data.get_ticker_history(start=sd, end=ed)

    for ticker in data:
        assert data[ticker].select(pl.col("date").min()).item().date() == sd, (
            "min date not correct"
        )
        assert data[ticker].select(pl.col("date").max()).item().date() == ed, (
            "max date not correct"
        )


# SECTION - Dividends
def test_nse_ticker_dividends(nse_tickers, nse_ticker_data):
    data = nse_ticker_data.get_ticker_dividends()
    assert isinstance(data, dict)
    assert data, "dividends dict is empty"
    assert nse_tickers[0] in data
    df = data[nse_tickers[0]]
    assert isinstance(df, pl.DataFrame)
    assert not df.is_empty(), "dividends DataFrame is empty"
    assert "Date" in df.columns, "dividends DataFrame missing 'Date' column"
    assert "Dividends" in df.columns, "dividends DataFrame missing 'Dividends' column"


def test_nse_tickers_dividends(nse_tickers_data):
    data = nse_tickers_data.get_ticker_dividends()
    assert isinstance(data, dict)
    assert data, "dividends dict is empty"
    for ticker in data:
        df = data[ticker]
        assert isinstance(df, pl.DataFrame)
        assert not df.is_empty(), f"dividends DataFrame for {ticker} is empty"
        assert "Date" in df.columns, (
            f"dividends DataFrame for {ticker} missing 'Date' column"
        )
        assert "Dividends" in df.columns, (
            f"dividends DataFrame for {ticker} missing 'Dividends' column"
        )


# SECTION - Balance Sheet
def test_nse_ticker_balance_sheet(nse_tickers, nse_ticker_data):
    data = nse_ticker_data.get_ticker_balance_sheet()
    assert isinstance(data, dict)
    assert data, "balance sheet dict is empty"
    assert nse_tickers[0] in data
    df = data[nse_tickers[0]]
    assert isinstance(df, pl.DataFrame)
    assert not df.is_empty(), "balance sheet DataFrame is empty"
    assert len(df.columns) > 0, "balance sheet DataFrame has no columns"


def test_nse_tickers_balance_sheet(nse_tickers_data):
    data = nse_tickers_data.get_ticker_balance_sheet()
    assert isinstance(data, dict)
    assert data, "balance sheet dict is empty"
    for ticker in data:
        df = data[ticker]
        assert isinstance(df, pl.DataFrame)
        assert not df.is_empty(), f"balance sheet DataFrame for {ticker} is empty"
        assert len(df.columns) > 0, (
            f"balance sheet DataFrame for {ticker} has no columns"
        )


# SECTION - Cashflow
def test_nse_ticker_cashflow(nse_tickers, nse_ticker_data):
    data = nse_ticker_data.get_ticker_get_cashflow()
    assert isinstance(data, dict)
    assert data, "cashflow dict is empty"
    assert nse_tickers[0] in data
    df = data[nse_tickers[0]]
    assert isinstance(df, pl.DataFrame)
    assert not df.is_empty(), "cashflow DataFrame is empty"
    assert len(df.columns) > 0, "cashflow DataFrame has no columns"


def test_nse_tickers_cashflow(nse_tickers_data):
    data = nse_tickers_data.get_ticker_get_cashflow()
    assert isinstance(data, dict)
    assert data, "cashflow dict is empty"
    for ticker in data:
        df = data[ticker]
        assert isinstance(df, pl.DataFrame)
        assert not df.is_empty(), f"cashflow DataFrame for {ticker} is empty"
        assert len(df.columns) > 0, f"cashflow DataFrame for {ticker} has no columns"


# SECTION - Financials
def test_nse_ticker_financials(nse_tickers, nse_ticker_data):
    data = nse_ticker_data.get_ticker_get_financials()
    assert isinstance(data, dict)
    assert data, "financials dict is empty"
    assert nse_tickers[0] in data
    df = data[nse_tickers[0]]
    assert isinstance(df, pl.DataFrame)
    assert not df.is_empty(), "financials DataFrame is empty"
    assert len(df.columns) > 0, "financials DataFrame has no columns"


def test_nse_tickers_financials(nse_tickers_data):
    data = nse_tickers_data.get_ticker_get_financials()
    assert isinstance(data, dict)
    assert data, "financials dict is empty"
    for ticker in data:
        df = data[ticker]
        assert isinstance(df, pl.DataFrame)
        assert not df.is_empty(), f"financials DataFrame for {ticker} is empty"
        assert len(df.columns) > 0, f"financials DataFrame for {ticker} has no columns"


# SECTION - Income Statement
def test_nse_ticker_income_stmt(nse_tickers, nse_ticker_data):
    data = nse_ticker_data.get_ticker_get_income_stmt()
    assert isinstance(data, dict)
    assert data, "income statement dict is empty"
    assert nse_tickers[0] in data
    df = data[nse_tickers[0]]
    assert isinstance(df, pl.DataFrame)
    assert not df.is_empty(), "income statement DataFrame is empty"
    assert len(df.columns) > 0, "income statement DataFrame has no columns"


def test_nse_tickers_income_stmt(nse_tickers_data):
    data = nse_tickers_data.get_ticker_get_income_stmt()
    assert isinstance(data, dict)
    assert data, "income statement dict is empty"
    for ticker in data:
        df = data[ticker]
        assert isinstance(df, pl.DataFrame)
        assert not df.is_empty(), f"income statement DataFrame for {ticker} is empty"
        assert len(df.columns) > 0, (
            f"income statement DataFrame for {ticker} has no columns"
        )


# SECTION - Analyst Price Targets


def test_nse_ticker_analyst_price_targets(nse_tickers, nse_ticker_data):
    data = nse_ticker_data.get_ticker_analyst_price_targets()
    assert isinstance(data, pl.DataFrame)
    assert not data.is_empty(), "analyst price targets DataFrame is empty"
    assert "ticker" in data.columns
    assert "mean" in data.columns, (
        "analyst price targets missing 'targetMeanPrice' column"
    )
    assert nse_tickers[0] in data["ticker"].to_list()


def test_nse_tickers_analyst_price_targets(nse_tickers_data):
    data = nse_tickers_data.get_ticker_analyst_price_targets()
    assert isinstance(data, pl.DataFrame)
    assert not data.is_empty(), "analyst price targets DataFrame is empty"
    assert "ticker" in data.columns
    for ticker in nse_tickers_data._ticker_without_exchange:
        assert ticker in data["ticker"].to_list()
    assert "mean" in data.columns, (
        "analyst price targets missing 'targetMeanPrice' column"
    )
