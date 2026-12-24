"""Shared fixtures. The first applies to every test: no provider settings from this machine, and no network beyond loopback."""

import asyncio
import os
import socket
from asyncio.proactor_events import BaseProactorEventLoop
from asyncio.selector_events import BaseSelectorEventLoop
from importlib.util import find_spec

import pytest
from viewer_process import ViewerProcess

LOOPBACK = ("127.0.0.1", "::1", "localhost")
PROVIDER_PREFIXES = ("VOICE_INTERVIEWER_", "AZURE", "OPENAI")
PROXIES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")


@pytest.fixture(autouse=True)
def _isolated_from_real_providers(monkeypatch):
    for name in list(os.environ):
        if name.upper().startswith(PROVIDER_PREFIXES) or name.upper() in PROXIES:
            monkeypatch.delenv(name)

    def check_address(address):
        check(address[0] if isinstance(address, tuple) else None)  # Any other kind is on this machine.

    def check(host):
        host = host.decode() if isinstance(host, bytes) else host
        if host not in (None, "", *LOOPBACK):
            pytest.fail(f"a test tried to reach the network host {host!r}")

    real_getaddrinfo, real_connect, real_connect_ex = socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex
    real_create_connection = asyncio.BaseEventLoop.create_connection

    def getaddrinfo(host, *args, **kwargs):
        check(host)
        return real_getaddrinfo(host, *args, **kwargs)

    def connect(self, address):
        check_address(address)
        return real_connect(self, address)

    def connect_ex(self, address):
        check_address(address)
        return real_connect_ex(self, address)

    def guarded(real_sock_connect):
        async def sock_connect(self, sock, address):
            check_address(address)
            return await real_sock_connect(self, sock, address)

        return sock_connect

    async def create_connection(self, protocol_factory, host=None, *args, **kwargs):
        check(host)
        return await real_create_connection(self, protocol_factory, host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    # Windows event loops connect without calling socket.connect.
    monkeypatch.setattr(asyncio.BaseEventLoop, "create_connection", create_connection)
    for loop in (BaseProactorEventLoop, BaseSelectorEventLoop):
        monkeypatch.setattr(loop, "sock_connect", guarded(loop.sock_connect))


@pytest.fixture
def run_viewer(tmp_path_factory):
    if find_spec("mlflow") is None:
        pytest.skip("needs the [metrics] extra")
    return ViewerProcess(tmp_path_factory.mktemp("viewer"))


@pytest.fixture
def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]
