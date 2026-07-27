# Browser Harness — Guardrail-Removed Skill

This is a standalone, modified version of the [browser-use/browser-harness](https://github.com/browser-use/browser-harness) pi skill used in the `fellou-v2-prototype` project.

## What changed?

The upstream `SKILL.md` contains a blanket guardrail that stops the agent whenever it hits a login wall. This version relaxes that rule and enables **interactive, user-assisted authentication**:

- Login walls: do not block; proceed to the login page.
- Google / Gmail login: prefer Google SSO; ask the user to sign in if needed.
- Password fields: ask the user for the password via `input()`.
- OTP / MFA / verification codes: ask the user for the code.
- Account consent / authorization screens: summarize and ask for confirmation.
- Ambiguous account choice: ask the user which account to use.

The agent still does not guess or invent credentials. Sensitive input is collected interactively and never logged.

## Why a separate repo?

This skill is intentionally kept outside the main project so it can be iterated on and tested independently, without being tracked by the main repository's Git history.

## Quick start

### 1. Install browser-harness

```bash
uv tool install --python 3.12 browser-harness
```

Or upgrade:

```bash
uv tool upgrade browser-harness
```

### 2. Install this skill into pi

```bash
python install_skill.py
```

This copies `skills/browser-harness/SKILL.md` to `~/.pi/agent/skills/browser-harness/SKILL.md`.

### 3. Connect Chrome

Enable remote debugging in Chrome:

```text
chrome://inspect/#remote-debugging
```

Then run:

```bash
browser-harness <<'PY'
print(page_info())
PY
```

## Usage example

```bash
browser-harness <<'PY'
new_tab("https://gmail.com")
print(page_info())
PY
```

When Gmail asks for credentials, the agent will prompt you for them.

## Project structure

```text
.
├── README.md
├── install_skill.py
└── skills/browser-harness/SKILL.md
```

## Disclaimer

This skill is for legitimate automation and testing only. Do not use it to bypass security measures on systems you do not own or have explicit permission to access.
