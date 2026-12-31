#!/usr/bin/env python3
"""Exercise upstream contracts that supersede the old WOOW login/OAuth patches (Hermes v1.1.2).

Runs against the digest-pinned image during its build. No real account, network
connection, credentials or model is used.
"""
import argparse
import asyncio
import json
from pathlib import Path
import sys
from types import SimpleNamespace

parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, default=Path("/opt/hermes"))
args = parser.parse_args()
sys.path.insert(0, str(args.root))

from hermes_cli.dashboard_auth import login_page
from tools.mcp.auth.flows import DashboardOAuthFlow  # 1.x: moved from tools.mcp.dashboard_oauth

prefix = "/api/hassio_ingress/" + "a" * 32
password = SimpleNamespace(name="password", display_name="Password", supports_password=True)
oauth = SimpleNamespace(name="oauth", display_name="OAuth", supports_password=False)
original = login_page.list_session_providers
original_interactive = login_page.list_interactive_entries  # 1.x: (registry name, provider) pairs
try:
    login_page.list_session_providers = lambda: [password, oauth]
    login_page.list_interactive_entries = lambda: [("password", password), ("oauth", oauth)]
    rendered = login_page.render_login_html(prefix=prefix)
    assert f'data-prefix="{prefix}"' in rendered
    assert "fetch(prefix + '/auth/password-login'" in rendered
    assert f'href="{prefix}/auth/login?provider=oauth"' in rendered
    assert "https://fonts.googleapis.com" in rendered
    assert f"{prefix}/https://" not in rendered
    assert "window.location.assign((data && data.next) || (prefix + '/'))" in rendered
    bare = login_page.render_login_html()
    assert 'href="/auth/login?provider=oauth"' in bare
finally:
    login_page.list_session_providers = original
    login_page.list_interactive_entries = original_interactive

flow = DashboardOAuthFlow(flow_id="synthetic", server_name="test",
                         hermes_home="/tmp", redirect_uri="https://example.invalid/callback")
flow.expected_state = "test-state"
try:
    flow.deliver_callback(code="test-code", state="wrong-state", error=None, iss="https://issuer.invalid")
except ValueError:
    pass
else:
    raise AssertionError("OAuth state mismatch was accepted")
flow.deliver_callback(code="test-code", state="test-state", error=None, iss="https://issuer.invalid")
assert asyncio.run(flow.wait_for_callback(timeout=1)) == ("test-code", "test-state", "https://issuer.invalid")
source = (args.root / "tools/mcp/auth/flows.py").read_text()
assert "_authorization_code_result(*await dashboard_flow.wait_for_callback())" in source
source = (args.root / "approval/gate.py").read_text()
assert "def _presence(" in source and "_NOTIFIER_BLIND_APPROVAL_PLATFORMS" in source
stamp = json.loads((args.root / "install-stamp.json").read_text())
assert stamp["baseVersion"] == "1.1.2", "upstream image version differs from the reviewed release"
assert stamp["commit"] == "d8778557d325ba4ad5c7da02ec9717c7e7b72e66", "upstream image commit differs from the tag"
from hermes_cli.version_info import get_version_info
info = get_version_info()
assert info.base_version == "1.1.2" and info.commit == stamp["commit"]
print("upstream v1.1.2 image provenance, HA login, OAuth state/issuer and approval contracts: ok")
