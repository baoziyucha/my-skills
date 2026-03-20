---
name: codex-workspace-switcher
description: Manage multiple isolated Codex login workspaces using separate CODEX_HOME profiles and fast switching. Use when users ask to switch Codex account/workspace quickly, avoid repeated `codex logout/login`, register multiple workspace identities, or troubleshoot workspace-switch failures.
---

# Codex Workspace Switcher

Use this skill to maintain multiple login identities for Codex with isolated `CODEX_HOME` directories and switch instantly between them.

## Prerequisites

Check required tools before first use:

```bash
command -v codex
command -v python3
command -v jq
command -v osascript
```

If any command is missing, install it before continuing.

## Script Path

```bash
export CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"
export WSCTL="$CODEX_HOME/skills/codex-workspace-switcher/scripts/wsctl.py"
```

## Quick Start

Initialize state:

```bash
python3 "$WSCTL" init
```

Register profiles (first-time login for each alias):

```bash
python3 "$WSCTL" register --name team-a --workspace-path /path/to/workspace-a --set-current
python3 "$WSCTL" register --name team-b --workspace-path /path/to/workspace-b
```

Switch current profile:

```bash
python3 "$WSCTL" switch --name team-b
```

Inspect state:

```bash
python3 "$WSCTL" list
python3 "$WSCTL" current
python3 "$WSCTL" doctor
```

## Commands

- `init`: Create `~/.codex-workspaces`, `manifest.json`, and `~/.codex-workspaces/bin/codex-ws`.
- `register --name <alias> [--workspace-path <path>] [--set-current]`: Create profile layout, run `codex login --device-auth`, enforce `auth.json` permission `0600`, then persist metadata.
- `switch --name <alias> [--workspace-path <path>] [--no-restart]`: Validate target profile login, set it as current, and restart Codex Desktop unless `--no-restart` is used.
- `list`: Show aliases, current marker, login status, workspace path, and profile home.
- `current`: Show active alias detail.
- `doctor`: Validate binaries, state files, symlinks, and permissions.

## Data Model

State file:

`~/.codex-workspaces/manifest.json`

Required structure:

- `version`: `1`
- `primary_codex_home`: usually `~/.codex`
- `current`: active alias or `null`
- `profiles`: per-alias object with:
  - `home`
  - `workspace_path`
  - `created_at`
  - `last_switched_at`

Per profile home (`~/.codex-workspaces/profiles/<alias>`):

- `auth.json`: isolated login token file
- `config.toml` symlink -> `~/.codex/config.toml`
- `skills` symlink -> `~/.codex/skills`

## Safety Rules

- Never print or log token values from `auth.json`.
- Print only command status, path, and validation results.
- Enforce directory/file permissions:
  - profile dir: `0700`
  - `auth.json`: `0600`
- If `manifest.json` is corrupted, back it up to `manifest.json.bak.<timestamp>` and stop.

## Troubleshooting

For detailed scenarios, open:

`references/troubleshooting.md`
