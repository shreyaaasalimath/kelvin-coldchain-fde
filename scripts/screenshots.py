"""Capture real screenshots of the running app (web :3000, API :8000). Uses a locally installed Chrome."""
import asyncio, os, sys
from playwright.async_api import async_playwright
OUT = os.path.join(os.path.dirname(__file__), "..", "docs", "screenshots")
CHROME = os.environ.get("CHROME", "/usr/bin/google-chrome")

async def login(page, user):
    await page.goto("http://localhost:3000/login")
    await page.get_by_text(user).click()
    await page.wait_for_url("**/dashboard")
    await page.wait_for_timeout(1500)

async def shot(page, name, url=None, wait=1800):
    if url: await page.goto(url)
    await page.wait_for_timeout(wait)
    await page.screenshot(path=os.path.join(OUT, f"{name}.png"), full_page=True)
    print("saved", name)

async def main(artifact_case, freeze_case):
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
        page = await b.new_page(viewport={"width": 1440, "height": 900})
        await login(page, "dana.qa@northwind")
        await shot(page, "01-dashboard")
        await shot(page, "02-cases", "http://localhost:3000/cases")
        await shot(page, "03-case-freeze-reject", f"http://localhost:3000/cases/{freeze_case}", 2500)
        await page.goto(f"http://localhost:3000/cases/{artifact_case}")
        await page.wait_for_timeout(1500)
        await page.get_by_text("Draft with AI").click()
        await shot(page, "04-case-with-ai-draft", wait=2500)
        await page.get_by_text("Sign decision as").click()
        await shot(page, "05-case-after-decision", wait=4000)
        await page.goto("http://localhost:3000/knowledge"); await page.wait_for_timeout(1200)
        await page.get_by_role("button", name="Ask").click()
        await shot(page, "06-knowledge-copilot", wait=2500)
        await shot(page, "07-integrations", "http://localhost:3000/integrations")
        await shot(page, "08-evals", "http://localhost:3000/evals", 2500)
        await shot(page, "09-live", "http://localhost:3000/live", 2500)
        await shot(page, "10-audit", "http://localhost:3000/audit")
        await login(page, "rita.admin@meridian")
        await shot(page, "11-meridian-settings", "http://localhost:3000/settings")
        await b.close()

asyncio.run(main(sys.argv[1], sys.argv[2]))
