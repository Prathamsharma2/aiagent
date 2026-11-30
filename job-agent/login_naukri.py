import os
import sys
import time
from playwright.sync_api import sync_playwright

def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    session_dir = os.path.join(script_dir, "data", "browser_session")
    os.makedirs(session_dir, exist_ok=True)

    print("=" * 60)
    print("🔐 NAUKRI BROWSER LOGIN HELPER")
    print("=" * 60)
    print("🚀 Opening Chrome browser with your profile...")

    # Clean stale locks
    import glob
    for lock_file in glob.glob(os.path.join(session_dir, "Singleton*")):
        try:
            os.remove(lock_file)
        except Exception:
            pass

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

        print("🌐 Navigating to Naukri login page...")
        try:
            page.goto("https://www.naukri.com/nlogin/login", wait_until="commit", timeout=60000)
        except Exception as e:
            print(f"ℹ️ Page loading in browser: {e}")

        print("\n" + "=" * 60)
        print("👉 Chrome window open hai.")
        print("👉 Apna Mobile/Email aur Password/OTP daal kar LOGIN karein.")
        print("⚡ Login hote hi yeh automatically session save karke confirm karega!")
        print("=" * 60 + "\n")

        # Smart wait loop: auto-detects successful login
        logged_in = False
        start_time = time.time()
        timeout_seconds = 600  # 10 minutes

        while time.time() - start_time < timeout_seconds:
            try:
                # Check if page is closed by user
                if page.is_closed():
                    print("ℹ️ Window closed by user.")
                    break

                current_url = page.url.lower()
                
                # Check URL redirect to dashboard / homepage / profile
                if "mnjuser" in current_url and "login" not in current_url:
                    logged_in = True
                    break

                # Check for profile elements (only visible when logged in)
                profile = page.query_selector(
                    ".view-profile-wrapper, a[href*='/mnjuser/profile'], a[title*='profile'], .user-name"
                )
                if profile:
                    logged_in = True
                    break

            except Exception:
                pass

            time.sleep(2)

        if logged_in:
            print("\n🎉 SUCCESS: Naukri Login detect ho gaya!")
            try:
                page.wait_for_timeout(4000)
            except Exception:
                pass
            print("💾 Session aur cookies successfully save ho gaye.")
        else:
            print("\nℹ️ Session timeout ya finish hua.")

        try:
            browser.close()
        except Exception:
            pass
        print("👋 Browser session closed.")

if __name__ == "__main__":
    main()
