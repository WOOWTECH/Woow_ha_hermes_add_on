#!/usr/bin/env python3
"""cont-init.d/035-woow-first-config: the first-start config writes run before any service (r19 F6).

`hermes tools enable` / `hermes config set` rewrite the whole config.yaml without a version check, so
run while the Dashboard is up they can drop a plugin a member just enabled. The cont-init does the
same writes before the services start. This test keeps it in step with woow-provision and the
service's defaults, checks it runs in the cont-init stage after the options/.env steps, and runs it
against a fake `hermes` (fresh start, second start, failure, member value kept)."""
import json, os, pathlib, re, stat, subprocess, sys, tempfile

ADDON = pathlib.Path(__file__).resolve().parent.parent
ROOT = ADDON / "rootfs"
SCRIPT = ROOT / "etc/cont-init.d/035-woow-first-config"
PROVISION = (ROOT / "usr/local/bin/woow-provision").read_text()
RUN = (ROOT / "etc/s6-overlay/s6-rc.d/woow-provision/run").read_text()
TEXT = SCRIPT.read_text()


def loop_items(text: str, var: str) -> list[str]:
    m = re.search(rf"for {var} in ([^;]+); do", text)
    assert m, f"no 'for {var} in ...' loop"
    return m.group(1).split()


def defaults(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip().startswith("set_default ")]


# 1. Same commands, stamp and defaults as the post-start service.
assert loop_items(TEXT, "t") == loop_items(PROVISION, "t") == ["video", "context_engine"]
assert loop_items(TEXT, "p") == loop_items(PROVISION, "p") == ["disk-cleanup", "security-guidance"]
assert 'POLICY_STAMP="$DATA/.woow-policy-v1"' in TEXT and 'POLICY_STAMP="$DATA/.woow-policy-v1"' in PROVISION
assert defaults(TEXT) == defaults(RUN) and len(defaults(RUN)) == 5, (defaults(TEXT), defaults(RUN))

# 2. A cont-init (runs before every s6-rc service, so before the Dashboard), after the options and
#    .env steps, executable in the image, and never fatal (S6_BEHAVIOUR_IF_STAGE2_FAILS=2 stops the add-on).
names = sorted(p.name for p in (ROOT / "etc/cont-init.d").iterdir())
assert names.index("035-woow-first-config") > names.index("03-woow-dotenv") > names.index("00-woow-options")
assert sorted(["01-hermes-setup", "02-reconcile-profiles", "035-woow-first-config"])[-1] == "035-woow-first-config"
assert SCRIPT.stat().st_mode & stat.S_IXUSR
dockerfile = (ADDON / "Dockerfile").read_text().replace("\\\n", " ")
assert "/etc/cont-init.d/035-woow-first-config" in dockerfile.split("RUN chmod 0755", 1)[1].split("\n", 1)[0]
assert TEXT.startswith("#!/command/with-contenv bash\n")
assert not re.search(r"^set -[a-z]*e", TEXT, re.M), "set -e would make a failed hermes call stop the add-on"
assert TEXT.rstrip().endswith("exit 0")
assert TEXT.index("installer_lock(") < TEXT.index("hermes_cli tools enable") < TEXT.index("set_default platforms"), "wait for the default plugins pass before any write"

# 3. Behaviour against a fake hermes that stores config as JSON.
FAKE = r'''#!/usr/bin/env python3
import json, os, sys
cfg_path = os.path.join(os.environ["HOME"], "config.json")
log = open(os.path.join(os.environ["HOME"], "calls.log"), "a"); log.write(" ".join(sys.argv[1:]) + "\n"); log.close()
cfg = json.load(open(cfg_path)) if os.path.exists(cfg_path) else {}
fail = os.environ.get("FAKE_FAIL", "")
a = sys.argv[1:]
if a[:2] == ["tools", "enable"] or a[:2] == ["plugins", "enable"]:
    if fail == a[0]:
        sys.exit(3)
    cfg.setdefault(a[0], []).append(a[2])
elif a[:2] == ["config", "get"]:
    if a[2] in cfg:
        print(cfg[a[2]])
    else:
        print("Config key not set: " + a[2], file=sys.stderr)
    sys.exit(0)
elif a[:2] == ["config", "set"]:
    cfg[a[2]] = a[3]
else:
    sys.exit(9)
json.dump(cfg, open(cfg_path, "w"))
'''
SETUIDGID = '#!/bin/sh\nshift\nexec "$@"\n'
FAKE_PY = '#!/bin/sh\necho "python $*" | tr "\\n" " " >> "$HOME/calls.log"; echo >> "$HOME/calls.log"\n[ "${FAKE_LOCK:-}" = busy ] && exit 1\nexit 0\n'


