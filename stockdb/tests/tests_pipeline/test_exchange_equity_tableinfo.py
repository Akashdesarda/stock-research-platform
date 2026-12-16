from datetime import date
from types import SimpleNamespace

import polars as pl
import pytest
from deltalake import DeltaTable
from pipeline import exchange_equity_tableinfo as equity
from pipeline import ticker_history_data_download as history
from stocksense.data import StockDataDB


@pytest.fixture
def equity_table(tmp_path, monkeypatch):
    root = tmp_path / "nse"
    root.mkdir()
    schema = {
        "symbol": pl.String,
        "company": pl.String,
        "index_symbol": pl.List(pl.String),
        "series": pl.String,
        "listing_date": pl.Date,
    }
    pl.DataFrame(
        [
            ("AAA", "Old A", ["Index"], "EQ", date(2000, 1, 1)),
            ("BBB", "Existing B", ["Index"], "EQ", date(2001, 1, 1)),
            ("DELISTED", "Old", ["Index"], "EQ", date(2002, 1, 1)),
        ],
        schema=schema,
        orient="row",
    ).write_delta(root / "equity")
    monkeypatch.setattr(
        equity,
        "settings",
        SimpleNamespace(stockdb=SimpleNamespace(data_base_path=tmp_path)),
    )
    return root / "equity", schema


@pytest.fixture
def downloaded_metadata(equity_table):
    _, schema = equity_table
    tickers = ["AAA", "BBB"] + [f"T{i:03}" for i in range(52)]
    metadata = pl.DataFrame(
        [
            (ticker, f"Company {ticker}", ["Index"], "EQ", date(2000, 1, 1))
            for ticker in tickers
        ],
        schema=schema,
        orient="row",
    )
    return tickers, metadata


def test_equity_sync_allows_count_increase_of_exactly_50(
    equity_table, downloaded_metadata
):
    path, _ = equity_table
    tickers, metadata = downloaded_metadata
    tickers, metadata = tickers[:53], metadata.head(53)
    version = DeltaTable(path).version()

    equity.update_equity_table("nse", tickers, metadata)

    assert DeltaTable(path).version() == version + 1
    result = StockDataDB(path).table_data.sort("symbol").collect()
    assert result.equals(metadata.sort("symbol"))
    assert "DELISTED" not in result["symbol"].to_list()


def test_equity_sync_rejects_count_increase_over_50(equity_table, downloaded_metadata):
    path, _ = equity_table
    tickers, metadata = downloaded_metadata
    before = StockDataDB(path).table_data.collect()

    with pytest.raises(ValueError, match="counts differ by more than 50"):
        equity.update_equity_table("nse", tickers, metadata)

    assert StockDataDB(path).table_data.collect().equals(before)


def test_equity_sync_rejects_count_decrease_over_50(equity_table, downloaded_metadata):
    path, _ = equity_table
    tickers, metadata = downloaded_metadata
    metadata.write_delta(path, mode="overwrite")
    before = StockDataDB(path).table_data.collect()

    with pytest.raises(ValueError, match="counts differ by more than 50"):
        equity.update_equity_table("nse", tickers[:3], metadata.head(3))

    assert StockDataDB(path).table_data.collect().equals(before)


def test_equity_sync_allows_count_decrease_of_exactly_50(
    equity_table, downloaded_metadata
):
    path, _ = equity_table
    tickers, metadata = downloaded_metadata
    metadata.write_delta(path, mode="overwrite")

    equity.update_equity_table("nse", tickers[:4], metadata.head(4))

    assert (
        StockDataDB(path)
        .table_data.collect()
        .sort("symbol")
        .equals(metadata.head(4).sort("symbol"))
    )


def test_equity_sync_allows_initial_download_into_empty_table(
    equity_table, downloaded_metadata
):
    path, _ = equity_table
    tickers, metadata = downloaded_metadata
    metadata.clear().write_delta(path, mode="overwrite")

    equity.update_equity_table("nse", tickers, metadata)

    assert (
        StockDataDB(path)
        .table_data.collect()
        .sort("symbol")
        .equals(metadata.sort("symbol"))
    )


def test_equity_sync_compares_counts_not_ticker_membership(
    equity_table, downloaded_metadata
):
    path, _ = equity_table
    tickers, metadata = downloaded_metadata

    equity.update_equity_table("nse", tickers[2:5], metadata.slice(2, 3))

    assert set(StockDataDB(path).table_data.collect()["symbol"]) == set(tickers[2:5])


