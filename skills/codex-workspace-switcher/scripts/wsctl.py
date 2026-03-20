#!/usr/bin/env python3
"""Manage isolated Codex login workspaces with fast switching."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MANIFEST_VERSION = 1
ALIAS_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


class WsctlError(Exception):
    """User-facing command error."""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def state_root() -> Path:
    raw = os.environ.get("WSCTL_STATE_ROOT", "~/.codex-workspaces")
    return Path(raw).expanduser()


def manifest_path() -> Path:
    return state_root() / "manifest.json"


def profiles_root() -> Path:
    return state_root() / "profiles"


def state_bin_dir() -> Path:
    return state_root() / "bin"


def primary_codex_home() -> Path:
    raw = os.environ.get("WSCTL_PRIMARY_CODEX_HOME", "~/.codex")
    return Path(raw).expanduser()


def codex_bin() -> str:
    found = shutil.which("codex")
    if not found:
        raise WsctlError("`codex` command not found in PATH.")
    return found


def validate_alias(alias: str) -> str:
    alias = alias.strip()
    if not ALIAS_RE.fullmatch(alias):
        raise WsctlError(
            "Invalid alias. Use lowercase letters, digits, and hyphens; max length is 64."
        )
    return alias


def ensure_dir(path: Path, mode: int) -> None:
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, mode)
    except PermissionError:
        # Non-fatal on some filesystems, but still useful in doctor output.
        pass


def mode_octal(path: Path) -> str:
    try:
        return oct(stat.S_IMODE(path.lstat().st_mode))
    except FileNotFoundError:
        return "missing"


def backup_manifest(reason: str) -> None:
    mpath = manifest_path()
    if not mpath.exists():
        raise WsctlError(f"{reason}. Manifest does not exist.")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = mpath.with_name(f"{mpath.name}.bak.{stamp}")
    shutil.copy2(mpath, backup)
    raise WsctlError(
        f"{reason}. Manifest was backed up to `{backup}`. Restore it or run `init` again."
    )


def validate_manifest_schema(data: Any) -> None:
    if not isinstance(data, dict):
        raise ValueError("manifest must be a JSON object")
    required = {"version", "primary_codex_home", "current", "profiles"}
    missing = required - set(data.keys())
    if missing:
        raise ValueError(f"missing keys: {', '.join(sorted(missing))}")
    if data["version"] != MANIFEST_VERSION:
        raise ValueError(f"unsupported version: {data['version']}")
    if not isinstance(data["primary_codex_home"], str):
        raise ValueError("primary_codex_home must be a string")
    if data["current"] is not None and not isinstance(data["current"], str):
        raise ValueError("current must be null or string")
    profiles = data["profiles"]
    if not isinstance(profiles, dict):
        raise ValueError("profiles must be an object")
    for alias, profile in profiles.items():
        if not isinstance(alias, str):
            raise ValueError("profile key must be a string")
        validate_alias(alias)
        if not isinstance(profile, dict):
            raise ValueError(f"profile `{alias}` must be an object")
        for key in ("home", "workspace_path", "created_at", "last_switched_at"):
            if key not in profile:
                raise ValueError(f"profile `{alias}` missing key `{key}`")
        if not isinstance(profile["home"], str):
            raise ValueError(f"profile `{alias}` home must be string")
        if profile["workspace_path"] is not None and not isinstance(profile["workspace_path"], str):
            raise ValueError(f"profile `{alias}` workspace_path must be string or null")
        if not isinstance(profile["created_at"], str):
            raise ValueError(f"profile `{alias}` created_at must be string")
        if profile["last_switched_at"] is not None and not isinstance(
            profile["last_switched_at"], str
        ):
            raise ValueError(f"profile `{alias}` last_switched_at must be string or null")


def load_manifest() -> dict[str, Any]:
    mpath = manifest_path()
    if not mpath.exists():
        raise WsctlError("Manifest not found. Run `python3 scripts/wsctl.py init` first.")
    try:
        data = json.loads(mpath.read_text(encoding="utf-8"))
    except Exception as exc:  # pylint: disable=broad-except
        backup_manifest(f"Manifest is not valid JSON ({exc})")
    try:
        validate_manifest_schema(data)
    except Exception as exc:  # pylint: disable=broad-except
        backup_manifest(f"Manifest schema validation failed ({exc})")
    return data


def save_manifest(data: dict[str, Any]) -> None:
    validate_manifest_schema(data)
    ensure_dir(state_root(), 0o700)
    mpath = manifest_path()
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", delete=False, dir=state_root(), prefix="manifest.", suffix=".tmp"
    ) as handle:
        json.dump(data, handle, ensure_ascii=True, indent=2, sort_keys=True)
        handle.write("\n")
        tmp_path = Path(handle.name)
    os.replace(tmp_path, mpath)
    try:
        os.chmod(mpath, 0o600)
    except PermissionError:
        pass


def resolve_workspace_path(path_value: str | None) -> str | None:
    if not path_value:
        return None
    return str(Path(path_value).expanduser().resolve())


def login_status(profile_home: Path) -> tuple[bool, str]:
    env = os.environ.copy()
    env["CODEX_HOME"] = str(profile_home)
    result = subprocess.run(
        [codex_bin(), "login", "status"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    output = f"{result.stdout}\n{result.stderr}".strip()
    logged_in = result.returncode == 0 and "logged in" in output.lower()
    return logged_in, output


def ensure_symlink(link_path: Path, target_path: Path) -> None:
    target_abs = target_path.expanduser().resolve(strict=False)
    if link_path.exists() or link_path.is_symlink():
        if not link_path.is_symlink():
            raise WsctlError(f"{link_path} exists and is not a symlink.")
        current = Path(os.readlink(link_path))
        current_abs = (link_path.parent / current).resolve(strict=False)
        if current_abs != target_abs:
            raise WsctlError(f"{link_path} points to {current_abs}, expected {target_abs}.")
        return
    link_path.symlink_to(target_abs)


def ensure_profile_layout(profile_home: Path, primary_home: Path) -> None:
    ensure_dir(profile_home, 0o700)
    ensure_symlink(profile_home / "config.toml", primary_home / "config.toml")
    ensure_symlink(profile_home / "skills", primary_home / "skills")


def write_runtime_wrapper() -> None:
    ensure_dir(state_bin_dir(), 0o700)
    wrapper_path = state_bin_dir() / "codex-ws"
    content = """#!/usr/bin/env bash
