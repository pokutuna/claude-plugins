#!/usr/bin/env bash
# Play a bell sound corresponding to the current herdr tab position, tmux window
# index, or Rex tab position.
# Falls back to bell_0.wav if in none of them or the index is out of range.
# Supports macOS (afplay) and Linux (paplay, aplay, pw-play).

set -euo pipefail

SOUNDS_DIR="$(cd "$(dirname "$0")/../sounds" && pwd)"
MAX_INDEX=21

# Print the position (1-based) of this pane's herdr tab, counted across all
# workspaces in sidebar order. This matches a tmux window index, where every
# window in the session gets its own number.
# HERDR_TAB_ID is fixed when the pane starts and goes stale if the pane is
# moved, so look up the pane's current tab first.
herdr_tab_index() {
    command -v jq &>/dev/null || return 1
    local tab
    tab=$(herdr pane get "$HERDR_PANE_ID" 2>/dev/null | jq -r '.result.pane.tab_id // empty')
    [ -n "$tab" ] || return 1
    # `herdr tab list` returns tabs in on-screen order within each workspace.
    # A tab's `number` field is not its position, so use the list order instead.
    jq -n -r --arg t "$tab" \
        --argjson ws "$(herdr workspace list 2>/dev/null)" \
        --argjson tabs "$(herdr tab list 2>/dev/null)" '
        ($ws.result.workspaces | map({key: .workspace_id, value: .number}) | from_entries) as $wsnum
        | $tabs.result.tabs
        | to_entries
        | sort_by($wsnum[.value.workspace_id], .key)
        | map(.value.tab_id)
        | index($t) // empty
        | . + 1'
}

# Print the position (1-based) of this pane's Rex tab, counted across all
# sessions in session order, like herdr_tab_index above.
# In the rex CLI a tab is a window and a pane is a block. REX_BLOCK stays valid
# when the pane's tab moves, so look up the tab that holds it now.
rex_tab_index() {
    command -v jq &>/dev/null || return 1
    local window session w pos=0
    window=$(rex block inspect "$REX_BLOCK" --json 2>/dev/null | jq -r '.block.window_id // empty')
    [ -n "$window" ] || return 1
    # `rex ls` prints sessions in session order, and `rex window ls` prints a
    # session's tabs in tab order.
    for session in $(rex ls -q --short=false 2>/dev/null); do
        for w in $(rex window ls -s "$session" -q --short=false 2>/dev/null); do
            pos=$((pos + 1))
            if [ "$w" = "$window" ]; then
                echo "$pos"
                return 0
            fi
        done
    done
    return 1
}

# Determine the window index: herdr tab position, then tmux window index, then
# Rex tab position. The inner multiplexer is checked first: herdr runs inside
# tmux or Rex, and tmux runs inside Rex.
INDEX=""
if [ "${HERDR_ENV:-}" = "1" ] && [ -n "${HERDR_PANE_ID:-}" ] && command -v herdr &>/dev/null; then
    INDEX=$(herdr_tab_index 2>/dev/null || true)
fi
if [ -z "$INDEX" ] && command -v tmux &>/dev/null && [ -n "${TMUX:-}" ] && [ -n "${TMUX_PANE:-}" ]; then
    INDEX=$(tmux display-message -t "$TMUX_PANE" -p '#{window_index}' 2>/dev/null || true)
fi
if [ -z "$INDEX" ] && [ -n "${REX_BLOCK:-}" ] && command -v rex &>/dev/null; then
    INDEX=$(rex_tab_index 2>/dev/null || true)
fi
INDEX=${INDEX:-0}

# Clamp to valid range
if [ "$INDEX" -gt "$MAX_INDEX" ] 2>/dev/null; then
    INDEX=$MAX_INDEX
fi

WAV="${SOUNDS_DIR}/bell_${INDEX}.wav"
if [ ! -f "$WAV" ]; then
    WAV="${SOUNDS_DIR}/bell_0.wav"
fi

# Play with available command
if command -v afplay &>/dev/null; then
    afplay "$WAV" &
elif command -v paplay &>/dev/null; then
    paplay "$WAV" &
elif command -v pw-play &>/dev/null; then
    pw-play "$WAV" &
elif command -v aplay &>/dev/null; then
    aplay -q "$WAV" &
fi