def run(data: pathlib.Path, bindir: pathlib.Path, **env):
    e = {"PATH": f"{bindir}:/usr/bin:/bin", "WOOW_FIRST_CONFIG_DATA": str(data),
         "WOOW_FIRST_CONFIG_HERMES": str(bindir / "hermes"), "WOOW_FIRST_CONFIG_PYTHON": str(bindir / "python"), **env}
    return subprocess.run(["bash", str(SCRIPT)], env=e, capture_output=True, text=True, timeout=60)


def calls(data):
    p = data / "calls.log"
    lines = p.read_text().splitlines() if p.exists() else []
    p.unlink(missing_ok=True)
    return lines


with tempfile.TemporaryDirectory() as tmp:
    tmp = pathlib.Path(tmp)
    bindir = tmp / "bin"; bindir.mkdir()
    for name, body in (("hermes", FAKE), ("s6-setuidgid", SETUIDGID), ("python", FAKE_PY)):
        (bindir / name).write_text(body); (bindir / name).chmod(0o755)

    # fresh start: everything written once, stamp left
    data = tmp / "fresh"; data.mkdir()
    r = run(data, bindir)
    assert r.returncode == 0, r
    cfg = json.loads((data / "config.json").read_text())
    assert cfg["tools"] == ["video", "context_engine"] and cfg["plugins"] == ["disk-cleanup", "security-guidance"], cfg
    assert cfg["web.search_backend"] == "ddgs" and cfg["browser.backend"] == "off" and cfg["platforms.webhook.extra.port"] == "8644"
    assert (data / ".woow-policy-v1").exists()
    log = calls(data)
    assert log[0].startswith("python -c") and "installer_lock" in log[0] and log[0].rstrip().endswith(" 180"), log[0]
    writes = [c for c in log[1:] if not c.startswith("config get")]
    assert len(writes) == 9, writes

    # second start: the hook calls hermes not at all (no boot delay; the service checks the defaults after the start)
    r = run(data, bindir)
    assert r.returncode == 0 and r.stdout == "", r
    assert calls(data) == []

    # a value the member set is kept; WEBHOOK_PORT from the add-on env is used
    data = tmp / "kept"; data.mkdir()
    (data / "config.json").write_text(json.dumps({"web.search_backend": "firecrawl"}))
    r = run(data, bindir, WEBHOOK_PORT="9000")
    assert r.returncode == 0, r
    cfg = json.loads((data / "config.json").read_text())
    assert cfg["web.search_backend"] == "firecrawl" and cfg["platforms.webhook.extra.port"] == "9000", cfg

    # a failing tools step: exit 0 (the add-on still starts), no stamp (the service retries), defaults still set;
    # the next start (still no stamp) tries again
    for failing in ("tools", "plugins"):
        data = tmp / f"fail-{failing}"; data.mkdir()
        r = run(data, bindir, FAKE_FAIL=failing)
        assert r.returncode == 0, r
        assert not (data / ".woow-policy-v1").exists()
        assert "woow-provision does it after the start" in r.stderr, r.stderr
        assert json.loads((data / "config.json").read_text())["browser.backend"] == "off"
        calls(data)
        r = run(data, bindir)
        assert r.returncode == 0 and (data / ".woow-policy-v1").exists(), r

    # a default plugins pass still holding the installer lock: no write at all (woow-provision does it later), exit 0
    data = tmp / "busy"; data.mkdir()
    r = run(data, bindir, FAKE_LOCK="busy")
    assert r.returncode == 0 and "still running" in r.stderr, r
    log = calls(data)
    assert len(log) == 1 and log[0].startswith("python"), log
    assert not (data / ".woow-policy-v1").exists() and not (data / "config.json").exists()

    # missing data dir: exit 0, nothing run
    r = run(tmp / "absent", bindir)
    assert r.returncode == 0, r

print("first config before services: ok")
