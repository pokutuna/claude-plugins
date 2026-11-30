#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""
RunPod Pod Creation Script

Reads config from runpod.toml and runs `runpodctl pod create`.
With --ssh, automatically waits and connects via SSH after creation.

Requires runpodctl >= 3.1.1. RunPod retired REST API v1 on 2026-11-15, and
runpodctl 2.x fails on `pod list` with `lookup rest.runpod.io: no such host`.

Usage:
  uv run --script create_pod.py                # Create a pod
  uv run --script create_pod.py --ssh           # Create and SSH connect
  uv run --script create_pod.py --dry-run       # Show command only
  uv run --script create_pod.py -c other.toml   # Use a different config
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

DEFAULTS = {
    "pod": {
        "container_disk_size": 20,
        "gpu_count": 1,
        "secure_cloud": True,
        "ports": ["22/tcp"],
    },
    "volume": {
        "volume_path": "/workspace",
    },
}


def find_config(config_path: str | None) -> Path:
    if config_path:
        p = Path(config_path)
        if not p.exists():
            print(f"Error: Config file not found: {p}", file=sys.stderr)
            sys.exit(1)
        return p

    p = Path.cwd() / "runpod.toml"
    if p.exists():
        return p

    print("Error: runpod.toml not found in current directory", file=sys.stderr)
    print("Use --config to specify the path", file=sys.stderr)
    sys.exit(1)


def load_config(config_path: Path) -> dict:
    with open(config_path, "rb") as f:
        config = tomllib.load(f)

    for section, defaults in DEFAULTS.items():
        if section not in config:
            config[section] = {}
        for key, value in defaults.items():
            config[section].setdefault(key, value)

    config.setdefault("init", {})
    config.setdefault("env", {})

    pod = config.get("pod", {})
    missing = [f"pod.{f}" for f in ("name", "gpu_type", "image") if not pod.get(f)]
    if missing:
        print(
            f"Error: Missing required fields in {config_path}: {', '.join(missing)}",
            file=sys.stderr,
        )
        sys.exit(1)

    if pod.get("stop_after"):
        print(
            f"Error: pod.stop_after in {config_path} is no longer supported: "
            "runpodctl >= 3 has no --stop-after flag. Remove it and stop the pod yourself.",
            file=sys.stderr,
        )
        sys.exit(1)

    return config


def build_env_vars(config: dict) -> dict[str, str]:
    env = {key: str(value) for key, value in config.get("env", {}).items()}

    quota_gb = config.get("volume", {}).get("quota_gb")
    if quota_gb is not None:
        env.setdefault("WORKSPACE_QUOTA_GB", str(quota_gb))

    return env


def build_create_command(config: dict, env_dict: dict[str, str]) -> list[str]:
    pod = config["pod"]
    volume = config.get("volume", {})

    cmd = [
        "runpodctl",
        "pod",
        "create",
        "--name",
        pod["name"],
        "--gpu-id",
        pod["gpu_type"],
        "--image",
        pod["image"],
        "--container-disk-in-gb",
        str(pod["container_disk_size"]),
    ]

    if pod.get("gpu_count", 1) > 1:
        cmd += ["--gpu-count", str(pod["gpu_count"])]

    if pod.get("datacenter_id"):
        cmd += ["--data-center-ids", pod["datacenter_id"]]

    cmd += ["--cloud-type", "SECURE" if pod.get("secure_cloud") else "COMMUNITY"]

    network_volume_id = volume.get("network_volume_id")
    if network_volume_id:
        cmd += [
            "--network-volume-id",
            network_volume_id,
            "--volume-mount-path",
            volume.get("volume_path", "/workspace"),
        ]

    ports = pod.get("ports", ["22/tcp"])
    if ports:
        cmd += ["--ports", ",".join(ports)]

    startup_command = pod.get("startup_command")
    if startup_command:
        cmd += ["--docker-args", startup_command]

    if env_dict:
        cmd += ["--env", json.dumps(env_dict)]

    return cmd


# Substrings in runpodctl stderr that indicate the pod was NOT created and a retry
# may succeed (typically stock exhaustion). Case-insensitive match.
RETRYABLE_ERROR_PATTERNS = (
    "no longer any instances available",
    "no instances available",
    "out of stock",
    "out of capacity",
    "no available gpus",
    "no capacity",
)


