import logging
from datetime import datetime

import polars as pl
from api.models import StockExchange
from rich.progress import track
from rich.prompt import Prompt
from stocksense.config import get_settings
from stocksense.data import Exchange, StockDataDB

logger = logging.getLogger("stocksense")
settings = get_settings()
exch = Exchange()


def get_all_tickers(exchange: str) -> list[str]:
    _ = getattr(exch, exchange.lower())
    tickers = _.get_stock_list()
    logger.info(f"Total {exchange} tickers in to download: {len(tickers)}")
    return tickers


def download_nse_equity_table_info(tickers: list[str]) -> pl.LazyFrame:
    data = []
    for ticker in track(tickers, description="Downloading NSE equity data"):
        try:
            ticker_info = exch.nse.get_stock_info(ticker)
        except Exception as e:
            logger.warning(f"Skipping {ticker} due to NSE request/response error: {e}")
            continue

        # NOTE - Not all tickers may have complete info, so need to handle those cases
        # getting symbol and company name
        info = ticker_info.get("info", None)
        metadata = ticker_info.get("metadata")
        if not info or not metadata:
            logger.warning(f"Skipping {ticker} as info or metadata is missing")
            continue

        # Metadata
        # Parse Listing Date
        listing_date_str = metadata.get("listingDate", "NA")
        listing_date = None
        if listing_date_str != "NA":
            try:
                listing_date = datetime.strptime(listing_date_str, "%d-%b-%Y").date()
            except (ValueError, TypeError):
                listing_date = None

        # Parse Index Symbol
        raw_index = metadata.get("pdSectorIndAll", "NA")
        if isinstance(raw_index, list):
            index = raw_index
        elif raw_index != "NA":
            index = [raw_index]
        else:
            index = ["No Index"]

        # Parse Series
        series = metadata.get("series", None)

        data.append({
            "symbol": info.get("symbol"),
            "company": info.get("companyName"),
            "index_symbol": index,
            "series": series,
            "listing_date": listing_date,
        })

    return pl.LazyFrame(
        data,
        schema={
            "symbol": pl.String,
            "company": pl.String,
            "index_symbol": pl.List(pl.String),
            "series": pl.String,
            "listing_date": pl.Date,
        },
        strict=False,
    )


def update_equity_table(
    exchange: str, tickers: list[str], equity_data: pl.DataFrame
) -> None:
    """Overwrite from downloaded data; tickers is retained for existing callers."""
    MAX_DIFF_ALLOWED = 50
    symbols = equity_data.get_column("symbol").to_list()
    if not symbols:
        raise ValueError("Downloaded metadata is empty")
    if any(symbol is None or not symbol.strip() for symbol in symbols):
        raise ValueError("Downloaded metadata contains invalid ticker symbols")
    downloaded = {symbol.upper() for symbol in symbols}
    if len(downloaded) != len(symbols):
        raise ValueError("Downloaded metadata contains duplicate ticker symbols")

    table_path = settings.stockdb.data_base_path / f"{exchange}/equity"
    equity_table = StockDataDB(table_path)
    counts = equity_table.table_data.select(
        pl.len().alias("rows"),
        pl.col("symbol").drop_nulls().str.to_uppercase().n_unique().alias("tickers"),
    ).collect()
    existing_count = counts.item(0, "tickers")
    if (
        counts.item(0, "rows")
        and abs(existing_count - len(downloaded)) > MAX_DIFF_ALLOWED
    ):
        raise ValueError(
            f"Equity ticker counts differ by more than {MAX_DIFF_ALLOWED} "
            f"(existing: {existing_count}, downloaded: {len(downloaded)})"
        )
    equity_table.write(equity_data, mode="overwrite")


if __name__ == "__main__":
    logger.setLevel(logging.INFO)
    selected_exch = Prompt.ask(
        "Choose exchange to download",
        choices=StockExchange._member_names_,
        default=StockExchange.nse.value,
        case_sensitive=False,
    ).lower()
    tickers = get_all_tickers(selected_exch)
    match selected_exch:
        case "nse":
            equity_data = download_nse_equity_table_info(tickers)
        case _:
            raise ValueError(f"Unsupported exchange: {selected_exch}")

    update_equity_table(selected_exch, tickers, equity_data.collect())
    logger.info(f"Equity data for {selected_exch} synchronized successfully.")