set -euo pipefail

STATE_ROOT="${WSCTL_STATE_ROOT:-$HOME/.codex-workspaces}"
MANIFEST="$STATE_ROOT/manifest.json"

if ! command -v codex >/dev/null 2>&1; then
  echo "[ERROR] codex command not found in PATH." >&2
  exit 2
fi

if [[ ! -f "$MANIFEST" ]]; then
  echo "[ERROR] Manifest not found at $MANIFEST. Run wsctl init first." >&2
  exit 2
fi

PROFILE_HOME="$(
python3 - "$MANIFEST" <<'PY'
import json
import sys
from pathlib import Path

manifest = Path(sys.argv[1])
try:
    data = json.loads(manifest.read_text(encoding="utf-8"))
except Exception as exc:
    print(f"[ERROR] Invalid manifest JSON: {exc}", file=sys.stderr)
    raise SystemExit(2)

current = data.get("current")
profiles = data.get("profiles") or {}
if not current:
    print("[ERROR] No active profile. Run wsctl switch --name <alias> first.", file=sys.stderr)
    raise SystemExit(2)
if current not in profiles:
    print(f"[ERROR] Active profile '{current}' not found in manifest.", file=sys.stderr)
    raise SystemExit(2)

home = profiles[current].get("home")
if not home:
    print(f"[ERROR] Profile '{current}' has no home configured.", file=sys.stderr)
    raise SystemExit(2)

print(home)
PY
)"

if [[ -z "$PROFILE_HOME" ]]; then
  echo "[ERROR] Failed to resolve active profile home." >&2
  exit 2
fi

