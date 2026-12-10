from collections.abc import AsyncGenerator
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import polars as pl
import pytest
import pytest_asyncio
from api.models import TickerInfoSection
from api.routers import per_security
from api.routers.per_security import _dataframe_records, _group_ticker_info
from httpx2 import ASGITransport, AsyncClient
from main import app
from stocksense.config import get_settings
from stocksense.data import StockDataDB
from stocksense.types import DataInterval, DataPeriod

settings = get_settings()


_NOW = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)


class _FixedDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return _NOW.astimezone(tz) if tz else _NOW.replace(tzinfo=None)


def _market_history(count: int) -> pl.DataFrame:
    return pl.DataFrame({
        "date": [date(2024, 1, 1) + timedelta(days=day) for day in range(count)],
        "ticker": ["TCS"] * count,
        "close": [100.0] * count,
    })


@pytest.mark.parametrize(
    "count", [1, 21, 22, 63, 64, 199, 200, 251, 252, 253]
)
def test_market_digest_insufficient_history(count):
    digest = per_security._market_digest(_market_history(count), _NOW)

    assert digest.price_return_21_sessions_percent == (0.0 if count >= 22 else None)
    assert digest.price_return_252_sessions_percent == (0.0 if count >= 253 else None)
    assert digest.distance_from_200_session_simple_moving_average_percent == (
        0.0 if count >= 200 else None
    )
    assert digest.volatility_63_sessions_annualized_percent == (
        0.0 if count >= 64 else None
    )
    assert digest.maximum_drawdown_252_sessions_percent == (
        0.0 if count >= 252 else None
    )
    assert digest.current_drawdown_252_sessions_percent == (
        0.0 if count >= 252 else None
    )


@pytest.mark.parametrize("close", [None, 0.0, -1.0, float("nan"), float("inf")])
def test_market_digest_invalid_close(close):
    data = _market_history(30).with_columns(pl.lit(close).alias("close"))
    with pytest.raises(ValueError, match="invalid closing prices"):
        per_security._market_digest(data, _NOW)


def test_market_digest_nonflat_metrics():
    data = _market_history(253).with_columns(
        pl.when(pl.col("date") == date(2024, 9, 9))
        .then(120.0)
        .otherwise(pl.col("close"))
        .alias("close")
    )
    digest = per_security._market_digest(data.reverse(), _NOW)

    assert digest.price_return_21_sessions_percent == 20.0
    assert digest.price_return_252_sessions_percent == 20.0
    assert digest.distance_from_200_session_simple_moving_average_percent == 19.88
    assert digest.volatility_63_sessions_annualized_percent == 40.0
    assert digest.maximum_drawdown_252_sessions_percent == 0.0
    assert digest.current_drawdown_252_sessions_percent == 0.0


def test_market_digest_252_session_return_and_drawdown_windows():
    data = _market_history(253).with_columns(
        pl.when(pl.col("date") == date(2024, 1, 1))
        .then(200.0)
        .otherwise(pl.col("close"))
        .alias("close")
    )
    digest = per_security._market_digest(data, _NOW)

    assert digest.price_return_252_sessions_percent == -50.0
    assert digest.maximum_drawdown_252_sessions_percent == 0.0
    assert digest.current_drawdown_252_sessions_percent == 0.0


def test_market_digest_falling_prices():
    data = _market_history(253).with_columns(
        pl.when(pl.col("date") > date(2024, 8, 19))
        .then(80.0)
        .otherwise(pl.col("close"))
        .alias("close")
    )
    digest = per_security._market_digest(data, _NOW)

    assert digest.price_return_21_sessions_percent == -20.0
    assert digest.price_return_252_sessions_percent == -20.0
    assert digest.volatility_63_sessions_annualized_percent == 40.0
    assert digest.maximum_drawdown_252_sessions_percent == -20.0
    assert digest.current_drawdown_252_sessions_percent == -20.0


