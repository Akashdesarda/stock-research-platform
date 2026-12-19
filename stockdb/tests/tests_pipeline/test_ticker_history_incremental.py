import asyncio
import logging
import threading
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import polars as pl
import pytest
from api.models import (
    StockExchange,
    TaskTickerHistoryDownloadInput,
    TickerHistoryDownloadMode,
)
from api.routers import ops
from deltalake import DeltaTable
from pipeline import ticker_history_data_download as pipeline
from stocksense.data import StockDataDB


@pytest.fixture
def history_tables(tmp_path, monkeypatch):
    root = tmp_path / "nse"
    root.mkdir()
    pl.DataFrame({
        "symbol": ["AAA", "BBB", "NEW"],
        "company": ["A", "B", "New"],
    }).write_delta(root / "equity")
    history = pl.DataFrame(
        {
            "date": [
                datetime(2024, 1, 1),
                datetime(2024, 1, 4),
                datetime(2024, 1, 6),
                datetime(2024, 1, 2),
            ],
            "ticker": ["AAA", "AAA", "BBB", "DELISTED"],
            "company": ["A", "A", "B", "Delisted"],
            "close": [1.0, 4.0, 6.0, 2.0],
        },
        schema_overrides={"close": pl.Float32},
    )
    history.write_delta(root / "ticker_history")
    config = SimpleNamespace(
        stockdb=SimpleNamespace(data_base_path=tmp_path, download_batch_size=10)
    )
    monkeypatch.setattr(pipeline, "settings", config)
    monkeypatch.setattr(ops, "settings", config)
    return root


@pytest.mark.asyncio
async def test_incremental_download_uses_oldest_latest_date_and_backfills_new_tickers(
    history_tables, monkeypatch
):
    requests = []

    def full_download(exchange, tickers):
        requests.append(("full", tickers))
        return pl.LazyFrame({
            "date": [datetime(2020, 1, 1)],
            "ticker": ["NEW"],
            "company": ["New"],
            "close": pl.Series([10.0], dtype=pl.Float32),
        })

    def incremental_download(exchange, tickers, start):
        requests.append(("incremental", tickers, start))
        return pl.LazyFrame({
            "date": [datetime(2024, 1, 4)],
            "ticker": ["AAA"],
            "company": ["A"],
            "close": pl.Series([40.0], dtype=pl.Float32),
        })

    monkeypatch.setattr(pipeline, "download_entire_ticker_history", full_download)
    monkeypatch.setattr(
        pipeline, "download_specific_date_ticker_history", incremental_download
    )

    await pipeline.download_ticker_history(StockExchange.nse)

    assert requests == [
        ("full", ["NEW"]),
        ("incremental", ["AAA", "BBB"], date(2024, 1, 4)),
    ]
    history = StockDataDB(history_tables / "ticker_history").table_data.collect()
    assert "DELISTED" not in history.get_column("ticker").to_list()
    assert history.filter(pl.col("ticker") == "NEW").get_column(
        "close"
    ).to_list() == [10.0]
    assert history.filter(
        (pl.col("ticker") == "AAA") & (pl.col("date") == datetime(2024, 1, 4))
    ).get_column("close").to_list() == [40.0]


@pytest.mark.asyncio
async def test_download_and_merge_run_outside_event_loop(history_tables, monkeypatch):
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = threading.Event()
    loop_thread = threading.get_ident()
    worker_threads = []
    original_merge = StockDataDB.merge

    def download(exchange, tickers):
        worker_threads.append(threading.get_ident())
        loop.call_soon_threadsafe(started.set)
        if not release.wait(timeout=5):
            raise TimeoutError("Download was not released")
        return pl.LazyFrame({
            "date": [datetime(2020, 1, 1)],
            "ticker": ["NEW"],
            "company": ["New"],
            "close": pl.Series([10.0], dtype=pl.Float32),
        })

    def merge(table, data):
        worker_threads.append(threading.get_ident())
        return original_merge(table, data)

    monkeypatch.setattr(pipeline, "download_entire_ticker_history", download)
    monkeypatch.setattr(StockDataDB, "merge", merge)
    task = asyncio.create_task(
        pipeline.download_ticker_history(StockExchange.nse, full_download=True)
    )
    try:
        await asyncio.wait_for(started.wait(), timeout=2)
        assert not task.done()
    finally:
        release.set()
    await task

    assert len(worker_threads) == 2
    assert all(thread != loop_thread for thread in worker_threads)