def parse_pod_id(stdout: str) -> str | None:
    try:
        data = json.loads(stdout)
        pod_id = data.get("id") or data.get("pod", {}).get("id")
        if pod_id:
            return pod_id
    except json.JSONDecodeError:
        pass

    match = re.search(r'pod "([a-z0-9]+)"', stdout)
    return match.group(1) if match else None


def create_pod(
    cmd: list[str], *, verbose: bool = True
) -> tuple[str | None, str | None]:
    """Run pod create. Returns (pod_id, retry_reason).

    - pod_id present: success.
    - retry_reason present: retryable failure (stock exhaustion), pod NOT created.
    - both None: unknown failure, do not retry.
    """
    result = subprocess.run(cmd, capture_output=True, text=True)
    output = result.stdout + result.stderr
    if verbose:
        print(output.rstrip())

    pod_id = parse_pod_id(result.stdout)
    if pod_id:
        return pod_id, None

    haystack = output.lower()
    for pattern in RETRYABLE_ERROR_PATTERNS:
        if pattern in haystack:
            return None, pattern

    # Unknown failure (not stock exhaustion): likely a config error such as a
    # bad gpu-id or image. Show the raw output even on quiet retries so the
    # cause is visible, then stop without retrying.
    if not verbose:
        print(output.rstrip(), file=sys.stderr)
    return None, None


