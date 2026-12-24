"""Command-line interface: ``fortivpn-autoconnect <command>``."""

from __future__ import annotations

import argparse
import fcntl
import logging
import signal
import subprocess
import sys
import time
from pathlib import Path

from . import __version__, config, keychain, menubar, paths, privileges, service, system
from .loop import Supervisor
from .otp import MessagesSource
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
    _lock_handle = open(paths.LOCK_FILE, "w")  # noqa: SIM115 - held for the life of the process
    try:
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
    )
    subprocess.run(
        [system.OPEN, "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles"], check=False
    )
    if for_service:
        subprocess.run([system.OPEN, "-R", str(target)], check=False)


def _messages_source(cfg: config.Config) -> MessagesSource:
    return MessagesSource(cfg.otp_marker, cfg.otp_min_digits, cfg.otp_max_digits)


def _binary(cfg: config.Config) -> str:
    try:
        return system.find_openfortivpn(cfg.openfortivpn_path)
    except system.ToolError as exc:
        raise UserError(str(exc)) from None


def _warn_binary(binary: str) -> None:
    writable = privileges.audit_binary(binary)
    if writable:
        print(
            "\nSecurity note: these locations on the path to openfortivpn are writable without root:\n"
            + "".join(f"  - {p}\n" for p in writable[:5])
            + "Malware already running as your user could replace openfortivpn and abuse the sudo rule.\n"
            "See SECURITY.md ('Residual risks') for hardening options.\n"
        )


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------
def cmd_setup(args, cfg: config.Config) -> int:
    binary = _binary(cfg)
    print(f"Configuration: {cfg.source}")
    print(f"openfortivpn:  {binary}")

    if args.reset_password or not keychain.has_password(cfg):
        keychain.store_password_interactively(cfg)
    else:
        print("Keychain:      password found (use --reset-password to change it)")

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

    stored = service.install_config(cfg)
    print(f"Config copy:   {stored} (used by the background service, mode 600)")

    if _messages_source(cfg).available():
        print("Messages:      readable from this terminal")
    else:
        print("Messages:      NOT readable from this terminal")
        _full_disk_access_help(for_service=False)
    print("\nSetup complete. Try it: fortivpn-autoconnect connect")
    return 0


def _preflight(cfg: config.Config) -> None:
    binary = _binary(cfg)
    if not keychain.has_password(cfg):
        raise UserError("No VPN password in the Keychain. Run: fortivpn-autoconnect setup")
    if not privileges.rule_active(cfg, binary):
        raise UserError("sudo rule missing or outdated (it must match your .env). Run: fortivpn-autoconnect setup")


def _supervise(args, cfg: config.Config, service_mode: bool) -> int:
    _preflight(cfg)
    _acquire_lock()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # launchd stop -> clean disconnect
    otp = _messages_source(cfg)
    if not otp.available():
        if not service_mode:
            _full_disk_access_help(for_service=False)
            raise UserError("Cannot read SMS codes without Full Disk Access.")
        # Do not attempt logins (each one triggers an SMS) until the permission is granted.
        log.error("The Messages database is not readable; grant Full Disk Access to %s", _python_app())
        system.notify("Full Disk Access required to read SMS codes")
        while not otp.available():
            system.write_state("error", last_error="Full Disk Access required to read SMS codes")
            time.sleep(60)
        log.info("Messages database is now readable.")
    follow = getattr(args, "follow_docker", None) or cfg.docker_compose_project
    if follow:
        log.info("Following Docker Compose project '%s'.", follow)
    supervisor = Supervisor(
        cfg,
        keychain.get_password(cfg),
        otp,
        verbose=args.verbose and not service_mode,
        follow_project=follow,
        once=getattr(args, "once", False),
        service=service_mode,
    )
    return supervisor.run()


def cmd_connect(args, cfg: config.Config) -> int:
    return _supervise(args, cfg, service_mode=False)


def cmd_run(args, cfg: config.Config) -> int:
    return _supervise(args, cfg, service_mode=args.service)


def cmd_install(args, cfg: config.Config) -> int:
    _preflight(cfg)
    paths.MESSAGES_OK_MARKER.unlink(missing_ok=True)  # must be re-confirmed by the agent itself
    service.install(cfg)
    print("Background service installed and started.")
    if cfg.docker_compose_project:
        print(f"  It connects while Compose project '{cfg.docker_compose_project}' is running.")
    else:
        print("  It keeps the VPN connected at all times.")
    print(f"  Log: {paths.LOG_FILE}")
    time.sleep(4)  # give the agent a moment to probe the Messages database
    if paths.MESSAGES_OK_MARKER.exists():
        print("  Messages access: OK")
    else:
        _full_disk_access_help(for_service=True)
    return 0


