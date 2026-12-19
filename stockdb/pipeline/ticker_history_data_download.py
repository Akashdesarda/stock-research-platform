import asyncio
import logging
from datetime import date, datetime

import polars as pl
from api.models import StockExchange
from rich.progress import track
from rich.prompt import Prompt
from stocksense.config import get_settings
from stocksense.data import StockDataDB, YFStockData
from stocksense.types import (
    DataInterval,
    DataPeriod,
    StockExchangeYahooIdentifier,
)

from pipeline._ticker_cleanup import remove_unlisted_tickers

logger = logging.getLogger("stocksense")
settings = get_settings()


class TickerHistoryDownloadError(Exception):
    """Some ticker-history batches failed after any successful batches were merged."""


def calculate_batches(n: int, batch_size: int) -> int:
    """
    Returns the total number of batches required to process 'n' items
    with each batch containing up to 'batch_size' items.
    """
    if batch_size <= 0:
        raise ValueError("Batch size must be greater than zero.")

    return (n + batch_size - 1) // batch_size


def prepare_ticker_history_table(symbol: str, df: pl.DataFrame) -> pl.LazyFrame:
    if not df.is_empty():
        return (
            df
            .lazy()  # converting to lazyframe
            .with_columns(
                # creating primary key
                # key=pl.lit(symbol.lower())
                # + pl.col("date").dt.date().cast(pl.String).str.replace_all("-", ""),
                ticker=pl.lit(symbol.upper()),
            )
            # dropping all null values
            .drop_nulls()
            # .select("date", "key", "ticker", "open", "high", "low", "close", "volume")
        )
    logger.warning(
        f"got empty dataframe, may not able to download {symbol} data from yahoo"
    )
    # passing empty lazyframe, which won't be considered while using pl.concat() in downstream
    return pl.LazyFrame(
        schema={
            "date": pl.Datetime("ns"),
            "open": pl.Float32,
            "high": pl.Float32,
            "low": pl.Float32,
            "close": pl.Float32,
            "volume": pl.Int64,
            "ticker": pl.String,
        }
    )


def _empty_history_frame() -> pl.LazyFrame:
    return pl.LazyFrame(
        schema={
            "date": pl.Datetime("ns"),
            "ticker": pl.String,
            "company": pl.String,
            "open": pl.Float32,
            "high": pl.Float32,
            "low": pl.Float32,
            "close": pl.Float32,
            "volume": pl.Int64,
        }
    )


def download_specific_date_ticker_history(
    exchange: StockExchange, ticker: list[str], last_run_date: date
) -> pl.LazyFrame:
    today = date.today()
    if isinstance(last_run_date, datetime):
        last_run_date = last_run_date.date()
    start_date = last_run_date
    if start_date > today:
        return _empty_history_frame()
    logger.debug(f"downloading from {start_date} to {today}")

    yf = YFStockData(
        ticker=ticker,
        exchange_market=getattr(StockExchangeYahooIdentifier, exchange.value),
    )
    result = yf.get_ticker_history(
        start=start_date,
        end=today,
        interval=DataInterval.ONE_DAY,
        # repair is useless (and slow) on a short incremental window
        repair=False,
    )

    return (
        pl
        .concat(
            [prepare_ticker_history_table(symbol, result[symbol]) for symbol in result],
            how="vertical_relaxed",
        )
        .drop_nulls()
        .join(
            other=pl.scan_delta(
                settings.stockdb.data_base_path / f"{exchange.value}/equity"
            ).rename({"symbol": "ticker"}),
            on="ticker",
            how="left",
        )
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
    )


def download_entire_ticker_history(
    exchange: StockExchange, ticker: list[str]
) -> pl.LazyFrame:
    yf = YFStockData(
        ticker=ticker,
        exchange_market=getattr(StockExchangeYahooIdentifier, exchange.value),
    )
    logger.debug("downloading entire historical data")
    result = yf.get_ticker_history(period=DataPeriod.MAX, interval=DataInterval.ONE_DAY)

    return (
        pl
        .concat(
            [prepare_ticker_history_table(symbol, result[symbol]) for symbol in result],
            how="vertical_relaxed",
        )
        .drop_nulls()
        .join(
            other=pl.scan_delta(
                settings.stockdb.data_base_path / f"{exchange.value}/equity"
            ).rename({"symbol": "ticker"}),
            on="ticker",
            how="left",
        )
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
    )


