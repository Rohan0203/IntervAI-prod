"""Python loads this first in the processes that `run_viewer` starts, and in all that they start.

It writes down each address they listen on, and stops and writes down each attempt to reach another machine.
"""

import os
import sys

LOG = os.environ.get("QUIET_PROCESS_LOG")


def watch(event, args):
    if event == "socket.getaddrinfo":
        host = args[0]
    elif event in ("socket.connect", "socket.bind"):
        if not isinstance(args[1], tuple):
            return
        host = args[1][0]
        if event == "socket.bind":
            write("listen", host, args[1][1])
            return
    else:
        return
    host = host.decode() if isinstance(host, bytes) else host
    if host not in (None, "", "127.0.0.1", "::1", "localhost"):
        write("outside", host)
        raise OSError(f"a test process tried to reach {host}")


def write(*words):
    with open(LOG, "a", encoding="utf-8") as log:
        log.write(" ".join(map(str, words)) + "\n")


if LOG:
    sys.addaudithook(watch)
