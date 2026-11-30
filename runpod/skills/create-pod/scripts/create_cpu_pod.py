#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""
RunPod CPU Pod Creation Script

Reads config from runpod.toml (same format as GPU pod) and creates a CPU pod
via the RunPod REST API v2 (POST https://api.runpod.io/v2/pods).
`runpodctl pod create --compute-type cpu` (3.1.1) exists but has no flags for the
CPU flavor or vCPU count, so it cannot request e.g. cpu3g with 4 vCPUs.

Reuses [volume], [init], [env] sections from runpod.toml.
GPU-specific fields (gpu_type, gpu_count) are ignored.

Usage:
  uv run --script create_cpu_pod.py                 # Create a CPU pod
  uv run --script create_cpu_pod.py --ssh            # Create and SSH connect
  uv run --script create_cpu_pod.py --dry-run        # Show request body only
  uv run --script create_cpu_pod.py -c other.toml    # Use a different config
"""

from __future__ import annotations

import argparse
import json
import os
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

CPU_DEFAULTS = {
    "cpu_flavor": "cpu3c",
    "vcpu_count": 2,
    "container_disk_size": 20,
    "image": "runpod/base:1.0.2-ubuntu2404",
    "ports": ["22/tcp"],
    "secure_cloud": True,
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

    config.setdefault("pod", {})
    config.setdefault("volume", {})
    config.setdefault("init", {})
    config.setdefault("env", {})

    return config


def get_api_key() -> str:
    key = os.environ.get("RUNPOD_API_KEY")
    if key:
        return key

    config_path = Path.home() / ".runpod" / "config.toml"
    if config_path.exists():
        with open(config_path, "rb") as f:
            config = tomllib.load(f)
        key = config.get("apikey") or config.get("default", {}).get("api_key")
        if key:
            return key

    print(
        "Error: RUNPOD_API_KEY not set and not found in ~/.runpod/config.toml",
        file=sys.stderr,
    )
    sys.exit(1)


def build_request_body(config: dict, args: argparse.Namespace) -> dict:
    pod = config["pod"]
    volume = config.get("volume", {})
    env_config = config.get("env", {})

    name = args.name or pod.get("name", "cpu-pod")
    image = args.image or pod.get("image", CPU_DEFAULTS["image"])
    cpu_flavor = args.cpu_flavor or pod.get("cpu_flavor", CPU_DEFAULTS["cpu_flavor"])
    vcpu_count = args.vcpu or pod.get("vcpu_count", CPU_DEFAULTS["vcpu_count"])
    # CPU pods have a max container disk of 20GB (API rejects larger values)
    container_disk = min(
        pod.get("container_disk_size", CPU_DEFAULTS["container_disk_size"]),
        20,
    )
    ports = pod.get("ports", CPU_DEFAULTS["ports"])
    secure_cloud = pod.get("secure_cloud", CPU_DEFAULTS["secure_cloud"])

    body: dict = {
        "name": name,
        "image": image,
        "cpu": {"id": cpu_flavor, "vcpuCount": vcpu_count},
        "disk": container_disk,
        "ports": ports,
        "cloud": "SECURE" if secure_cloud else "COMMUNITY",
        "startSsh": True,
    }

    datacenter_id = (
        args.datacenter if args.datacenter is not None else pod.get("datacenter_id")
    )
    if datacenter_id:
        body["dataCenterIds"] = [datacenter_id]

    network_volume_id = volume.get("network_volume_id")
    if network_volume_id:
        body["mounts"] = {
            "network": [
                {
                    "volumeId": network_volume_id,
                    "path": volume.get("volume_path", "/workspace"),
                }
            ]
        }
    elif volume.get("volume_size", 0) > 0:
        # API v2 rejects a pod-local persistent volume for CPU pods.
        print(
            "Warning: volume.volume_size is ignored for CPU pods (API v2 does not support it)",
            file=sys.stderr,
        )

    if env_config:
        env_dict = {}
        for key, value in env_config.items():
            env_dict[key] = str(value)
        quota_gb = volume.get("quota_gb")
        if quota_gb is not None:
            env_dict.setdefault("WORKSPACE_QUOTA_GB", str(quota_gb))
        body["env"] = env_dict

    return body


def create_pod_api(body: dict, api_key: str) -> dict:
    url = "https://api.runpod.io/v2/pods"
    data = json.dumps(body).encode()
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        error_body = e.read().decode()
        print(f"Error: API returned {e.code}", file=sys.stderr)
        print(error_body, file=sys.stderr)
        sys.exit(1)


def print_pod_summary(body: dict) -> None:
    print("Creating RunPod CPU instance...")
    print(f"  Name: {body['name']}")
    print(f"  CPU Flavor: {body['cpu']['id']}")
    print(f"  vCPUs: {body['cpu']['vcpuCount']}")
    print(f"  Image: {body['image']}")
    print(f"  Container Disk: {body['disk']}GB")
    if body.get("dataCenterIds"):
        print(f"  Datacenter: {body['dataCenterIds'][0]}")
    for mount in body.get("mounts", {}).get("network", []):
        print(f"  Network Volume: {mount['volumeId']} -> {mount['path']}")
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
    init_config = config.get("init", {})
    script_path = init_config.get("script")
    commands = init_config.get("commands", [])

    if not script_path and not commands:
        return None

    parts: list[str] = []
    # set -a exports the RunPod env vars so child processes (the init script) see them.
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
    parser = argparse.ArgumentParser(
        description="Create a RunPod CPU pod from runpod.toml"
    )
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
    parser.add_argument("--image", help="Override container image")
    parser.add_argument("--datacenter", help="Override datacenter ID")
    parser.add_argument(
        "--cpu-flavor",
        help="CPU flavor ID (default: cpu3c)",
        choices=["cpu3c", "cpu3g", "cpu3m", "cpu5c", "cpu5g", "cpu5m"],
    )
    parser.add_argument(
        "--vcpu", type=int, help="Number of vCPUs, a power of two (default: 2)"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Print request body without executing"
    )
    args = parser.parse_args()

    api_key = get_api_key()
    config_path = find_config(args.config)
    config = load_config(config_path)
    config_dir = config_path.parent

    body = build_request_body(config, args)

    if args.dry_run:
        print(json.dumps(body, indent=2))
        return

    print_pod_summary(body)
    result = create_pod_api(body, api_key)

    pod_id = result.get("id")
    if not pod_id:
        print("Failed to create pod or parse pod ID.", file=sys.stderr)
        print(json.dumps(result, indent=2), file=sys.stderr)
        sys.exit(1)

    cost = result.get("cost", "?")
    print(f'Pod created: "{pod_id}" for ${cost} / hr')
    print("Check status: runpodctl pod list")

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
