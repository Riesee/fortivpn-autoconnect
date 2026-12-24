"""Windows system tray icon (the counterpart of the macOS SwiftBar menu bar item).

It runs unelevated, only reads the state file written by the service and
sends reconnect / pause / resume requests through the control file, so it
never needs administrator rights.
"""

from __future__ import annotations

import os
import threading
import time

from . import paths, system

COLORS = {
    "connected": (46, 160, 67),
    "connecting": (219, 160, 0),
    "waiting_otp": (219, 160, 0),
    "retry": (207, 34, 46),
    "error": (207, 34, 46),
    "idle": (130, 130, 130),
    "paused": (130, 130, 130),
    "stopped": (90, 90, 90),
    "off": (90, 90, 90),
}

LABELS = {
    "connected": "Connected",
    "connecting": "Connecting...",
    "waiting_otp": "Waiting for SMS code...",
    "retry": "Connection failed, will retry",
    "error": "Error, paused",
    "idle": "Idle",
    "paused": "Paused",
    "stopped": "Stopped",
    "off": "Service not running",
}


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if not paths.IS_WINDOWS:
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True
    # Never use os.kill() on Windows: it terminates the process.
    import ctypes

    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ctypes.GetLastError() == 5  # access denied: exists but belongs to someone else
    try:
        code = ctypes.c_ulong()
        kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        return code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def current_status() -> tuple[str, dict]:
    state = system.read_state()
    try:
        alive = pid_alive(int(state.get("pid", 0)))
    except (TypeError, ValueError):
        alive = False
    status = state.get("state", "off") if alive else "off"
    return status, state


def describe(status: str, state: dict) -> list[str]:
    lines = [f"FortiVPN: {LABELS.get(status, status)}"]
    if status == "connected":
        if state.get("ip"):
            lines.append(f"IP: {state['ip']}")
        if state.get("since"):
            minutes = int((time.time() - float(state["since"])) // 60)
            lines.append(f"Connected for {minutes // 60}h {minutes % 60:02d}m")
    if status in ("retry", "error") and state.get("last_error"):
        lines.append(f"Last error: {str(state['last_error'])[:100]}")
    if status == "idle" and state.get("project"):
        lines[0] += f" ({state['project']} not running)"
    return lines


def _icon_image(color: tuple[int, int, int]):
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.polygon([(32, 4), (58, 14), (54, 42), (32, 60), (10, 42), (6, 14)], fill=color)  # shield
    draw.rectangle([24, 28, 40, 44], fill=(255, 255, 255))  # lock body
    draw.arc([25, 16, 39, 34], 180, 360, fill=(255, 255, 255), width=4)  # lock shackle
    return image


def run() -> None:  # pragma: no cover - needs a desktop session
    import pystray

    def open_log(icon, item):
        if paths.LOG_FILE.exists():
            os.startfile(paths.LOG_FILE)  # noqa: S606 - opens the log in the default viewer

    def menu_items():
        status, state = current_status()
        items = [pystray.MenuItem(line, None, enabled=False) for line in describe(status, state)]
        items += [
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Reconnect", lambda icon, item: system.request("reconnect")),
            pystray.MenuItem("Resume", lambda icon, item: system.request("resume"))
            if status == "paused"
            else pystray.MenuItem("Pause", lambda icon, item: system.request("pause")),
            pystray.MenuItem("Open log", open_log),
            pystray.MenuItem("Quit tray icon", lambda icon, item: icon.stop()),
        ]
        return items

    icon = pystray.Icon(paths.APP_NAME, _icon_image(COLORS["off"]), "FortiVPN", pystray.Menu(menu_items))

    def refresh():
        last = None
        while icon.visible or last is None:
            status, state = current_status()
            if status != last:
                icon.icon = _icon_image(COLORS.get(status, COLORS["off"]))
                last = status
            icon.title = " - ".join(describe(status, state))[:120]
            icon.update_menu()
            time.sleep(3)

    def setup(icon):
        icon.visible = True
        threading.Thread(target=refresh, daemon=True).start()

    icon.run(setup)
