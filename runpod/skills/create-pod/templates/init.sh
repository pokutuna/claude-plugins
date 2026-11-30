#!/bin/bash
# RunPod init script - runs on SSH connect (via create_pod.py --ssh)
# Customize for your project.
#
# This script runs interactively (output is visible).
# The pod's default startup command is NOT affected.
#
# Put here what the container disk loses on every pod stop or recreate:
# apt packages, pip installs into the system python, ~/.config/gh.
# Things that live on the Network Volume (/workspace) — tools, data, models —
# only need to be set up once per Volume; keep them out of this script.
#
# Initialization flag: skips re-init on later SSH connections to the same pod.
# It lives on the container disk, not on the Volume: a flag on /workspace would
# survive into the next pod and skip init there, although that pod's container
# disk has none of the packages installed.
# To re-initialize: rm /root/.runpod-init/done
set -euo pipefail

INIT_FLAG="/root/.runpod-init/done"

if [ -f "$INIT_FLAG" ]; then
  echo "Already initialized: $(tr '\n' ' ' < "$INIT_FLAG")"
  exit 0
fi

echo "=== Initializing ==="

# --- Git credentials (requires gh CLI) ---
# gh reads GH_TOKEN, not GITHUB_TOKEN
# export GH_TOKEN="${GH_TOKEN:-${GITHUB_TOKEN:-}}"
# gh auth setup-git
# gh api user --jq '.login' | xargs git config --global user.name
# gh api user --jq '.email' | xargs git config --global user.email

# --- Sync repository ---
# cd "$PROJECT_ROOT"
# git fetch
# git reset --hard origin/main

# --- Install dependencies ---
# uv sync

# --- Project-specific setup ---
# Add your initialization steps here

# Record what this init ran against (HEAD is empty outside a git repo)
mkdir -p "$(dirname "$INIT_FLAG")"
{
  echo "head=$(git -C "${PROJECT_ROOT:-.}" rev-parse HEAD 2>/dev/null || true)"
  echo "pod=${RUNPOD_POD_ID:-unknown}"
  echo "at=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
} > "$INIT_FLAG"
echo "=== Done ==="
