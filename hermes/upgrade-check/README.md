# Upgrade data checks

The Store runs `seed` on the latest Stable image and `verify` on this PR's
candidate, using the same test-only data directories and mock Supervisor.
Both hooks use Python's standard library and leave no background processes.

`seed` signs in with the mock add-on's generated password, imports one synthetic
conversation through the native Dashboard API, confirms it is readable, saves
the session cookie, and writes small skill, memory and inactive plugin-data
fixtures. `verify` uses that same cookie, checks the history and file contents,
and compares the four bootstrap secrets and Supervisor options. Hook state and
cookies remain private in `HOOK_STATE_DIR`; reports contain names and results.

This verifies native history migration and persisted login identity. It does
not install or pair Paseo, contact a model provider, prove real plugin account
continuity, or deliver a mobile notification. The rollout owner must verify
those on its selected HA instance. Never run these hooks against live data.
