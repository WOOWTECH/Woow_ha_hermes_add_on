#!/usr/bin/env python3
"""Exercise hook HTTP/cookie/report behavior without a database or dependencies."""
import hashlib
import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

ADDON = Path(__file__).resolve().parents[1]


class UpgradeHooks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in ("data/secrets", "home", "state", "reports"):
            (self.root / name).mkdir(parents=True)
        (self.root / "data/options.json").write_text(json.dumps({"dashboard_username": "synthetic-user"}))
        for name in ("dashboard_password", "api_server_key", "webhook_secret", "basic_auth_secret"):
            (self.root / "data/secrets" / name).write_text("synthetic-private-" + name)
        self.sessions = {}
        self.cookie_valid = True
        self.candidate = False
        self.reject_saved_cookie = False
        self.identity = {"user_id": "synthetic-user", "provider": "basic"}
        self.logins = 0
        owner = self

        class API(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, code, body, cookie=False):
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                if cookie:
                    value = "synthetic-cookie-current" if owner.candidate else "synthetic-cookie"
                    self.send_header("Set-Cookie", f"woow_session={value}; Path=/; HttpOnly")
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())

            def authenticated(self):
                value = "synthetic-cookie-current" if owner.candidate and owner.reject_saved_cookie else "synthetic-cookie"
                return owner.cookie_valid and self.headers.get("Cookie") == "woow_session=" + value

            def do_GET(self):
                if self.path == "/api/auth/providers":
                    return self.reply(200, {"providers": [{"name": "basic", "supports_password": True}]})
                if not self.authenticated():
                    return self.reply(401, {"detail": "Unauthorized"})
                if self.path == "/api/auth/me":
                    return self.reply(200, owner.identity)
                if self.path == "/api/health":
                    return self.reply(200, {"ok": True, "version": "1.1.2",
                                            "commit": "d8778557d325ba4ad5c7da02ec9717c7e7b72e66"})
                sid = self.path.split("/")[3].split("?")[0]
                row = owner.sessions.get(sid)
                self.reply(200 if row else 404, row or {"detail": "Not found"})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/auth/password-login":
                    owner.logins += 1
                    valid = body.get("provider") == "basic" and body.get("password") == "synthetic-private-dashboard_password"
                    return self.reply(200 if valid else 422, {"ok": valid}, cookie=valid)
                if self.path == "/api/sessions/import" and self.authenticated():
                    if body.get("expected_revision") != 0 or not body.get("request_id"):
                        return self.reply(409, {"detail": "mutation_identity_required"})
                    for row in body["sessions"]:
                        owner.sessions[row["id"]] = row
                    return self.reply(200, {"ok": True})
                self.reply(401, {"detail": "Unauthorized"})

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), API)
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()
        self.addCleanup(self.stop_server)

    def stop_server(self):
        self.server.shutdown()
        self.thread.join(timeout=5)
        self.server.server_close()
        self.assertFalse(self.thread.is_alive())

    def hook(self, phase):
        self.candidate = phase == "verify"
        env = dict(os.environ, ADDON_URL=f"http://127.0.0.1:{self.server.server_port}",
                   REPORT_DIR=str(self.root / "reports"), HOOK_STATE_DIR=str(self.root / "state"),
                   DATA_DIR_DATA=str(self.root / "data"), DATA_DIR_ADDON_CONFIG=str(self.root / "home"),
                   PYTHONDONTWRITEBYTECODE="1")
        result = subprocess.run([sys.executable, str(ADDON / "upgrade-check" / phase)], env=env,
                                text=True, capture_output=True, timeout=10)
        report_path = self.root / "reports" / (phase + ".json")
        report = json.loads(report_path.read_text())
        self.assertEqual(report_path.stat().st_mode & 0o777, 0o644)
        self.assertEqual(result.stdout + result.stderr, "")
        self.assertNotIn("synthetic-private", json.dumps(report))
        self.assertNotIn("synthetic-cookie", json.dumps(report))
        return result.returncode, report

    def test_upgrade_reuses_the_saved_session_and_same_identity(self):
        self.assertEqual(self.hook("seed")[0], 0)
        code, report = self.hook("verify")
        self.assertEqual(code, 0)
        self.assertIn({"name": "existing dashboard session survives", "result": "pass"}, report["checks"])
        self.assertIn({"name": "dashboard account identity survives", "result": "pass"}, report["checks"])
        self.assertEqual(self.logins, 1)
        self.assertTrue(self.sessions)

    def test_rejected_cookie_blocks_without_reauthentication(self):
        self.assertEqual(self.hook("seed")[0], 0)
        self.reject_saved_cookie = True
        code, report = self.hook("verify")
        self.assertEqual(code, 1)
        self.assertEqual(report["checks"][-1]["detail"], "HTTPError")
        self.assertEqual(self.logins, 1)

    def test_changed_account_identity_blocks_verification(self):
        self.assertEqual(self.hook("seed")[0], 0)
        self.identity = {"user_id": "different-user", "provider": "basic"}
        code, report = self.hook("verify")
        self.assertEqual(code, 1)
        self.assertIn({"name": "dashboard account identity survives", "result": "fail"}, report["checks"])

    def test_changed_bootstrap_identity_is_reported(self):
        self.assertEqual(self.hook("seed")[0], 0)
        (self.root / "data/secrets/api_server_key").write_text("changed-synthetic-value")
        code, report = self.hook("verify")
        self.assertEqual(code, 1)
        self.assertIn({"name": "identity api_server_key", "result": "fail"}, report["checks"])

    def test_missing_history_is_reported(self):
        self.assertEqual(self.hook("seed")[0], 0)
        self.sessions.clear()
        self.assertEqual(self.hook("verify")[0], 1)

    def test_installed_1x_default_plugin_is_reported(self):
        self.assertEqual(self.hook("seed")[0], 0)
        (self.root / "home/plugins/qqbot").mkdir(parents=True)
        code, report = self.hook("verify")
        self.assertEqual(code, 1)
        self.assertIn({"name": "1.x default plugin not installed: qqbot", "result": "fail"}, report["checks"])
        self.assertIn({"name": "1.x default plugin not installed: google", "result": "pass"}, report["checks"])

    def test_enabled_1x_default_plugin_is_reported(self):
        self.assertEqual(self.hook("seed")[0], 0)
        (self.root / "home/config.yaml").write_text(
            "model:\n  default: x\nplugins:\n  disabled:\n  - qqbot\n  enabled:\n  - disk-cleanup\n  - weixin\n"
            "  other: 1\nweixin: {}\n")
        code, report = self.hook("verify")
        self.assertEqual(code, 1)
        self.assertIn({"name": "1.x default plugin not enabled: qqbot", "result": "pass"}, report["checks"])
        self.assertIn({"name": "1.x default plugin not enabled: weixin", "result": "fail"}, report["checks"])


