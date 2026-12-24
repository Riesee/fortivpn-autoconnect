"""Command-line interface: ``fortivpn-autoconnect <command>``."""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import signal
import subprocess
import sys
import time
from pathlib import Path

from . import __version__, config, credentials, paths, system
from .loop import Supervisor
from .tunnel import FatalError

log = logging.getLogger("fortivpn_autoconnect")

_lock_handle = None


class UserError(RuntimeError):
    """An error with a message meant for the user; printed without a traceback."""


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _acquire_lock() -> None:
    global _lock_handle
    paths.ensure_private_dir(paths.STATE_DIR)
    _lock_handle = open(paths.LOCK_FILE, "a+")  # noqa: SIM115 - held for the life of the process
    try:
        if paths.IS_WINDOWS:
            import msvcrt

            _lock_handle.seek(0)
            msvcrt.locking(_lock_handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(_lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise UserError(
            "Another instance is already running (background service or a terminal). "
            "Check with: fortivpn-autoconnect status"
        ) from None


def _python_app() -> Path:
    """The binary macOS attributes Full Disk Access to for this Python (python.org builds use Python.app)."""
    exe = Path(sys.executable).resolve()
    app = exe.parent.parent / "Resources" / "Python.app"
    return app if app.exists() else exe


def _full_disk_access_help(for_service: bool) -> None:
    target = _python_app() if for_service else Path("your terminal app (e.g. Terminal or iTerm)")
    print(
        "\nReading SMS codes requires Full Disk Access (the Messages database is protected by macOS):\n"
        "  1. System Settings > Privacy & Security > Full Disk Access (opening it now)\n"
        "  2. Click '+', press Cmd+Shift+G and add:\n"
        f"       {target}\n"
        "  3. Make sure its switch is on, then run this command again.\n"
        "Alternatively set OTP_SOURCE=relay to receive codes from your phone (see README).\n"
    )
    subprocess.run(
        [system.OPEN, "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles"], check=False
    )
    if for_service:
        subprocess.run([system.OPEN, "-R", str(target)], check=False)


def _otp_source(cfg: config.Config):
    if cfg.otp_source == "relay":
        from .relay import RelaySource

        return RelaySource(cfg)
    from .otp import MessagesSource

    return MessagesSource(cfg.otp_marker, cfg.otp_min_digits, cfg.otp_max_digits)


def _vpn_binary(cfg: config.Config) -> str:
    try:
        if paths.IS_WINDOWS:
            return system.find_openconnect(cfg.openconnect_path)
        return system.find_openfortivpn(cfg.openfortivpn_path)
    except system.ToolError as exc:
        raise UserError(str(exc)) from None


def _warn_binary(binary: str) -> None:
    from . import privileges

    writable = privileges.audit_binary(binary)
    if writable:
        print(
            "\nSecurity note: these locations on the path to openfortivpn are writable without root:\n"
            + "".join(f"  - {p}\n" for p in writable[:5])
            + "Malware already running as your user could replace openfortivpn and abuse the sudo rule.\n"
            "See SECURITY.md ('Residual risks') for hardening options.\n"
        )


def _service():
    if paths.IS_WINDOWS:
        from . import winservice

        return winservice
    if paths.IS_LINUX:
        from . import linuxservice

        return linuxservice
    from . import service

    return service


def _service_running() -> bool:
    svc = _service()
    return svc.is_loaded() if paths.IS_MACOS else svc.is_running()


def _store_name() -> str:
    if paths.IS_WINDOWS:
        return "Credential Manager"
    return "Keychain" if paths.IS_MACOS else "Keyring"


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------
def cmd_setup(args, cfg: config.Config) -> int:
    binary = _vpn_binary(cfg)
    print(f"Configuration: {cfg.source}")
    print(f"VPN client:    {binary}")

    store = _store_name()
    if args.reset_password or not credentials.has_password(cfg):
        credentials.store_password_interactively(cfg)
    else:
        print(f"{store + ':':<15}password found (use --reset-password to change it)")

    if not paths.IS_WINDOWS:
        from . import privileges

        if privileges.rule_active(cfg, binary):
            print("sudo rule:     OK")
        else:
            privileges.install_rule(cfg, binary)
            if not privileges.rule_active(cfg, binary):
                raise UserError(
                    "The sudo rule was installed but is not effective. Check /etc/sudoers includes "
                    "#includedir /private/etc/sudoers.d"
                )
            print("sudo rule:     installed")
        _warn_binary(binary)

    from .service import install_config

    stored = install_config(cfg)
    print(f"Config copy:   {stored} (used by the background service)")

    source = _otp_source(cfg)
    if cfg.otp_source == "relay":
        print(f"SMS codes:     phone relay ({'reachable' if source.available() else 'NOT reachable'})")
        print("               Set up your phone with: fortivpn-autoconnect relay setup")
    elif source.available():
        print("SMS codes:     Messages database readable from this terminal")
    else:
        print("SMS codes:     Messages database NOT readable from this terminal")
        _full_disk_access_help(for_service=False)
    next_step = "an elevated terminal" if paths.IS_WINDOWS else "a terminal"
    print(f"\nSetup complete. Try it from {next_step}: fortivpn-autoconnect connect")
    return 0


def _preflight(cfg: config.Config) -> None:
    binary = _vpn_binary(cfg)
    if not credentials.has_password(cfg):
        raise UserError("No VPN password stored. Run: fortivpn-autoconnect setup")
    if not paths.IS_WINDOWS:
        from . import privileges

        if not privileges.rule_active(cfg, binary):
            raise UserError("sudo rule missing or outdated (it must match your .env). Run: fortivpn-autoconnect setup")


def _supervise(args, cfg: config.Config, service_mode: bool) -> int:
    _preflight(cfg)
    _acquire_lock()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # service stop -> clean disconnect
    otp = _otp_source(cfg)
    if not otp.available():
        if not service_mode:
            if cfg.otp_source == "messages":
                _full_disk_access_help(for_service=False)
                raise UserError("Cannot read SMS codes without Full Disk Access.")
            raise UserError("The relay server is not reachable; check RELAY_URL / RELAY_TOKEN and your network.")
        # Do not attempt logins (each one triggers an SMS) until codes can be read.
        reason = (
            "Full Disk Access required to read SMS codes"
            if cfg.otp_source == "messages"
            else "relay server not reachable"
        )
        log.error("%s", reason)
        system.notify(reason)
        while not otp.available():
            system.write_state("error", last_error=reason)
            time.sleep(60)
        log.info("SMS code source is available again.")
    follow = getattr(args, "follow_docker", None) or cfg.docker_compose_project
    if follow:
        log.info("Following Docker Compose project '%s'.", follow)
    supervisor = Supervisor(
        cfg,
        credentials.get_password(cfg),
        otp,
        verbose=args.verbose and not service_mode,
        follow_project=follow,
        once=getattr(args, "once", False),
        service=service_mode,
    )
    return supervisor.run()


def cmd_connect(args, cfg: config.Config) -> int:
    if paths.IS_WINDOWS and not system.is_admin():
        raise UserError("On Windows, `connect` must run in an elevated terminal (Run as administrator).")
    return _supervise(args, cfg, service_mode=False)


def cmd_run(args, cfg: config.Config) -> int:
    return _supervise(args, cfg, service_mode=args.service)


def cmd_install(args, cfg: config.Config) -> int:
    _preflight(cfg)
    if paths.IS_WINDOWS:
        from . import winservice

        winservice.install(cfg)
        print("Background task installed and started (it starts automatically at every logon).")
    elif paths.IS_LINUX:
        from . import linuxservice

        linuxservice.install(cfg)
        print("systemd user service installed and started (it starts automatically when you log in).")
    else:
        from . import service

        paths.MESSAGES_OK_MARKER.unlink(missing_ok=True)  # must be re-confirmed by the agent itself
        service.install(cfg)
        print("Background service installed and started.")
    if cfg.docker_compose_project:
        print(f"  It connects while Compose project '{cfg.docker_compose_project}' is running.")
    else:
        print("  It keeps the VPN connected at all times.")
    print(f"  Log: {paths.LOG_FILE}")
    if paths.IS_MACOS and cfg.otp_source == "messages":
        time.sleep(4)  # give the agent a moment to probe the Messages database
        if paths.MESSAGES_OK_MARKER.exists():
            print("  Messages access: OK")
        else:
            _full_disk_access_help(for_service=True)
    return 0


def cmd_uninstall(args, cfg: config.Config | None) -> int:
    from . import menubar

    _service().uninstall()
    if paths.IS_WINDOWS:
        from . import winservice

        winservice.uninstall_tray()
    elif paths.IS_MACOS:
        menubar.uninstall()
    print("Background service and status icon removed.")
    if args.purge:
        if not paths.IS_WINDOWS:
            from . import privileges

            privileges.remove_rule()
        if cfg:
            credentials.delete_password(cfg)
        for path in (paths.CONFIG_FILE, paths.STATE_FILE, paths.MESSAGES_OK_MARKER, paths.CONTROL_FILE):
            path.unlink(missing_ok=True)
        print("Purged: stored password, stored configuration and state" + ("" if paths.IS_WINDOWS else ", sudo rule"))
    return 0


def cmd_restart(args, cfg) -> int:
    _service().restart()
    print("Reconnecting now.")
    return 0


def cmd_status(args, cfg: config.Config | None) -> int:
    from .tray import current_status

    status, state = current_status()
    ip = state.get("ip", "") if status == "connected" else system.tunnel_ip()
    print(f"Service:          {'running' if _service_running() else 'not running'}")
    print(f"State:            {status}")
    print(f"Tunnel:           {'up (' + ip + ')' if status == 'connected' or ip else 'down'}")
    if cfg:
        print(f"Gateway:          {cfg.gateway}")
        print(f"SMS code source:  {cfg.otp_source}")
        if cfg.otp_source == "messages":
            print(f"Messages access:  {'OK' if paths.MESSAGES_OK_MARKER.exists() else 'not confirmed'}")
        if cfg.docker_compose_project:
            from .loop import compose_project_running

            running = compose_project_running(cfg.docker_compose_project)
            print(f"Compose project:  {cfg.docker_compose_project} ({'running' if running else 'not running'})")
        if not paths.IS_WINDOWS:
            from . import privileges

            try:
                binary = system.find_openfortivpn(cfg.openfortivpn_path)
                print(f"sudo rule:        {'OK' if privileges.rule_active(cfg, binary) else 'missing/outdated'}")
            except system.ToolError as exc:
                print(f"openfortivpn:     {exc}")
    if state.get("last_error"):
        print(f"Last error:       {state['last_error']}")
    from .service import tail_log

    tail = tail_log()
    if tail:
        print("\nRecent log:\n" + tail, end="")
    return 0


def cmd_menubar(args, cfg) -> int:
    if paths.IS_LINUX:
        print(
            "A status icon is not available on Linux; desktop notifications (notify-send) report connection "
            "changes, and `fortivpn-autoconnect status` shows the details."
        )
        return 0
    if paths.IS_WINDOWS:
        from . import winservice

        if args.action == "install":
            winservice.install_tray()
            print("Tray icon installed and started (it starts automatically at logon).")
        else:
            winservice.uninstall_tray()
            print("Tray icon removed from autostart (quit it from its menu).")
        return 0
    from . import menubar

    if args.action == "install":
        menubar.install()
        print(
            "Menu bar item installed (look for the 'VPN' shield). "
            "To start SwiftBar at login: SwiftBar menu > Preferences > Launch at Login."
        )
    else:
        menubar.uninstall()
        print("Menu bar item removed.")
    return 0


def cmd_tray_run(args, cfg) -> int:  # pragma: no cover - needs a desktop session
    from . import tray

    tray.run()
    return 0


PHONE_GUIDE = """
Phone setup - forward the OTP SMS to this topic (keep the URL secret, it works like a password):

  URL:    {url}
  Method: POST    Body: the SMS text    {auth}

iPhone (iOS 17+), Shortcuts app:
  Automation > + > Message > "Message Contains": {marker}  > Run Immediately > Next
  > New Blank Automation > add "Get Contents of URL":
      URL = the URL above, Method = POST, Request Body = File, File = Shortcut Input{ios_auth}

Android, "SMS to URL Forwarder" (open source, F-Droid / Google Play):
  Add rule > Sender: the OTP sender name (avoid *, which forwards every SMS)
  > URL = the URL above{android_auth} > Save

Then verify with:  fortivpn-autoconnect relay listen
"""


def cmd_relay(args, cfg: config.Config | None) -> int:
    from .relay import RelaySource, new_topic

    if args.action == "setup":
        if cfg and cfg.relay_topic and not args.new_topic:
            topic, url = cfg.relay_topic, cfg.relay_topic_url
            print("Using the RELAY_TOPIC from your configuration (use --new-topic to rotate it).")
        else:
            topic = new_topic()
            base = cfg.relay_url if cfg else config.DEFAULT_RELAY_URL
            url = f"{base.rstrip('/')}/{topic}"
            print("Add these lines to your .env, then run `fortivpn-autoconnect setup` again:\n")
            print("  OTP_SOURCE=relay")
            print(f"  RELAY_TOPIC={topic}")
        token = bool(cfg and cfg.relay_token)
        print(
            PHONE_GUIDE.format(
                url=url,
                marker=cfg.otp_marker if cfg else "<your OTP_MARKER>",
                auth="Header: Authorization: Bearer <RELAY_TOKEN>" if token else "",
                ios_auth=", Headers: Authorization = Bearer <RELAY_TOKEN>" if token else "",
                android_auth=', Headers: {"Authorization": "Bearer <RELAY_TOKEN>"}' if token else "",
            )
        )
        return 0

    if not cfg or not cfg.relay_topic:
        raise UserError("No RELAY_TOPIC configured. Run: fortivpn-autoconnect relay setup")
    source = RelaySource(cfg)
    source.prepare()
    print(
        f"Listening for {args.seconds}s - send yourself a test SMS containing '{cfg.otp_marker} 123456' "
        "or trigger a VPN login. Digits are masked."
    )
    code = source.wait(args.seconds)
    print("Received a code - the phone forwarding works." if code else "Nothing received.")
    return 0 if code else 1


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fortivpn-autoconnect",
        description="Hands-free FortiGate SSL-VPN with automatic SMS one-time passwords (macOS, Windows, Linux).",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--config", metavar="PATH", help="path to the .env file")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging and VPN client output")
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")

    p = sub.add_parser("setup", help="store the password, prepare privileges, check the SMS code source")
    p.add_argument("--reset-password", action="store_true", help="replace the stored password")
    p.set_defaults(func=cmd_setup)

    p = sub.add_parser("connect", help="connect in the foreground and reconnect on drops (Ctrl+C to stop)")
    p.add_argument("--once", action="store_true", help="exit when the tunnel closes instead of reconnecting")
    p.add_argument("--follow-docker", metavar="PROJECT", help="stay connected only while this Compose project runs")
    p.set_defaults(func=cmd_connect)

    p = sub.add_parser("install", help="install and start the background service")
    p.set_defaults(func=cmd_install)

    p = sub.add_parser("uninstall", help="remove the background service and status icon")
    p.add_argument("--purge", action="store_true", help="also remove the stored password, privileges and config")
    p.set_defaults(func=cmd_uninstall, config_optional=True)

    p = sub.add_parser("restart", help="reconnect now (restarts the background service)")
    p.set_defaults(func=cmd_restart, config_optional=True)

    p = sub.add_parser("status", help="show service, tunnel and permission status")
    p.set_defaults(func=cmd_status, config_optional=True)

    p = sub.add_parser("menubar", help="add or remove the status icon (macOS menu bar / Windows tray)")
    p.add_argument("action", choices=["install", "uninstall"])
    p.set_defaults(func=cmd_menubar, config_optional=True)

    p = sub.add_parser("relay", help="phone relay for SMS codes: print phone setup, or listen to test it")
    p.add_argument("action", choices=["setup", "listen"])
    p.add_argument("--new-topic", action="store_true", help="generate a new secret topic (setup)")
    p.add_argument("--seconds", type=int, default=120, help="how long to listen (listen)")
    p.set_defaults(func=cmd_relay, config_optional=True)

    p = sub.add_parser("run")  # used by the background service
    p.add_argument("--service", action="store_true")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("tray-run")  # used by the Windows tray autostart entry
    p.set_defaults(func=cmd_tray_run, config_optional=True)
    return parser


def _configure_logging(verbose: bool, service_mode: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    fmt = "%(asctime)s %(levelname)s %(message)s"
    datefmt = "%Y-%m-%d %H:%M:%S" if service_mode else "%H:%M:%S"
    if service_mode and not paths.IS_MACOS:
        # pythonw (Windows) has no console and systemd would only keep it in the journal;
        # launchd on macOS redirects stdout to the log file instead.
        paths.LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            paths.LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter(fmt, datefmt))
        logging.basicConfig(level=level, handlers=[handler])
    else:
        logging.basicConfig(level=level, format=fmt, datefmt=datefmt)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    service_mode = getattr(args, "service", False)
    _configure_logging(args.verbose, service_mode)
    if not (paths.IS_MACOS or paths.IS_WINDOWS or paths.IS_LINUX):
        print("fortivpn-autoconnect supports macOS, Windows and Linux only.", file=sys.stderr)
        return 2
    try:
        try:
            cfg = config.load(args.config)
        except config.ConfigError:
            if not getattr(args, "config_optional", False):
                raise
            cfg = None
        return args.func(args, cfg)
    except (
        config.ConfigError,
        UserError,
        FatalError,
        credentials.CredentialError,
        system.ToolError,
        RuntimeError,
    ) as exc:
        log.error("%s", exc)
        if service_mode:
            system.notify(str(exc).splitlines()[0])
            time.sleep(300)  # the service manager restarts us on exit; avoid a tight error/notification loop
        return 2
    except KeyboardInterrupt:
        return 130