async def prepare_history_download(
    exchange: StockExchange,
) -> tuple[StockDataDB, pl.DataFrame, date | None, set[str]]:
    tickers = (
        await pl
        .scan_delta(settings.stockdb.data_base_path / f"{exchange.value}/equity")
        .select(pl.col("symbol").alias("ticker"))
        .collect_async()
    )
    symbols = tickers.get_column("ticker").to_list()
    history_path = settings.stockdb.data_base_path / f"{exchange.value}/ticker_history"
    await asyncio.to_thread(remove_unlisted_tickers, history_path, "ticker", symbols)
    ticker_history_table = StockDataDB(history_path)
    latest_dates = (
        await ticker_history_table.table_data
        .filter(pl.col("ticker").is_not_null() & pl.col("date").is_not_null())
        .group_by(pl.col("ticker").str.to_uppercase())
        .agg(pl.col("date").max().cast(pl.Date).alias("date"))
        .collect_async()
    )
    oldest_date = latest_dates.select(pl.col("date").min()).item()
    if oldest_date is not None:
        oldest_tickers = (
            latest_dates.filter(pl.col("date") == oldest_date)
            .get_column("ticker")
            .sort()
            .to_list()
        )
        logger.info(
            "Oldest latest history date for %s: %s; tickers: %s",
            exchange.value,
            oldest_date,
            oldest_tickers,
        )
    known_tickers = set(latest_dates.get_column("ticker").to_list())
    missing_tickers = {
        ticker for ticker in symbols if ticker.upper() not in known_tickers
    }
    return ticker_history_table, tickers, oldest_date, missing_tickers


async def download_ticker_history(
    exchange: StockExchange, full_download: bool = False
) -> dict:
    batch_size = settings.stockdb.download_batch_size
    (
        ticker_history_table,
        tickers,
        oldest_date,
        missing_tickers,
    ) = await prepare_history_download(exchange)
    logger.debug(f"total tickers: {tickers.height}")

    if full_download or oldest_date is None:
        missing_tickers = set(tickers.get_column("ticker").to_list())
    if full_download:
        logger.info("full download requested, running for max date")
    elif oldest_date is None:
        logger.info(f"no data found for {exchange}, running for max date")
    else:
        logger.info(f"oldest per-ticker latest date was: {oldest_date}")

    # running batch job
    batched_data = []
    failed_batches = 0
    no_of_batches = calculate_batches(tickers.height, batch_size=batch_size)
    for batch in track(
        range(no_of_batches),
        description="Downloading ticker history data",
        total=no_of_batches,
    ):
        current_tickers = (
            tickers
            .slice(batch * batch_size, batch_size)
            .select("ticker")
            .to_series()
            .to_list()
        )
        logger.debug(f"current tickers: \n{current_tickers}")
        for use_max, batch_tickers in (
            (True, [ticker for ticker in current_tickers if ticker in missing_tickers]),
            (
                False,
                [ticker for ticker in current_tickers if ticker not in missing_tickers],
            ),
        ):
            if not batch_tickers:
                continue
            try:
                if use_max:
                    batched_data.append(
                        await asyncio.to_thread(
                            download_entire_ticker_history, exchange, batch_tickers
                        )
                    )
                else:
                    assert oldest_date is not None
                    batched_data.append(
                        await asyncio.to_thread(
                            download_specific_date_ticker_history,
                            exchange,
                            batch_tickers,
                            oldest_date,
                        )
                    )
            except Exception:
                failed_batches += 1
                logger.exception(f"batch {batch} failed, skipping: {batch_tickers}")

    if not batched_data:
        if failed_batches:
            raise TickerHistoryDownloadError(
                f"{failed_batches} ticker-history batch(es) failed; no data was merged."
            )
        logger.warning("no data downloaded, nothing to merge")
        return {}

    complete_ticker_history_data = pl.concat(batched_data, how="vertical_relaxed")
    logger.info("downloading complete of ticker history data")

    # merging data into respective deltalake table
    result = await asyncio.to_thread(
        ticker_history_table.merge, await complete_ticker_history_data.collect_async()
    )
    logger.info(
        f"successfully merged data into {ticker_history_table.db_path} with following result: {result}"
    )
    if failed_batches:
        raise TickerHistoryDownloadError(
            f"{failed_batches} ticker-history batch(es) failed; "
            "successful batches were merged. Check StockDB logs before retrying."
        )
    return result


if __name__ == "__main__":
    logger.setLevel(logging.INFO)
    selected_exc = Prompt.ask(
        "Choose exchange to download",
        choices=StockExchange._member_names_,
        default=StockExchange.nse.value,
        case_sensitive=False,
    ).lower()

    asyncio.run(download_ticker_history(getattr(StockExchange, selected_exc)))