@pytest.mark.asyncio
async def test_failed_batches_are_reported_after_successful_batches_are_merged(
    history_tables, monkeypatch
):
    def fail_download(exchange, tickers):
        raise RuntimeError("Yahoo unavailable")

    def incremental_download(exchange, tickers, start):
        return pl.LazyFrame({
            "date": [datetime(2024, 1, 4)],
            "ticker": ["AAA"],
            "company": ["A"],
            "close": pl.Series([40.0], dtype=pl.Float32),
        })

    monkeypatch.setattr(pipeline, "download_entire_ticker_history", fail_download)
    monkeypatch.setattr(
        pipeline, "download_specific_date_ticker_history", incremental_download
    )

    with pytest.raises(
        pipeline.TickerHistoryDownloadError, match="successful batches were merged"
    ):
        await pipeline.download_ticker_history(StockExchange.nse)

    history = StockDataDB(history_tables / "ticker_history").table_data.collect()
    assert history.filter(
        (pl.col("ticker") == "AAA") & (pl.col("date") == datetime(2024, 1, 4))
    ).get_column("close").to_list() == [40.0]


@pytest.mark.asyncio
async def test_all_failed_batches_report_that_nothing_was_merged(
    history_tables, monkeypatch
):
    def fail_download(*args):
        raise RuntimeError("Yahoo unavailable")

    monkeypatch.setattr(pipeline, "download_entire_ticker_history", fail_download)
    monkeypatch.setattr(
        pipeline, "download_specific_date_ticker_history", fail_download
    )

    with pytest.raises(pipeline.TickerHistoryDownloadError, match="no data was merged"):
        await pipeline.download_ticker_history(StockExchange.nse)


@pytest.mark.asyncio
async def test_download_batch_failure_returns_error_response(monkeypatch):
    monkeypatch.setattr(
        ops,
        "prepare_history_download",
        AsyncMock(return_value=(None, None, None, set())),
    )
    monkeypatch.setattr(
        ops,
        "download_ticker_history",
        AsyncMock(side_effect=pipeline.TickerHistoryDownloadError("Download failed")),
    )

    with pytest.raises(ops.HTTPException) as exc:
        await ops.daily_ticker_history_download(TaskTickerHistoryDownloadInput())

    assert exc.value.status_code == 502
    assert exc.value.detail == "Download failed"


