import logging
from json import JSONDecodeError

import reflex as rx
from httpx2 import AsyncClient, RequestError, Response
from stocksense.config import get_settings

from .shared import CommonMixin

logger = logging.getLogger("stocksense")
settings = get_settings()


class HomeState(CommonMixin, rx.State):
    """State for the home page"""

    # UI State
    selected_status_exchange: str = ""

    # Status State (populated by event)
    stockdb_api: bool = False
    stockdb_data_status: dict[str, str] = {}
    stocksense_ai_api: bool = False

    @rx.event
    def set_selected_status_exchange(self, value: str):
        self.selected_status_exchange = value

    @rx.event
    async def check_input_status(self):
        """Check the status of services and data availability."""
        async with AsyncClient() as client:

            async def get_health(url: str, timeout: int) -> Response | None:
                try:
                    return await client.get(url, timeout=timeout, follow_redirects=True)
                except RequestError as exc:
                    logger.warning(f"Health check failed for {url}: {exc}")

            # 1. Check StockDB API health
            stockdb_api_response = await get_health(
                f"{settings.stockdb.stockdb_url}:{settings.stockdb.port}/health/api", 5
            )
            self.stockdb_api = (
                stockdb_api_response is not None
                and stockdb_api_response.status_code == 200
            )
            logger.debug(f"StockDB API health check status: {self.stockdb_api}")

            # 2. Check StockDB data health
            stockdb_data_response = await get_health(
                f"{settings.stockdb.stockdb_url}:{settings.stockdb.port}/health/data/",
                20,
            )
            self.stockdb_data_status = {}
            if (
                stockdb_data_response is not None
                and stockdb_data_response.status_code == 200
            ):
                try:
                    self.stockdb_data_status = stockdb_data_response.json()
                    logger.debug(
                        f"StockDB data health check status: {self.stockdb_data_status}"
                    )
                except JSONDecodeError as exc:
                    logger.warning("StockDB data health check failed: %s", exc)

            # 3. Check Stocksense AI API health
            ai_api_response = await get_health(
                f"{settings.ai.ai_url}:{settings.ai.port}/health", 5
            )
            self.stocksense_ai_api = (
                ai_api_response is not None and ai_api_response.status_code == 200
            )
            logger.debug(
                f"Stocksense AI API health check status: {self.stocksense_ai_api}"
            )

        # 3. Set default selection if needed
        if not self.selected_status_exchange and self.stockdb_data_status:
            # Select the first available exchange key by default
            self.selected_status_exchange = list(self.stockdb_data_status.keys())[0]

    @rx.var
    def data_exchange_options(self) -> list[str]:
        return list(self.stockdb_data_status.keys())

    @rx.var
    def selected_exchange_status(self) -> str:
        return self.stockdb_data_status.get(self.selected_status_exchange, "")
