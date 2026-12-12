"""Browser end-to-end tests against the running stack (web :3000, API :8000, worker, mock :9100).

    pip install playwright pytest && python -m playwright install chromium   # or set CHROME=/path/to/chrome
    pytest e2e -q

These drive the real UI with a real browser, so they catch what unit and API tests cannot: wiring between
the Next.js pages, the API, the worker and the mock enterprise systems.
"""
from __future__ import annotations

import os

import httpx
import pytest
from playwright.sync_api import Page, expect, sync_playwright

WEB = os.environ.get("KELVIN_WEB", "http://localhost:3000")
API = os.environ.get("KELVIN_API", "http://localhost:8000")
MOCK = os.environ.get("KELVIN_MOCK", "http://localhost:9100")


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        exe = os.environ.get("CHROME")
        b = p.chromium.launch(executable_path=exe, args=["--no-sandbox"]) if exe else p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser):
    ctx = browser.new_context(viewport={"width": 1400, "height": 900})
    pg = ctx.new_page()
    yield pg
    ctx.close()


def login(page: Page, user: str) -> None:
    page.goto(f"{WEB}/login")
    page.get_by_text(user).click()
    page.wait_for_url("**/dashboard")
    expect(page.get_by_role("heading", name="Operations dashboard")).to_be_visible()


def api_token(user: str) -> dict:
    t = httpx.post(f"{API}/api/v1/auth/dev-login", json={"username": user}).json()["access_token"]
    return {"Authorization": f"Bearer {t}"}


def pending_case(user: str, rec: str) -> dict:
    items = httpx.get(f"{API}/api/v1/cases", params={"status": "PENDING_QA", "recommendation": rec, "limit": 50},
                      headers=api_token(user)).json()["items"]
    if not items:
        pytest.skip(f"no pending {rec} case left; reseed with `make seed` and drain the worker")
    return items[-1]


def test_live_stream_connects_without_token_in_url(page: Page):
    """The shell's SSE stream authenticates with the Authorization header; no request URL carries the token."""
    urls: list[str] = []
    page.on("request", lambda r: urls.append(r.url))
    login(page, "dana.qa@northwind")
    expect(page.get_by_text("live updates")).to_be_visible(timeout=10_000)
    assert any("/api/v1/stream" in u for u in urls)
    assert not any("access_token=" in u for u in urls)


def test_api_rejects_token_in_query_string():
    t = api_token("dana.qa@northwind")["Authorization"].split()[1]
    assert httpx.get(f"{API}/api/v1/me", params={"access_token": t}).status_code == 401


def test_qa_signs_decision_and_writeback_reaches_all_systems(page: Page):
    case = pending_case("dana.qa@northwind", "RELEASE_WITH_DEVIATION")
    login(page, "dana.qa@northwind")
    page.goto(f"{WEB}/cases/{case['id']}")
    expect(page.get_by_text("Why the engine recommends this")).to_be_visible()
    page.get_by_role("button", name="Sign decision as Dana Okafor").click()
    expect(page.get_by_text("By dana.qa@northwind")).to_be_visible(timeout=10_000)
    # The worker delivers the outbox; the page refreshes on SSE events. Allow a few delivery cycles.
    # precautionary hold + ERP decision + quality record + chat = 4 messages, all delivered
    expect(page.get_by_text("CLOSED", exact=True).first).to_be_visible(timeout=45_000)
    expect(page.locator("text=pending")).to_have_count(0)
    expect(page.locator("text=sent")).to_have_count(4)
    state = httpx.get(f"{MOCK}/_control/state").json()
    assert state["erp"]["northwind"][case["batch_no"]] == "UNRESTRICTED"
    assert any(d["batch_no"] == case["batch_no"] for d in state["deviations"])


def test_override_without_justification_is_rejected_in_ui(page: Page):
    case = pending_case("dana.qa@northwind", "RELEASE_WITH_DEVIATION")
    login(page, "dana.qa@northwind")
    page.goto(f"{WEB}/cases/{case['id']}")
    page.get_by_role("radio").nth(2).check()  # REJECT = override of the recommendation
    page.get_by_role("button", name="Sign decision as Dana Okafor").click()
    expect(page.get_by_text("requires a justification")).to_be_visible()


def test_analyst_cannot_decide(page: Page):
    case = pending_case("dana.qa@northwind", "RELEASE_WITH_DEVIATION")
    login(page, "priya.ops@northwind")
    page.goto(f"{WEB}/cases/{case['id']}")
    expect(page.get_by_text("You do not have QA approver rights")).to_be_visible()
    expect(page.get_by_role("button", name="Sign decision")).to_have_count(0)


def test_second_customer_sees_its_own_systems_only(page: Page):
    login(page, "rita.admin@meridian")
    expect(page.get_by_text("Meridian Specialty Pharmacy Network (simulated)")).to_be_visible()
    page.goto(f"{WEB}/integrations")
    expect(page.get_by_text("erp → orderhub_rest")).to_be_visible()
    expect(page.get_by_text("quality → jira")).to_be_visible()
    expect(page.get_by_text("erp_soap")).to_have_count(0)


def test_copilot_streams_a_cited_answer(page: Page):
    login(page, "dana.qa@northwind")
    page.goto(f"{WEB}/knowledge")
    page.get_by_role("button", name="Ask").click()
    expect(page.locator("text=[S1]").first).to_be_visible(timeout=15_000)
