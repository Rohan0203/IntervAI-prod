"""The guard in `conftest` stops every usual way to connect to another machine."""

import asyncio
import socket

import pytest

ELSEWHERE = ("192.0.2.1", 9)  # An address reserved for documentation.


def refused():
    return pytest.raises(pytest.fail.Exception, match="tried to reach the network host '192.0.2.1'")


@pytest.mark.parametrize("method", ["connect", "connect_ex"])
def test_a_plain_socket_cannot_leave_this_machine(method):
    with socket.socket() as sock, refused():
        sock.settimeout(1)
        getattr(sock, method)(ELSEWHERE)


@pytest.mark.parametrize("name", ["SelectorEventLoop", "ProactorEventLoop"])
def test_an_event_loop_cannot_leave_this_machine(name):
    if not hasattr(asyncio, name):
        pytest.skip(f"{name} does not exist on this system")

    async def connect():
        with socket.socket() as sock:
            sock.setblocking(False)
            await asyncio.wait_for(asyncio.get_running_loop().sock_connect(sock, ELSEWHERE), timeout=1)

    with asyncio.Runner(loop_factory=getattr(asyncio, name)) as runner, refused():
        runner.run(connect())


def test_this_machine_can_still_be_reached():
    with socket.create_server(("127.0.0.1", 0)) as server, socket.socket() as sock:
        assert sock.connect_ex(server.getsockname()) == 0
