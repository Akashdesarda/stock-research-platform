import csv
import functools
import io
import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, ClassVar

import polars as pl
import requests
from curl_cffi.requests import Session as CurlSession
from curl_cffi.requests.exceptions import RequestException as CurlRequestException
from jugaad_data.nse import NSELive, bhavcopy_raw
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

logger = logging.getLogger("stocksense")

_REQUEST_TIMEOUT_SECONDS = 20
# NSE moved live APIs from nseindia.com to nseindia.in (Nov 2026). Akamai
# Bot Manager 403s a plain `requests` TLS fingerprint on these hosts.
_NSE_ORIGIN = "https://www.nseindia.in"
_NSE_API_BASE = f"{_NSE_ORIGIN}/api"
_ALL_INDICES_PATH = "/allIndices"
_LIVE_INDEX_PATH = "/equity-stock-indices"
_WARMUP_PATHS = ("/", "/market-data/live-market-indices")
_INDEX_CACHE_TTL = timedelta(hours=12)
_API_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Referer": f"{_NSE_ORIGIN}/market-data/live-market-indices",
}


def _reset_nse_client(retry_state) -> None:
    """Drop cached HTTP clients so the next attempt gets a fresh
    session (new cookies + TLS impersonation). Retrying on a throttled
    session is pointless."""
    extra = retry_state.kwargs.copy()
    if len(retry_state.args) > 1:
        extra["arg"] = retry_state.args[1]
    logger.warning(
        f"NSE request {extra} failed (attempt {retry_state.attempt_number}): "
        f"{retry_state.outcome.exception()!r} - resetting session before retry"
    )
    NSEAccessor._client = None
    NSEAccessor._http_session = None


