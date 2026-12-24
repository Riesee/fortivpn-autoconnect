<div align="center">

# fortivpn-autoconnect

**Hands-free FortiGate SSL-VPN on macOS and Windows — including the SMS one-time password.**

[![CI](https://github.com/Riesee/fortivpn-autoconnect/actions/workflows/ci.yml/badge.svg)](https://github.com/Riesee/fortivpn-autoconnect/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.9%2B-blue)
![Platforms](https://img.shields.io/badge/platform-macOS%20%7C%20Windows-lightgrey)

</div>

If your company VPN is a FortiGate SSL-VPN with SMS two-factor authentication, connecting usually means:
open FortiClient, type your password, wait for the SMS, unlock your phone, type the code — again after every
sleep, network change or dropped connection.

`fortivpn-autoconnect` does all of that for you. It drives an open-source FortiGate client, takes the password
from the operating system's credential store, receives the SMS code automatically and keeps the tunnel up in
the background.

## Features

- **Zero-touch login** — password from the macOS Keychain / Windows Credential Manager, SMS code received
  automatically, typed into the VPN client's prompts. Nothing to click, nothing to copy.
- **Works with any phone** — on a Mac with an iPhone, codes are read straight from the Messages app. With an
  Android phone, or on Windows, the phone forwards the SMS through a private relay (iOS Shortcuts or an
  Android forwarder app → [ntfy](https://ntfy.sh)).
- **Stays connected** — reconnects after drops, sleep or network changes, with exponential back-off so a
  failing server is not flooded with SMS requests.
- **Background service** — `launchd` agent on macOS, Task Scheduler task on Windows; starts at login.
- **Follow a Docker Compose project** *(optional)* — connect only while a given Compose project has running
  containers, disconnect when it stops.
- **Status icon** *(optional)* — macOS menu bar ([SwiftBar](https://github.com/swiftbar/SwiftBar)) or Windows
  system tray: connected / connecting / waiting for SMS / error, with *Reconnect*, *Pause* and *Open log*.
- **Security-first** — no secrets in files or on command lines, least-privilege elevation, strict validation of
  every configuration value. See [Security](#security).

## How it works

```
 phone ─── SMS ───► Messages app ─────────────┐   (macOS + iPhone)
   │                                          ▼
   └── HTTPS POST ──► ntfy relay ──► fortivpn-autoconnect ── prompts ──► openfortivpn / openconnect ──► FortiGate
   (iOS Shortcuts /                  (background service)
    Android forwarder)                        ▲
                                password from Keychain / Credential Manager
```

| | macOS | Windows |
|---|---|---|
| VPN client | [openfortivpn](https://github.com/adrienverge/openfortivpn) | [OpenConnect](https://www.infradead.org/openconnect/) (`--protocol=fortinet`) |
| Privileges | `sudo` rule pinned to one exact command line | Task Scheduler task with *highest privileges* |
| Password | Keychain | Credential Manager |
| SMS code | Messages app (iPhone) **or** relay (any phone) | relay (iPhone or Android) |
| Background | `launchd` agent | Task Scheduler (at logon) |
| Status icon | SwiftBar menu bar item | system tray icon |

> Both clients speak FortiGate's PPP-based tunnel protocol. Gateways that *only* offer the newer non-PPP
> ("v2") tunnel or SAML-only login are not supported.

## Requirements

- Python 3.9 or later
- **macOS** 12+: [Homebrew](https://brew.sh) and `brew install openfortivpn`
- **Windows** 10/11: an OpenConnect build for Windows (see [Windows setup](#windows))
- A phone that receives the OTP SMS (iPhone or Android)

## Installation

```bash
git clone https://github.com/Riesee/fortivpn-autoconnect.git
cd fortivpn-autoconnect
python3 -m pip install --user .        # Windows: py -m pip install --user .
cp .env.example .env                   # Windows: copy .env.example .env
```

Edit `.env` (see [Configuration](#configuration)). If `fortivpn-autoconnect` is not on your `PATH` afterwards,
run it as `python3 -m fortivpn_autoconnect` (Windows: `py -m fortivpn_autoconnect`).

## Configuration

| Variable | Required | Description |
|---|:---:|---|
| `VPN_HOST` | ✓ | Gateway hostname or IPv4 address, without scheme or port |
| `VPN_PORT` | | Gateway port (default `443`) |
| `VPN_USERNAME` | ✓ | Your VPN username |
| `OTP_MARKER` | ✓ | Text that appears in every OTP SMS before the code, e.g. `ACME OTP`. Only messages containing it are used. |
| `OTP_SOURCE` | | `messages` (macOS + iPhone, default on macOS) or `relay` (any phone, default on Windows) |
| `RELAY_URL` | | ntfy server, `https://` only (default `https://ntfy.sh`) |
| `RELAY_TOPIC` | relay | Secret topic name; generate it with `fortivpn-autoconnect relay setup` |
| `RELAY_TOKEN` | | Access token for self-hosted or access-controlled ntfy servers |
| `VPN_TRUSTED_CERT` | | macOS: SHA-256 digest of a self-signed gateway certificate (printed on first connect) |
| `VPN_SERVERCERT` | | Windows: `pin-sha256:…` of a self-signed gateway certificate (printed on first connect) |
| `OTP_MIN_DIGITS` / `OTP_MAX_DIGITS` | | Code length range (default `4`–`8`) |
| `OTP_TIMEOUT` | | Seconds to wait for the SMS (default `90`) |
| `DOCKER_COMPOSE_PROJECT` | | Connect only while this Compose project has running containers |
| `KEYCHAIN_SERVICE` | | Name of the stored credential (default `fortivpn-autoconnect`) |
| `OPENFORTIVPN_PATH` / `OPENCONNECT_PATH` | | Absolute path to the VPN client if it is not found automatically |

**The password is never stored in `.env`** — `setup` puts it in the Keychain / Credential Manager.
Treat `.env` as private anyway: with the relay it contains your secret topic.

Certificate pins: verify any value the tool prints **with your IT team** before trusting it.

The configuration file is looked up in this order: `--config PATH`, `$FORTIVPN_AUTOCONNECT_ENV`, `./.env`, then
the private copy that `setup` makes (`~/.config/fortivpn-autoconnect/.env` on macOS,
`%LOCALAPPDATA%\fortivpn-autoconnect\.env` on Windows). The background service uses that copy — **re-run
`setup` after editing `.env`.**

## Getting the SMS code to your computer

### Option A — macOS + iPhone: Messages app (no relay)

1. iPhone: *Settings › Apps › Messages › Text Message Forwarding* → enable this Mac.
2. Grant **Full Disk Access** (macOS protects the Messages database) to your terminal app (for `connect`) and to
   the Python interpreter (for the background service; `install` opens the right settings pane and shows the
   file). *System Settings › Privacy & Security › Full Disk Access › `+` › `⌘⇧G` › paste the path.*

### Option B — any phone, macOS or Windows: relay

The phone forwards the OTP SMS to a secret [ntfy](https://ntfy.sh) topic over HTTPS; the tool listens on it.

```bash
fortivpn-autoconnect relay setup
```

This generates a random 256-bit topic, prints the two lines to add to `.env` (`OTP_SOURCE=relay`,
`RELAY_TOPIC=…`) and the exact phone instructions with your URL:

- **iPhone (iOS 17+), Shortcuts app** — *Automation › + › Message › Message Contains:* your `OTP_MARKER`
  › *Run Immediately* › add **Get Contents of URL**: your topic URL, *Method* `POST`, *Request Body* `File` =
  *Shortcut Input*.
- **Android** — install the open-source [SMS to URL Forwarder](https://f-droid.org/packages/tech.bogomolov.incomingsmsgateway/)
  (F-Droid / Google Play) › add a rule: *Sender* = the OTP sender name (not `*`, which would forward every SMS),
  *URL* = your topic URL.

Verify the phone side:

```bash
fortivpn-autoconnect relay listen     # then send yourself a test SMS like "ACME OTP 123456"
```

For more control, [self-host ntfy](https://docs.ntfy.sh/install/) with access control and set `RELAY_URL` and
`RELAY_TOKEN` (the phone then sends an `Authorization: Bearer <token>` header).

## Usage

### macOS

```bash
fortivpn-autoconnect setup            # Keychain password, pinned sudo rule (asks for your Mac password once)
fortivpn-autoconnect connect          # foreground; Ctrl+C disconnects cleanly
fortivpn-autoconnect install          # background service, starts at login
fortivpn-autoconnect menubar install  # optional menu bar icon (installs SwiftBar with Homebrew if needed)
```

### Windows

1. **Install OpenConnect.** OpenConnect does not currently publish an official Windows release. The
   [Chocolatey package](https://community.chocolatey.org/packages/openconnect) installs the build produced by the
   project's own CI: `choco install openconnect` (in an elevated PowerShell). Any other build works too — point
   `OPENCONNECT_PATH` at its `openconnect.exe` (it needs `wintun.dll` next to it).
2. Set up the relay (Option B above) — Windows has no Messages app.
3. Then:

```powershell
fortivpn-autoconnect setup            # stores the password in Credential Manager
# in an elevated terminal (Run as administrator) - openconnect needs it to create the network adapter:
fortivpn-autoconnect connect          # try it in the foreground
fortivpn-autoconnect install          # Task Scheduler task with highest privileges, starts at logon
# in a normal terminal:
fortivpn-autoconnect menubar install  # tray icon, starts at logon
```

After `install`, no UAC prompt appears again; the task starts at every logon.

### Commands

| Command | Description |
|---|---|
| `setup [--reset-password]` | Store the password, prepare privileges (macOS), copy the config, check the SMS code source |
| `connect [--once] [--follow-docker PROJECT]` | Connect in the foreground |
| `install` | Install and start the background service |
| `status` | Service, tunnel, SMS source and recent log |
| `restart` | Reconnect now |
| `menubar install\|uninstall` | Status icon: macOS menu bar or Windows tray |
| `relay setup [--new-topic]` | Generate a relay topic and print the phone setup |
| `relay listen [--seconds N]` | Check that the phone forwards codes |
| `uninstall [--purge]` | Remove the service and status icon; `--purge` also removes the stored password, privileges and config |

Global options: `--config PATH`, `-v/--verbose`, `--version`.

### Status icon

| State | macOS symbol | Windows tray colour |
|---|---|---|
| Connected (menu shows IP and uptime) | `lock.shield.fill` | green |
| Connecting / waiting for the SMS code | `arrow.triangle.2.circlepath` / `message.badge` | amber |
| Failed, will retry (menu shows the last error) | `exclamationmark.shield` | red |
| Idle (followed Compose project not running) / paused | `shield` / `pause.circle` | grey |
| Service not running | `shield.slash` | dark grey |

## Troubleshooting

| Symptom | What to check |
|---|---|
| *"No SMS code within 90 seconds"* | **Messages:** does the SMS appear in Messages on the Mac? **Relay:** run `relay listen` and send a test SMS. In both cases `OTP_MARKER` must match the SMS text exactly (case-sensitive). The log contains a *Diagnostics* line with the message shape (digits masked). |
| *"Messages database not readable"* | Grant Full Disk Access (Option A), then `fortivpn-autoconnect restart`. |
| *"relay server refused access / unreachable"* | Check `RELAY_URL`, `RELAY_TOKEN` and that HTTPS to the server is allowed on your network. |
| *"sudo rule missing or outdated"* (macOS) | Run `setup`. Re-run it after changing host, port, username or certificate. |
| *"needs administrator rights"* (Windows) | Run `connect` / `install` from an elevated terminal. |
| *"gateway certificate is not trusted"* | Verify the printed value with your IT team, set `VPN_TRUSTED_CERT` (macOS) or `VPN_SERVERCERT` (Windows), re-run `setup`. |
| *"Authentication failed"* | Wrong password (`setup --reset-password`) or a rejected code. The service pauses 15 minutes after this to avoid locking your account. |

Logs: `~/Library/Logs/fortivpn-autoconnect.log` (macOS), `%LOCALAPPDATA%\fortivpn-autoconnect\logs\` (Windows).
`fortivpn-autoconnect status` shows the tail.

## Security

- **No secrets on disk or in argv.** The password stays in the Keychain / Credential Manager and is typed into
  the VPN client's own prompt — it never appears in process listings, the environment, files or logs.
- **Least privilege.** macOS: a sudo rule that allows exactly one command line
  (`openfortivpn -c /dev/null <host>:<port> -u <user> [--trusted-cert …]`), installed race-free and validated with
  `visudo`. Windows: one Task Scheduler task; the unelevated tray icon talks to it only through a request file.
- **Strict input validation.** Every value that reaches a command line, the sudoers rule or an HTTP request is
  checked against an allow-list pattern; the `.env` parser does no interpolation or command substitution.
- **No shell, absolute paths.** External commands run as argument lists via absolute paths.
- **Relay hardening.** HTTPS only with certificate verification, redirects refused, 256-bit random topic,
  optional access token, only messages newer than the login attempt are used.
- **Minimal SMS handling.** Only messages containing your marker are considered; logged text has every digit
  masked.

Read **[SECURITY.md](SECURITY.md)** for the threat model and the **residual risks** (e.g. the relay server can
see forwarded codes, user-writable install locations) and for how to report a vulnerability.

## Uninstall

```bash
fortivpn-autoconnect uninstall --purge      # Windows: from an elevated terminal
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
unlocked computer, and with the relay, anyone holding your relay topic *and* your password), which some
policies do not allow.
