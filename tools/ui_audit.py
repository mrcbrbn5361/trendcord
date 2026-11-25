"""Trendcord UI audit: tüm sayfaları birden fazla ekran genişliğinde tarar.

Kullanim:
    python tools/ui_audit.py [base_url]

Cikti: HTTP status, yatay tasma ve console error'lar.
"""
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
PATHS = [
    "/", "/features", "/how-it-works", "/servers", "/users", "/compare",
    "/stats", "/privacy", "/terms", "/alerts", "/favorites", "/komutlar",
    "/mcp",
]
WIDTHS = [375, 768, 1280]
issues = 0

with sync_playwright() as p:
    chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    browser = p.chromium.launch(executable_path=str(chrome), args=["--no-sandbox"]) if chrome.exists() else p.chromium.launch()
    for width in WIDTHS:
        for path in PATHS:
            page = browser.new_page(viewport={"width": width, "height": 800})
            errors = []
            base_origin = BASE.rstrip("/")

            def on_console(m):
                if m.type != "error":
                    return
                loc = (m.location or {}).get("url", "")
                if loc.startswith(base_origin):
                    errors.append(m.text[:120])

            page.on("console", on_console)
            page.on("pageerror", lambda e: errors.append(str(e)[:120]))
            try:
                resp = page.goto(BASE + path, wait_until="domcontentloaded", timeout=15000)
                page.wait_for_timeout(250)
                sw = page.evaluate("document.documentElement.scrollWidth")
                cw = page.evaluate("document.documentElement.clientWidth")
                status = resp.status if resp else 0
                overflow = sw > cw
                real_errors = [e for e in errors if "Uncaught" in e or "Failed to load resource" in e]
                if status >= 500 or overflow or real_errors:
                    issues += 1
                    print(f"[{width}] {path} status={status} overflow={overflow} errors={real_errors[:2]}")
            except Exception as e:
                issues += 1
                print(f"[{width}] {path} EXCEPTION {str(e)[:100]}")
            page.close()
    browser.close()

print(f"AUDIT TAMAMLANDI: {issues} sorun")
sys.exit(1 if issues else 0)