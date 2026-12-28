"""Opt-in resource leases for a trusted local study request."""

import os
import shlex
import socket
import subprocess
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

from study_provider import START, health, remote, remote_client


def listening(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


@contextmanager
def engine(bridge, deadline):
    c = remote_client(bridge)
    owner = None
    try:
        if health(c) == "000":
            script = 'exec 9>"$HOME/.mr-study.lock"; flock -n 9 || exit 1; ' + START
            pid, born = map(int, remote(c, "bash -c " + shlex.quote(script)).split())
            owner = (pid, born)
        while health(c) != "200":
            if not owner or time.time() + 3 >= deadline:
                raise RuntimeError("node4 busy or unavailable")
            time.sleep(3)
        yield
    finally:
        try:
            if owner:
                pid, born = owner
                remote(
                    c,
                    f'if test "$(awk \'{{print $22}}\' /proc/{pid}/stat)" = {born} && ! ss -tn state established | grep -q ":18642 "; then kill -TERM {pid}; fi; true',
                )
        finally:
            c.close()


def ensure_gateway(binary, shortcut=None, cdp=False):
    if os.name != "nt":
        raise RuntimeError("Windows launcher required")
    if not listening(3006):
        if not shortcut or Path(shortcut).suffix.lower() != ".lnk":
            raise RuntimeError("authorized GemLatch shortcut required")
        os.startfile(str(Path(shortcut).resolve(strict=True)))
        for _ in range(20):
            time.sleep(0.5)
            if listening(3006):
                break
        if not listening(3006):
            raise RuntimeError("gateway unavailable")
    if cdp and not listening(9222):
        script = (
            Path(binary).resolve(strict=True).parent / "scripts" / "start-chrome.ps1"
        )
        # Use the installed launcher with its dedicated profile; never touch a daily profile.
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-File", str(script)],
            timeout=35,
            creationflags=subprocess.CREATE_NO_WINDOW,
            check=True,
            capture_output=True,
        )


@contextmanager
def resources(config, deadline):
    with ExitStack() as stack:
        if config.get("gateway"):
            ensure_gateway(**config["gateway"])
        if config.get("node4"):
            stack.enter_context(engine(config["node4"], deadline))
        yield
