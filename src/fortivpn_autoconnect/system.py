"""Small wrappers around operating-system tools (macOS and Windows).

All external commands are executed with an argument list (never through a
shell), so no value is ever interpreted by ``sh`` or ``cmd.exe``.
"""

from __future__ import annotations

import base64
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
ROOT_GROUP = "wheel" if paths.IS_MACOS else "root"
NOTIFY_SEND = "/usr/bin/notify-send"
SYSTEMCTL = "/usr/bin/systemctl" if os.path.exists("/usr/bin/systemctl") else "/bin/systemctl"
IP_CANDIDATES = ("/usr/sbin/ip", "/sbin/ip", "/usr/bin/ip", "/bin/ip")

BREW_PREFIXES = ("/opt/homebrew/bin", "/usr/local/bin")
_SYSTEM_ROOT = os.environ.get("SYSTEMROOT", r"C:\Windows")
_PROGRAM_FILES = os.environ.get("PROGRAMFILES", r"C:\Program Files")
_PROGRAM_FILES_X86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
POWERSHELL = rf"{_SYSTEM_ROOT}\System32\WindowsPowerShell\v1.0\powershell.exe"
SCHTASKS = rf"{_SYSTEM_ROOT}\System32\schtasks.exe"

DOCKER_CANDIDATES = (
    "/usr/local/bin/docker",
    "/opt/homebrew/bin/docker",
    "/Applications/Docker.app/Contents/Resources/bin/docker",
    rf"{_PROGRAM_FILES}\Docker\Docker\resources\bin\docker.exe",
)
OPENCONNECT_CANDIDATES = (
    r"C:\msys64\mingw64\bin\openconnect.exe",
    r"C:\msys64\ucrt64\bin\openconnect.exe",
    rf"{_PROGRAM_FILES}\OpenConnect\openconnect.exe",
    rf"{_PROGRAM_FILES_X86}\OpenConnect\openconnect.exe",
)

# The toast text is read from environment variables inside a fixed script, so a message can never
# change what PowerShell executes.
_TOAST_SCRIPT = """
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
$t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent(
    [Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$n = $t.GetElementsByTagName('text')
$n.Item(0).AppendChild($t.CreateTextNode($env:FVA_TITLE)) > $null
$n.Item(1).AppendChild($t.CreateTextNode($env:FVA_MESSAGE)) > $null
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show(
    [Windows.UI.Notifications.ToastNotification]::new($t))
"""


class ToolError(RuntimeError):
    """A required system tool is missing or failed."""


def run(args: list[str], timeout: float = 30, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False, **kwargs)


def notify(message: str, title: str = "FortiVPN Autoconnect") -> None:
    """Show a desktop notification.

    The text is passed as AppleScript arguments (macOS) or environment
    variables (Windows), never spliced into script source, so quotes or
    backslashes in an error message cannot change what runs.
    """
    if paths.IS_LINUX:
        if os.path.exists(NOTIFY_SEND):
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                run([NOTIFY_SEND, "--app-name", paths.APP_NAME, "--", title, message[:200]], timeout=10)
        return
    if paths.IS_WINDOWS:
        encoded = base64.b64encode(_TOAST_SCRIPT.encode("utf-16-le")).decode("ascii")
        env = dict(os.environ, FVA_TITLE=title, FVA_MESSAGE=message[:200])
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            run(
                [POWERSHELL, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                timeout=15,
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        return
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
    candidates = extra if paths.IS_WINDOWS else (*(f"{p}/{name}" for p in BREW_PREFIXES), *extra)
    for candidate in candidates:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def find_openfortivpn(configured: str = "") -> str:
    path = configured or which("openfortivpn")
    if not path or not os.access(path, os.X_OK):
        hint = "brew install openfortivpn" if paths.IS_MACOS else "sudo apt install openfortivpn"
        raise ToolError(f"openfortivpn not found. Install it with: {hint}")
    return path


def find_openconnect(configured: str = "") -> str:
    path = configured or which("openconnect", OPENCONNECT_CANDIDATES)
    if not path or not os.path.isfile(path):
        raise ToolError("openconnect not found. Install it (see README, 'Windows') or set OPENCONNECT_PATH.")
    return path


def find_docker() -> str | None:
    return which("docker", DOCKER_CANDIDATES)


def is_admin() -> bool:
    if paths.IS_WINDOWS:
        import ctypes

        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except (AttributeError, OSError):
            return False
    return os.geteuid() == 0


def tunnel_ip(interface: str = "ppp0") -> str:
    if paths.IS_WINDOWS:
        return ""  # the Windows backend reports the address openconnect prints
    if paths.IS_LINUX:
        ip_tool = next((c for c in IP_CANDIDATES if os.path.exists(c)), None)
        if not ip_tool:
            return ""
        try:
            out = run([ip_tool, "-4", "-o", "addr", "show", "dev", interface], timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return ""
        match = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", out)
        return match.group(1) if match else ""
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
# State and control files (shared with the menu bar / tray icon)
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


CONTROL_ACTIONS = ("reconnect", "pause", "resume")


def request(action: str) -> None:
    """Ask the running service to reconnect, pause or resume (used by the tray icon and `restart`)."""
    if action not in CONTROL_ACTIONS:
        raise ValueError(action)
    paths.ensure_private_dir(paths.STATE_DIR)
    tmp = paths.CONTROL_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"action": action, "time": time.time()}), encoding="utf-8")
    tmp.replace(paths.CONTROL_FILE)


def take_request() -> str | None:
    """Return and clear a pending control request, ignoring anything malformed or stale."""
    try:
        data = json.loads(paths.CONTROL_FILE.read_text(encoding="utf-8"))
        paths.CONTROL_FILE.unlink()
    except (OSError, ValueError):
        return None
    action = data.get("action") if isinstance(data, dict) else None
    fresh = isinstance(data, dict) and time.time() - float(data.get("time", 0)) < 300
    return action if action in CONTROL_ACTIONS and fresh else None
