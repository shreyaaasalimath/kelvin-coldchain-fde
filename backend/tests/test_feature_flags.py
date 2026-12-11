"""Feature-flag overrides are read per request, so every API process agrees without restarts."""
from kelvin.db import tenant_session
from kelvin.models import FeatureFlagOverride
from kelvin.tenancy.manifest import get_manifest
from tests.conftest import token


def _clear(tenant: str) -> None:
    with tenant_session(tenant) as s:
        s.query(FeatureFlagOverride).delete()


def test_override_written_elsewhere_is_seen_without_restart(api):
    _clear("northwind")
    h = token(api, "dana.qa@northwind")
    assert api.get("/api/v1/me", headers=h).json()["features"]["copilot"] is True
    # Simulate a different API process / admin tool writing the override directly.
    with tenant_session("northwind") as s:
        s.add(FeatureFlagOverride(tenant_id="northwind", flag="copilot", enabled=False, updated_by="other-process"))
    assert api.get("/api/v1/me", headers=h).json()["features"]["copilot"] is False
    r = api.post("/api/v1/ask", headers=h, json={"question": "what happens on freezing?"})
    assert r.status_code == 403
    assert get_manifest("northwind").features["copilot"] is True  # cached manifest never mutated
    _clear("northwind")


def test_flag_api_requires_admin_and_is_tenant_scoped(api):
    _clear("northwind"), _clear("meridian")
    assert api.put("/api/v1/config/flags", headers=token(api, "dana.qa@northwind"),
                   json={"flag": "narrative_drafts", "enabled": False}).status_code == 403
    r = api.put("/api/v1/config/flags", headers=token(api, "marcus.admin@northwind"),
                json={"flag": "narrative_drafts", "enabled": False})
    assert r.status_code == 200
    assert api.get("/api/v1/me", headers=token(api, "dana.qa@northwind")).json()["features"]["narrative_drafts"] is False
    assert api.get("/api/v1/me", headers=token(api, "sam.qa@meridian")).json()["features"]["narrative_drafts"] is True
    _clear("northwind")
