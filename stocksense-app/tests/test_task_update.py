import asyncio
from contextlib import asynccontextmanager

import httpx2
import pytest

from webapp.state.management import TaskState


class UpdateState:
    task_mode = "auto"
    download_mode = "incremental"
    selected_exchange = "nse"
    selected_ticker = []
    start_date = ""
    end_date = ""
    update_is_submitting = False
    update_submit_error = ""
    update_submit_success = ""

    def __init__(self, response):
        self.response = response
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.requests = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    @asynccontextmanager
    async def _stockdb_client(self, *, read_timeout):
        assert read_timeout is None
        yield self

    async def post(self, url, *, json):
        self.requests.append((url, json))
        self.started.set()
        await self.release.wait()
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


@pytest.mark.parametrize(
    ("response", "success", "error"),
    [
        (
            httpx2.Response(200, json={"message": "No new data to download"}),
            "No new data to download",
            "",
        ),
        (
            httpx2.Response(200, json={"num_target_rows_inserted": 5}),
            "Data update task successfully completed!",
            "",
        ),
        (
            httpx2.Response(502, json={"detail": "Some batches failed"}),
            "",
            "Some batches failed",
        ),
    ],
)
def test_update_waits_for_and_reports_stockdb_response(response, success, error):
    async def check_update():
        state = UpdateState(response)
        task = asyncio.create_task(TaskState.submit_update_data_task.fn(state))
        await asyncio.wait_for(state.started.wait(), timeout=2)
        assert state.update_is_submitting
        assert not task.done()
        await TaskState.submit_update_data_task.fn(state)
        assert len(state.requests) == 1
        state.release.set()
        await task

        assert state.requests == [(
            "/operation/download/ticker/history",
            {
                "task_mode": "auto",
                "download_mode": "incremental",
                "exchange": "nse",
                "ticker": None,
                "start_date": None,
                "end_date": None,
            },
        )]
        assert not state.update_is_submitting
        assert state.update_submit_success == success
        assert state.update_submit_error == error

    asyncio.run(check_update())


def test_update_reports_unknown_outcome_on_connection_failure():
    async def check_update():
        state = UpdateState(httpx2.ReadError("connection lost"))
        state.release.set()
        await TaskState.submit_update_data_task.fn(state)
        assert not state.update_is_submitting
        assert "may still be running" in state.update_submit_error
        assert not state.update_submit_success

    asyncio.run(check_update())


def test_update_requires_an_exchange():
    async def check_update():
        state = UpdateState(httpx2.Response(200, json={}))
        state.selected_exchange = ""
        await TaskState.submit_update_data_task.fn(state)
        assert state.update_submit_error == "Select an exchange before submitting."
        assert not state.requests
        assert not state.update_is_submitting

    asyncio.run(check_update())
