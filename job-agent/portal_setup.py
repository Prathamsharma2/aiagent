import os
import sys
import json
import time
from playwright.sync_api import sync_playwright

from free_guard import FreeGuard
from profile_loader import get_user_data_dict
from storage import clean_chrome_profile_state, get_portal_session_dir


FREE_JOB_PORTALS = [
    {
        "id": "naukri",
        "name": "Naukri.com",
        "url": "https://www.naukri.com/registration/createAccount",
        "login_url": "https://www.naukri.com/nlogin/login",
        "focus": "India IT / Data Science / Freshers (0-1 yr)",
    },
    {
        "id": "wellfound",
        "name": "Wellfound (AngelList Talent)",
        "url": "https://wellfound.com/jobs/signup",
        "login_url": "https://wellfound.com/login",
        "focus": "Startups (India + Global Remote) — Free direct founder apply",
    },
    {
        "id": "instahyre",
        "name": "Instahyre",
        "url": "https://www.instahyre.com/candidate/register/",
        "login_url": "https://www.instahyre.com/login/",
        "focus": "High-response Indian tech startups & product companies",
    },
    {
        "id": "cutshort",
        "name": "Cutshort",
        "url": "https://cutshort.io/profile/candidate-signup",
        "login_url": "https://cutshort.io/login",
        "focus": "India AI / Full-Stack direct recruiter chat",
    },
    {
        "id": "hirist",
        "name": "Hirist.tech",
        "url": "https://www.hirist.tech/jobseeker/register",
        "login_url": "https://www.hirist.tech/",
        "focus": "Exclusive Indian Software / Data Science / AI engineering jobs",
    },
    {
        "id": "internshala",
        "name": "Internshala",
        "url": "https://internshala.com/registration/student",
        "login_url": "https://internshala.com/login/user",
        "focus": "Fresher & Internship roles (India + Remote)",
    },
    {
        "id": "foundit",
        "name": "Foundit (Monster India)",
        "url": "https://www.foundit.in/seeker-profile/login",
        "login_url": "https://www.foundit.in/seeker-profile/login",
        "focus": "Pan-India corporate & IT roles",
    },
    {
        "id": "unstop",
        "name": "Unstop",
        "url": "https://unstop.com/auth/signup",
        "login_url": "https://unstop.com/auth/login",
        "focus": "India Campus, Fresher Tech & AI Hiring Challenges",
    },
    {
        "id": "indeed",
        "name": "Indeed India",
        "url": "https://secure.indeed.com/auth?hl=en_IN&service=my&co=IN&continue=https%3A%2F%2Fin.indeed.com%2F",
        "login_url": "https://in.indeed.com/",
        "focus": "Broad India + Haryana/NCR/Remote listings",
    },
    {
        "id": "shine",
        "name": "Shine.com",
        "url": "https://www.shine.com/registration/parser/",
        "login_url": "https://www.shine.com/myshine/login/",
        "focus": "Free resume parser signup + India IT jobs",
    },
    {
        "id": "glassdoor",
        "name": "Glassdoor India",
        "url": "https://www.glassdoor.co.in/profile/joinNow_input.htm",
        "login_url": "https://www.glassdoor.co.in/index.htm",
        "focus": "Company Easy Apply + salary insights",
    },
    {
        "id": "yc_waas",
        "name": "YC Work at a Startup",
        "url": "https://www.workatastartup.com/",
        "login_url": "https://www.workatastartup.com/",
        "focus": "Y Combinator funded startups (Remote + Engineering)",
    },
    {
        "id": "wwr",
        "name": "We Work Remotely",
        "url": "https://weworkremotely.com/users/sign_up",
        "login_url": "https://weworkremotely.com/users/sign_in",
        "focus": "Global 100% Remote programming jobs",
    },
]


