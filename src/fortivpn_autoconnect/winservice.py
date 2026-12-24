"""Running in the background on Windows as a Task Scheduler task.

openconnect needs administrator rights to create the Wintun adapter. The task
is registered once from an elevated terminal with *Run with highest
privileges*, starts at logon of the installing user and needs no UAC prompt
afterwards - the Windows counterpart of the pinned sudo rule on macOS.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from . import paths, system
from .config import Config

TRAY_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
TRAY_VALUE = f"{paths.APP_NAME}-tray"


class WinServiceError(RuntimeError):
    pass


def pythonw() -> str:
    candidate = Path(sys.executable).with_name("pythonw.exe")
    return str(candidate) if candidate.exists() else sys.executable


def _user() -> str:
    domain = os.environ.get("USERDOMAIN", "")
    user = os.environ.get("USERNAME", "")
    if not user:
        raise WinServiceError("cannot determine the current Windows user")
    return f"{domain}\\{user}" if domain else user


def task_xml(config_file: Path, python: str | None = None, user: str | None = None) -> str:
    python = python or pythonw()
    user = user or _user()
    arguments = f'-m fortivpn_autoconnect --config "{config_file}" run --service'
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Keeps the FortiGate SSL-VPN connected (fortivpn-autoconnect).</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{escape(user)}</UserId>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{escape(user)}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>999</Count>
    </RestartOnFailure>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(python)}</Command>
      <Arguments>{escape(arguments)}</Arguments>
      <WorkingDirectory>{escape(str(paths.CONFIG_DIR))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def _schtasks(*args: str) -> None:
    result = system.run([system.SCHTASKS, *args], timeout=60)
    if result.returncode != 0:
        raise WinServiceError((result.stderr or result.stdout).strip() or f"schtasks {args[0]} failed")


def install(cfg: Config) -> None:
    if not system.is_admin():
        raise WinServiceError("Run this from an elevated terminal (right-click > Run as administrator).")
    from .service import install_config  # shared: copies .env to the private config directory

    config_file = install_config(cfg)
    paths.LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fva-") as tmpdir:
        xml_file = Path(tmpdir) / "task.xml"
        xml_file.write_text(task_xml(config_file), encoding="utf-16")
        _schtasks("/Create", "/TN", paths.TASK_NAME, "/XML", str(xml_file), "/F")
    _schtasks("/Run", "/TN", paths.TASK_NAME)


def uninstall() -> None:
    if not system.is_admin():
        raise WinServiceError("Run this from an elevated terminal (right-click > Run as administrator).")
    system.run([system.SCHTASKS, "/End", "/TN", paths.TASK_NAME], timeout=60)
    system.run([system.SCHTASKS, "/Delete", "/TN", paths.TASK_NAME, "/F"], timeout=60)


def state() -> str:
    """Task state as reported by Task Scheduler ('Running', 'Ready', 'Disabled') or '' if not installed."""
    script = f"(Get-ScheduledTask -TaskName '{paths.TASK_NAME}' -ErrorAction SilentlyContinue).State"
    result = system.run([system.POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", script], timeout=30)
    return result.stdout.strip()


def is_running() -> bool:
    return state() == "Running"


def restart() -> None:
    if is_running():
        system.request("reconnect")  # no elevation needed: the running service picks it up
        return
    if not state():
        raise WinServiceError("The service is not installed. Run (as administrator): fortivpn-autoconnect install")
    _schtasks("/Run", "/TN", paths.TASK_NAME)


# --------------------------------------------------------------------------
# Tray icon autostart (per user, no elevation)
# --------------------------------------------------------------------------
def tray_command() -> str:
    return f'"{pythonw()}" -m fortivpn_autoconnect tray-run'


def install_tray() -> None:
    import subprocess
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, TRAY_RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, TRAY_VALUE, 0, winreg.REG_SZ, tray_command())
    subprocess.Popen(  # noqa: S603 - fixed argument list
        [pythonw(), "-m", "fortivpn_autoconnect", "tray-run"],
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
        close_fds=True,
    )


def uninstall_tray() -> None:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, TRAY_RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, TRAY_VALUE)
    except FileNotFoundError:
        pass
