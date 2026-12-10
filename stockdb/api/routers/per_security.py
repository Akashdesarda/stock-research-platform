from datetime import UTC, datetime, timedelta, timezone
from math import isfinite, sqrt
from typing import Annotated, Any, Literal

import polars as pl
from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from stocksense.config import get_settings
from stocksense.data import StockDataDB, YFStockData
from stocksense.types import DataInterval, DataPeriod

from api.dependency.utils import yahoo_finance_aware_ticker
from api.models import (
    APITags,
    ExchangeTickerInfo,
    MarketDigest,
    StockExchange,
    StockExchangeFullName,
    StockExchangeYahooIdentifier,
    TickerHistoryOutput,
    TickerHistoryQuery,
    TickerInfoSection,
    YahooTickerIdentifier,
)

settings = get_settings()

router = APIRouter(prefix="/api/per-security", tags=[APITags.per_security])

_INFO_SECTION_FIELDS: dict[TickerInfoSection, tuple[str, ...]] = {
    TickerInfoSection.profile: (
        "shortName",
        "longName",
        "address1",
        "address2",
        "city",
        "state",
        "zip",
        "country",
        "phone",
        "fax",
        "website",
        "sector",
        "sectorKey",
        "sectorDisp",
        "industry",
        "industryKey",
        "industryDisp",
        "longBusinessSummary",
        "fullTimeEmployees",
    ),
    TickerInfoSection.leadership: (
        "companyOfficers",
        "executiveTeam",
        "compensationAsOfEpochDate",
    ),
    TickerInfoSection.profitability: (
        "financialCurrency",
        "lastFiscalYearEnd",
        "mostRecentQuarter",
        "totalRevenue",
        "grossProfits",
        "ebitda",
        "netIncomeToCommon",
        "grossMargins",
        "ebitdaMargins",
        "operatingMargins",
        "profitMargins",
        "returnOnAssets",
        "returnOnEquity",
    ),
    TickerInfoSection.financial_strength: (
        "financialCurrency",
        "mostRecentQuarter",
        "totalCash",
        "totalCashPerShare",
        "totalDebt",
        "debtToEquity",
        "currentRatio",
        "quickRatio",
        "operatingCashflow",
        "freeCashflow",
        "bookValue",
    ),
    TickerInfoSection.growth: (
        "lastFiscalYearEnd",
        "nextFiscalYearEnd",
        "mostRecentQuarter",
        "revenueGrowth",
        "earningsGrowth",
        "earningsQuarterlyGrowth",
        "revenuePerShare",
        "trailingEps",
        "forwardEps",
        "epsTrailingTwelveMonths",
        "epsForward",
        "epsCurrentYear",
        "earningsTimestamp",
        "earningsTimestampStart",
        "earningsTimestampEnd",
        "earningsCallTimestampStart",
        "earningsCallTimestampEnd",
        "isEarningsDateEstimate",
    ),
    TickerInfoSection.valuation: (
        "currency",
        "financialCurrency",
        "regularMarketTime",
        "marketCap",
        "enterpriseValue",
        "trailingPE",
        "forwardPE",
        "pegRatio",
        "trailingPegRatio",
        "priceToBook",
        "priceToSalesTrailing12Months",
        "enterpriseToRevenue",
        "enterpriseToEbitda",
        "priceEpsCurrentYear",
    ),
    TickerInfoSection.dividends: (
        "currency",
        "dividendRate",
        "dividendYield",
        "payoutRatio",
        "fiveYearAvgDividendYield",
        "trailingAnnualDividendRate",
        "trailingAnnualDividendYield",
        "lastDividendValue",
        "lastDividendDate",
        "exDividendDate",
    ),
    TickerInfoSection.market: (
        "currency",
        "exchange",
        "fullExchangeName",
        "exchangeTimezoneName",
        "marketState",
        "regularMarketTime",
        "quoteSourceName",
        "exchangeDataDelayedBy",
        "currentPrice",
        "regularMarketPrice",
        "regularMarketPreviousClose",
        "regularMarketOpen",
        "regularMarketDayLow",
        "regularMarketDayHigh",
        "regularMarketVolume",
        "averageVolume",
        "fiftyTwoWeekLow",
        "fiftyTwoWeekHigh",
        "fiftyDayAverage",
        "twoHundredDayAverage",
        "beta",
        "sharesOutstanding",
        "floatShares",
        "heldPercentInsiders",
        "heldPercentInstitutions",
        "priceHint",
        "previousClose",
        "open",
        "dayLow",
        "dayHigh",
        "volume",
        "averageVolume10days",
        "averageDailyVolume10Day",
        "averageDailyVolume3Month",
        "bid",
        "ask",
        "bidSize",
        "askSize",
        "allTimeHigh",
        "allTimeLow",
        "fulldayPrice",
        "fulldayChange",
        "fulldayChangePercent",
        "impliedSharesOutstanding",
        "lastSplitFactor",
        "lastSplitDate",
        "52WeekChange",
        "SandP52WeekChange",
        "fiftyDayAverageChange",
        "fiftyDayAverageChangePercent",
        "twoHundredDayAverageChange",
        "twoHundredDayAverageChangePercent",
        "regularMarketChange",
        "regularMarketChangePercent",
        "regularMarketDayRange",
        "fiftyTwoWeekLowChange",
        "fiftyTwoWeekLowChangePercent",
        "fiftyTwoWeekRange",
        "fiftyTwoWeekHighChange",
        "fiftyTwoWeekHighChangePercent",
        "fiftyTwoWeekChangePercent",
        "firstTradeDateMilliseconds",
        "corporateActions",
    ),
    TickerInfoSection.analyst_outlook: (
        "currency",
        "targetHighPrice",
        "targetLowPrice",
        "targetMeanPrice",
        "targetMedianPrice",
        "recommendationMean",
        "recommendationKey",
        "numberOfAnalystOpinions",
        "averageAnalystRating",
    ),
    TickerInfoSection.metadata: (
        "maxAge",
        "quoteType",
        "typeDisp",
        "language",
        "region",
        "tradeable",
        "triggerable",
        "customPriceAlertConfidence",
        "messageBoardId",
        "exchangeTimezoneShortName",
        "gmtOffSetMilliseconds",
        "market",
        "esgPopulated",
        "sourceInterval",
        "cryptoTradeable",
        "hasPrePostMarketData",
        "isCMEFuture",
    ),
}


