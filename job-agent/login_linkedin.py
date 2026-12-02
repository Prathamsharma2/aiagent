import os
import sys
import time
import glob
from playwright.sync_api import sync_playwright

def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    session_dir = os.path.join(script_dir, "data", "browser_session")
    os.makedirs(session_dir, exist_ok=True)

    # 1. Clean stale locks
    for lock_file in glob.glob(os.path.join(session_dir, "Singleton*")):
        try:
            os.remove(lock_file)
        except Exception:
            pass

    print("=" * 60)
    print("🔐 LINKEDIN BROWSER LOGIN HELPER")
    print("=" * 60)
    print("🚀 Opening Chrome browser with your profile...")

    with sync_playwright() as p:
        browser = p.chromium.launch_persistent_context(
            user_data_dir=session_dir,
            headless=False,
            channel="chrome",
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-infobars",
                "--window-size=1280,850"
            ],
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        page = browser.pages[0] if browser.pages else browser.new_page()
        page.add_init_script("delete Object.getPrototypeOf(navigator).webdriver")
        page.set_default_navigation_timeout(90000)

        print("🌐 Navigating to LinkedIn login page...")
        try:
            page.goto("https://www.linkedin.com/login", wait_until="commit", timeout=60000)
        except Exception as e:
            print(f"ℹ️ Navigation: {e}")

        print("\n" + "=" * 60)
        print("👉 Screen par Chrome window khul chuki hai.")
        print("👉 Apna LinkedIn Email aur Password/OTP daal kar login karein.")
        print("👉 Jab login ho jaye, screen ke TOP-RIGHT par bane GREEN BUTTON par click karein:")
        print("   ['✅ LinkedIn Login Complete! Click Here To Save']")
        print("=" * 60 + "\n")

        # Injected confirmation button script
        inject_script = """() => {
            if (document.getElementById('agy-confirm-linkedin')) return;
            const btn = document.createElement('button');
            btn.id = 'agy-confirm-linkedin';
            btn.innerText = '✅ LinkedIn Login Complete! Click Here To Save';
            btn.style.cssText = 'position:fixed;top:15px;right:20px;z-index:999999999;background:#0a66c2;color:#ffffff;padding:12px 22px;font-size:15px;font-weight:bold;border:2px solid #ffffff;border-radius:25px;cursor:pointer;box-shadow:0 4px 15px rgba(0,0,0,0.5);font-family:sans-serif;';
            btn.onclick = () => { 
                window.__agy_confirmed_li = true; 
                btn.innerText = '💾 Saving session...';
                btn.style.background = '#057642';
            };
            document.body.appendChild(btn);
        }"""

        logged_in = False
        start_time = time.time()
        timeout_seconds = 900  # 15 minutes

        while time.time() - start_time < timeout_seconds:
            try:
                if page.is_closed():
                    print("ℹ️ Window closed.")
                    break

                # Ensure confirmation button is present
                try:
                    page.evaluate(inject_script)
                except Exception:
                    pass

                # Check if user clicked button
                confirmed = False
                try:
                    confirmed = page.evaluate("() => Boolean(window.__agy_confirmed_li)")
                except Exception:
                    pass

                if confirmed:
                    logged_in = True
                    break

                # Check URL redirect to feed
                current_url = page.url.lower()
                if "/feed" in current_url:
                    logged_in = True
                    break

                # Check li_at cookie
                cookies = browser.cookies("https://www.linkedin.com")
                if any(c.get("name") == "li_at" for c in cookies):
                    logged_in = True
                    break

            except Exception:
                pass

            time.sleep(1)

        if logged_in:
            print("\n🎉 SUCCESS: LinkedIn Login successfully confirmed!")
            time.sleep(3)
            print("💾 LinkedIn session aur cookies successfully save ho gaye.")
        else:
            print("\nℹ️ Session timeout ya close hua.")

        try:
            browser.close()
        except Exception:
            pass
        print("👋 Browser session closed.")

if __name__ == "__main__":
    main()