@dataclass
class NSEAccessor:
    _client: ClassVar[NSELive | None] = None
    _http_session: ClassVar[CurlSession | None] = None
    _all_indices_cache: ClassVar[tuple[datetime, list[dict[str, Any]]] | None] = None

    @classmethod
    def _nse(cls) -> NSELive:
        """Lazily create the NSELive client (its constructor makes a live
        network call to seed session cookies, so it must not run at import
        time)."""
        if cls._client is None:
            client = NSELive()
            # NSELive never passes timeout= to its requests.Session, so a
            # throttled/stalled NSE connection hangs forever. Enforce one here.
            client.s.request = functools.partial(
                client.s.request, timeout=_REQUEST_TIMEOUT_SECONDS
            )
            cls._client = client
        return cls._client

    @classmethod
    def _http(cls) -> CurlSession:
        """Chrome-impersonating session for NSE JSON APIs.

        Warm the Akamai cookies by hitting the public site first. A plain
        `requests` session (including jugaad's NSELive.s) is 403'd on
        nseindia.in regardless of User-Agent.
        """
        if cls._http_session is None:
            session = CurlSession(
                impersonate="chrome", timeout=_REQUEST_TIMEOUT_SECONDS
            )
            for path in _WARMUP_PATHS:
                session.get(f"{_NSE_ORIGIN}{path}")
            cls._http_session = session
        return cls._http_session

    @classmethod
    def _nse_get(
        cls, path: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """GET an NSE JSON API path using the curl_cffi session."""
        response = cls._http().get(
            f"{_NSE_API_BASE}{path}",
            params=params or {},
            headers=_API_HEADERS,
        )
        response.raise_for_status()
        if not response.content:
            raise ValueError(f"NSE {path} returned an empty body")
        try:
            payload = response.json()
        except ValueError as exc:
            raise ValueError(f"NSE {path} returned non-JSON") from exc
        if not isinstance(payload, dict):
            raise TypeError(f"NSE {path} returned a non-object payload")
        return payload

    @classmethod
    @retry(
        retry=retry_if_exception_type((
            CurlRequestException,
            requests.exceptions.RequestException,
            ValueError,
        )),
        wait=wait_exponential_jitter(initial=2, max=30),
        stop=stop_after_attempt(4),
        before_sleep=_reset_nse_client,
        reraise=True,
    )
    def _nse_get_retry(
        cls, path: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        return cls._nse_get(path, params)

    @classmethod
    def _all_indices_records(
        cls, *, force_refresh: bool = False
    ) -> list[dict[str, Any]]:
        """Index names change slowly; cache the allIndices payload and fall
        back to the last good copy if NSE is throttling."""
        now = datetime.now(UTC)
        cached = cls._all_indices_cache
        if (
            not force_refresh
            and cached is not None
            and now - cached[0] < _INDEX_CACHE_TTL
        ):
            return cached[1]

        try:
            payload = cls._nse_get_retry(_ALL_INDICES_PATH)
            data = payload.get("data")
            if not isinstance(data, list) or not data:
                raise ValueError("NSE allIndices payload had no data")
            records = [row for row in data if isinstance(row, dict)]
            if not records:
                raise ValueError("NSE allIndices payload had no index records")
            cls._all_indices_cache = (now, records)
            return records
        except Exception:
            if cached is not None:
                logger.warning(
                    "NSE allIndices fetch failed; returning stale cache from %s",
                    cached[0].isoformat(),
                    exc_info=True,
                )
                return cached[1]
            raise

    @classmethod
    def get_stock_list(cls) -> list:
        """Fetch the list of stocks from NSE."""
        for days_back in range(7):
            fetch_date = date.today() - timedelta(days=days_back)
            try:
                raw = bhavcopy_raw(fetch_date)
            except Exception:
                logger.warning(
                    f"failed to fetch NSE equity list from bhavcopy for {fetch_date}"
                )
                continue
            if symbols := {
                row["TckrSymb"]
                for row in csv.DictReader(io.StringIO(raw))
                if row.get("SctySrs") == "EQ"
            }:
                logger.debug(f"fetched NSE equity list from bhavcopy for {fetch_date}")
                return sorted(symbols)
        raise RuntimeError("Unable to fetch NSE equity list from bhavcopy")

    @classmethod
    @retry(
        retry=retry_if_exception_type(requests.exceptions.RequestException),
        wait=wait_exponential_jitter(initial=2, max=30),
        stop=stop_after_attempt(4),
        before_sleep=_reset_nse_client,
        reraise=True,
    )
    def get_stock_info(cls, symbol: str) -> dict:
        """Fetch stock information for a given symbol from NSE."""
        quote = cls._nse().stock_quote(symbol)
        meta = quote["metaData"]
        sec = quote["secInfo"]

        return {
            "info": {
                "symbol": meta["symbol"],
                "companyName": meta["companyName"],
            },
            "metadata": {
                "listingDate": sec["listingDate"].split(" ")[0],
                "pdSectorIndAll": sec["indexList"],
                "series": meta["series"],
            },
            "priceInfo": quote["priceInfo"],
            "industryInfo": {
                "macro": sec["macro"],
                "sector": sec["sector"],
                "industry": sec["industryInfo"],
            },
        }

    @classmethod
    def get_index_list(cls) -> list:
        """Fetch the list of indices from NSE."""
        symbols = []
        for record in cls._all_indices_records():
            symbol = record.get("indexSymbol") or record.get("index")
            if symbol:
                symbols.append(symbol)
        if not symbols:
            raise ValueError("NSE allIndices payload had no index symbols")
        return symbols

    @classmethod
    def get_index_info(cls, index_name: str) -> dict:
        """Fetch index information for a given index name from NSE."""
        payload = cls._nse_get_retry(_LIVE_INDEX_PATH, {"index": index_name})
        data = payload.get("data")
        if not data:
            raise ValueError(f"No index found for {index_name!r}")

        record = data[0]
        return {**record, "index": record["symbol"]}

    @classmethod
    def get_index_quote(cls) -> pl.DataFrame:
        """Fetch quotes for all indices from NSE."""
        return pl.DataFrame(cls._all_indices_records())

    @classmethod
    def get_stock_quote_in_index(cls, index_name: str) -> pl.DataFrame:
        """Fetch stock quotes in a given index from NSE."""
        payload = cls._nse_get_retry(_LIVE_INDEX_PATH, {"index": index_name})
        data = payload.get("data")
        if not isinstance(data, list):
            raise ValueError(f"NSE live index {index_name!r} returned no data")
        return pl.DataFrame(data)