# The shared 004 hook: byte for byte the same file as Woow_podman_hermes
# container/rootfs/etc/cont-init.d/004-woow-hold-defaults and the k3s chart's
# files/first-start/004-woow-hold-defaults. Change it in all three or in none.
HOLD_DEFAULTS_SHA256 = "2457915961e3cbf3677bc9fbf082a7e8ecdf0dd1f7a463d890415a150a58e039"


class HoldDefaultsHook(unittest.TestCase):
    """0.1.25: the hook that holds the 1.x default plugins runs after the options and before stage2."""

    def test_runs_between_options_and_upstream_setup(self):
        hooks = sorted(p.name for p in (ADDON / "rootfs/etc/cont-init.d").iterdir())
        self.assertIn("003-woow-data-owner", hooks)
        self.assertIn("004-woow-hold-defaults", hooks)
        # s6 runs cont-init.d in byte order; 01-hermes-setup comes from the base image.
        order = sorted(hooks + ["01-hermes-setup"])
        self.assertLess(order.index("00-woow-options"), order.index("003-woow-data-owner"))
        self.assertLess(order.index("003-woow-data-owner"), order.index("004-woow-hold-defaults"))
        self.assertLess(order.index("004-woow-hold-defaults"), order.index("01-hermes-setup"))

    def test_shared_hook_is_the_canonical_file(self):
        data = (ADDON / "rootfs/etc/cont-init.d/004-woow-hold-defaults").read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(), HOLD_DEFAULTS_SHA256)

    def test_ha_owner_hook_uses_the_stage2_repair(self):
        text = (ADDON / "rootfs/etc/cont-init.d/003-woow-data-owner").read_text()
        self.assertTrue(text.startswith("#!/command/with-contenv bash\n"))
        self.assertIn("/opt/woow/restore_ownership.py --root", text)
        self.assertTrue((ADDON / "rootfs/opt/woow/restore_ownership.py").is_file())

    def test_image_makes_it_executable_and_checks_it(self):
        dockerfile = (ADDON / "Dockerfile").read_text()
        chmod = dockerfile[dockerfile.index("RUN chmod 0755 /etc/cont-init.d/"):]
        chmod = chmod[:chmod.index("\n\n")]
        for hook in ("003-woow-data-owner", "004-woow-hold-defaults"):
            self.assertIn("/etc/cont-init.d/" + hook, chmod)
            self.assertIn("bash -n /etc/cont-init.d/" + hook, dockerfile)

    def test_hook_holds_exactly_the_three_and_keeps_the_off_switch(self):
        text = (ADDON / "rootfs/etc/cont-init.d/004-woow-hold-defaults").read_text()
        self.assertTrue(text.startswith("#!/command/with-contenv bash\n"))
        self.assertIn("names=${WOOW_HOLD_DEFAULT_PLUGINS-google qqbot weixin}", text)
        self.assertIn("if [[ $names == off ]]", text)
        self.assertIn("feature_in_use(", text)
        body = text[text.index("<<'PY'"):text.index("\nPY\n")]
        self.assertNotIn("hermes-mobile-app-connector", body)  # a default since 0.23.6: not held
        for untouched in ("plugins.enabled", "plugins.disabled", "allow_lazy_installs"):
            self.assertNotIn("write_config_key(cfg, \"" + untouched, text)

    def test_ci_runs_the_image_test(self):
        workflow = (ADDON.parent / ".github/workflows/publish-hermes-addon-images.yml").read_text()
        self.assertIn("test/test-hold-defaults.py", workflow)


if __name__ == "__main__":
    unittest.main(verbosity=2)
