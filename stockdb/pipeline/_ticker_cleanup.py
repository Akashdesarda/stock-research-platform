import logging
from pathlib import Path
from typing import Literal

import polars as pl
from deltalake import DeltaTable

logger = logging.getLogger("stocksense")


def validate_ticker_list(tickers: list[str]) -> None:
    if not tickers or any(
        ticker is None or not ticker.strip() or ticker != ticker.strip()
        for ticker in tickers
    ):
        raise ValueError("Cannot clean ticker data: invalid ticker list")


def remove_unlisted_tickers(
    table_path: Path, column: Literal["ticker", "symbol"], tickers: list[str]
) -> None:
    validate_ticker_list(tickers)
    listed = {ticker.upper() for ticker in tickers}
    stored = (
        pl
        .scan_delta(table_path)
        .select(column)
        .unique()
        .collect()
        .get_column(column)
        .to_list()
    )
    unlisted = [
        ticker
        for ticker in stored
        if ticker is not None and ticker.upper() not in listed
    ]
    predicates = []
    if unlisted:
        quoted = ", ".join("'" + ticker.replace("'", "''") + "'" for ticker in unlisted)
        predicates.append(f"{column} IN ({quoted})")
    if None in stored:
        predicates.append(f"{column} IS NULL")
    if predicates:
        result = DeltaTable(table_path).delete(predicate=" OR ".join(predicates))
        logger.info("Removed unlisted tickers from %s: %s", table_path, result)
