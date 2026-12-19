#!/usr/bin/env bash
set -euo pipefail

if [ "${SANDBOX_MODE:-isolate}" = "isolate" ] && [ -f /sys/fs/cgroup/cgroup.controllers ]; then
    CGROUP_ROOT="/sys/fs/cgroup/reejudge_isolate_${ISOLATE_BOX_ID_OFFSET:-0}"
    mkdir -p /run/isolate "$CGROUP_ROOT"

    for ctrl in cpuset cpu memory pids; do
        if grep -qw "$ctrl" /sys/fs/cgroup/cgroup.controllers 2>/dev/null; then
            echo "+$ctrl" > /sys/fs/cgroup/cgroup.subtree_control 2>/dev/null || true
        fi
    done

    for ctrl in cpuset cpu memory pids; do
        if grep -qw "$ctrl" "$CGROUP_ROOT/cgroup.controllers" 2>/dev/null; then
            echo "+$ctrl" > "$CGROUP_ROOT/cgroup.subtree_control" 2>/dev/null || true
        fi
    done

    printf '%s\n' "$CGROUP_ROOT" > /run/isolate/cgroup
fi

exec /usr/local/bin/reejudge-worker "$@"
