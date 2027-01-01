#!/usr/bin/env python3
"""cont-init.d/003-woow-data-owner + 004-woow-hold-defaults in the image (root, no network, homes under /tmp).

The 1.x default plugins google, qqbot and weixin are recorded in `_default_plugins_installed`
before stage2, so upstream's installer never installs them; a home that uses one keeps it.
004 is the file shared byte for byte with the Podman image and the k3s chart; it runs as the
owner of the data directory. 003 (HA only) first hands a root-owned addon_config volume to hermes.
Run with the image's Python as root:
  docker run --rm --network none --user 0:0 -v "$PWD/hermes:/tests:ro" \
    --entrypoint /opt/hermes/.venv/bin/python IMAGE /tests/test/test-hold-defaults.py
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import yaml

ADDON = Path(__file__).resolve().parents[1]
HOOK = ADDON / "rootfs/etc/cont-init.d/004-woow-hold-defaults"
OWNER_HOOK = ADDON / "rootfs/etc/cont-init.d/003-woow-data-owner"
PYTHON = "/opt/hermes/.venv/bin/python"
EXAMPLE = Path("/opt/hermes/cli-config.yaml.example")
HELD = ["google", "qqbot", "weixin"]
UID = GID = 10000
KEY = "_default_plugins_installed"

# A 0.23.6-era config.yaml (add-on 0.1.24): only the keys that matter here, in a fixed order.
OLD = {
    "_config_version": 56,
    "model": {"default": "openrouter/auto", "provider": "openrouter"},
    "plugins": {"enabled": ["security-guidance", "hermes-paseo", "disk-cleanup"],
                "disabled": ["zz-member-off"]},
    "platforms": {"webhook": {"enabled": True, "extra": {"port": 8644}}},
    "web": {"search_backend": "ddgs"},
    "_default_plugins_installed": ["hermes-mobile-app-connector"],
}


class HoldDefaults(unittest.TestCase):
    def setUp(self):
        self.assertEqual(os.geteuid(), 0, "run as root, like cont-init")
        self.temp = tempfile.TemporaryDirectory(prefix="hold-defaults-")
        self.addCleanup(self.temp.cleanup)
        # The shared hook drops to the owner of the data directory: it must be able to reach it.
        os.chmod(self.temp.name, 0o755)
        self.data = Path(self.temp.name) / "data"
        self.data.mkdir(mode=0o755)
        os.chown(self.data, UID, GID)

    def home(self, path, doc=OLD, env=""):
        path.mkdir(parents=True, exist_ok=True)
        for part in [path, *path.parents]:
            if part == self.data:
                break
            os.chown(part, UID, GID)
        cfg = path / "config.yaml"
        cfg.write_text(yaml.safe_dump(doc, sort_keys=False))
        os.chown(cfg, UID, GID)
        cfg.chmod(0o600)
        if env:
            (path / ".env").write_text(env)
            os.chown(path / ".env", UID, GID)
        return cfg

    def run_hook(self, hooks=(OWNER_HOOK, HOOK), **extra):
        """Both hooks in boot order, as s6 runs cont-init.d."""
        env = {"PATH": "/usr/bin:/bin", "WOOW_HOLD_DEFAULTS_DATA": str(self.data), "WOOW_HOLD_DEFAULTS_PYTHON": PYTHON}
        env.update(extra)
        out = ""
        for hook in hooks:
            result = subprocess.run(["bash", str(hook)], env=env, text=True, capture_output=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            out += result.stdout + result.stderr
        return out

    def assertOwnedByHermes(self):
        # Root starts the hooks with HERMES_HOME on the volume: nothing they leave may be root's
        # (config.yaml.lock, backups/config/, the home skeleton upstream's loaders create).
        found = sorted(str(p.relative_to(self.data)) for p in [self.data, *self.data.rglob("*")]
                       if p.lstat().st_uid != UID)
        self.assertEqual(found, [])
        self.assertIn("config.yaml", {p.name for p in self.data.iterdir()})

    def doc(self, home=None):
        return yaml.safe_load(((home or self.data) / "config.yaml").read_text())

    def test_new_volume_seeds_example_and_holds_all(self):
        out = self.run_hook()
        cfg = self.data / "config.yaml"
        expected = yaml.safe_load(EXAMPLE.read_text()) or {}
        got = self.doc()
        self.assertEqual(got.pop(KEY), HELD)
        self.assertEqual(got, expected)
        st = cfg.stat()
        self.assertEqual((st.st_uid, st.st_gid, st.st_mode & 0o777), (UID, GID, 0o640))
        self.assertEqual((self.data / ".woow-default-hold-v1").read_text(), "google qqbot weixin\n")
        self.assertIn("held google,qqbot,weixin; in use: -", out)
        self.assertOwnedByHermes()

    def test_old_volume_only_adds_the_ledger(self):
        cfg = self.home(self.data)
        before = cfg.stat()
        self.run_hook()
        got = self.doc()
        self.assertEqual(got.pop(KEY), ["google", "hermes-mobile-app-connector", "qqbot", "weixin"])
        old = dict(OLD)
        old.pop(KEY)
        self.assertEqual(got, old)
        self.assertEqual(list(got), list(old))
        self.assertEqual(got["plugins"], OLD["plugins"])
        after = cfg.stat()
        self.assertEqual((after.st_uid, after.st_gid, after.st_mode & 0o777),
                         (before.st_uid, before.st_gid, 0o600))
        self.assertFalse(list(self.data.glob("*.woow-tmp")))
        self.assertOwnedByHermes()

    def test_qq_credentials_keep_qqbot(self):
        self.home(self.data, env="QQ_APP_ID=1000\nQQ_CLIENT_SECRET=synthetic\n")
        out = self.run_hook()
        self.assertNotIn("qqbot", self.doc()[KEY])
        self.assertIn("google", self.doc()[KEY])
        self.assertIn("in use: qqbot", out)

    def test_qq_credentials_in_container_env_keep_qqbot_on_default_home(self):
        self.home(self.data)
        self.run_hook(QQ_APP_ID="1000", QQ_CLIENT_SECRET="synthetic")
        self.assertNotIn("qqbot", self.doc()[KEY])

    def test_gemini_provider_keeps_google(self):
        doc = dict(OLD, model={"default": "gemini-2.5-pro", "provider": "gemini"})
        self.home(self.data, doc)
        self.run_hook()
        self.assertNotIn("google", self.doc()[KEY])
        self.assertIn("qqbot", self.doc()[KEY])

    def test_profiles_are_held_with_their_own_env(self):
        self.home(self.data)
        prof = self.data / "profiles" / "acceptance"
        self.home(prof, env="QQ_APP_ID=1000\nQQ_CLIENT_SECRET=synthetic\n")
        plain = self.data / "profiles" / "plain"
        self.home(plain)
        self.run_hook()
        self.assertIn("qqbot", self.doc()[KEY])
        self.assertNotIn("qqbot", self.doc(prof)[KEY])
        self.assertTrue(set(HELD) <= set(self.doc(plain)[KEY]))
        self.assertTrue((prof / ".woow-default-hold-v1").is_file())
        self.assertOwnedByHermes()

    def test_installed_plugin_folder_is_left_alone(self):
        self.home(self.data)
        (self.data / "plugins" / "qqbot").mkdir(parents=True)
        self.run_hook()
        self.assertEqual(self.doc()[KEY], ["google", "hermes-mobile-app-connector", "weixin"])

    def test_second_start_writes_nothing(self):
        cfg = self.home(self.data)
        self.run_hook()
        mtime = cfg.stat().st_mtime_ns
        data = cfg.read_bytes()
        self.run_hook()
        self.assertEqual((cfg.stat().st_mtime_ns, cfg.read_bytes()), (mtime, data))

    def test_off_writes_nothing(self):
        cfg = self.home(self.data)
        data = cfg.read_bytes()
        out = self.run_hook(WOOW_HOLD_DEFAULT_PLUGINS="off")
        self.assertEqual(cfg.read_bytes(), data)
        self.assertFalse((self.data / ".woow-default-hold-v1").exists())
        self.assertIn("off", out)

    def test_broken_config_is_not_written_and_not_stamped(self):
        cfg = self.data / "config.yaml"
        cfg.write_text("model: [unclosed\nsecret_line: synthetic-private-value\n")
        data = cfg.read_bytes()
        out = self.run_hook()
        self.assertEqual(cfg.read_bytes(), data)
        self.assertFalse((self.data / ".woow-default-hold-v1").exists())
        self.assertIn("not done", out)
        self.assertNotIn("synthetic-private", out)

    def test_root_owned_new_install_is_handed_to_hermes_first(self):
        # HA Supervisor creates the addon_config directory as root on a new install.
        os.chown(self.data, 0, 0)
        out = self.run_hook()
        self.assertIn("[woow-data-owner]", out)
        self.assertEqual(self.doc()[KEY], HELD)
        self.assertOwnedByHermes()

    def test_root_owned_restored_volume_is_handed_to_hermes_first(self):
        # A Supervisor backup restore extracts the volume as root: hermes could not write config.yaml.
        self.home(self.data)
        prof = self.data / "profiles" / "plain"
        self.home(prof)
        for path in [self.data, *self.data.rglob("*")]:
            os.lchown(path, 0, 0)
        (self.data / "config.yaml").chmod(0o600)
        self.run_hook()
        self.assertTrue(set(HELD) <= set(self.doc()[KEY]))
        self.assertTrue(set(HELD) <= set(self.doc(prof)[KEY]))
        self.assertOwnedByHermes()

    def test_owner_hook_leaves_a_hermes_owned_volume_alone(self):
        self.home(self.data)
        other = self.data / "member-file"
        other.write_text("x")
        os.chown(other, 12345, 12345)
        out = self.run_hook(hooks=(OWNER_HOOK,))
        self.assertEqual(out, "")
        self.assertEqual(other.stat().st_uid, 12345)

    def test_symlinked_config_is_refused(self):
        real = Path(self.temp.name) / "elsewhere.yaml"
        real.write_text(yaml.safe_dump(OLD))
        (self.data / "config.yaml").symlink_to(real)
        self.run_hook()
        self.assertNotIn("google", yaml.safe_load(real.read_text())[KEY])
        self.assertFalse((self.data / ".woow-default-hold-v1").exists())

    def test_upstream_installer_then_installs_none_of_them(self):
        self.home(self.data)
        self.run_hook()
        probe = (
            "import json, sys; sys.path.insert(0, '/opt/hermes'); from pathlib import Path\n"
            "from hermes_cli import default_plugins as dp\n"
            "home = Path(sys.argv[1]); ents = dp.default_entries()\n"
            "held = [e for e in ents if e.name in ('google', 'qqbot', 'weixin')]\n"
            "print(json.dumps({'defaults': sorted(e.name for e in ents), 'held_entries': len(held),\n"
            "  'pending': sorted(e.name for e in ents if e.name not in dp._recorded(home)),\n"
            "  'result': dp.install_defaults(home, entries=held)}))\n")
        env = {"PATH": "/usr/bin:/bin", "HERMES_HOME": str(self.data), "HOME": str(self.data)}
        result = subprocess.run([PYTHON, "-I", "-B", "-c", probe, str(self.data)], env=env,
                                text=True, capture_output=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        report = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertTrue(set(HELD) <= set(report["defaults"]), report)
        self.assertEqual(report["held_entries"], 3)
        self.assertEqual(report["pending"], [])
        self.assertEqual(report["result"], {"installed": [], "owed": []})
        self.assertFalse(any((self.data / "plugins" / n).exists() for n in HELD))
        self.assertNotIn("google", (self.doc().get("plugins") or {}).get("enabled", []))


if __name__ == "__main__":
    unittest.main(verbosity=2)
