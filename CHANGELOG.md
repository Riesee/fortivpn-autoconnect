# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project follows
[Semantic Versioning](https://semver.org/).

## [Unreleased]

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
