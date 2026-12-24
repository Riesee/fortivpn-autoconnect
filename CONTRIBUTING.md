# Contributing

Thanks for helping improve fortivpn-autoconnect!

## Development setup

```bash
git clone https://github.com/Riesee/fortivpn-autoconnect.git
cd fortivpn-autoconnect
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

## Checks

Every pull request must pass:

```bash
ruff check .          # lint, including security rules (flake8-bandit)
ruff format --check . # formatting
pytest                # runs on macOS, Windows and Linux; no VPN, root or network needed
```

## Guidelines

- **Security first.** Never put secrets on a command line, in the environment, in files or in logs. Invoke
  external tools with argument lists and absolute paths, never through a shell. Validate any new configuration
  value with an allow-list pattern before it can reach a command line or the sudoers rule.
- **Keep the sudo rule pinned.** Changes to the openfortivpn command line change the rule; mention this in the
  changelog because users must re-run `setup`.
- **Tests.** Add or update tests for behaviour changes. Use the fixtures in `tests/conftest.py`; tests must not
  touch the real home directory, Keychain, Credential Manager, launchd, Task Scheduler, the
  Messages database or the network. Platform-specific code paths are exercised with fakes (see
  `tests/fakes/fake_openconnect.py`); mark tests that only make sense on POSIX with `posix_only`.
- **Commits.** Small, focused commits with descriptive messages. Update `CHANGELOG.md` under *Unreleased*.

## Reporting bugs

Open an issue with the bug template. Include `fortivpn-autoconnect --version`, your macOS version and the
relevant part of `~/Library/Logs/fortivpn-autoconnect.log`. **Remove hostnames, usernames and IP addresses**
before posting. For security issues, see [SECURITY.md](SECURITY.md).