@router.get("/")
async def list_exchange() -> dict[str, str]:
    """Get list of available exchanges"""
    return {exchange.name.lower(): exchange.value for exchange in StockExchangeFullName}


@router.get("/{exchange}", response_model=list[ExchangeTickerInfo])
async def list_ticker(
    exchange: Annotated[
        StockExchange,
        Path(
            description="Symbol of the exchange",
            examples=["nse", "nyse"],
        ),
    ],
) -> list[dict]:
    """Get all the available `ticker` in given `exchange`"""
    table_path = settings.stockdb.data_base_path / f"{exchange.value}/equity"

    if not table_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Exchange data for '{exchange.value}' not found",
        )
    result = await (
        pl
        .scan_delta(table_path)
        .select(pl.col("symbol").alias("ticker"), "company")
        .sort("ticker")
        .collect_async()  # ty:ignore[invalid-await]
    )
    return result.to_dicts()


@router.get("/{exchange}/{index}", response_model=list[ExchangeTickerInfo])
async def list_ticker_in_index(
    exchange: Annotated[
        StockExchange,
        Path(
            description="Symbol of the exchange",
            examples=["nse", "nyse"],
        ),
    ],
    index: Annotated[
        str,
        Path(
            description="Index symbol to filter tickers",
            examples=["NIFTY 50", "S&P 500"],
        ),
    ],
) -> list[dict]:
    """Get all the available `ticker` in given `exchange` & `index`"""
    table_path = settings.stockdb.data_base_path / f"{exchange.value}/equity"
    if not table_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Exchange data for '{exchange.value}' not found",
        )
    result = await (
        pl
        .scan_delta(table_path)
        .filter(pl.col("index_symbol").list.contains(index))
        .select(pl.col("symbol").alias("ticker"), "company")
        .sort("ticker")
        .collect_async()  # ty:ignore[invalid-await]
    )
    return result.to_dicts()


@router.get("/{exchange}/{ticker}/info")
def ticker_information(
    ticker: Annotated[YahooTickerIdentifier, Depends(yahoo_finance_aware_ticker)],
    sections: Annotated[
        list[TickerInfoSection] | None,
        Query(description="Repeat to select sections; omit for all grouped data"),
    ] = None,
) -> dict[str, Any]:
    """Get all ticker information grouped by section, or selected sections."""
    # `full` is an aggregate view and must not be combined with narrower sections.
    if sections and TickerInfoSection.full in sections and len(set(sections)) > 1:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The full section cannot be combined with other sections",
        )

    info = _yahoo_stock_data(ticker).get_ticker_info()[ticker.symbol]
    return _group_ticker_info(info, sections)


