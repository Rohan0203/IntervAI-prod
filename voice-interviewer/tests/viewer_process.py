"""Runs the viewer as its own process, as a user would, and watches its network use. See `quiet_process`."""

import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

from voice_interviewer.evals import viewer

WATCH = Path(__file__).parent / "quiet_process"
# The server gets only the variables in `_KEPT`, so the two that carry the watch are added to them.
START = """\
import sys
from voice_interviewer.evals import viewer
viewer._KEPT += ("PYTHONPATH", "QUIET_PROCESS_LOG")
if {loud}:
    viewer._QUIET.clear()
sys.exit(viewer.main(sys.argv[1:]))
"""


class ViewerProcess:
    def __init__(self, folder: Path):
        self._folder, self._log = folder, folder / "network.log"
        self._log.touch()
        # MLflow is always quiet under pytest and in CI, so those variables must not get through.
        self._environ = {name: value for name, value in os.environ.items() if name.upper() in viewer._KEPT}
        self._environ |= {"PYTHONPATH": str(WATCH), "QUIET_PROCESS_LOG": str(self._log)}

    def _start(self, args, loud, **options):
        command = [sys.executable, "-c", START.format(loud=loud), *map(str, args)]
        return subprocess.Popen(command, env=self._environ, cwd=self._folder, **options)

    def __call__(self, *args, quiet=True):
        process = self._start(args, not quiet, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        try:
            out, err = process.communicate(timeout=240)
        finally:
            process.kill()
        return subprocess.CompletedProcess(args, process.returncode, out, err)

    @contextmanager
    def started(self, *args):
        """The process and everything it started are stopped at the end, by process id."""
        with open(self._folder / "server.log", "wb") as output:
            process = self._start(args, False, stdout=output, stderr=output, start_new_session=True)
            try:
                yield
            finally:
                if sys.platform == "win32":
                    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, timeout=30)
                else:
                    os.killpg(process.pid, 9)
                process.wait(timeout=30)

    def _seen(self, kind):
        lines = [line.split() for line in self._log.read_text(encoding="utf-8").splitlines()]
        return [words[1:] for words in lines if words[0] == kind]

    def outside(self):
        """The other machines that were tried so far. They are forgotten after this."""
        hosts = [host for (host,) in self._seen("outside")]
        kept = [line for line in self._log.read_text(encoding="utf-8").splitlines(keepends=True) if not line.startswith("outside")]
        self._log.write_text("".join(kept), encoding="utf-8")
        return hosts

    def listened_on(self, port):
        return {host for host, used in self._seen("listen") if used == str(port)}