export CODEX_HOME="$PROFILE_HOME"
exec codex "$@"
"""
    wrapper_path.write_text(content, encoding="utf-8")
    wrapper_path.chmod(0o755)


def command_init(_: argparse.Namespace) -> int:
    ensure_dir(state_root(), 0o700)
    ensure_dir(profiles_root(), 0o700)
    ensure_dir(state_bin_dir(), 0o700)

    mpath = manifest_path()
    if mpath.exists():
        _ = load_manifest()
        print(f"[OK] Manifest already exists: {mpath}")
    else:
        manifest = {
            "version": MANIFEST_VERSION,
            "primary_codex_home": str(primary_codex_home().resolve()),
            "current": None,
            "profiles": {},
        }
        save_manifest(manifest)
        print(f"[OK] Created manifest: {mpath}")

    write_runtime_wrapper()
    print(f"[OK] Installed runtime wrapper: {state_bin_dir() / 'codex-ws'}")
    print("Add this to PATH if desired:")
    print(f'  export PATH="{state_bin_dir()}:$PATH"')
    return 0


def command_doctor(_: argparse.Namespace) -> int:
    failures = 0

    def check(ok: bool, label: str, detail: str = "") -> None:
        nonlocal failures
        prefix = "[OK]" if ok else "[FAIL]"
        print(f"{prefix} {label}{(': ' + detail) if detail else ''}")
        if not ok:
            failures += 1

    for binary in ("codex", "python3", "jq", "osascript"):
        check(shutil.which(binary) is not None, f"binary {binary}")

    root = state_root()
    check(root.exists(), f"state root {root}", f"mode={mode_octal(root)}")
    check(profiles_root().exists(), f"profiles dir {profiles_root()}", f"mode={mode_octal(profiles_root())}")
    check(state_bin_dir().exists(), f"bin dir {state_bin_dir()}", f"mode={mode_octal(state_bin_dir())}")

    wrapper = state_bin_dir() / "codex-ws"
    check(wrapper.exists(), f"wrapper {wrapper}", f"mode={mode_octal(wrapper)}")

    try:
        manifest = load_manifest()
        check(True, f"manifest {manifest_path()}")
    except WsctlError as exc:
        check(False, "manifest", str(exc))
        print(f"[SUMMARY] doctor finished with {failures} failure(s).")
        return 1

    primary_home = Path(manifest["primary_codex_home"]).expanduser()
    check(primary_home.exists(), f"primary CODEX_HOME {primary_home}")

    for alias in sorted(manifest["profiles"].keys()):
        profile = manifest["profiles"][alias]
        home = Path(profile["home"]).expanduser()
        check(home.exists(), f"profile {alias} home {home}", f"mode={mode_octal(home)}")
        auth = home / "auth.json"
        check(auth.exists(), f"profile {alias} auth", f"mode={mode_octal(auth)}")
        if auth.exists():
            auth_mode = stat.S_IMODE(auth.lstat().st_mode)
            check(auth_mode == 0o600, f"profile {alias} auth permissions", f"found={oct(auth_mode)} expected=0o600")
        cfg = home / "config.toml"
        skills = home / "skills"
        check(cfg.is_symlink(), f"profile {alias} config symlink")
        check(skills.is_symlink(), f"profile {alias} skills symlink")
        if cfg.is_symlink():
            cfg_target = (cfg.parent / Path(os.readlink(cfg))).resolve(strict=False)
            expected = (primary_home / "config.toml").resolve(strict=False)
            check(cfg_target == expected, f"profile {alias} config target", f"{cfg_target} -> {expected}")
        if skills.is_symlink():
            skills_target = (skills.parent / Path(os.readlink(skills))).resolve(strict=False)
            expected = (primary_home / "skills").resolve(strict=False)
            check(skills_target == expected, f"profile {alias} skills target", f"{skills_target} -> {expected}")

    if manifest.get("current"):
        current = manifest["current"]
        check(current in manifest["profiles"], f"current alias {current}")

    print(f"[SUMMARY] doctor finished with {failures} failure(s).")
    return 1 if failures else 0


def command_register(args: argparse.Namespace) -> int:
    alias = validate_alias(args.name)
    manifest = load_manifest()
    ensure_dir(state_root(), 0o700)
    ensure_dir(profiles_root(), 0o700)
    ensure_dir(state_bin_dir(), 0o700)

    primary_home = Path(manifest["primary_codex_home"]).expanduser().resolve()
    profile_home = (profiles_root() / alias).resolve()
    ensure_profile_layout(profile_home, primary_home)

    logged_in, status = login_status(profile_home)
    if not logged_in:
        print(f"[INFO] Starting device-auth login for profile `{alias}`...")
        env = os.environ.copy()
        env["CODEX_HOME"] = str(profile_home)
        result = subprocess.run([codex_bin(), "login", "--device-auth"], env=env, check=False)
        if result.returncode != 0:
            raise WsctlError(
                f"Device-auth login exited with status {result.returncode}. Profile `{alias}` not registered."
            )
        logged_in, status = login_status(profile_home)
    else:
        print(f"[INFO] Profile `{alias}` is already logged in. Skipping device-auth.")

    if not logged_in:
        raise WsctlError(
            f"Profile `{alias}` is not logged in after login attempt. login status output: {status}"
        )

    auth_path = profile_home / "auth.json"
    if auth_path.exists():
        try:
            os.chmod(auth_path, 0o600)
        except PermissionError:
            pass
    else:
        raise WsctlError(f"`{auth_path}` was not created. Registration failed.")

    workspace_path = resolve_workspace_path(args.workspace_path)
    existing = manifest["profiles"].get(alias, {})
    if workspace_path is None:
        workspace_path = existing.get("workspace_path")

    created_at = existing.get("created_at") or now_iso()
    last_switched_at = existing.get("last_switched_at")

    manifest["profiles"][alias] = {
        "home": str(profile_home),
        "workspace_path": workspace_path,
        "created_at": created_at,
        "last_switched_at": last_switched_at,
    }

    if args.set_current or manifest.get("current") is None:
        manifest["current"] = alias
        manifest["profiles"][alias]["last_switched_at"] = now_iso()

    save_manifest(manifest)
    write_runtime_wrapper()

    print(f"[OK] Registered profile `{alias}`.")
    print(f"[OK] CODEX_HOME={profile_home}")
    if workspace_path:
        print(f"[OK] Default workspace path: {workspace_path}")
    return 0


def codex_process_running() -> bool:
    result = subprocess.run(["pgrep", "-x", "Codex"], capture_output=True, text=True, check=False)
    return result.returncode == 0


def restart_codex_desktop(profile_home: Path, workspace_path: str | None) -> None:
    target_workspace = workspace_path or str(Path.cwd().resolve())

    quit_result = subprocess.run(
        ["osascript", "-e", 'tell application "Codex" to quit'],
        capture_output=True,
        text=True,
        check=False,
    )
    if quit_result.returncode != 0:
        stderr = quit_result.stderr.strip() or "unknown error"
        print(f"[WARN] Unable to quit Codex gracefully: {stderr}")

    for _ in range(16):
        if not codex_process_running():
            break
        time.sleep(0.5)
    else:
        print("[WARN] Codex process is still running; attempting to launch anyway.")

    env = os.environ.copy()
    env["CODEX_HOME"] = str(profile_home)
    subprocess.Popen(  # pylint: disable=consider-using-with
        [codex_bin(), "app", target_workspace],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    print(f"[OK] Relaunch command issued with workspace `{target_workspace}`.")


def command_switch(args: argparse.Namespace) -> int:
    alias = validate_alias(args.name)
    manifest = load_manifest()
    profiles = manifest["profiles"]
    if alias not in profiles:
        raise WsctlError(f"Profile `{alias}` not found. Use register first.")

    profile = profiles[alias]
    profile_home = Path(profile["home"]).expanduser().resolve()
    if not profile_home.exists():
        raise WsctlError(f"Profile home does not exist: {profile_home}")

    logged_in, status = login_status(profile_home)
    if not logged_in:
        raise WsctlError(
            f"Profile `{alias}` is not logged in. Run register for this alias. status={status}"
        )

    if args.workspace_path:
        profile["workspace_path"] = resolve_workspace_path(args.workspace_path)

    profile["last_switched_at"] = now_iso()
    manifest["current"] = alias
    save_manifest(manifest)
    write_runtime_wrapper()

    if args.no_restart:
        target_workspace = profile.get("workspace_path") or "."
        print("[OK] Switched manifest current profile without desktop restart.")
        print("Manual launch command:")
        print(
            f"  CODEX_HOME={shlex.quote(str(profile_home))} codex app {shlex.quote(str(target_workspace))}"
        )
    else:
        restart_codex_desktop(profile_home, profile.get("workspace_path"))

    print(f"[OK] Current profile is now `{alias}`.")
    return 0


def command_list(_: argparse.Namespace) -> int:
    manifest = load_manifest()
    current = manifest.get("current")
    profiles = manifest["profiles"]
    if not profiles:
        print("[INFO] No profiles registered.")
        return 0

    print("Alias\tCurrent\tLoggedIn\tWorkspacePath\tHome")
    for alias in sorted(profiles.keys()):
        profile = profiles[alias]
        logged_in, _ = login_status(Path(profile["home"]))
        marker = "yes" if alias == current else "no"
        workspace = profile.get("workspace_path") or "-"
        print(f"{alias}\t{marker}\t{'yes' if logged_in else 'no'}\t{workspace}\t{profile['home']}")
    return 0


def command_current(_: argparse.Namespace) -> int:
    manifest = load_manifest()
    current = manifest.get("current")
    if not current:
        raise WsctlError("No current profile. Use `switch` or `register --set-current` first.")
    profiles = manifest["profiles"]
    if current not in profiles:
        raise WsctlError(f"Current profile `{current}` is missing from profiles map.")
    profile = profiles[current]
    logged_in, _ = login_status(Path(profile["home"]))
    print(f"alias: {current}")
    print(f"home: {profile['home']}")
    print(f"workspace_path: {profile.get('workspace_path') or '-'}")
    print(f"created_at: {profile.get('created_at')}")
    print(f"last_switched_at: {profile.get('last_switched_at') or '-'}")
    print(f"logged_in: {'yes' if logged_in else 'no'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Fast workspace switching for Codex via isolated CODEX_HOME profiles."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    init_cmd = sub.add_parser("init", help="Initialize ~/.codex-workspaces and manifest.json.")
    init_cmd.set_defaults(func=command_init)

    doctor_cmd = sub.add_parser("doctor", help="Validate required binaries, manifest, links, permissions.")
    doctor_cmd.set_defaults(func=command_doctor)

    register_cmd = sub.add_parser("register", help="Create profile, login with device-auth, and persist metadata.")
    register_cmd.add_argument("--name", required=True, help="Profile alias, e.g. team-a.")
    register_cmd.add_argument(
        "--workspace-path", help="Default workspace path used by `switch` for desktop launch."
    )
    register_cmd.add_argument(
        "--set-current", action="store_true", help="Set this profile as current after successful register."
    )
    register_cmd.set_defaults(func=command_register)

    list_cmd = sub.add_parser("list", help="List registered profiles.")
    list_cmd.set_defaults(func=command_list)

    current_cmd = sub.add_parser("current", help="Show current profile details.")
    current_cmd.set_defaults(func=command_current)

    switch_cmd = sub.add_parser("switch", help="Switch current profile and restart Codex desktop by default.")
    switch_cmd.add_argument("--name", required=True, help="Profile alias.")
    switch_cmd.add_argument(
        "--workspace-path",
        help="Optional workspace path override to store for this profile before switching.",
    )
    switch_cmd.add_argument(
        "--no-restart",
        action="store_true",
        help="Only switch manifest current profile; do not restart desktop automatically.",
    )
    switch_cmd.set_defaults(func=command_switch)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return args.func(args)
    except WsctlError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("[ERROR] Interrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
