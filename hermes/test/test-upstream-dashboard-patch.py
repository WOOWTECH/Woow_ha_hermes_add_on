#!/usr/bin/env python3
"""0.1.24: the upstream hermes-agent 1.0.1 Dashboard fix, applied at build time.

`patches/upstream-1.0.1-dashboard.diff` is the upstream change, unchanged, re-based
on v0.23.6 (only line offsets differ). `patches/upstream-1.0.1-dashboard.py` applies
it to /opt/hermes and is fail-closed: each file must have the reviewed v0.23.6
SHA-256 before and the reviewed patched SHA-256 after, and `--check` refuses a
missing, partial or altered result.

Checks here:
  * the diff file is the pinned one and touches only the two pinned files;
  * made-up and tampered sources, symlinks and partial results are refused
    without writing anything;
  * the real v0.23.6 files (commit a6d60eda, fetched from GitHub and checked by
    SHA-256) become the reviewed patched files, a second run changes nothing,
    and `--check` passes only after the patch;
  * the Dockerfile applies and checks it in the patch step, before the patch
    folder is removed.

`--source-dir DIR` uses a v0.23.6 tree on disk (for example the image's
/opt/hermes, read-only: it is copied) instead of fetching from GitHub.
"""
import argparse
import hashlib
import importlib.util
import shutil
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ADDON = HERE.parent
SCRIPT = ADDON / "patches/upstream-1.0.1-dashboard.py"
DIFF = ADDON / "patches/upstream-1.0.1-dashboard.diff"
UPSTREAM_COMMIT = "a6d60eda2aa6d0bf59189a79647ca8e35600a141"  # v0.23.6

spec = importlib.util.spec_from_file_location("dashboard_fix", SCRIPT)
patcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patcher)

SOURCE_DIR = None


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fetch(rel):
    url = f"https://raw.githubusercontent.com/NousResearch/hermes-agent/{UPSTREAM_COMMIT}/{rel}"
    last = None
    for attempt in range(6):
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                return response.read()
        except OSError as error:  # URLError, HTTPError (e.g. 503), timeouts
            last = error
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"cannot fetch {rel}: {last}")


def original_tree(root):
    for rel, (before, _after) in patcher.FILES.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if SOURCE_DIR is not None:
            data = (SOURCE_DIR / rel).read_bytes()
        else:
            data = fetch(rel)
        assert sha(data) == before, f"{rel}: v0.23.6 source differs from the pin"
        target.write_bytes(data)


class StaticTests(unittest.TestCase):
    def test_diff_is_pinned_and_touches_only_the_pinned_files(self):
        data = DIFF.read_bytes()
        self.assertEqual(sha(data), patcher.DIFF_SHA256)
        touched = sorted(
            line[len("+++ b/"):] for line in data.decode().splitlines() if line.startswith("+++ b/")
        )
        self.assertEqual(touched, sorted(patcher.FILES))
        self.assertEqual(len(patcher.FILES), 2)
        for before, after in patcher.FILES.values():
            self.assertRegex(before, r"^[0-9a-f]{64}$")
            self.assertRegex(after, r"^[0-9a-f]{64}$")
            self.assertNotEqual(before, after)

    def test_dockerfile_applies_and_checks_in_the_patch_step(self):
        dockerfile = (ADDON / "Dockerfile").read_text()
        apply_line = "python3 /tmp/woow-own-patches/upstream-1.0.1-dashboard.py"
        check_line = "python3 /tmp/woow-own-patches/upstream-1.0.1-dashboard.py --check"
        self.assertEqual(dockerfile.count(apply_line + " \\\n") + dockerfile.count(apply_line + "\n"), 1)
        self.assertEqual(dockerfile.count(check_line), 1)
        start = dockerfile.index("COPY patches/ /tmp/woow-own-patches/")
        end = dockerfile.index("rm -rf /tmp/woow-own-patches")
        self.assertLess(start, dockerfile.index(apply_line), "patch runs after the COPY")
        self.assertLess(dockerfile.index(check_line), end, "check runs before the folder is removed")
        self.assertLess(dockerfile.index(apply_line + " \\"), dockerfile.index(check_line))

    def test_public_text_names_only_the_upstream_release(self):
        # The add-on's public text describes this as the upstream 1.0.1 Dashboard
        # security fix; it does not repeat what the fix is about.
        def between(name, start, end):
            text = (ADDON / name).read_text()
            return text[text.index(start):text.index(end)]

        parts = {
            "CHANGELOG.md": between("CHANGELOG.md", "## 0.1.24", "## 0.1.23"),
            "DOCS.md": between("DOCS.md", "## Upgrading to add-on 0.1.24", "## Upgrading to add-on 0.1.23"),
            "README.md": between("README.md", "## 升級至 0.1.24", "## 升級至 0.1.23"),
            "Dockerfile": "".join(l for l in (ADDON / "Dockerfile").read_text().splitlines(True) if "1.0.1" in l),
            "patch script": SCRIPT.read_text(),
        }
        for name, text in parts.items():
            self.assertIn("1.0.1", text, f"{name} names the upstream release")
            for word in ("GHSA", "review/", "rev-parse", "end-of-options", "Sec-Fetch", "cross-site", "worktree"):
                self.assertNotIn(word, text, f"{name} mentions {word}")


class OfflineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write_all(self, text):
        paths = []
        for rel in patcher.FILES:
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            paths.append(path)
        return paths

    def test_missing_source_is_refused(self):
        for check in (False, True):
            with self.assertRaises((OSError, ValueError)):
                patcher.patch_directory(self.root, check)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_unknown_source_is_refused_without_write(self):
        paths = self.write_all("# unrelated upstream source\n")
        for check in (False, True):
            with self.assertRaises(ValueError):
                patcher.patch_directory(self.root, check)
            for path in paths:
                self.assertEqual(path.read_text(), "# unrelated upstream source\n")

    def test_symlink_is_refused(self):
        outside = self.root / "outside.py"
        outside.write_text("untouched\n")
        for rel in patcher.FILES:
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.symlink_to(outside)
        with self.assertRaises(ValueError):
            patcher.patch_directory(self.root)
        self.assertEqual(outside.read_text(), "untouched\n")

    def test_tampered_diff_is_refused(self):
        with self.assertRaises(ValueError):
            patcher.load_diff(DIFF.read_bytes() + b"\n")


class RealSourceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        original_tree(self.root)

    def digests(self):
        return {rel: sha((self.root / rel).read_bytes()) for rel in patcher.FILES}

    def test_v0236_becomes_the_reviewed_result_once(self):
        with self.assertRaises(ValueError):
            patcher.patch_directory(self.root, check=True)
        self.assertEqual(self.digests(), {rel: pins[0] for rel, pins in patcher.FILES.items()})
        patcher.patch_directory(self.root)
        self.assertEqual(self.digests(), {rel: pins[1] for rel, pins in patcher.FILES.items()})
        patcher.patch_directory(self.root, check=True)
        patcher.patch_directory(self.root)  # second run: already patched, unchanged
        self.assertEqual(self.digests(), {rel: pins[1] for rel, pins in patcher.FILES.items()})
        for rel in patcher.FILES:
            compile((self.root / rel).read_text(), rel, "exec")

    def test_partial_result_is_refused(self):
        patcher.patch_directory(self.root)
        first = sorted(patcher.FILES)[0]
        original = self.temp.name + "-orig"
        Path(original).mkdir()
        self.addCleanup(shutil.rmtree, original, True)
        saved = Path(original)
        original_tree(saved)
        (self.root / first).write_bytes((saved / first).read_bytes())
        with self.assertRaises(ValueError):
            patcher.patch_directory(self.root, check=True)

    def test_altered_result_is_refused(self):
        patcher.patch_directory(self.root)
        last = sorted(patcher.FILES)[-1]
        path = self.root / last
        path.write_bytes(path.read_bytes() + b"# changed\n")
        for check in (False, True):
            with self.assertRaises(ValueError):
                patcher.patch_directory(self.root, check)
        self.assertTrue(path.read_bytes().endswith(b"# changed\n"))

    def test_one_altered_original_writes_nothing(self):
        last = sorted(patcher.FILES)[-1]
        path = self.root / last
        path.write_bytes(path.read_bytes() + b"# changed\n")
        before = {rel: (self.root / rel).read_bytes() for rel in patcher.FILES}
        with self.assertRaises(ValueError):
            patcher.patch_directory(self.root)
        self.assertEqual({rel: (self.root / rel).read_bytes() for rel in patcher.FILES}, before)


def main():
    global SOURCE_DIR
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source-dir", type=Path)
    args, rest = parser.parse_known_args()
    SOURCE_DIR = args.source_dir
    unittest.main(argv=[sys.argv[0], *rest], verbosity=2)


if __name__ == "__main__":
    main()
