#!/bin/sh
set -eu
umask 077
source_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
skill_root=${1:-"$HOME/.agents/skills"}
target="$skill_root/agent-resource-manager"
[ "$(uname -s)" = Darwin ] || { echo 'This release supports macOS.' >&2; exit 1; }
python3 -c 'import sys; sys.exit(sys.version_info < (3,9))'
mkdir -p "$skill_root"
if [ -e "$target" ] || [ -L "$target" ]; then
  echo 'Existing Agent Resource Manager installation. No files replaced.' >&2
  exit 1
fi
stage=$(mktemp -d "$skill_root/.agent-resource-manager.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
cp -R "$source_dir/SKILL.md" "$source_dir/agents" "$source_dir/scripts" \
  "$source_dir/references" "$stage/"
[ -s "$stage/SKILL.md" ] && [ -x "$stage/scripts/arm.py" ]
python3 - "$stage" "$target" <<'PY'
import ctypes
import errno
import os
import sys

# Darwin RENAME_EXCL rejects an existing target atomically.
libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
if libc.renamex_np(os.fsencode(sys.argv[1]), os.fsencode(sys.argv[2]), 4):
    if ctypes.get_errno() == errno.EEXIST:
        sys.exit("Existing Agent Resource Manager installation. No files replaced.")
    sys.exit("Could not complete the staged installation.")
PY
printf '%s\n' "Installed at $target"