def test_market_digest_peak_to_trough_drawdown():
    data = _market_history(253).with_columns(
        pl.when(pl.col("date") == date(2024, 9, 7))
        .then(120.0)
        .when(pl.col("date") == date(2024, 9, 8))
        .then(90.0)
        .when(pl.col("date") == date(2024, 9, 9))
        .then(110.0)
        .otherwise(pl.col("close"))
        .alias("close")
    )
    digest = per_security._market_digest(data, _NOW)
    assert digest.maximum_drawdown_252_sessions_percent == -25.0
    assert digest.current_drawdown_252_sessions_percent == -8.33


def test_market_digest_rejects_missing_dates():
    data = _market_history(2).with_columns(pl.lit(None).cast(pl.Date).alias("date"))
    with pytest.raises(ValueError, match="missing or duplicate dates"):
        per_security._market_digest(data, _NOW)


def test_market_digest_rejects_nonfinite_calculation():
    data = _market_history(22).with_columns(
        pl.when(pl.col("date") == date(2024, 1, 1))
        .then(1e-300)
        .otherwise(1e300)
        .alias("close")
    )
    with pytest.raises(ValueError, match="non-finite market metrics"):
        per_security._market_digest(data, _NOW)


def test_market_digest_rejects_nonfinite_intermediate_return():
    data = _market_history(64).with_columns(
        pl.when(pl.col("date") == date(2024, 1, 2))
        .then(1e300)
        .otherwise(1e-300)
        .alias("close")
    )
    with pytest.raises(ValueError, match="non-finite market metrics"):
        per_security._market_digest(data, _NOW)


def test_market_digest_large_finite_volatility():
    data = _market_history(64).with_columns(
        pl.when(pl.col("date") == date(2024, 3, 4))
        .then(1e155)
        .otherwise(1.0)
        .alias("close")
    )
    digest = per_security._market_digest(data, _NOW)

    assert digest.volatility_63_sessions_annualized_percent == pytest.approx(2e157)


@pytest.mark.asyncio
async def test_market_digest_endpoint(async_client: AsyncClient, monkeypatch):
    data = pl.concat([
        _market_history(300),
        _market_history(300).with_columns(pl.lit("OTHER").alias("ticker")),
    ]).reverse()
    monkeypatch.setattr(per_security, "datetime", _FixedDatetime)
    monkeypatch.setattr(
        per_security,
        "StockDataDB",
        lambda path: SimpleNamespace(
            polars_filter=lambda predicate: data.lazy().filter(predicate)
        ),
    )

    response = await async_client.get("/api/per-security/nse/tcs/market-digest")

    assert response.status_code == 200
    result = response.json()
    assert result == {
        "stored_daily_observations": 253,
        "price_return_21_sessions_percent": 0.0,
        "price_return_252_sessions_percent": 0.0,
        "distance_from_200_session_simple_moving_average_percent": 0.0,
        "volatility_63_sessions_annualized_percent": 0.0,
        "maximum_drawdown_252_sessions_percent": 0.0,
        "current_drawdown_252_sessions_percent": 0.0,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case, expected_status",
    [
        ("empty", 404),
        ("duplicate", 422),
        ("boundary_duplicate", 422),
        ("missing_date", 422),
        ("invalid_close", 422),
        ("future", 422),
    ],
)
async def test_market_digest_endpoint_errors(
    async_client, monkeypatch, case, expected_status
):
    data = _market_history(3)
    if case == "empty":
        data = data.head(0)
    elif case == "duplicate":
        data = pl.concat([data, data.tail(1)])
    elif case == "boundary_duplicate":
        data = _market_history(253)
        data = pl.concat([data, data.head(1)])
    elif case == "missing_date":
        data = pl.concat([
            _market_history(300),
            data.head(1).with_columns(pl.lit(None).cast(pl.Date).alias("date")),
        ])
    elif case == "invalid_close":
        data = data.with_columns(pl.lit(0.0).alias("close"))
    elif case == "future":
        data = data.head(1).with_columns(pl.lit(date(2026, 12, 12)).alias("date"))
    monkeypatch.setattr(per_security, "datetime", _FixedDatetime)
    monkeypatch.setattr(
        per_security,
        "StockDataDB",
        lambda path: SimpleNamespace(
            polars_filter=lambda predicate: data.lazy().filter(predicate)
        ),
    )

    response = await async_client.get("/api/per-security/nse/tcs/market-digest")
    assert response.status_code == expected_status
    if case == "future":
        assert "future date" in response.json()["detail"]