@pytest.mark.asyncio
async def test_logs_all_tickers_with_oldest_latest_date(history_tables, caplog):
    history_path = history_tables / "ticker_history"
    history = StockDataDB(history_path).table_data.collect().with_columns(
        pl.when(pl.col("ticker") == "BBB")
        .then(pl.lit(datetime(2024, 1, 4)))
        .otherwise(pl.col("date"))
        .alias("date")
    )
    history.write_delta(history_path, mode="overwrite")

    with caplog.at_level(logging.INFO, logger="stocksense"):
        await pipeline.prepare_history_download(StockExchange.nse)

    assert (
        "Oldest latest history date for nse: 2024-01-04; tickers: ['AAA', 'BBB']"
        in caplog.messages
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("full_download", [False, True])
async def test_full_history_for_all_tickers_when_requested_or_table_empty(
    history_tables, monkeypatch, full_download
):
    if not full_download:
        history = StockDataDB(history_tables / "ticker_history").table_data.collect()
        history.clear().write_delta(history_tables / "ticker_history", mode="overwrite")
    requests = []

    def download_all(exchange, tickers):
        requests.append(tickers)
        return pl.LazyFrame({
            "date": [datetime(2020, 1, 1)],
            "ticker": ["NEW"],
            "company": ["New"],
            "close": pl.Series([10.0], dtype=pl.Float32),
        })

    monkeypatch.setattr(pipeline, "download_entire_ticker_history", download_all)
    await pipeline.download_ticker_history(
        StockExchange.nse, full_download=full_download
    )

    assert requests == [["AAA", "BBB", "NEW"]]
    assert "DELISTED" not in (
        StockDataDB(history_tables / "ticker_history")
        .table_data.select("ticker")
        .collect()
        .get_column("ticker")
        .to_list()
    )


@pytest.mark.asyncio
async def test_cleanup_keeps_listed_symbols_case_insensitively_and_removes_invalid_history(
    history_tables,
):
    history_path = history_tables / "ticker_history"
    history = StockDataDB(history_path).table_data.collect()
    extra = pl.DataFrame({
        "date": [datetime(2024, 1, 7)] * 3,
        "ticker": ["aaa", "O'OLD", None],
        "company": ["A", "Old", "Unknown"],
        "close": pl.Series([7.0] * 3, dtype=pl.Float32),
    })
    pl.concat([history, extra]).write_delta(history_path, mode="overwrite")

    _, _, oldest_date, _ = await pipeline.prepare_history_download(StockExchange.nse)

    remaining = StockDataDB(history_path).table_data.collect()
    assert set(remaining.get_column("ticker").to_list()) == {"AAA", "aaa", "BBB"}
    assert oldest_date == date(2024, 1, 6)


@pytest.mark.asyncio
@pytest.mark.parametrize("symbols", [[], [None], [""], [" AAA"]])
async def test_invalid_equity_list_stops_cleanup_without_changing_history(
    history_tables, symbols
):
    equity_path = history_tables / "equity"
    pl.DataFrame({
        "symbol": pl.Series(symbols, dtype=pl.String),
        "company": pl.Series(["Company"] * len(symbols), dtype=pl.String),
    }).write_delta(equity_path, mode="overwrite")
    history_path = history_tables / "ticker_history"
    before = StockDataDB(history_path).table_data.collect()

    with pytest.raises(ValueError, match="invalid ticker list"):
        await pipeline.download_ticker_history(StockExchange.nse)

    after = StockDataDB(history_path).table_data.collect()
    assert before.equals(after)


@pytest.mark.asyncio
async def test_repeated_cleanup_does_not_create_new_delta_version(history_tables):
    history_path = history_tables / "ticker_history"
    await pipeline.prepare_history_download(StockExchange.nse)
    version = DeltaTable(history_path).version()

    await pipeline.prepare_history_download(StockExchange.nse)

    assert DeltaTable(history_path).version() == version


def test_incremental_window_includes_latest_date_and_today(history_tables, monkeypatch):
    requests = []

    class FakeYahoo:
        def __init__(self, **kwargs):
            pass

        def get_ticker_history(self, **kwargs):
            requests.append(kwargs)
            return {
                "AAA": pl.DataFrame({
                    "date": [datetime.combine(date.today(), time())],
                    "open": [1.0],
                    "high": [1.0],
                    "low": [1.0],
                    "close": [1.0],
                    "volume": [1],
                })
            }

    monkeypatch.setattr(pipeline, "YFStockData", FakeYahoo)
    result = pipeline.download_specific_date_ticker_history(
        StockExchange.nse, ["AAA"], date.today()
    ).collect()

    assert requests[0]["start"] == date.today()
    assert requests[0]["end"] == date.today()
    assert result.get_column("ticker").to_list() == ["AAA"]


def test_future_incremental_start_does_not_download(history_tables, monkeypatch):
    yahoo = Mock()
    monkeypatch.setattr(pipeline, "YFStockData", yahoo)

    result = pipeline.download_specific_date_ticker_history(
        StockExchange.nse, ["AAA"], date.today() + timedelta(days=1)
    ).collect()

    assert result.is_empty()
    yahoo.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "condition", ["stale", "listed_stale", "missing", "empty", "fresh"]
)
async def test_auto_download_checks_all_tickers_and_missing_history(
    history_tables, monkeypatch, condition
):
    cutoff = (
        date.today()
        if datetime.now().hour >= 18
        else date.today() - timedelta(days=1)
    )
    symbols = ["AAA", "BBB", "NEW"]
    dates = [cutoff] * 3
    if condition == "stale":
        symbols.append("DELISTED")
        dates.append(cutoff - timedelta(days=3))
    elif condition == "listed_stale":
        dates[0] = cutoff - timedelta(days=3)
    elif condition == "missing":
        symbols.pop()
        dates.pop()
    elif condition == "empty":
        symbols.clear()
        dates.clear()
    pl.DataFrame({
        "ticker": pl.Series(symbols, dtype=pl.String),
        "date": pl.Series(dates, dtype=pl.Date).cast(pl.Datetime),
        "company": pl.Series(["Company"] * len(symbols), dtype=pl.String),
        "close": pl.Series([1.0] * len(symbols), dtype=pl.Float32),
    }).write_delta(history_tables / "ticker_history", mode="overwrite")
    download = AsyncMock(return_value={"downloaded": True})
    monkeypatch.setattr(ops, "download_ticker_history", download)

    result = await ops.daily_ticker_history_download(TaskTickerHistoryDownloadInput())

    if condition in {"fresh", "stale"}:
        assert result == {"message": "No new data to download"}
        download.assert_not_awaited()
    else:
        assert result == {"downloaded": True}
        download.assert_awaited_once_with(exchange=StockExchange.nse)
    remaining = StockDataDB(history_tables / "ticker_history").table_data.collect()
    assert "DELISTED" not in remaining.get_column("ticker").to_list()


@pytest.mark.asyncio
async def test_auto_full_download_runs_when_history_is_fresh(history_tables, monkeypatch):
    history_path = history_tables / "ticker_history"
    pl.DataFrame({
        "ticker": ["AAA", "BBB", "NEW", "DELISTED"],
        "date": [datetime.combine(date.today(), time())] * 4,
        "company": ["A", "B", "New", "Delisted"],
        "close": pl.Series([1.0] * 4, dtype=pl.Float32),
    }).write_delta(history_path, mode="overwrite")
    download = AsyncMock(return_value={"downloaded": True})
    monkeypatch.setattr(ops, "download_ticker_history", download)

    result = await ops.daily_ticker_history_download(
        TaskTickerHistoryDownloadInput(download_mode=TickerHistoryDownloadMode.full)
    )

    assert result == {"downloaded": True}
    download.assert_awaited_once_with(exchange=StockExchange.nse, full_download=True)
    remaining = StockDataDB(history_path).table_data.collect()
    assert "DELISTED" not in remaining.get_column("ticker").to_list()
