"""Applies to every test: no provider settings from this machine, and no network beyond loopback."""

import asyncio
import os
import socket

import pytest

LOOPBACK = ("127.0.0.1", "::1", "localhost")
PROVIDER_PREFIXES = ("VOICE_INTERVIEWER_", "AZURE", "OPENAI")
PROXIES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")


@pytest.fixture(autouse=True)
def _isolated_from_real_providers(monkeypatch):
    for name in list(os.environ):
        if name.upper().startswith(PROVIDER_PREFIXES) or name.upper() in PROXIES:
            monkeypatch.delenv(name)

    def check(host):
        host = host.decode() if isinstance(host, bytes) else host
        if host not in (None, "", *LOOPBACK):
            pytest.fail(f"a test tried to reach the network host {host!r}")

    real_getaddrinfo, real_connect = socket.getaddrinfo, socket.socket.connect
    real_create_connection = asyncio.BaseEventLoop.create_connection

    def getaddrinfo(host, *args, **kwargs):
        check(host)
        return real_getaddrinfo(host, *args, **kwargs)

    def connect(self, address):
        check(address[0])
        return real_connect(self, address)

    async def create_connection(self, protocol_factory, host=None, *args, **kwargs):
        check(host)
        return await real_create_connection(self, protocol_factory, host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", connect)
    # Windows event loops connect without calling socket.connect.
    monkeypatch.setattr(asyncio.BaseEventLoop, "create_connection", create_connection)
