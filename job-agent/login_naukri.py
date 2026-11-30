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
    print("Opening Chrome with your persistent profile...")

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

        print("🌐 Navigating to Naukri Login page...")
        page.goto("https://www.naukri.com/nlogin/login", wait_until="domcontentloaded")

        print("\n👉 Chrome window mein apna Naukri login (Email/Phone + OTP/Password) complete karein.")
        print("👉 Login ho jaane ke baad profile page dikhega.")
        print("-" * 60)
        try:
            input("👉 Jab login ho jaye, session save karne ke liye yahan ENTER dabayein: ")
        except (KeyboardInterrupt, EOFError):
            pass

        print("💾 Session save ho raha hai...")
        page.wait_for_timeout(2000)
        browser.close()
        print("🎉 Login cookies aur session successfully save ho gaya!")
        print("Ab agent automatically aapke account se apply karega.")

if __name__ == "__main__":
    main()