@pytest.mark.asyncio
async def test_market_digest_duplicate_normalized_timestamps(async_client, monkeypatch):
    data = pl.DataFrame({
        "date": [datetime(2024, 1, 1, 9), datetime(2024, 1, 1, 15)],
        "ticker": ["TCS", "TCS"],
        "close": [100.0, 101.0],
    })
    monkeypatch.setattr(per_security, "datetime", _FixedDatetime)
    monkeypatch.setattr(
        per_security,
        "StockDataDB",
        lambda path: SimpleNamespace(
            polars_filter=lambda predicate: data.lazy().filter(predicate)
        ),
    )
    response = await async_client.get("/api/per-security/nse/tcs/market-digest")
    assert response.status_code == 422
    assert "duplicate dates" in response.json()["detail"]


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid_date, expected_status", [
    (date(2024, 1, 1), 200),
    (date(2024, 1, 2), 422),
])
async def test_market_digest_only_validates_retained_closes(
    async_client, monkeypatch, invalid_date, expected_status
):
    data = _market_history(254).with_columns(
        pl.when(pl.col("date") == invalid_date)
        .then(0.0)
        .otherwise(pl.col("close"))
        .alias("close")
    )
    monkeypatch.setattr(per_security, "datetime", _FixedDatetime)
    monkeypatch.setattr(
        per_security,
        "StockDataDB",
        lambda path: SimpleNamespace(
            polars_filter=lambda predicate: data.lazy().filter(predicate)
        ),
    )
    response = await async_client.get("/api/per-security/nse/tcs/market-digest")
    assert response.status_code == expected_status


def test_market_digest_openapi_contract():
    schema = app.openapi()
    operation = schema["paths"]["/api/per-security/{exchange}/{ticker}/market-digest"]["get"]
    response_schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
    assert response_schema["$ref"].endswith("/MarketDigest")


@pytest.mark.asyncio
async def test_market_digest_storage_failure(monkeypatch):
    def unavailable(path):
        raise RuntimeError("Storage unavailable")

    monkeypatch.setattr(per_security, "StockDataDB", unavailable)
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        response = await client.get("/api/per-security/nse/tcs/market-digest")
    assert response.status_code == 500


@pytest_asyncio.fixture(scope="module")
async def nse_stock_data() -> pl.LazyFrame:
    sd = StockDataDB(settings.stockdb.data_base_path / "nse/ticker_history")
    return sd.table_data


@pytest_asyncio.fixture(scope="module")
async def async_client() -> AsyncGenerator[AsyncClient, None]:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac


@pytest.mark.parametrize("sections", [None, [TickerInfoSection.full]])
def test_full_info_preserves_all_fields(sections):
    info = {
        "symbol": "TCS.NS",
        "longName": "Tata Consultancy Services",
        "financialCurrency": "INR",
        "totalCash": 0,
        "totalDebt": None,
        "companyOfficers": [{"name": "Officer"}],
        "newYahooField": [1, None],
        "other": {"nested": True},
    }

    result = _group_ticker_info(info, sections)

    assert result["profile"] == {"longName": "Tata Consultancy Services"}
    assert result["leadership"] == {"companyOfficers": [{"name": "Officer"}]}
    assert result["financial_strength"] == {
        "financialCurrency": "INR",
        "totalCash": 0,
        "totalDebt": None,
    }
    assert result["other"] == {"newYahooField": [1, None], "other": {"nested": True}}
    recovered = {"symbol": result["symbol"]}
    for section, fields in result.items():
        if section != "symbol":
            recovered.update(fields)
    assert recovered == info


