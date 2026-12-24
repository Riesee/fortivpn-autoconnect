"""Small wrappers around macOS command-line tools.

All external commands are executed with an argument list (never through a
shell), so no value is ever interpreted by ``sh``.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import paths

# System tools are always invoked by absolute path. Looking them up in PATH would let a user-writable
# directory early in PATH (e.g. /usr/local/bin on Intel Macs) shadow `sudo` and capture the VPN password.
SUDO = "/usr/bin/sudo"
SECURITY = "/usr/bin/security"
LAUNCHCTL = "/bin/launchctl"
OSASCRIPT = "/usr/bin/osascript"
IFCONFIG = "/sbin/ifconfig"
OPEN = "/usr/bin/open"
DEFAULTS = "/usr/bin/defaults"
VISUDO = "/usr/sbin/visudo"
INSTALL = "/usr/bin/install"

BREW_PREFIXES = ("/opt/homebrew/bin", "/usr/local/bin")
DOCKER_CANDIDATES = (
    "/usr/local/bin/docker",
    "/opt/homebrew/bin/docker",
    "/Applications/Docker.app/Contents/Resources/bin/docker",
)


class ToolError(RuntimeError):
    """A required system tool is missing or failed."""


def run(args: list[str], timeout: float = 30, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False, **kwargs)


def notify(message: str, title: str = "FortiVPN Autoconnect") -> None:
    """Show a Notification Center banner.

    The text is passed as AppleScript *arguments*, not spliced into the script,
    so quotes or backslashes in an error message cannot change what runs.
    """
    script = [
        "-e",
        "on run argv",
        "-e",
        "display notification (item 1 of argv) with title (item 2 of argv)",
        "-e",
        "end run",
    ]
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        run([OSASCRIPT, *script, message[:200], title], timeout=10)


def which(name: str, extra: tuple[str, ...] = ()) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    for candidate in (*(f"{p}/{name}" for p in BREW_PREFIXES), *extra):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def find_openfortivpn(configured: str = "") -> str:
    path = configured or which("openfortivpn")
    if not path or not os.access(path, os.X_OK):
        raise ToolError("openfortivpn not found. Install it with: brew install openfortivpn")
    return path


def find_docker() -> str | None:
    return which("docker", DOCKER_CANDIDATES)


def tunnel_ip(interface: str = "ppp0") -> str:
    try:
        out = run([IFCONFIG, interface], timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    match = re.search(r"inet (\S+)", out)
    return match.group(1) if match else ""


def current_user() -> str:
    import pwd

    name = pwd.getpwuid(os.getuid()).pw_name
    if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
        raise ToolError(f"unsupported user name for sudoers: {name!r}")
    return name


# --------------------------------------------------------------------------
# State file (read by the menu bar plugin)
# --------------------------------------------------------------------------
def write_state(state: str, **extra) -> None:
    data = {"state": state, "pid": os.getpid(), "updated": time.time(), **extra}
    try:
        paths.ensure_private_dir(paths.STATE_DIR)
        tmp = paths.STATE_FILE.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        tmp.replace(paths.STATE_FILE)
    except OSError:
        pass


def read_state() -> dict:
    try:
        return json.loads(Path(paths.STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
