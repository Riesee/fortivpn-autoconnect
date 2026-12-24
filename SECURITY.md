# Security Policy

## Reporting a vulnerability

Please **do not open a public issue** for security problems. Use GitHub's
[private vulnerability reporting](https://github.com/Riesee/fortivpn-autoconnect/security/advisories/new)
instead. You can expect an acknowledgement within a few days. Please include the version, macOS version and
steps to reproduce.

## Supported versions

Only the latest release receives security fixes.

## Threat model

`fortivpn-autoconnect` runs on a single-user Mac, Windows PC or Linux desktop and automates a login that normally needs a password and an
SMS code. It aims to make sure that:

1. **Credentials do not leak** — to other local users, to files, to process listings, to logs or to
   crash reports.
2. **The privileges it needs cannot be borrowed** — the root access granted to openfortivpn cannot be used to
   run anything else.
3. **Untrusted input cannot change what runs** — configuration values, SMS text, server error messages and
   menu bar text are treated as data, never as code or arguments.

### What protects what

| Asset / risk | Mitigation |
|---|---|
| VPN password | Stored only in the macOS Keychain / Windows Credential Manager / Linux Secret Service keyring. Typed into the VPN client's prompt (pty on macOS/Linux, pipe on Windows); never in argv, environment, files or logs. |
| One-time code (Messages) | Read from the Messages database read-only; only messages newer than the login attempt and containing `OTP_MARKER` are considered; digits are masked in every log line. |
| One-time code (relay) | HTTPS only with certificate verification; redirects refused; 256-bit random topic; optional Bearer token; messages published before the login attempt are ignored, so a captured old code is never replayed by the tool. |
| Root / administrator rights | macOS/Linux: see the next row. Windows: one Task Scheduler task registered from an elevated terminal; the unelevated tray icon can only *request* reconnect/pause/resume through a file with a fixed set of actions. |
| Root via sudo (macOS/Linux) | `NOPASSWD` rule pinned to one exact command line, including `-c /dev/null` to ignore openfortivpn's (Homebrew-writable) default config file. No wildcards. Installed via a root-owned temporary copy, validated with `visudo`, mode `0440`. |
| Argument / sudoers injection | Allow-list validation of host, port, username, certificate digest, project name, Keychain service and binary path. `.env` parsing has no interpolation. |
| Command shadowing | System tools are invoked by absolute path; no `shell=True` anywhere. |
| Script injection | Notification text is passed as `osascript` arguments (macOS), `notify-send` arguments after `--` (Linux) or environment variables read by a fixed PowerShell script (Windows), never spliced into script source. The systemd unit quotes and escapes every argument and rejects line breaks. |
| Menu bar injection | Text shown in SwiftBar is stripped of `|` and newlines so it cannot add SwiftBar parameters. |
| Local disclosure | Config/state/log files are `600` in `700` directories; the tool warns if `.env` is group/world readable. |
| Man-in-the-middle | The VPN client verifies the gateway certificate; a self-signed certificate must be pinned explicitly (`VPN_TRUSTED_CERT` / `VPN_SERVERCERT`) after out-of-band verification. On Windows the tool answers "no" to openconnect's "accept this certificate?" prompt. |

## Residual risks — please read

No tool can make these go away; they are documented so you can decide.

1. **User-writable Homebrew prefix (macOS).** Homebrew installs openfortivpn and its libraries (e.g. OpenSSL) in a
   prefix owned by your user (`/opt/homebrew` or `/usr/local`). Malware *already running as your user* could
   replace those files and then use the sudo rule to run code as root. `setup` and the CLI print a warning
   listing such paths. If this matters in your environment:
   - build openfortivpn with static dependencies into a root-owned location (for example
     `/usr/local/libexec/openfortivpn`, `chown -R root:wheel`), point `OPENFORTIVPN_PATH` at it and re-run
     `setup`; or
   - do not use the background service; run `connect` manually and remove the sudo rule
     (`uninstall --purge`), so sudo asks for your password each time.
   On Linux, the distribution package (`/usr/bin/openfortivpn`) is root-owned, so this risk does not apply.
2. **The relay server sees forwarded codes.** With `OTP_SOURCE=relay`, the SMS text passes through the ntfy
   server (ntfy.sh caches messages for a few hours). Anyone who learns your topic can read codes while they are
   valid - but a code alone is useless without your VPN password, which never leaves your computer. To remove
   the third party, [self-host ntfy](https://docs.ntfy.sh/install/) with access control and set `RELAY_TOKEN`.
   Rotate a leaked topic with `relay setup --new-topic`.
3. **Elevated code in user-writable locations (Windows).** The Task Scheduler task runs Python and this package
   with administrator rights, but a per-user Python installation and `pip install --user` live in folders your
   user can write. Malware already running as your user could modify them and gain administrator rights at the
   next logon. To harden: install Python for all users and the package system-wide from an elevated terminal
   (`py -m pip install .`), so both live under `C:\Program Files`.
4. **Full Disk Access.** Reading the Messages database requires granting Full Disk Access to your terminal
   and/or Python. That permission is broad: any script run by that interpreter could read your protected
   files. The tool itself only opens `~/Library/Messages/chat.db` read-only.
5. **Automated second factor.** Anyone with access to your unlocked computer (and the forwarded SMS) can open the
   VPN without your phone. Make sure this is acceptable under your organization's policy, and lock your Mac.
6. **SMS is a weak second factor** in general (SIM swapping, interception). Prefer FortiToken/TOTP if your
   organization offers it.