def test_selected_info_sections():
    info = {
        "symbol": "TCS.NS",
        "longName": "Tata Consultancy Services",
        "financialCurrency": "INR",
        "totalRevenue": 1000,
        "totalCash": 0,
        "totalDebt": None,
        "newYahooField": "not selected",
    }

    result = _group_ticker_info(
        info,
        [
            TickerInfoSection.profile,
            TickerInfoSection.profitability,
            TickerInfoSection.financial_strength,
        ],
    )

    assert result == {
        "symbol": "TCS.NS",
        "profile": {"longName": "Tata Consultancy Services"},
        "profitability": {"financialCurrency": "INR", "totalRevenue": 1000},
        "financial_strength": {
            "financialCurrency": "INR",
            "totalCash": 0,
            "totalDebt": None,
        },
    }


def test_info_other_and_missing_fields():
    info = {"symbol": "TCS.NS", "marketCap": 5000, "newYahooField": None}

    assert _group_ticker_info(info, [TickerInfoSection.other]) == {
        "symbol": "TCS.NS",
        "other": {"newYahooField": None},
    }
    assert _group_ticker_info({}, [TickerInfoSection.market]) == {"market": {}}


def test_financial_records_replace_nonfinite_values():
    data = pl.DataFrame({
        "date": [date(2024, 3, 31), date(2023, 3, 31)],
        "value": [float("nan"), float("inf")],
    })

    assert _dataframe_records(data) == [
        {"date": date(2024, 3, 31), "value": None},
        {"date": date(2023, 3, 31), "value": None},
    ]
    assert _dataframe_records(pl.DataFrame()) == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("route", "params"),
    [
        ("info", {"sections": "unknown"}),
        ("info", [("sections", "full"), ("sections", "profile")]),
        ("dividends", {"period": "invalid"}),
        ("balance-sheet", {"period": "invalid"}),
        ("income-statement", {"period": "invalid"}),
    ],
)
async def test_invalid_yahoo_query(async_client: AsyncClient, route, params):
    response = await async_client.get(
        f"/api/per-security/nse/tcs/{route}", params=params
    )
    assert response.status_code == 422


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_yahoo_info(async_client: AsyncClient):
    response = await async_client.get("/api/per-security/nasdaq/aapl/info")

    assert response.status_code == 200
    info = response.json()
    assert info["symbol"] == "AAPL"
    assert info["profile"]["longName"]
    assert isinstance(info["other"], dict)

    selected = await async_client.get(
        "/api/per-security/nasdaq/aapl/info", params={"sections": "profile"}
    )
    assert selected.status_code == 200
    assert selected.json()["symbol"] == "AAPL"
    assert set(selected.json()) == {"symbol", "profile"}


@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("route", "params", "expected_column"),
    [
        ("analyst-price-targets", {}, "ticker"),
        ("dividends", {}, "Dividends"),
        ("dividends", {"period": "1y"}, "Dividends"),
        ("balance-sheet", {}, "index"),
        ("balance-sheet", {"period": "yearly"}, "index"),
        ("balance-sheet", {"period": "quarterly"}, "index"),
        ("income-statement", {}, "index"),
        ("income-statement", {"period": "yearly"}, "index"),
        ("income-statement", {"period": "quarterly"}, "index"),
        ("cash-flow", {}, "index"),
    ],
)
async def test_live_yahoo_financial_records(
    async_client: AsyncClient, route, params, expected_column
):
    response = await async_client.get(
        f"/api/per-security/nasdaq/aapl/{route}", params=params
    )

    assert response.status_code == 200
    records = response.json()
    assert records
    assert expected_column in records[0]
    if route == "analyst-price-targets":
        assert records[0]["ticker"] == "AAPL"


