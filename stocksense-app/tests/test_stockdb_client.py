import asyncio
import threading

from webapp.state import shared
from webapp.state.home import HomeState


def test_stockdb_client_initialization_does_not_block_event_loop(monkeypatch):
    async def check_client():
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        release = threading.Event()
        closed = False
        options = {}

        class FakeClient:
            def __init__(self, **kwargs):
                options.update(kwargs)
                loop.call_soon_threadsafe(started.set)
                if not release.wait(timeout=5):
                    raise TimeoutError("Client initialization was not released")

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc_value, traceback):
                nonlocal closed
                closed = True

        monkeypatch.setattr(shared, "AsyncClient", FakeClient)
        state = HomeState(_reflex_internal_init=True, init_substates=False)

        async def use_client():
            async with state._stockdb_client() as client:
                assert isinstance(client, FakeClient)

        task = asyncio.create_task(use_client())
        try:
            await asyncio.wait_for(started.wait(), timeout=2)
            assert not task.done()
        finally:
            release.set()
        await task

        assert closed
        assert options["follow_redirects"] is True
        assert options["base_url"] == (
            f"{shared.settings.stockdb.stockdb_url}:"
            f"{shared.settings.stockdb.port}/api"
        )
        timeout = options["timeout"]
        assert (timeout.connect, timeout.read, timeout.write, timeout.pool) == (
            5,
            120,
            120,
            10,
        )

    asyncio.run(check_client())


def test_stockdb_client_closes_after_use():
    async def check_client():
        state = HomeState(_reflex_internal_init=True, init_substates=False)
        async with state._stockdb_client() as client:
            assert not client.is_closed
        assert client.is_closed

    asyncio.run(check_client())
