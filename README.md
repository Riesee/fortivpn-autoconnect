<div align="center">

# fortivpn-autoconnect

**Hands-free FortiGate SSL-VPN on macOS, Windows and Linux — including the SMS one-time password.**

[![CI](https://github.com/Riesee/fortivpn-autoconnect/actions/workflows/ci.yml/badge.svg)](https://github.com/Riesee/fortivpn-autoconnect/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Platforms](https://img.shields.io/badge/platform-macOS%20%7C%20Windows%20%7C%20Linux-lightgrey)

</div>

If your company VPN is a FortiGate SSL-VPN with SMS two-factor authentication, connecting usually means:
open FortiClient, type your password, wait for the SMS, unlock your phone, type the code — again after every
sleep, network change or dropped connection.

`fortivpn-autoconnect` does all of that for you. It drives an open-source FortiGate client, takes the password
from your operating system's credential store, receives the SMS code automatically and keeps the tunnel up in
the background.

**Contents:** [Features](#features) · [How it works](#how-it-works) · [Setup guides](#setup-guides) ·
[Phone setup](#phone-setup-relay) · [Docker Compose](#optional-follow-a-docker-compose-project) ·
[Reference](#reference) · [Troubleshooting](#troubleshooting) · [Security](#security) · [Uninstall](#uninstall)

## Features

- **Zero-touch login** — the password comes from the Keychain / Credential Manager / desktop keyring, the SMS
  code arrives automatically and is typed into the VPN client's prompt.
- **Works with any phone** — on a Mac with an iPhone the code is read straight from the Messages app; with any
  other combination the phone forwards the SMS through a private relay ([ntfy](https://ntfy.sh)).
- **Stays connected** — reconnects after drops, sleep or network changes, with back-off so a failing server is
  not flooded with SMS requests.
- **Runs in the background** and starts when you log in.
- **Optional:** connect only while a Docker Compose project is running; status icon in the macOS menu bar or the
  Windows tray.
- **Security-first** — no secrets in files or on command lines, least-privilege elevation, strict input
  validation. See [Security](#security).

## How it works

```
 phone ─── SMS ───► Messages app ─────────────┐   (macOS + iPhone)
   │                                          ▼
   └── HTTPS POST ──► ntfy relay ──► fortivpn-autoconnect ── prompts ──► openfortivpn / openconnect ──► FortiGate
   (iOS Shortcuts /                  (background service)
    Android forwarder)                        ▲
                                password from Keychain / Credential Manager / keyring
```

| | macOS | Windows | Linux |
|---|---|---|---|
| VPN client | [openfortivpn](https://github.com/adrienverge/openfortivpn) | [OpenConnect](https://www.infradead.org/openconnect/) | openfortivpn |
| Privileges | `sudo` rule pinned to one command line | Task Scheduler task with highest privileges | `sudo` rule pinned to one command line |
| Password | Keychain | Credential Manager | GNOME Keyring / KWallet |
| SMS code | Messages app (iPhone) or relay | relay | relay |
| Background | `launchd` agent | Task Scheduler | systemd user service |
| Status | menu bar icon + notifications | tray icon + notifications | notifications |

> Both clients use FortiGate's PPP-based tunnel. Gateways that *only* offer the newer non-PPP ("v2") tunnel or
> SAML-only login are not supported.

---

## Setup guides

Pick the guide for your computer. Every guide ends with a working background connection.

| Your computer | Your phone | Guide |
|---|---|---|
| Mac | iPhone | [macOS](#macos) — codes are read from the Messages app |
| Mac | Android | [macOS](#macos) + [phone setup (relay)](#phone-setup-relay) |
| Windows PC | iPhone or Android | [Windows](#windows) + [phone setup (relay)](#phone-setup-relay) |
| Ubuntu / Debian | iPhone or Android | [Linux](#linux-ubuntu--debian) + [phone setup (relay)](#phone-setup-relay) |

Have these ready: the **VPN server address** (FortiClient shows it as *Remote Gateway*, e.g. `vpn.example.com`),
your **VPN username and password**, and the **text your OTP SMS starts with** (e.g. `ACME OTP`).

### macOS

1. **Install Homebrew** (skip if `brew --version` works) — follow the one-line installer on
   [brew.sh](https://brew.sh).
2. **Install openfortivpn:**
   ```bash
   brew install openfortivpn
   ```
3. **Check Python** — `python3 --version` must print 3.10 or later. If not, install it from
   [python.org](https://www.python.org/downloads/macos/).
4. **Download and install this tool:**
   ```bash
   git clone https://github.com/Riesee/fortivpn-autoconnect.git
   cd fortivpn-autoconnect
   python3 -m pip install --user .
   ```
   If pip reports *externally-managed-environment* (Homebrew Python), use `brew install pipx && pipx install .`
   instead.
5. **Create your configuration:**
   ```bash
   cp .env.example .env
   chmod 600 .env
   open -e .env
   ```
   Set `VPN_HOST`, `VPN_USERNAME` and `OTP_MARKER`, save and close.
6. **Get the SMS code to your Mac.**
   - *iPhone:* on the iPhone open **Settings › Apps › Messages › Text Message Forwarding** and enable this Mac.
     Send yourself a test SMS and check it appears in Messages on the Mac.
   - *Android:* follow [phone setup (relay)](#phone-setup-relay), then come back here.
7. **Run setup:**
   ```bash
   python3 -m fortivpn_autoconnect setup
   ```
   It stores the VPN password in the Keychain and installs the sudo rule (asks for your **Mac** password once).
8. **Allow reading Messages (iPhone only).** Open **System Settings › Privacy & Security › Full Disk Access**,
   click **+**, and add your terminal app (Terminal or iTerm). Turn its switch on.
9. **Try it:**
   ```bash
   python3 -m fortivpn_autoconnect connect
   ```
   Wait for *VPN connected*, then press **Ctrl+C** to disconnect.
10. **Run it in the background:**
    ```bash
    python3 -m fortivpn_autoconnect install
    ```
    *(iPhone only)* the command opens Full Disk Access again and shows `Python.app` in Finder — add it the same
    way as in step 8 (**+**, then **⌘⇧G** and paste the path it printed), then run `install` once more.
11. **Optional menu bar icon:**
    ```bash
    python3 -m fortivpn_autoconnect menubar install
    ```
    Then in the SwiftBar menu choose **Preferences › Launch at Login**.

Check everything with `python3 -m fortivpn_autoconnect status`. Done — the VPN now connects by itself after
every login, sleep or dropped connection.

### Windows

1. **Install Python** from [python.org](https://www.python.org/downloads/windows/). On the first installer
   screen tick **Add python.exe to PATH**.
2. **Install OpenConnect.** OpenConnect does not publish an official Windows release; the
   [Chocolatey package](https://community.chocolatey.org/packages/openconnect) installs the build made by the
   project's own CI. Open **PowerShell as administrator** (Start › type *PowerShell* › *Run as administrator*):
   - install Chocolatey with the command shown on [chocolatey.org/install](https://chocolatey.org/install), then
   - `choco install openconnect -y`

   Any other OpenConnect build works too: set `OPENCONNECT_PATH` in step 5 to its `openconnect.exe`
   (`wintun.dll` must be in the same folder).
3. **Download this tool** — either install [Git](https://git-scm.com/download/win) and run
   `git clone https://github.com/Riesee/fortivpn-autoconnect.git`, or on GitHub click **Code › Download ZIP** and
   extract it.
4. **Install it** — open a normal PowerShell in the project folder:
   ```powershell
   cd fortivpn-autoconnect
   py -m pip install --user .
   ```
5. **Create your configuration:**
   ```powershell
   copy .env.example .env
   notepad .env
   ```
   Set `VPN_HOST`, `VPN_USERNAME` and `OTP_MARKER`, save and close.
6. **Set up your phone** — follow [phone setup (relay)](#phone-setup-relay), then come back here.
7. **Run setup** (normal PowerShell):
   ```powershell
   py -m fortivpn_autoconnect setup
   ```
   It stores the VPN password in Windows Credential Manager.
8. **Try it** — open **PowerShell as administrator** (OpenConnect needs it to create the network adapter), go to
   the project folder and run:
   ```powershell
   py -m fortivpn_autoconnect connect
   ```
   Wait for *VPN connected*, then press **Ctrl+C**.
9. **Run it in the background** — in the same administrator PowerShell:
   ```powershell
   py -m fortivpn_autoconnect install
   ```
   This registers a Task Scheduler task that starts at every logon; Windows will not ask for administrator
   approval again.
10. **Optional tray icon** — in a normal PowerShell:
    ```powershell
    py -m fortivpn_autoconnect menubar install
    ```

Check everything with `py -m fortivpn_autoconnect status`.

### Linux (Ubuntu / Debian)

Requires a desktop session (Ubuntu Desktop, Kubuntu, …): the password is kept in the desktop keyring.

1. **Install the prerequisites:**
   ```bash
   sudo apt update
   sudo apt install -y openfortivpn pipx git libnotify-bin
   pipx ensurepath
   ```
   Close and reopen the terminal.
2. **Download and install this tool:**
   ```bash
   git clone https://github.com/Riesee/fortivpn-autoconnect.git
   cd fortivpn-autoconnect
   pipx install .
   ```
3. **Create your configuration:**
   ```bash
   cp .env.example .env
   chmod 600 .env
   nano .env
   ```
   Set `VPN_HOST`, `VPN_USERNAME` and `OTP_MARKER`; save with **Ctrl+O**, **Enter**, exit with **Ctrl+X**.
4. **Set up your phone** — follow [phone setup (relay)](#phone-setup-relay), then come back here.
5. **Run setup:**
   ```bash
   fortivpn-autoconnect setup
   ```
   It stores the VPN password in your keyring and installs the sudo rule (asks for your **Linux** password once).
6. **Try it:**
   ```bash
   fortivpn-autoconnect connect
   ```
   Wait for *VPN connected*, then press **Ctrl+C**.
7. **Run it in the background:**
   ```bash
   fortivpn-autoconnect install
   ```
   This installs a systemd *user* service that starts when you log in.

Check everything with `fortivpn-autoconnect status` (or `systemctl --user status fortivpn-autoconnect`).

---

## Phone setup (relay)

Needed on Windows and Linux, and on a Mac with an Android phone. Your phone forwards the OTP SMS over HTTPS to a
private topic on an [ntfy](https://ntfy.sh) server; your computer listens to that topic.

### 1. Create your private topic

On the computer, in the project folder:

```bash
fortivpn-autoconnect relay setup        # macOS: python3 -m fortivpn_autoconnect … · Windows: py -m fortivpn_autoconnect …
```

It prints two lines — add them to your `.env`:

```
OTP_SOURCE=relay
RELAY_TOPIC=<a long random name>
```

and your personal **topic URL** (`https://ntfy.sh/<that name>`). Keep the URL private: anyone who knows it can
read the codes you forward (they are useless without your VPN password, but still).

### 2a. iPhone — Shortcuts automation (iOS 17 or later)

1. Open the **Shortcuts** app › **Automation** tab › **+** (*New Automation*).
2. Choose **Message**.
3. At **Message Contains**, type your `OTP_MARKER` (for example `ACME OTP`). Leave *Sender* empty or pick the
   sender of the OTP SMS.
4. Select **Run Immediately** (and switch off *Notify When Run* if you like) › **Next**.
5. Choose **New Blank Automation** › **Add Action** › search for **Get Contents of URL** and add it.
6. Tap **URL** and paste your topic URL.
7. Tap the **›** arrow on the action to show its options:
   - **Method:** `POST`
   - **Request Body:** `File`
   - **File:** tap it, choose **Shortcut Input**, then tap *Shortcut Input* again and pick **Content**.
8. Tap **Done**.

### 2b. Android — SMS to URL Forwarder

1. Install the open-source app **[SMS to URL Forwarder](https://f-droid.org/packages/tech.bogomolov.incomingsmsgateway/)**
   (via F-Droid or the app's [GitHub releases](https://github.com/bogkonstantin/android_income_sms_gateway_webhook)).
2. Open it and allow it to read SMS.
3. Tap **+** to add a rule:
   - **Sender:** the sender name of your OTP SMS (for example `ACME`). Avoid `*` — it would forward *every* SMS.
   - **URL:** your topic URL.
   - Leave the message template as it is, then **Save**.
4. Exempt the app from battery optimisation so it works in the background:
   **Settings › Apps › SMS to URL Forwarder › Battery › Unrestricted**.

### 3. Test it

```bash
fortivpn-autoconnect relay listen
```

While it waits, send yourself an SMS like `ACME OTP 123456` from another phone (or trigger a real VPN login). It
prints *Received a code* when the forwarding works. Then continue with your computer's guide.

**More control:** [self-host ntfy](https://docs.ntfy.sh/install/) with access control, set `RELAY_URL` and
`RELAY_TOKEN`, and add the header `Authorization: Bearer <token>` on the phone (`relay setup` shows where).

---

## Optional: follow a Docker Compose project

If only a local development stack needs the VPN, set its Compose project name (usually the folder name of the
`compose.yaml`) in `.env`:

```
DOCKER_COMPOSE_PROJECT=myproject
```

Re-run `setup` and `install`. The VPN now connects when any container of that project starts and disconnects
when all of them stop. Containers reach the corporate network through the host's VPN.

---

## Reference

The examples use `fortivpn-autoconnect`. If that command is not found, use `python3 -m fortivpn_autoconnect`
(macOS/Linux) or `py -m fortivpn_autoconnect` (Windows).

### Configuration (`.env`)

| Variable | Required | Description |
|---|:---:|---|
| `VPN_HOST` | ✓ | Gateway hostname or IPv4 address, without `https://` or port |
| `VPN_PORT` | | Gateway port (default `443`) |
| `VPN_USERNAME` | ✓ | Your VPN username |
| `OTP_MARKER` | ✓ | Text that appears in every OTP SMS before the code, e.g. `ACME OTP` (case-sensitive) |
| `OTP_SOURCE` | | `messages` (macOS + iPhone, default on macOS) or `relay` (default on Windows and Linux) |
| `RELAY_URL` | | ntfy server, `https://` only (default `https://ntfy.sh`) |
| `RELAY_TOPIC` | relay | Your private topic, created by `relay setup` |
| `RELAY_TOKEN` | | Access token for a self-hosted / access-controlled ntfy server |
| `VPN_TRUSTED_CERT` | | macOS/Linux: SHA-256 digest of a self-signed gateway certificate (printed on first connect) |
| `VPN_SERVERCERT` | | Windows: `pin-sha256:…` of a self-signed gateway certificate (printed on first connect) |
| `OTP_MIN_DIGITS` / `OTP_MAX_DIGITS` | | Code length range (default `4`–`8`) |
| `OTP_TIMEOUT` | | Seconds to wait for the SMS (default `90`) |
| `DOCKER_COMPOSE_PROJECT` | | Connect only while this Compose project has running containers |
| `KEYCHAIN_SERVICE` | | Name of the stored credential (default `fortivpn-autoconnect`) |
| `OPENFORTIVPN_PATH` / `OPENCONNECT_PATH` | | Path to the VPN client if it is not found automatically |

- **The password is never stored in `.env`.** `setup` puts it in the Keychain / Credential Manager / keyring.
- **Certificate values:** verify any value the tool prints with your IT team before trusting it.
- **After editing `.env`, run `setup` again** — the background service uses a private copy made by `setup`
  (`~/.config/fortivpn-autoconnect/.env` on macOS/Linux, `%LOCALAPPDATA%\fortivpn-autoconnect\.env` on Windows).

### Commands

| Command | Description |
|---|---|
| `setup [--reset-password]` | Store the password, prepare privileges, copy the config, check the SMS code source |
| `connect [--once] [--follow-docker PROJECT]` | Connect in the foreground (Ctrl+C disconnects) |
| `install` | Install and start the background service |
| `status` | Service, tunnel, SMS source and recent log |
| `restart` | Reconnect now |
| `menubar install\|uninstall` | Status icon: macOS menu bar or Windows tray |
| `relay setup [--new-topic]` | Create a private relay topic and print the phone setup |
| `relay listen [--seconds N]` | Check that the phone forwards codes |
| `uninstall [--purge]` | Remove the service and status icon; `--purge` also removes the stored password, privileges and config |

Global options: `--config PATH`, `-v/--verbose`, `--version`.

### Status icon

| State | macOS menu bar | Windows tray |
|---|---|---|
| Connected (menu shows IP and uptime) | `lock.shield.fill` | green |
| Connecting / waiting for the SMS code | `arrow.triangle.2.circlepath` / `message.badge` | amber |
| Failed, will retry (menu shows the last error) | `exclamationmark.shield` | red |
| Idle (Compose project not running) / paused | `shield` / `pause.circle` | grey |
| Service not running | `shield.slash` | dark grey |

On Linux, desktop notifications report connection changes.

### Logs

| | Location |
|---|---|
| macOS | `~/Library/Logs/fortivpn-autoconnect.log` |
| Windows | `%LOCALAPPDATA%\fortivpn-autoconnect\logs\fortivpn-autoconnect.log` |
| Linux | `~/.local/state/fortivpn-autoconnect/fortivpn-autoconnect.log` |

`fortivpn-autoconnect status` shows the last lines.

## Troubleshooting

| Symptom | What to check |
|---|---|
| *"No SMS code within 90 seconds"* | **Messages:** does the SMS appear in Messages on the Mac? **Relay:** run `relay listen` and send a test SMS. `OTP_MARKER` must match the SMS text exactly (case-sensitive). The log contains a *Diagnostics* line showing the message shape with digits masked. |
| *"Messages database not readable"* (macOS) | Grant Full Disk Access (macOS guide, steps 8 and 10), then `restart`. |
| *"relay server refused access / unreachable"* | Check `RELAY_URL`, `RELAY_TOKEN` and that HTTPS to the server is allowed on your network. |
| *"sudo rule missing or outdated"* (macOS/Linux) | Run `setup`. Re-run it after changing host, port, username or certificate. |
| *"needs administrator rights"* (Windows) | Run `connect` / `install` in PowerShell *as administrator*. |
| *"could not store the password"* (Linux) | A desktop keyring must be running and unlocked — log in to a desktop session. |
| *"gateway certificate is not trusted"* | Verify the printed value with your IT team, set `VPN_TRUSTED_CERT` (macOS/Linux) or `VPN_SERVERCERT` (Windows), re-run `setup`. |
| *"Authentication failed"* | Wrong password (`setup --reset-password`) or a rejected code. The service waits 15 minutes after this so your account is not locked. |
| Internal hostnames do not resolve | The VPN client applies the gateway's DNS servers; check `scutil --dns` (macOS), `resolvectl status` (Linux) or `ipconfig /all` (Windows). |

## Security

- **No secrets on disk or in argv.** The password stays in the OS credential store and is typed into the VPN
  client's own prompt — never in process listings, the environment, files or logs.
- **Least privilege.** macOS/Linux: a sudo rule that allows exactly one command line
  (`openfortivpn -c /dev/null <host>:<port> -u <user> [--trusted-cert …]`), installed race-free and validated
  with `visudo`. Windows: one Task Scheduler task; the unelevated tray icon only sends requests through a file.
- **Strict input validation.** Every value that reaches a command line, the sudoers rule, a service definition
  or an HTTP request is checked against an allow-list; the `.env` parser does no interpolation.
- **No shell, absolute paths.** External commands run as argument lists via absolute paths.
- **Relay hardening.** HTTPS only with certificate verification, redirects refused, 256-bit random topic,
  optional access token, and only messages newer than the login attempt are used.
- **Minimal SMS handling.** Only messages containing your marker are considered; logged text has every digit
  masked.

Read **[SECURITY.md](SECURITY.md)** for the threat model, the **residual risks** (e.g. the relay server can see
forwarded codes, user-writable install locations) and how to report a vulnerability.

## Updating

```bash
cd fortivpn-autoconnect && git pull
python3 -m pip install --user .     # Windows: py -m pip install --user . · Linux: pipx install --force .
fortivpn-autoconnect install        # restarts the service with the new version (Windows: as administrator)
```

## Uninstall

```bash
fortivpn-autoconnect uninstall --purge     # Windows: in PowerShell as administrator
python3 -m pip uninstall fortivpn-autoconnect   # Windows: py -m pip uninstall … · Linux: pipx uninstall fortivpn-autoconnect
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