@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["balance-sheet", "income-statement"])
async def test_live_yahoo_statement_period(async_client: AsyncClient, route):
    yearly = await async_client.get(
        f"/api/per-security/nasdaq/aapl/{route}", params={"period": "yearly"}
    )
    quarterly = await async_client.get(
        f"/api/per-security/nasdaq/aapl/{route}", params={"period": "quarterly"}
    )

    assert yearly.status_code == quarterly.status_code == 200
    yearly_dates = sorted(
        date.fromisoformat(key) for key in yearly.json()[0] if key != "index"
    )
    quarterly_dates = sorted(
        date.fromisoformat(key) for key in quarterly.json()[0] if key != "index"
    )
    assert 270 <= (yearly_dates[-1] - yearly_dates[-2]).days <= 400
    assert 50 <= (quarterly_dates[-1] - quarterly_dates[-2]).days <= 130


@pytest.mark.asyncio
async def test_ticker_history_tcs(
    async_client: AsyncClient, nse_stock_data: pl.LazyFrame
):
    response = await async_client.get(
        url="/api/per-security/nse/tcs/history",
        params={
            "period": DataPeriod.ONE_MONTH.value,
            "interval": DataInterval.ONE_DAY.value,
        },
    )
    assert response.status_code == 200

    result = pl.LazyFrame(response.json())
    assert result.collect_schema().names() == nse_stock_data.collect_schema().names()
    assert not result.select("close").collect().is_empty()
    count = (
        await result
        .filter(pl.col("ticker") == "TCS")
        .select("ticker")
        .count()
        .collect_async()
    )
    assert count.item() > 0
    assert count.item() < 31  # less than 31 days in a month


@pytest.mark.asyncio
async def test_ticker_history_tcs_date(
    async_client: AsyncClient, nse_stock_data: pl.LazyFrame
):
    only_date_response = await async_client.get(
        url="/api/per-security/nse/tcs/history",
        params={
            "start_date": date(2024, 3, 10),
            "end_date": date(2024, 3, 20),
        },  # type: ignore
    )
    only_date_result = pl.LazyFrame(only_date_response.json())

    assert only_date_response.status_code == 200

    assert (
        only_date_result.collect_schema().names()
        == nse_stock_data.collect_schema().names()
    )
    assert not only_date_result.select("close").collect().is_empty()

    dates = await only_date_result.select(
        pl.col("date").min().cast(pl.Datetime).cast(pl.Date).alias("min_date"),
        pl.col("date").max().cast(pl.Datetime).cast(pl.Date).alias("max_date"),
    ).collect_async()
    assert dates.item(0, "min_date") >= date(2024, 3, 10)
    assert dates.item(0, "max_date") <= date(2024, 3, 20)

    # 1 month
    dates_and_interval_response = await async_client.get(
        url="/api/per-security/nse/tcs/history",
        params={
            "start_date": date(2024, 3, 1),
            "end_date": date(2024, 5, 30),
            "interval": DataInterval.ONE_MONTH.value,
        },  # type: ignore
    )
    dates_and_interval_result = pl.LazyFrame(dates_and_interval_response.json())
    assert dates_and_interval_response.status_code == 200
    assert not dates_and_interval_result.select("close").collect().is_empty()
    assert dates_and_interval_result.select("close").count().collect().item() == 3

    # 1 week
    dates_and_interval_response = await async_client.get(
        url="/api/per-security/nse/tcs/history",
        params={
            "start_date": date(2024, 3, 1),
            "end_date": date(2024, 5, 30),
            "interval": DataInterval.ONE_WEEK.value,
        },  # type: ignore
    )
    dates_and_interval_1w_result = pl.LazyFrame(dates_and_interval_response.json())
    assert dates_and_interval_response.status_code == 200
    assert not dates_and_interval_1w_result.select("close").collect().is_empty()
    assert dates_and_interval_1w_result.select("close").count().collect().item() == 13