def cmd_uninstall(args, cfg: config.Config | None) -> int:
    service.uninstall()
    menubar.uninstall()
    print("Background service and menu bar item removed.")
    if args.purge:
        privileges.remove_rule()
        if cfg:
            keychain.delete_password(cfg)
        for path in (paths.CONFIG_FILE, paths.STATE_FILE, paths.MESSAGES_OK_MARKER):
            path.unlink(missing_ok=True)
        print("Purged: sudo rule, Keychain item, stored configuration and state.")
    return 0


def cmd_restart(args, cfg) -> int:
    service.restart()
    print("Service restarted; it will reconnect now.")
    return 0


def cmd_status(args, cfg: config.Config | None) -> int:
    state = system.read_state()
    ip = system.tunnel_ip()
    print(f"Service:          {'running' if service.is_loaded() else 'not running'}")
    print(f"State:            {state.get('state', 'unknown')}")
    print(f"Tunnel:           {'up (' + ip + ')' if ip else 'down'}")
    print(f"Messages access:  {'OK' if paths.MESSAGES_OK_MARKER.exists() else 'not confirmed'}")
    if cfg:
        print(f"Gateway:          {cfg.gateway}")
        if cfg.docker_compose_project:
            from .loop import compose_project_running

            running = compose_project_running(cfg.docker_compose_project)
            print(f"Compose project:  {cfg.docker_compose_project} ({'running' if running else 'not running'})")
        try:
            binary = system.find_openfortivpn(cfg.openfortivpn_path)
            print(f"sudo rule:        {'OK' if privileges.rule_active(cfg, binary) else 'missing/outdated'}")
        except system.ToolError as exc:
            print(f"openfortivpn:     {exc}")
    if state.get("last_error"):
        print(f"Last error:       {state['last_error']}")
    tail = service.tail_log()
    if tail:
        print("\nRecent log:\n" + tail, end="")
    return 0


def cmd_menubar(args, cfg) -> int:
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


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fortivpn-autoconnect",
        description="Hands-free FortiGate SSL-VPN on macOS: openfortivpn + Keychain + SMS codes from Messages.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--config", metavar="PATH", help="path to the .env file")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging and openfortivpn output")
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")

    p = sub.add_parser("setup", help="store the password, install the sudo rule, check permissions")
    p.add_argument("--reset-password", action="store_true", help="replace the password stored in the Keychain")
    p.set_defaults(func=cmd_setup)

    p = sub.add_parser("connect", help="connect in the foreground and reconnect on drops (Ctrl+C to stop)")
    p.add_argument("--once", action="store_true", help="exit when the tunnel closes instead of reconnecting")
    p.add_argument("--follow-docker", metavar="PROJECT", help="stay connected only while this Compose project runs")
    p.set_defaults(func=cmd_connect)

    p = sub.add_parser("install", help="install and start the background service (launchd)")
    p.set_defaults(func=cmd_install)

    p = sub.add_parser("uninstall", help="remove the background service and menu bar item")
    p.add_argument("--purge", action="store_true", help="also remove the sudo rule, Keychain item and stored config")
    p.set_defaults(func=cmd_uninstall, config_optional=True)

    p = sub.add_parser("restart", help="restart the background service (forces a reconnect)")
    p.set_defaults(func=cmd_restart, config_optional=True)

    p = sub.add_parser("status", help="show service, tunnel and permission status")
    p.set_defaults(func=cmd_status, config_optional=True)

    p = sub.add_parser("menubar", help="add or remove the menu bar status item (SwiftBar)")
    p.add_argument("action", choices=["install", "uninstall"])
    p.set_defaults(func=cmd_menubar, config_optional=True)

    p = sub.add_parser("run")  # used by the launchd agent
    p.add_argument("--service", action="store_true")
    p.set_defaults(func=cmd_run)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    service_mode = getattr(args, "service", False)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S" if service_mode else "%H:%M:%S",
    )
    if sys.platform != "darwin":
        print("fortivpn-autoconnect supports macOS only.", file=sys.stderr)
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
        keychain.KeychainError,
        service.ServiceError,
        system.ToolError,
        RuntimeError,
    ) as exc:
        log.error("%s", exc)
        if service_mode:
            system.notify(str(exc).splitlines()[0])
            time.sleep(300)  # launchd restarts the agent on exit; avoid a tight error/notification loop
        return 2
    except KeyboardInterrupt:
        return 130