def prefill_public_signup_fields(page, user_data: dict, resume_path: str) -> list[str]:
    """
    Safely pre-fills non-sensitive signup/profile fields (name, email, phone, location, resume)
    from profile.json without ever solving CAPTCHAs, setting passwords, or submitting OTPs.
    Returns list of filled field descriptions.
    """
    filled = []
    if not page:
        return filled

    try:
        is_paid, reason = FreeGuard.check_page_for_paid(page)
        if is_paid:
            print(f"  🛡️ [FreeGuard] Paid wall detected ({reason}) — leaving untouched.")
            return filled
    except Exception:
        pass

    # Upload resume if a visible file input is present (e.g. Shine parser / Naukri createAccount)
    if resume_path and os.path.exists(resume_path):
        try:
            for fi in page.locator("input[type='file']").all()[:3]:
                if fi.count() > 0:
                    fi.set_input_files(resume_path)
                    filled.append(f"resume:{os.path.basename(resume_path)}")
                    break
        except Exception:
            pass

    field_rules = [
        (["full name", "fullname", "your name"], user_data.get("name", "Pratham Sharma")),
        (["first name", "firstname", "fname"], user_data.get("first_name", "Pratham")),
        (["last name", "lastname", "surname"], user_data.get("last_name", "Sharma")),
        (["name"], user_data.get("name", "Pratham Sharma")),
        (["email", "e-mail"], user_data.get("email", "kkrpratham33@gmail.com")),
        (["mobile", "phone", "contact"], user_data.get("phone", "7988105180")),
        (["city", "location", "current city"], user_data.get("city", "Kurukshetra")),
        (["state"], user_data.get("state", "Haryana")),
        (["postal", "pincode", "pin code", "zip"], user_data.get("postal_code", "136118")),
    ]

    try:
        for inp in page.locator("input[type='text'], input[type='email'], input[type='tel'], input:not([type])").all()[:25]:
            try:
                if not inp.is_visible(timeout=120) or not inp.is_enabled():
                    continue
                cur = (inp.input_value() or "").strip()
                if cur:
                    continue
                meta = " ".join(
                    filter(
                        None,
                        [
                            inp.get_attribute("name"),
                            inp.get_attribute("id"),
                            inp.get_attribute("placeholder"),
                            inp.get_attribute("aria-label"),
                        ],
                    )
                ).lower()
                if any(bad in meta for bad in ["password", "otp", "captcha", "verification code", "search"]):
                    continue
                for keys, val in field_rules:
                    if val and any(k in meta for k in keys):
                        inp.fill(str(val))
                        filled.append(f"{keys[0]}={val}")
                        break
            except Exception:
                pass
    except Exception:
        pass

    return filled


def list_portals():
    print("=" * 72)
    print("🌐 13 FREE JOB PORTALS SUPPORTED FOR ASSISTED PROFILE SETUP")
    print("=" * 72)
    for idx, portal in enumerate(FREE_JOB_PORTALS, 1):
        print(f" {idx:2d}. {portal['name']:<30s} | {portal['focus']}")
        print(f"     Signup: {portal['url']}")
    print("=" * 72)


