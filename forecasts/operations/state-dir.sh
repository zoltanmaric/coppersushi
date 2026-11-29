#!/bin/sh
# Locate the existing deployment shared by all linked worktrees.
set -eu
common=$(git rev-parse --path-format=absolute --git-common-dir)
state_dir="$(dirname "$common")/forecasts/infra/aws/.state"
if [ ! -s "$state_dir/terraform.tfstate" ] || [ ! -s "$state_dir/terraform.tfvars.json" ]; then
    echo "Missing existing forecast state or variables in $state_dir. Recover the authoritative deployment files before planning." >&2
    exit 1
fi
printf '%s\n' "$state_dir"
