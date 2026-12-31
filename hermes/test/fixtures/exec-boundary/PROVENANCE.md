# HA exec-boundary regression sources

Current fixture source: official Hermes Agent **v1.1.2**, commit
`d8778557d325ba4ad5c7da02ec9717c7e7b72e66`, `docker/<filename>` (add-on 0.1.25).
Relative to v0.23.6 both files now resolve `id`, `s6-setuidgid` and `with-contenv`
by absolute path and hand the dropped process a PATH with the hermes user's
`~/.local/bin` after the venv bin; the token-clearing anchors (`set -e`, and in
`main-wrapper.sh` the re-entry marker) are unchanged, so the patch is the same.
The test relocates `/usr/bin/id` to its double like the other fixed paths.

| File | SHA256 |
| --- | --- |
| `hermes-exec-shim.sh` | `5d32fd865c5647b770b6a7e69dbaa81371b669e1830f6631bcf497409cc6eac3` |
| `main-wrapper.sh` | `09b57fd680a3b75fc6701d861ce3f25de970aa7f6fc0ae623fd5aecd94aa0de4` |

## Boundary and checks

The shim clears `SUPERVISOR_TOKEN` and `HASSIO_TOKEN` immediately after `set -e`,
before its missing-binary, non-root, root opt-out and privilege-drop branches.
The main wrapper clears them before the `with-contenv` helper exec **and again
after re-entry**, because the helper can reload them from its environment dir.
All routing/drop/exit logic and other environment values remain upstream's.

`00-woow-options` is unchanged: its Supervisor bootstrap calls still precede the
existing removal of both s6 token envfiles. Do not move cleanup before bootstrap.
This patch applies to exec boundaries, not to the initialization scripts.

From the repository root:

```sh
# Expected RED on the original source (sentinel token propagation):
python3 hermes/test/test-exec-boundary.py --unpatched
# Expected GREEN; also run by the existing unit-test workflow:
python3 hermes/test/test-exec-boundary.py
```

Tests patch the real captured source, parse/run it with `/bin/sh`, and relocate
only fixed filesystem paths to a temporary sandbox. External `id`, s6 helpers,
venv activation and final executables are doubles; no entire shell body is
mocked. UID branches are simulated, **not kernel privilege-drop proofs**.
The helper double intentionally reintroduces both sentinel tokens to verify the
second cleanup. Tests check root/non-root/opt-out, routing, empty/quoted argv,
exit codes, absent tokens, provider/custom environment preservation, unsupported
UID and missing-helper failures, drift rejection, complete idempotence, and
all-files preflight. Environments are built from synthetic values, not inherited
from the test runner. Docker build also verifies the exact patch and shell syntax.

## Limits / separate gates

The recovery evidence found **no Supervisor/HASSIO token in normal UID10000 s6
agent services**. This change closes Docker-exec environment inheritance; it is
not evidence of an active-agent leak. Existing live evidence of denied access to
PID1 environ/options is not repeated by these tests. Unsetting a child environment
does not isolate same-UID process environments, provider files, arbitrary root
exec, or direct invocations bypassing the wrappers.

API-enforced no-tools is a **separate, still-open gate**, not satisfied by this
patch. Bootstrap curl's Authorization-in-argv window is also deferred. Full
image boot, actual s6 UID/capability behavior, UI, model/provider integration and
HA deployment are not established by these local tests. Do not deploy or send
paid/tool-capable requests based solely on this regression suite.
