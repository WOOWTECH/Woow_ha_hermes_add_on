#!/usr/bin/env python3
"""Run inside the candidate image (CI): the core is exactly upstream Hermes v1.1.2.

0.1.25: v1.1.2 ships the hermes-agent 1.0.1 Dashboard fix itself, so the 0.1.24 backport
(the patch script and diff under patches/) is gone. This replaces its --check: the install stamp,
the image provenance marker and the runtime version all name the reviewed release and
commit, and the two Dashboard files are byte-for-byte upstream v1.1.2 (no own patch may
touch them). The file hashes are the upstream v1.1.2 source hashes, the same values the
Podman package pins in container/upstream.json and checks against the upstream tree.

  /opt/hermes/.venv/bin/python -I /t/check-upstream-release-image.py --dockerfile /d/Dockerfile
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

VERSION = "1.1.2"
COMMIT = "d8778557d325ba4ad5c7da02ec9717c7e7b72e66"
DASHBOARD_SHA256 = {
    "hermes_cli/dashboard_auth/middleware.py": "c8b6920ee37091c40ce9020ffb26ff541f226816c3eeac8d3348597bfa458735",
    "hermes_cli/web_git.py": "7c4aab4366329925fa3e4012cb1c65029d3ae77d9545eed7bbfbe7ffec7b41f8",
}

parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, default=Path("/opt/hermes"))
parser.add_argument("--marker", type=Path, default=Path("/etc/hermes/image-provenance.json"))
parser.add_argument("--dockerfile", type=Path, help="hermes/Dockerfile: its base tag must be this release")
args = parser.parse_args()

if args.dockerfile:
    base = re.search(r"^ARG HERMES_BASE=(\S+)$", args.dockerfile.read_text(), re.M)
    assert base and ":v%s@sha256:" % VERSION in base.group(1), "Dockerfile base is not v" + VERSION

stamp = json.loads((args.root / "install-stamp.json").read_text())
marker = json.loads(args.marker.read_text())
assert stamp["baseVersion"] == stamp["displayVersion"] == VERSION, "install stamp is not v" + VERSION
assert stamp["commit"] == marker["revision"] == COMMIT, "upstream commit differs from the v%s tag" % VERSION
assert not stamp.get("dirty"), "upstream install stamp is dirty"

sys.path.insert(0, str(args.root))
from hermes_cli.version_info import get_version_info  # noqa: E402

info = get_version_info()
assert info.base_version == VERSION and info.commit == COMMIT, "runtime version is not v" + VERSION
assert info.distance == 0, "runtime is not the exact release"

for name, digest in DASHBOARD_SHA256.items():
    actual = hashlib.sha256((args.root / name).read_bytes()).hexdigest()
    assert actual == digest, "%s differs from upstream v%s" % (name, VERSION)

print(json.dumps({"core": VERSION, "commit": COMMIT, "dashboard_files": sorted(DASHBOARD_SHA256)},
                 sort_keys=True))