def _group_ticker_info(
    info: dict[str, Any], sections: list[TickerInfoSection] | None = None
) -> dict[str, Any]:
    # Unclassified Yahoo fields must remain visible instead of being silently dropped.
    if not sections or TickerInfoSection.full in sections:
        sections = [*_INFO_SECTION_FIELDS, TickerInfoSection.other]

    result: dict[str, Any] = {}
    if "symbol" in info:
        result["symbol"] = info["symbol"]
    # Initialize the set of classified fields with the symbol field.
    classified_fields = {"symbol"}
    for fields in _INFO_SECTION_FIELDS.values():
        classified_fields.update(fields)

    # Iterate over each section and add its fields to the classified set.
    for section in sections:
        # NOTE - sections that are not recognized in the info fields into other.
        if section == TickerInfoSection.other:
            result[section.value] = {
                field: value
                for field, value in info.items()
                if field not in classified_fields
            }
        else:
            result[section.value] = {
                field: info[field]
                for field in _INFO_SECTION_FIELDS[section]
                if field in info
            }
    return result


def _yahoo_stock_data(ticker: YahooTickerIdentifier) -> YFStockData:
    return YFStockData(
        ticker.symbol,
        getattr(StockExchangeYahooIdentifier, ticker.exchange.lower()),
    )


def _dataframe_records(data: pl.DataFrame) -> list[dict[str, Any]]:
    return data.with_columns(
        pl
        .when(pl.col(pl.Float32, pl.Float64).is_finite())
        .then(pl.col(pl.Float32, pl.Float64))
        .otherwise(None)
    ).to_dicts()


def _market_digest(data: pl.DataFrame, now: datetime) -> MarketDigest:
    # The latest 253 observations define every lookback, even for short-history tickers.
    data = data.with_columns(pl.col("date").cast(pl.Date)).sort("date")
    dates = data.get_column("date")
    if data.is_empty() or dates.null_count() or dates.n_unique() != len(dates):
        raise ValueError("History contains missing or duplicate dates")
    # making sure the latest date is not in the future
    if dates[-1] > now.astimezone(timezone(timedelta(hours=14))).date():
        raise ValueError("History contains a future date")
    # keep only the latest 253 sessions for the digest calculation
    data = data.tail(253).with_columns(pl.col("close").cast(pl.Float64))
    close = pl.col("close")
    if not data.select((close.is_finite() & (close > 0)).fill_null(False).all()).item():
        raise ValueError("History contains invalid closing prices")

    def available(count: int, expression: pl.Expr) -> pl.Expr:
        return pl.when(pl.len() >= count).then(expression * 100).otherwise(None)

    last = close.last()
    window = close.tail(252)
    returns = (close / close.shift(1) - 1).tail(63)
    scale = returns.abs().max()
    # Scaling avoids overflow in the variance of large but finite returns.
    volatility = pl.when(scale == 0).then(0.0).otherwise(
        (returns / scale).std(ddof=1) * scale
    ) * sqrt(252)
    metrics = data.select(
        pl.len().alias("stored_daily_observations"),
        available(22, last / close.shift(21).last() - 1).alias(
            "price_return_21_sessions_percent"
        ),
        available(253, last / close.shift(252).last() - 1).alias(
            "price_return_252_sessions_percent"
        ),
        available(200, last / (close.tail(200) / 200).sum() - 1).alias(
            "distance_from_200_session_simple_moving_average_percent"
        ),
        available(64, volatility).alias("volatility_63_sessions_annualized_percent"),
        available(252, (window / window.cum_max() - 1).min()).alias(
            "maximum_drawdown_252_sessions_percent"
        ),
        available(252, last / window.max() - 1).alias(
            "current_drawdown_252_sessions_percent"
        ),
    ).row(0, named=True)

    for name, value in metrics.items():
        if isinstance(value, float):
            if not isfinite(value):
                raise ValueError("History produces non-finite market metrics")
            metrics[name] = round(value, 2)

    return MarketDigest.model_validate(metrics)


@router.get("/{exchange}/{ticker}/market-digest", response_model=MarketDigest)
async def ticker_market_digest(
    ticker: Annotated[YahooTickerIdentifier, Depends(yahoo_finance_aware_ticker)],
) -> MarketDigest:
    """GET compact market context (not a financial-health assessment) metrics that use stored daily
    observations, unavailable metrics are null. It is based on `ticker` in given `exchange`
    """
    history = StockDataDB(
        settings.stockdb.data_base_path / f"{ticker.exchange.lower()}/ticker_history"
    )
    data = await (
        history
        .polars_filter(pl.col("ticker") == ticker.symbol)
        .select(pl.col("date").cast(pl.Date), "close")
        .sort("date", descending=True, nulls_last=False)
        .limit(254)
        .collect_async()
    )
    if data.is_empty():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No history found for '{ticker.symbol}'",
        )
    try:
        return _market_digest(data, datetime.now(UTC))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Invalid ticker history: {exc}",
        ) from exc


