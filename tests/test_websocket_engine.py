"""Reconnect behaviour of the gameplay WebSocket engine, against a local fake server."""
import asyncio
import json

import unittest
from unittest import mock

import websockets

from bot.game import websocket_engine as we


def _run(server_handler, *, engine_count=1):
    """Start a local WS server, point the engine at it, run engine(s)."""
    connections = []

    async def handler(ws):
        connections.append(ws)
        await server_handler(ws, len(connections))

    async def main():
        async with websockets.serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            we.WS_URL = f"ws://127.0.0.1:{port}"
            engines = [we.WebSocketEngine("game-1", "agent-1") for _ in range(engine_count)]
            results = await asyncio.wait_for(
                asyncio.gather(*(e.run() for e in engines)), timeout=10
            )
            return results, len(connections)

    return asyncio.run(main())


class _MonkeyPatch:
    """Tiny stand-in for pytest's monkeypatch, so tests also run under unittest."""

    def __init__(self, case):
        self._case = case

    def setattr(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self._case.addCleanup(patcher.stop)


def _patch(monkeypatch):
    monkeypatch.setattr(we, "get_api_key", lambda: "test-key")
    monkeypatch.setattr(we, "_retry_sleep", _fast_sleep)
    monkeypatch.setattr(we, "_engine_lock", asyncio.Lock())
    monkeypatch.setattr(we, "WS_URL", we.WS_URL)  # restored after each test




async def _fast_sleep(_delay):
    await asyncio.sleep(0)


def check_4008_stops_without_reconnecting(monkeypatch):
    _patch(monkeypatch)

    async def server(ws, n):
        await ws.close(code=4008, reason="reconnected")

    (result,), n_conn = _run(server)
    assert result["status"] == we.SUPERSEDED
    assert n_conn == 1  # no reconnect attempt


def check_other_close_codes_still_reconnect(monkeypatch):
    _patch(monkeypatch)

    async def server(ws, n):
        if n < 3:
            await ws.close(code=1011, reason="server error")
        else:
            await ws.send(json.dumps({"type": "game_ended", "result": {"finalRank": 1}}))
            await ws.wait_closed()

    (result,), n_conn = _run(server)
    assert result["type"] == "game_ended"
    assert n_conn == 3


def check_only_one_engine_connects_per_process(monkeypatch):
    _patch(monkeypatch)

    async def server(ws, n):
        await asyncio.sleep(0.2)
        await ws.send(json.dumps({"type": "game_ended"}))
        await ws.wait_closed()

    results, n_conn = _run(server, engine_count=2)
    assert n_conn == 1
    statuses = sorted(r.get("status", r.get("type")) for r in results)
    assert statuses == ["game_ended", we.SUPERSEDED]


def check_stop_closes_socket_and_does_not_reconnect(monkeypatch):
    _patch(monkeypatch)

    async def server(ws, n):
        await ws.wait_closed()

    async def main():
        conns = []

        async def handler(ws):
            conns.append(ws)
            await server(ws, len(conns))

        async with websockets.serve(handler, "127.0.0.1", 0) as srv:
            we.WS_URL = f"ws://127.0.0.1:{srv.sockets[0].getsockname()[1]}"
            engine = we.WebSocketEngine("game-1", "agent-1")
            task = asyncio.create_task(engine.run())
            while engine.ws is None:
                await asyncio.sleep(0.01)
            await engine.stop()
            result = await asyncio.wait_for(task, timeout=5)
            return result, len(conns)

    result, n_conn = asyncio.run(main())
    assert result == {"status": "disconnected"}
    assert n_conn == 1


def check_heartbeat_backs_off_and_skips_settlement_when_superseded(monkeypatch):
    from bot import heartbeat as hb

    calls = {"settle": 0, "sleeps": []}

    class FakeEngine:
        def __init__(self, *a):
            pass

        async def run(self):
            return {"status": we.SUPERSEDED, "reason": "reconnected"}

    async def fake_settle(*a, **kw):
        calls["settle"] += 1

    async def fake_sleep(s):
        calls["sleeps"].append(s)

    async def noop():
        pass

    monkeypatch.setattr(hb, "WebSocketEngine", FakeEngine)
    monkeypatch.setattr(hb, "settle_game", fake_settle)
    monkeypatch.setattr(hb.asyncio, "sleep", fake_sleep)

    beat = hb.Heartbeat()
    monkeypatch.setattr(beat.memory, "save", noop)

    async def main():
        for _ in range(5):
            await beat._play_game("game-1", "agent-1", "free")

    asyncio.run(main())
    assert calls["settle"] == 0
    assert calls["sleeps"] == [30, 60, 120, 300, 300]


class WebSocketEngineTests(unittest.TestCase):
    def test_4008_stops_without_reconnecting(self):
        check_4008_stops_without_reconnecting(_MonkeyPatch(self))

    def test_other_close_codes_still_reconnect(self):
        check_other_close_codes_still_reconnect(_MonkeyPatch(self))

    def test_only_one_engine_connects_per_process(self):
        check_only_one_engine_connects_per_process(_MonkeyPatch(self))

    def test_stop_closes_socket_and_does_not_reconnect(self):
        check_stop_closes_socket_and_does_not_reconnect(_MonkeyPatch(self))

    def test_heartbeat_backs_off_and_skips_settlement_when_superseded(self):
        check_heartbeat_backs_off_and_skips_settlement_when_superseded(_MonkeyPatch(self))
