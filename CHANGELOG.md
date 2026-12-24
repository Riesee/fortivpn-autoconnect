# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project follows
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Changed
- Python 3.10 or later is now required (3.9 reached end of life and is no longer available on CI runners).
- CI: actions/checkout and actions/setup-python v7, job timeouts, a single macOS job (runner capacity).

## [1.2.0] - 2026-12-24

### Added
- **Linux support** (Ubuntu / Debian desktops): openfortivpn through the same pinned sudo rule, password in the
  Secret Service keyring (GNOME Keyring / KWallet), systemd user service, desktop notifications, relay for SMS codes.
- Step-by-step setup guides in the README for macOS, Windows and Linux, plus detailed iPhone and Android setup.
- Linux tests (systemd unit quoting, notifications, tunnel address); tests now pin platform behaviour explicitly.

## [1.1.0] - 2026-12-24

### Added
- **Windows support**: OpenConnect (`--protocol=fortinet`) backend, Windows Credential Manager, Task Scheduler
  background task with highest privileges, system tray icon, toast notifications.
- **Phone relay** (`OTP_SOURCE=relay`): any phone (iOS Shortcuts or an Android SMS forwarder) forwards the OTP SMS
  to a secret ntfy topic over HTTPS. Works on macOS and Windows. New `relay setup` and `relay listen` commands.
- Pause / resume / reconnect requests from the status icon, and a *paused* state.
- `VPN_SERVERCERT`, `OPENCONNECT_PATH`, `OTP_SOURCE`, `RELAY_URL`, `RELAY_TOPIC`, `RELAY_TOKEN` settings.
- CI now also runs on Windows.

### Fixed
- `.env` lines with an empty value followed by a comment (`KEY=   # note`) were parsed as the comment text.

### Unchanged
- macOS with an iPhone keeps reading codes from the Messages app by default; no configuration change is needed.

## [1.0.0] - 2026-12-24

### Added
- Automatic FortiGate SSL-VPN login through openfortivpn with the password from the macOS Keychain.
- SMS one-time password read from the Messages database (iPhone Text Message Forwarding), format-tolerant
  code extraction with a configurable marker and length.
- Supervisor with reconnects, exponential back-off and a pause after authentication failures.
- Per-user launchd background service (`install`, `uninstall`, `restart`, `status`).
- Optional Docker Compose project following.
- Optional SwiftBar menu bar item with reconnect/stop/start/log actions.
- Pinned sudo rule installed race-free and validated with `visudo`.
- `.env` configuration with strict validation.