def test_equity_sync_rejects_empty_download_without_mutating_table(equity_table):
    path, schema = equity_table
    before = StockDataDB(path).table_data.collect()

    with pytest.raises(ValueError, match="Downloaded metadata is empty"):
        equity.update_equity_table("nse", ["AAA"], pl.DataFrame(schema=schema))

    assert StockDataDB(path).table_data.collect().equals(before)


def test_equity_sync_uses_downloaded_data_with_empty_requested_list(
    equity_table, downloaded_metadata
):
    path, _ = equity_table
    _, metadata = downloaded_metadata
    metadata = metadata.head(3)

    equity.update_equity_table("nse", [], metadata)

    assert StockDataDB(path).table_data.collect().sort("symbol").equals(
        metadata.sort("symbol")
    )


def test_equity_sync_accepts_partial_metadata_within_count_limit(
    equity_table, downloaded_metadata
):
    path, _ = equity_table
    tickers, metadata = downloaded_metadata
    tickers, metadata = tickers[:53], metadata.head(53)

    equity.update_equity_table("nse", tickers + ["MISSING"], metadata)

    assert StockDataDB(path).table_data.collect().sort("symbol").equals(
        metadata.sort("symbol")
    )


@pytest.mark.parametrize("failure", ["exception", "missing_info", "missing_metadata"])
def test_failed_metadata_request_is_skipped_during_overwrite(
    equity_table, downloaded_metadata, monkeypatch, failure
):
    path, _ = equity_table
    tickers, _ = downloaded_metadata
    tickers = tickers[:53] + ["MISSING"]
    before = StockDataDB(path).table_data.collect().with_columns(
        pl.when(pl.col("symbol") == "DELISTED")
        .then(pl.lit("MISSING"))
        .otherwise(pl.col("symbol"))
        .alias("symbol")
    )
    before.write_delta(path, mode="overwrite")

    class FakeNSE:
        def get_stock_info(self, ticker):
            if ticker == "MISSING":
                if failure == "exception":
                    raise ConnectionError("request failed")
                if failure == "missing_info":
                    return {"metadata": {"series": "EQ"}}
                return {"info": {"symbol": ticker}}
            return {
                "info": {"symbol": ticker, "companyName": ticker},
                "metadata": {"series": "EQ"},
            }

    monkeypatch.setattr(equity, "exch", SimpleNamespace(nse=FakeNSE()))
    metadata = equity.download_nse_equity_table_info(tickers).collect()

    equity.update_equity_table("nse", tickers, metadata)

    result = StockDataDB(path).table_data.collect()
    assert "MISSING" not in result["symbol"].to_list()
    assert result.sort("symbol").equals(metadata.sort("symbol"))


def test_duplicate_tickers_cannot_be_overwritten(equity_table, downloaded_metadata):
    path, _ = equity_table
    tickers, metadata = downloaded_metadata
    before = StockDataDB(path).table_data.collect()
    duplicate = pl.concat([metadata, metadata.head(1)])

    with pytest.raises(ValueError, match="duplicate ticker symbols"):
        equity.update_equity_table("nse", tickers, duplicate)

    assert StockDataDB(path).table_data.collect().equals(before)


@pytest.mark.asyncio
async def test_history_cleanup_uses_synchronized_equity_list(
    equity_table, downloaded_metadata, monkeypatch
):
    equity_path, _ = equity_table
    tickers, metadata = downloaded_metadata
    tickers, metadata = tickers[:53], metadata.head(53)
    history_path = equity_path.parent / "ticker_history"
    pl.DataFrame({
        "ticker": ["AAA", "BBB", "DELISTED"],
        "date": [date(2024, 1, 4), date(2024, 1, 6), date(2020, 1, 1)],
    }).write_delta(history_path)
    monkeypatch.setattr(history, "settings", equity.settings)
    equity.update_equity_table("nse", tickers, metadata)

    _, _, oldest_date, missing = await history.prepare_history_download(
        history.StockExchange.nse
    )

    assert oldest_date == date(2024, 1, 4)
    assert missing == set(tickers) - {"AAA", "BBB"}
    assert set(StockDataDB(history_path).table_data.collect()["ticker"]) == {
        "AAA",
        "BBB",
    }