@router.get("/{exchange}/{ticker}/analyst-price-targets")
async def ticker_analyst_price_targets(
    ticker: Annotated[YahooTickerIdentifier, Depends(yahoo_finance_aware_ticker)],
) -> list[dict[str, Any]]:
    """Get analyst price targets as a list of records."""
    data = _yahoo_stock_data(ticker).get_ticker_analyst_price_targets()
    return _dataframe_records(data)


@router.get("/{exchange}/{ticker}/dividends")
async def ticker_dividends(
    ticker: Annotated[YahooTickerIdentifier, Depends(yahoo_finance_aware_ticker)],
    period: Annotated[
        DataPeriod, Query(description="Dividend history period")
    ] = DataPeriod.FIVE_YEARS,
) -> list[dict[str, Any]]:
    """Get dividend history as a list of records."""
    data = _yahoo_stock_data(ticker).get_ticker_dividends(period=period.value)
    return _dataframe_records(data[ticker.symbol])


@router.get("/{exchange}/{ticker}/balance-sheet")
async def ticker_balance_sheet(
    ticker: Annotated[YahooTickerIdentifier, Depends(yahoo_finance_aware_ticker)],
    period: Annotated[
        Literal["yearly", "quarterly"], Query(description="Statement frequency")
    ] = "quarterly",
) -> list[dict[str, Any]]:
    """Get the balance sheet as a list of records."""
    data = _yahoo_stock_data(ticker).get_ticker_balance_sheet(period=period)
    return _dataframe_records(data[ticker.symbol])


@router.get("/{exchange}/{ticker}/income-statement")
async def ticker_income_statement(
    ticker: Annotated[YahooTickerIdentifier, Depends(yahoo_finance_aware_ticker)],
    period: Annotated[
        Literal["yearly", "quarterly"], Query(description="Statement frequency")
    ] = "yearly",
) -> list[dict[str, Any]]:
    """Get the income statement as a list of records."""
    data = _yahoo_stock_data(ticker).get_ticker_get_income_stmt(period=period)
    return _dataframe_records(data[ticker.symbol])


@router.get("/{exchange}/{ticker}/cash-flow")
async def ticker_cash_flow(
    ticker: Annotated[YahooTickerIdentifier, Depends(yahoo_finance_aware_ticker)],
) -> list[dict[str, Any]]:
    """Get the annual cash-flow statement as a list of records."""
    data = _yahoo_stock_data(ticker).get_ticker_get_cashflow()
    return _dataframe_records(data[ticker.symbol])


@router.get("/{exchange}/{ticker}/history", response_model=list[TickerHistoryOutput])
async def ticker_history(
    ticker: Annotated[YahooTickerIdentifier, Depends(yahoo_finance_aware_ticker)],
    query_param: Annotated[TickerHistoryQuery, Query()],
) -> list[dict]:
    """Get stock history data for given `Ticker`"""
    history_data = StockDataDB(
        settings.stockdb.data_base_path / f"{ticker.exchange.lower()}/ticker_history"
    )
    # Building the query
    query = [pl.col("ticker") == ticker.symbol]
    # 1. start & end condition
    if query_param.start_date is not None:
        query.append(
            pl.col("date").is_between(query_param.start_date, query_param.end_date)
        )
    # 2. Period condition
    elif query_param.period is not None:
        query.append(
            pl.col("date")
            >= (
                pl.col("date").min()
                if query_param.period == DataPeriod.MAX
                else pl.datetime(datetime.now().year, 1, 1)
                if query_param.period == DataPeriod.YEAR_TO_DATE
                else pl.col("date").max().dt.offset_by(f"-{query_param.period.value}")
            )
        )
    result = history_data.polars_filter(query)

    # 3. Interval condition
    if query_param.interval not in {
        DataInterval.ONE_DAY,
        DataInterval.FIVE_DAYS,
        DataInterval.ONE_WEEK,
        DataInterval.ONE_MONTH,
        DataInterval.THREE_MONTHS,
    }:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Interval less than 1 day is not supported",
        )
    # NOTE - Normalize interval value for '1w'/'1wk'
    interval_value = query_param.interval.value
    if interval_value == "1wk":
        interval_value = "1w"

    result = (
        result
        .sort([
            "ticker",
            "date",
        ])  # dynamic grouping requires ascending data within each ticker
        .group_by_dynamic(
            index_column="date",
            group_by="ticker",
            every=interval_value,
            start_by="datapoint",  # grouping should start from first data point
            # aggregation is done by simply taking all value from group; then taking first value from each
        )
        .agg(pl.all().first())
        .select(
            "date",
            "ticker",
            "company",
            "open",
            "high",
            "low",
            "close",
            "volume",
        )
        .sort("date", descending=True)  # sorting back to latest date first
    )

    result = await result.collect_async()  # ty:ignore[invalid-await]
    return result.to_dicts()