def find_existing_pod(name: str) -> str | None:
    """Return the id of a RUNNING pod with the given name, or None."""
    result = subprocess.run(
        ["runpodctl", "pod", "list", "--name", name],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return None
    try:
        pods = json.loads(result.stdout)
    except json.JSONDecodeError:
        return None
    if not isinstance(pods, list):
        return None
    for pod in pods:
        if pod.get("desiredStatus") in ("RUNNING", "PROVISIONING"):
            return pod.get("id")
    return None


def print_pod_summary(config: dict) -> None:
    pod = config["pod"]
    volume = config.get("volume", {})

    print("Creating RunPod instance...")
    print(f"  Name: {pod['name']}")
    print(f"  GPU: {pod['gpu_type']}")
    if pod.get("datacenter_id"):
        print(f"  Datacenter: {pod['datacenter_id']}")
    print(f"  Image: {pod['image']}")
    if volume.get("network_volume_id"):
        print(
            f"  Network Volume: {volume['network_volume_id']} -> {volume.get('volume_path', '/workspace')}"
        )
    print()


DEFAULT_SSH_KEY = Path.home() / ".runpod" / "ssh" / "RunPod-Key-Go"
DEFAULT_GRAPHQL_URL = "https://api.runpod.io/graphql"


def get_api_credentials() -> tuple[str, str] | None:
    """Return (api_key, graphql_url) from env or ~/.runpod/config.toml."""
    key = os.environ.get("RUNPOD_API_KEY")
    url = None
    config_path = Path.home() / ".runpod" / "config.toml"
    if config_path.exists():
        with open(config_path, "rb") as f:
            config = tomllib.load(f)
        key = key or config.get("apikey")
        url = config.get("apiurl")
    if not key:
        return None
    return key, url or DEFAULT_GRAPHQL_URL


def query_ssh_endpoint(pod_id: str) -> tuple[str, int] | None:
    """Return the public (ip, port) mapped to port 22 from GraphQL pod.runtime.ports."""
    creds = get_api_credentials()
    if not creds:
        return None
    api_key, url = creds
    query = (
        "query($p: String!) { pod(input: {podId: $p}) "
        "{ runtime { ports { ip privatePort publicPort type isIpPublic } } } }"
    )
    req = urllib.request.Request(
        url,
        data=json.dumps({"query": query, "variables": {"p": pod_id}}).encode(),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read())
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return None
    runtime = ((data.get("data") or {}).get("pod") or {}).get("runtime") or {}
    for port in runtime.get("ports") or []:
        if (
            port.get("privatePort") == 22
            and port.get("type") == "tcp"
            and port.get("isIpPublic") is not False
            and port.get("ip")
            and port.get("publicPort")
        ):
            return port["ip"], int(port["publicPort"])
    return None


def ssh_banner_ready(host: str, port: int, timeout: float = 5) -> bool:
    """True when host:port answers with an SSH banner (no key or handshake needed)."""
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            return sock.recv(4).startswith(b"SSH-")
    except OSError:
        return False


def resolve_ssh_command(pod_id: str) -> list[str] | None:
    """Return the ssh command for the pod, or None if it is not reachable yet.

    `runpodctl ssh info` (3.1.1) can keep returning `pod not ready: no container
    reported yet` for a pod that already accepts SSH, because runtimeStatus stays
    `initializing`. When it has no ssh_command, build one from the GraphQL
    pod.runtime.ports instead.
    """
    info: dict = {}
    if shutil.which("runpodctl"):
        result = subprocess.run(
            ["runpodctl", "ssh", "info", pod_id],
            capture_output=True,
            text=True,
        )
        try:
            parsed = json.loads(result.stdout)
            if isinstance(parsed, dict):
                info = parsed
        except json.JSONDecodeError:
            pass
        if result.returncode == 0 and info.get("ssh_command"):
            return shlex.split(info["ssh_command"])

    key_path = (info.get("ssh_key") or {}).get("path") or str(DEFAULT_SSH_KEY)
    if not Path(key_path).exists():
        return None
    endpoint = query_ssh_endpoint(pod_id)
    if not endpoint or not ssh_banner_ready(*endpoint):
        return None
    host, port = endpoint
    return ["ssh", "-i", key_path, f"root@{host}", "-p", str(port)]


def wait_for_ssh(
    pod_id: str, timeout: int = 300, interval: int = 5
) -> list[str] | None:
    start = time.time()
    while time.time() - start < timeout:
        ssh_cmd = resolve_ssh_command(pod_id)
        if ssh_cmd:
            print()
            return ssh_cmd

        elapsed = int(time.time() - start)
        print(f"  Not ready yet... ({elapsed}s/{timeout}s)", file=sys.stderr)
        time.sleep(interval)

    return None


def build_remote_command(config: dict, config_dir: Path) -> str | None:
    """Build a remote command string from init config."""
    init_config = config.get("init", {})
    script_path = init_config.get("script")
    commands = init_config.get("commands", [])

    has_init = script_path or commands
    if not has_init:
        return None

    parts: list[str] = []

    # Load RunPod env vars (.bashrc is not sourced for SSH remote commands).
    # set -a exports them so child processes (the init script) see them too.
    parts.append("set -a; . /etc/rp_environment 2>/dev/null; set +a")

    if script_path:
        full_path = config_dir / script_path
        if not full_path.exists():
            print(f"Error: Init script not found: {full_path}", file=sys.stderr)
            sys.exit(1)
        escaped = shlex.quote(full_path.read_text())
        parts.append(f"bash -c {escaped}")

    for cmd in commands:
        parts.append(cmd)

    # Stay in an interactive shell after init
    parts.append("exec bash -i")
    return " && ".join(parts)


def build_ssh_args(ssh_cmd: list[str], remote_command: str | None) -> list[str]:
    if not remote_command:
        return ssh_cmd
    return [*ssh_cmd, "-t", remote_command]


def ssh_in_tmux_window(ssh_cmd: list[str], remote_command: str | None) -> None:
    """Open a new local tmux window running SSH and report its index/id.

    Runs SSH as the window's own command in a single `tmux new-window`
    invocation, so there is no separate send-keys step that could race against
    other processes creating/closing windows in between. After SSH exits we drop
    into an interactive shell so the window stays open.
    """
    args = build_ssh_args(ssh_cmd, remote_command)
    window_cmd = f'{shlex.join(args)}; exec "${{SHELL:-/bin/sh}}"'
    # -P -F prints the new window's index/id so we can report the exact target.
    result = subprocess.run(
        [
            "tmux",
            "new-window",
            "-P",
            "-F",
            "#{window_index}\t#{window_id}",
            "sh",
            "-c",
            window_cmd,
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        print(
            f"Warning: Failed to open tmux window: {result.stderr.strip()}\n"
            "Falling back to direct SSH.",
            file=sys.stderr,
        )
        os.execvp(args[0], args)
    window_index, sep, window_id = result.stdout.strip().partition("\t")
    if not sep:
        # Unexpected -P output; the window exists but we can't report a target.
        print("Opened SSH connection in a new tmux window.")
        return
    print(f"Opened SSH connection in tmux window {window_index} ({window_id}).")
    # window_id (@N) is stable across renumbering/close; prefer it for attaching.
    print(f"Attach with: tmux select-window -t {window_id}")


def in_herdr() -> bool:
    """True inside a herdr-managed pane.

    Checked before tmux because herdr is the inner multiplexer when both are used.
    """
    return os.environ.get("HERDR_ENV") == "1" and shutil.which("herdr") is not None


def ssh_in_herdr_tab(ssh_cmd: list[str], remote_command: str | None) -> None:
    """Open a new tab in the current herdr workspace running SSH and report its id.

    `herdr pane run` types the command into the tab's shell, and macOS rejects
    a line longer than the terminal's input limit; the remote command embeds the
    whole init script. So the SSH command goes into a temporary script that
    deletes itself on start, and only `sh <script>` is typed. The tab's shell
    stays open after SSH exits.
    """
    args = build_ssh_args(ssh_cmd, remote_command)
    fd, script = tempfile.mkstemp(prefix="runpod-ssh-", suffix=".sh")
    with os.fdopen(fd, "w") as f:
        f.write(f'rm -f -- "$0"\n{shlex.join(args)}\n')

    create_args = ["herdr", "tab", "create", "--cwd", os.getcwd(), "--focus"]
    if workspace := os.environ.get("HERDR_WORKSPACE_ID"):
        create_args += ["--workspace", workspace]
    created = subprocess.run(create_args, capture_output=True, text=True)
    tab_id = pane_id = None
    if created.returncode == 0:
        result = json.loads(created.stdout).get("result", {})
        tab_id = result.get("tab", {}).get("tab_id")
        pane_id = result.get("root_pane", {}).get("pane_id")
    error = created.stderr.strip() or created.stdout.strip()
    if pane_id:
        run = subprocess.run(
            ["herdr", "pane", "run", pane_id, f"sh {shlex.quote(script)}"],
            capture_output=True,
            text=True,
        )
        if run.returncode == 0:
            print(f"Opened SSH connection in herdr tab {tab_id} (pane {pane_id}).")
            print(f"Focus with: herdr tab focus {tab_id}")
            return
        error = run.stderr.strip()

    Path(script).unlink(missing_ok=True)
    print(
        f"Warning: Failed to open herdr tab: {error}\nFalling back to direct SSH.",
        file=sys.stderr,
    )
    os.execvp(args[0], args)


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a RunPod pod from runpod.toml")
    parser.add_argument(
        "--config",
        "-c",
        metavar="PATH",
        help="Path to runpod.toml (default: ./runpod.toml)",
    )
    parser.add_argument(
        "--ssh", action="store_true", help="Wait for pod and connect via SSH"
    )
    parser.add_argument("--name", help="Override pod name")
    parser.add_argument("--gpu", help="Override GPU type")
    parser.add_argument("--datacenter", help="Override datacenter ID")
    parser.add_argument(
        "--jupyter",
        action="store_true",
        help="Expose the Jupyter HTTP port and print its proxy URL",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Print command without executing"
    )
    parser.add_argument(
        "--retry",
        action="store_true",
        help="Retry on stock-exhaustion errors until a pod is acquired",
    )
    parser.add_argument(
        "--retry-interval",
        type=int,
        default=60,
        help="Seconds between retries (default: 60, min: 30)",
    )
    parser.add_argument(
        "--retry-max",
        type=int,
        default=20,
        help="Max retry attempts (default: 20)",
    )
    parser.add_argument(
        "--allow-duplicate",
        action="store_true",
        help="Create even if a pod with the same name is already running",
    )
    args = parser.parse_args()

    if args.retry_interval < 30:
        print(
            "Error: --retry-interval must be >= 30 seconds (rate limit safety)",
            file=sys.stderr,
        )
        sys.exit(1)

    if not shutil.which("runpodctl"):
        print(
            "Error: runpodctl not found. Install: https://github.com/runpod/runpodctl",
            file=sys.stderr,
        )
        sys.exit(1)

    config_path = find_config(args.config)
    config = load_config(config_path)
    config_dir = config_path.parent

    if args.name:
        config["pod"]["name"] = args.name
    if args.gpu:
        config["pod"]["gpu_type"] = args.gpu
    if args.datacenter:
        config["pod"]["datacenter_id"] = args.datacenter

    if args.jupyter and "8888/http" not in config["pod"]["ports"]:
        config["pod"]["ports"] = [*config["pod"]["ports"], "8888/http"]

    env_vars = build_env_vars(config)
    cmd = build_create_command(config, env_vars)

    if args.dry_run:
        print(shlex.join(cmd))
        return

    print_pod_summary(config)

    if not args.allow_duplicate:
        existing = find_existing_pod(config["pod"]["name"])
        if existing:
            print(
                f"Error: pod with name '{config['pod']['name']}' is already running (id: {existing})",
                file=sys.stderr,
            )
            print(
                f"  Connect: runpodctl ssh info {existing}\n"
                f"  Or pass --allow-duplicate to create another",
                file=sys.stderr,
            )
            sys.exit(1)

    pod_id: str | None = None
    attempt = 1
    while True:
        if attempt > 1:
            print(f"\nAttempt {attempt}/{args.retry_max}...")
        # Show full output only on the first attempt and the final attempt;
        # quiet intermediate retries to keep the log readable.
        verbose = attempt == 1 or attempt == args.retry_max or not args.retry
        pod_id, retry_reason = create_pod(cmd, verbose=verbose)

        if pod_id:
            break

        if not args.retry or not retry_reason or attempt >= args.retry_max:
            if retry_reason and attempt >= args.retry_max:
                print(
                    f"Failed: retry limit reached ({args.retry_max} attempts), last reason: {retry_reason}",
                    file=sys.stderr,
                )
            elif not retry_reason:
                print("Failed to create pod or parse pod ID.", file=sys.stderr)
            else:
                print(
                    f"Failed: {retry_reason} (pass --retry to keep trying)",
                    file=sys.stderr,
                )
            sys.exit(1)

        print(
            f"  Stock unavailable ({retry_reason!r}), retrying in {args.retry_interval}s "
            f"(attempt {attempt}/{args.retry_max})...",
            file=sys.stderr,
        )
        try:
            time.sleep(args.retry_interval)
        except KeyboardInterrupt:
            print("\nAborted by user.", file=sys.stderr)
            sys.exit(130)
        attempt += 1

    print()
    print(f"Pod created: {pod_id}")
    print("Check status: runpodctl pod list")
    if args.jupyter:
        jupyter_url = f"https://{pod_id}-8888.proxy.runpod.net"
        token = config.get("env", {}).get("JUPYTER_PASSWORD")
        if token:
            jupyter_url += f"/?token={token}"
        print(f"Jupyter: {jupyter_url}")

    if not args.ssh:
        return

    print()
    print("Waiting for SSH to become available...")
    ssh_cmd = wait_for_ssh(pod_id)

    if not ssh_cmd:
        print(
            f"Timed out. The pod is still running (billing). Try: runpodctl ssh info {pod_id}",
            file=sys.stderr,
        )
        sys.exit(1)

    remote_command = build_remote_command(config, config_dir)
    use_tmux = config.get("init", {}).get("tmux_window", False)

    if remote_command:
        reconnect_args = build_ssh_args(ssh_cmd, remote_command)
        print(f"Reconnect: {shlex.join(reconnect_args)}")
        print()

    if use_tmux and in_herdr():
        ssh_in_herdr_tab(ssh_cmd, remote_command)
    elif use_tmux:
        ssh_in_tmux_window(ssh_cmd, remote_command)
    else:
        exec_args = build_ssh_args(ssh_cmd, remote_command)
        print(f"Connecting: {shlex.join(exec_args)}")
        os.execvp(exec_args[0], exec_args)


if __name__ == "__main__":
    main()
