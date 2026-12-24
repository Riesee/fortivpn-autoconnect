<div align="center">

# fortivpn-autoconnect

**Hands-free FortiGate SSL-VPN on macOS — including the SMS one-time password.**

[![CI](https://github.com/Riesee/fortivpn-autoconnect/actions/workflows/ci.yml/badge.svg)](https://github.com/Riesee/fortivpn-autoconnect/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.9%2B-blue)
![Platform](https://img.shields.io/badge/platform-macOS-lightgrey)

</div>

If your company VPN is a FortiGate SSL-VPN with SMS two-factor authentication, connecting usually means:
open FortiClient, type your password, wait for the SMS, unlock your phone, type the code — again after every
sleep, network change or dropped connection.

`fortivpn-autoconnect` does all of that for you. It drives
[openfortivpn](https://github.com/adrienverge/openfortivpn) (an open-source FortiGate client), takes the
password from the macOS Keychain, reads the SMS code from the Messages app as soon as it arrives on your Mac,
and keeps the tunnel up in the background.

## Features

- **Zero-touch login** — password from the Keychain, SMS code read from Messages (via iPhone *Text Message
  Forwarding*), typed into openfortivpn's prompts. Nothing to click, nothing to copy.
- **Stays connected** — reconnects automatically after drops, sleep or network changes, with exponential
  back-off so a failing server is not flooded with SMS requests.
- **Background service** — runs as a per-user `launchd` agent and starts at login.
- **Follow a Docker Compose project** *(optional)* — connect only while a given Compose project has running
  containers, disconnect when it stops. Ideal when only your local dev stack needs the corporate network.
- **Menu bar status** *(optional)* — a shield icon shows *connected / connecting / waiting for SMS / error*,
  with *Reconnect*, *Stop/Start* and *Open log* actions (via [SwiftBar](https://github.com/swiftbar/SwiftBar)).
- **Security-first** — no secrets in files or on command lines, a sudo rule pinned to one exact command line,
  strict validation of every configuration value. See [Security](#security).

## How it works

```
┌──────────────┐  password   ┌──────────────────┐  sudo (one pinned command)  ┌──────────────┐
│ macOS        │────────────►│                  │────────────────────────────►│ openfortivpn │──► FortiGate
│ Keychain     │             │ fortivpn-        │◄──── prompts via a pty ─────│  (as root)   │
└──────────────┘             │ autoconnect      │                             └──────────────┘
┌──────────────┐  SMS code   │ (launchd agent)  │── state.json ──► menu bar (SwiftBar)
│ Messages     │────────────►│                  │
│ (chat.db, ro)│             └──────────────────┘◄── docker ps (optional Compose project)
└──────────────┘
```

1. The VPN password is read from your login Keychain.
2. openfortivpn is started through `sudo` using a rule that allows **only** this tool's exact command line.
3. When the gateway asks for the one-time password, the tool watches the Messages database (read-only) for a
   **new** message containing your configured marker (e.g. `ACME OTP`) and extracts the code.
4. The code is typed into openfortivpn's prompt; once the tunnel is up the tool supervises it and reconnects
   on failure.

## Requirements

- macOS 12 or later
- Python 3.9+ (`python3 --version`)
- [Homebrew](https://brew.sh) and `openfortivpn` (`brew install openfortivpn`)
- An iPhone receiving the OTP SMS, with **Text Message Forwarding** to this Mac enabled
  (iPhone: *Settings › Apps › Messages › Text Message Forwarding*)
- A FortiGate SSL-VPN that uses username + password + SMS (or no) one-time password.
  SAML/SSO-only gateways are not supported by openfortivpn's password flow.

## Installation

```bash
git clone https://github.com/Riesee/fortivpn-autoconnect.git
cd fortivpn-autoconnect
python3 -m pip install --user .
```

> If `fortivpn-autoconnect` is not found afterwards, add Python's user `bin` directory to your `PATH`, or run
> the tool as `python3 -m fortivpn_autoconnect`.

## Configuration

```bash
cp .env.example .env
chmod 600 .env
open -e .env        # or any editor
```

| Variable | Required | Description |
|---|:---:|---|
| `VPN_HOST` | ✓ | Gateway hostname or IPv4 address, without scheme or port (`vpn.example.com`) |
| `VPN_PORT` | | Gateway port (default `443`) |
| `VPN_USERNAME` | ✓ | Your VPN username |
| `VPN_TRUSTED_CERT` | | SHA-256 digest of the gateway certificate, only if it is not signed by a public CA. The tool prints the value on first connect — **verify it with your IT team before trusting it.** |
| `OTP_MARKER` | ✓ | Text that appears in every OTP SMS before the code, e.g. `ACME OTP`. Only messages containing it are considered. |
| `OTP_MIN_DIGITS` / `OTP_MAX_DIGITS` | | Code length range (default `4`–`8`) |
| `OTP_TIMEOUT` | | Seconds to wait for the SMS (default `90`) |
| `DOCKER_COMPOSE_PROJECT` | | If set, the background service connects only while this Compose project has running containers |
| `KEYCHAIN_SERVICE` | | Keychain item name (default `fortivpn-autoconnect`) |
| `OPENFORTIVPN_PATH` | | Absolute path to openfortivpn if it is not in the standard Homebrew location |

The **password is never stored in `.env`**. It goes into your login Keychain during setup.

The configuration file is looked up in this order: `--config PATH`, `$FORTIVPN_AUTOCONNECT_ENV`, `./.env`,
`~/.config/fortivpn-autoconnect/.env`. `setup` copies your `.env` to the last location (mode `600`), which is
what the background service uses — re-run `setup` after editing `.env`.

## Usage

### 1. One-time setup

```bash
fortivpn-autoconnect setup
```

This stores the password in the Keychain, installs the pinned sudo rule (asks for your macOS password once),
and checks that the Messages database is readable.

**Full Disk Access.** macOS protects the Messages database. Grant *Full Disk Access* to:

- your terminal app, to use `connect` in a terminal, and
- the Python interpreter (`…/Python.framework/Versions/3.x/Resources/Python.app` for python.org builds), for
  the background service. `install` opens the right settings pane and reveals the file in Finder.

*System Settings › Privacy & Security › Full Disk Access › `+` › `⌘⇧G` › paste the path › Open.*

### 2. Connect in a terminal

```bash
fortivpn-autoconnect connect          # Ctrl+C disconnects cleanly
fortivpn-autoconnect connect --once   # do not reconnect when the tunnel drops
```

### 3. Run in the background

```bash
fortivpn-autoconnect install    # start now and at every login
fortivpn-autoconnect status     # service, tunnel, permissions, recent log
fortivpn-autoconnect restart    # force a reconnect
```

### 4. Menu bar item (optional)

```bash
fortivpn-autoconnect menubar install
```

Installs SwiftBar with Homebrew if needed and adds a shield icon. If you already use SwiftBar, the plugin is
placed in your existing plugin folder. Enable *Launch at Login* in SwiftBar's preferences.

| Icon | Meaning |
|---|---|
| `lock.shield.fill` | Connected (menu shows IP and uptime) |
| `arrow.triangle.2.circlepath` | Connecting |
| `message.badge` | Waiting for the SMS code |
| `exclamationmark.shield` | Failed, will retry (menu shows the last error) |
| `shield` | Idle — the followed Compose project is not running |
| `shield.slash` | Service not running |

### Commands

| Command | Description |
|---|---|
| `setup [--reset-password]` | Store the password, install the sudo rule, copy the config, check permissions |
| `connect [--once] [--follow-docker PROJECT]` | Connect in the foreground |
| `install` | Install and start the background service |
| `status` | Show service, tunnel and permission status and the recent log |
| `restart` | Restart the service (reconnects with a new SMS) |
| `menubar install\|uninstall` | Add or remove the menu bar item |
| `uninstall [--purge]` | Remove the service and menu bar item; `--purge` also removes the sudo rule, Keychain item and stored config |

Global options: `--config PATH`, `-v/--verbose`, `--version`.

## Troubleshooting

| Symptom | What to check |
|---|---|
| *"No SMS code within 90 seconds"* | Does the SMS appear in **Messages on the Mac**? If not, enable Text Message Forwarding. If it does, check that `OTP_MARKER` matches the SMS text exactly (case-sensitive). The log contains a *Diagnostics* line with the message shape (digits masked). |
| *"Messages database not readable"* | Grant Full Disk Access (see above), then `fortivpn-autoconnect restart`. |
| *"sudo rule missing or outdated"* | Run `fortivpn-autoconnect setup`. The rule must match your `.env`, so re-run setup after changing host, port, username or certificate. |
| *"gateway certificate is not trusted"* | Verify the printed digest with your IT team, set `VPN_TRUSTED_CERT`, re-run `setup`. |
| *"Authentication failed"* | Wrong password (`setup --reset-password`) or a wrong/expired code. The service pauses 15 minutes after this to avoid locking your account. |
| Internal hostnames do not resolve | openfortivpn applies the DNS servers pushed by the gateway; check `scutil --dns`. |

Logs: `~/Library/Logs/fortivpn-autoconnect.log` (`fortivpn-autoconnect status` shows the tail).

## Security

This tool handles credentials and runs a privileged process, so it is designed conservatively:

- **No secrets on disk or in argv.** The password stays in the Keychain and is typed into openfortivpn's
  prompt through a pseudo-terminal — it never appears in `ps`, the environment, config files or logs.
- **Least-privilege sudo.** The sudoers rule allows exactly one command line
  (`openfortivpn -c /dev/null <host>:<port> -u <user> [--trusted-cert …]`), so it cannot be abused to load
  pppd plugins, alternative config files or log files as root. `-c /dev/null` ignores openfortivpn's default
  config file. The rule is validated with `visudo` and installed root-owned with mode `0440` without
  time-of-check/time-of-use races.
- **Strict input validation.** Every value that reaches a command line or the sudoers rule is checked against
  an allow-list pattern; the `.env` parser does no interpolation or command substitution.
- **No shell, absolute paths.** All external commands are executed as argument lists via absolute paths
  (`/usr/bin/sudo`, `/usr/bin/security`, …), so a writable directory in `PATH` cannot shadow them.
- **Messages are read-only and minimal.** Only messages that arrive after a login attempt starts and contain
  your marker are considered; logged message text has every digit masked.
- **Private files.** Config, state and log files are created with mode `600` in `700` directories.

Please read **[SECURITY.md](SECURITY.md)** for the threat model and the residual risks (notably the
Homebrew installation prefix being user-writable), and for how to report a vulnerability.

## Uninstall

```bash
fortivpn-autoconnect uninstall --purge
python3 -m pip uninstall fortivpn-autoconnect
```

## Contributing

Issues and pull requests are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)

## Disclaimer

This project is not affiliated with or endorsed by Fortinet. FortiGate and FortiClient are trademarks of
Fortinet, Inc. Use it only with VPNs you are authorized to access and in line with your organization's
security policy — automating a second factor changes who can complete a login (anyone with access to your
unlocked Mac), which some policies do not allow.