def run_interactive(portal_filter: str = "", batch_size: int = 5):
    script_dir = os.path.dirname(os.path.abspath(__file__))
    data_dir = os.path.join(script_dir, "data")
    status_file = os.path.join(data_dir, "portal_profiles.json")
    os.makedirs(data_dir, exist_ok=True)

    user_data = get_user_data_dict()
    resume_path = os.path.join(script_dir, "resume", "MYRESUME.pdf")
    if not os.path.exists(resume_path):
        resume_path = os.path.join(script_dir, "resume", "Pratham_Sharma_Resume_Improved.pdf")

    selected = FREE_JOB_PORTALS
    if portal_filter:
        toks = [t.strip().lower() for t in portal_filter.split(",") if t.strip()]
        selected = [p for p in FREE_JOB_PORTALS if any(t in p["id"] or t in p["name"].lower() for t in toks)]
        if not selected:
            print(f"⚠️ No matching portal for '{portal_filter}'. Showing all.")
            selected = FREE_JOB_PORTALS

    saved_status = {}
    if os.path.exists(status_file):
        try:
            with open(status_file, "r", encoding="utf-8") as f:
                saved_status = json.load(f)
        except Exception:
            saved_status = {}

    print("\n" + "=" * 72)
    print("🪟 ASSISTED MULTI-WINDOW PROFILE SETUP (1 CHROME WINDOW PER WEBSITE)")
    print(f"👤 Candidate: {user_data['name']} | {user_data['email']} | +91-{user_data['phone']}")
    print(f"📍 Address:   {user_data['address']} ({user_data['postal_code']})")
    print(f"📄 Resume:    {os.path.basename(resume_path)} | Batch Windows: {batch_size}")
    print("=" * 72)

    batch_size = max(1, min(batch_size, 5))
    with sync_playwright() as p:
        for b_start in range(0, len(selected), batch_size):
            batch = selected[b_start : b_start + batch_size]
            print(f"\n🚀 Opening Batch ({b_start + 1}..{b_start + len(batch)} of {len(selected)}): {len(batch)} separate Chrome windows...")
            opened_contexts = []
            try:
                for offset, portal in enumerate(batch):
                    portal_session_dir = get_portal_session_dir(portal["id"], data_dir=data_dir)
                    clean_chrome_profile_state(portal_session_dir)
                    win_x = 40 + (offset * 55)
                    win_y = 40 + (offset * 40)
                    print(f"  🪟 Window #{offset + 1}: {portal['name']} ({portal_session_dir})")
                    ctx = p.chromium.launch_persistent_context(
                        user_data_dir=portal_session_dir,
                        headless=False,
                        channel="chrome",
                        args=[
                            "--disable-blink-features=AutomationControlled",
                            "--no-sandbox",
                            "--no-first-run",
                            "--no-default-browser-check",
                            "--disable-session-crashed-bubble",
                            "--hide-crash-restore-bubble",
                            "--disable-infobars",
                            "--disable-dev-shm-usage",
                            f"--window-position={win_x},{win_y}",
                            "--window-size=1180,800",
                        ],
                        user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                    )
                    opened_contexts.append((portal, ctx))
                    page = ctx.pages[0] if ctx.pages else ctx.new_page()
                    try:
                        page.goto(portal["url"], timeout=25000, wait_until="domcontentloaded")
                        time.sleep(1.5)
                        filled = prefill_public_signup_fields(page, user_data, resume_path)
                        if filled:
                            print(f"    ✍️ [{portal['name']}] Pre-filled: {', '.join(filled)}")
                        else:
                            print(f"    ℹ️ [{portal['name']}] Open in Window #{offset + 1} — ready for Google/OTP/Profile setup.")
                    except Exception as e:
                        print(f"    ⚠️ [{portal['name']}] Navigation note: {e}")

                print("\n  👉 Har Chrome window mein sirf ussi website ki OTP / Password / CAPTCHA / Profile complete karein.")
                ans = input("  ⏎ Is batch ke sabhi windows complete hone par ENTER dabayein (ya 'quit' likhein): ").strip().lower()
                for portal, _ in opened_contexts:
                    saved_status[portal["id"]] = {
                        "name": portal["name"],
                        "session_dir": get_portal_session_dir(portal["id"], data_dir=data_dir),
                        "status": "skipped" if ans == "skip" else "session_saved",
                        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                    }
                with open(status_file, "w", encoding="utf-8") as f:
                    json.dump(saved_status, f, indent=2)
                if ans == "quit":
                    break
            finally:
                for _, ctx in opened_contexts:
                    try:
                        ctx.close()
                    except Exception:
                        pass

    print("\n✅ Dedicated multi-window portal sessions saved ->", status_file)


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--list" in args:
        list_portals()
    else:
        batch_n = 5
        for i, a in enumerate(args):
            if a == "--batch" and i + 1 < len(args) and args[i + 1].isdigit():
                batch_n = int(args[i + 1])
            elif a.startswith("--batch=") and a.split("=", 1)[1].isdigit():
                batch_n = int(a.split("=", 1)[1])
        filt = next((a for a in args if not a.startswith("-") and not a.isdigit()), "")
        run_interactive(portal_filter=filt, batch_size=batch_n)
