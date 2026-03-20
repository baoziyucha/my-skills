# Troubleshooting

## `register` hangs waiting for login

`register` runs `codex login --device-auth` in the target profile. Complete the browser/device flow, then return to terminal. If the command exits non-zero, rerun:

```bash
python3 scripts/wsctl.py register --name <alias>
```

## `switch` says profile not logged in

This means the target profile has no valid auth token. Re-register that alias:

```bash
python3 scripts/wsctl.py register --name <alias>
```

## Desktop does not restart cleanly

`switch` first asks Codex Desktop to quit via AppleScript, then launches `codex app`. If the old app is still open:

1. Quit Codex Desktop manually.
2. Run again:

```bash
python3 scripts/wsctl.py switch --name <alias>
```

Or switch metadata only:

```bash
python3 scripts/wsctl.py switch --name <alias> --no-restart
```

Then launch manually:

```bash
CODEX_HOME="<profile_home>" codex app "<workspace_path>"
```
