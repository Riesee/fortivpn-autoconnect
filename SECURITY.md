# Security Policy

## Reporting a vulnerability

Please **do not open a public issue** for security problems. Use GitHub's
[private vulnerability reporting](https://github.com/Riesee/fortivpn-autoconnect/security/advisories/new)
instead. You can expect an acknowledgement within a few days. Please include the version, macOS version and
steps to reproduce.

## Supported versions

Only the latest release receives security fixes.

## Threat model

`fortivpn-autoconnect` runs on a single-user Mac and automates a login that normally needs a password and an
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
| VPN password | Stored only in the login Keychain. Typed into openfortivpn through a pty; never in argv, environment, files or logs. |
| One-time code | Read from the Messages database read-only; only messages newer than the login attempt and containing `OTP_MARKER` are considered; digits are masked in every log line. |
| Root via sudo | `NOPASSWD` rule pinned to one exact command line, including `-c /dev/null` to ignore openfortivpn's (Homebrew-writable) default config file. No wildcards. Installed via a root-owned temporary copy, validated with `visudo`, mode `0440`. |
| Argument / sudoers injection | Allow-list validation of host, port, username, certificate digest, project name, Keychain service and binary path. `.env` parsing has no interpolation. |
| Command shadowing | System tools are invoked by absolute path; no `shell=True` anywhere. |
| AppleScript injection | Notification text is passed as `osascript` arguments, not spliced into the script. |
| Menu bar injection | Text shown in SwiftBar is stripped of `|` and newlines so it cannot add SwiftBar parameters. |
| Local disclosure | Config/state/log files are `600` in `700` directories; the tool warns if `.env` is group/world readable. |
| Man-in-the-middle | openfortivpn verifies the gateway certificate; a self-signed certificate must be pinned explicitly with `VPN_TRUSTED_CERT` after out-of-band verification. |

## Residual risks — please read

No tool can make these go away; they are documented so you can decide.

1. **User-writable Homebrew prefix.** Homebrew installs openfortivpn and its libraries (e.g. OpenSSL) in a
   prefix owned by your user (`/opt/homebrew` or `/usr/local`). Malware *already running as your user* could
   replace those files and then use the sudo rule to run code as root. `setup` and the CLI print a warning
   listing such paths. If this matters in your environment:
   - build openfortivpn with static dependencies into a root-owned location (for example
     `/usr/local/libexec/openfortivpn`, `chown -R root:wheel`), point `OPENFORTIVPN_PATH` at it and re-run
     `setup`; or
   - do not use the background service; run `connect` manually and remove the sudo rule
     (`uninstall --purge`), so sudo asks for your password each time.
2. **Full Disk Access.** Reading the Messages database requires granting Full Disk Access to your terminal
   and/or Python. That permission is broad: any script run by that interpreter could read your protected
   files. The tool itself only opens `~/Library/Messages/chat.db` read-only.
3. **Automated second factor.** Anyone with access to your unlocked Mac (and the forwarded SMS) can open the
   VPN without your phone. Make sure this is acceptable under your organization's policy, and lock your Mac.
4. **SMS is a weak second factor** in general (SIM swapping, interception). Prefer FortiToken/TOTP if your
   organization offers it.
