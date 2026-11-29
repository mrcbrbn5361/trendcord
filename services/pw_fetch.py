"""Playwright fetcher - ayri surecte calistirilir.

Web servisi ile ayni process'te Chromium acmak 2GB VM'de SEGV'ye yol aciyor.
Bu script sadece tek URL alir, JSON yazdirir ve cikar; ana process guvende kalir.
"""
import json, random, sys

UA = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
]

def main():
    url = sys.argv[1]
    timeout_ms = int(sys.argv[2]) if len(sys.argv) > 2 else 25000
    wait_ms = int(sys.argv[3]) if len(sys.argv) > 3 else 1500
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=[
                "--no-sandbox", "--disable-dev-shm-usage",
                "--disable-blink-features=AutomationControlled",
            ])
            context = browser.new_context(
                user_agent=random.choice(UA),
                locale="tr-TR",
                viewport={"width": 1366, "height": 768},
                extra_http_headers={"Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8"},
            )
            try:
                context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined});")
            except Exception:
                pass
            page = context.new_page()
            status = 0
            try:
                resp = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                status = int(resp.status) if resp else 0
            except Exception:
                status = 0
            try:
                page.wait_for_timeout(wait_ms)
                page.mouse.wheel(0, 1200)
                page.wait_for_timeout(500)
            except Exception:
                pass
            html = page.content()
            final = page.url
            context.close()
            browser.close()
        print(json.dumps({"html": html or "", "status": status, "url": final or url}))
    except Exception as e:
        print(json.dumps({"html": "", "status": 0, "url": url, "error": str(e)[:200]}))

if __name__ == "__main__":
    main()
