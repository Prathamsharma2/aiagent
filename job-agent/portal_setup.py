import json
import os
import re
import signal
import sys
import time
from playwright.sync_api import sync_playwright

from free_guard import FreeGuard
from profile_loader import choose_phone_value_for_element, get_user_data_dict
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
        "url": "https://www.instahyre.com/candidates/register/",
        "login_url": "https://www.instahyre.com/login/",
        "focus": "High-response Indian tech startups & product companies",
    },
    {
        "id": "cutshort",
        "name": "Cutshort",
        "url": "https://cutshort.io/?redirect_url=%2Fprofile%2Fcandidate-signup",
        "login_url": "https://cutshort.io/login",
        "focus": "India AI / Full-Stack direct recruiter chat",
    },
    {
        "id": "hirist",
        "name": "Hirist.com",
        "url": "https://www.hirist.com/",
        "login_url": "https://www.hirist.com/",
        "focus": "Exclusive Indian Software / Data Science / AI engineering jobs",
    },
    {
        "id": "shine",
        "name": "Shine.com",
        "url": "https://www.shine.com/registration/parser/",
        "login_url": "https://www.shine.com/myshine/login/",
        "focus": "Free resume parser signup + India IT jobs",
    },
    {
        "id": "unstop",
        "name": "Unstop",
        "url": "https://unstop.com/auth/signup",
        "login_url": "https://unstop.com/auth/login",
        "focus": "India Campus, Fresher Tech & AI Hiring Challenges",
    },
    {
        "id": "apna",
        "name": "Apna.co",
        "url": "https://apna.co/?user_auth=phone_number",
        "login_url": "https://apna.co/?user_auth=phone_number",
        "focus": "Free India Tech, Data & Operations jobs (Phone OTP)",
    },
    {
        "id": "foundit",
        "name": "Foundit (Monster India)",
        "url": "https://www.foundit.in/rio/login",
        "login_url": "https://www.foundit.in/rio/login",
        "focus": "Pan-India corporate & IT roles",
    },
    {
        "id": "internshala",
        "name": "Internshala",
        "url": "https://internshala.com/registration/student?utm_source=is_header_homepage",
        "login_url": "https://internshala.com/login/user",
        "focus": "Fresher & Internship roles (India + Remote)",
    },
    {
        "id": "weekday",
        "name": "Weekday",
        "url": "https://www.weekday.works/candidates",
        "login_url": "https://www.weekday.works/candidates",
        "focus": "Startups & YC-backed India tech auto-apply",
    },
    {
        "id": "indeed",
        "name": "Indeed India",
        "url": "https://in.indeed.com/",
        "login_url": "https://in.indeed.com/",
        "focus": "Broad India + Haryana/NCR/Remote listings",
    },
    {
        "id": "yc_waas",
        "name": "YC Work at a Startup",
        "url": "https://www.workatastartup.com/",
        "login_url": "https://www.workatastartup.com/",
        "focus": "Y Combinator funded startups (Remote + Engineering)",
    },
    {
        "id": "remotive",
        "name": "Remotive",
        "url": "https://remotive.com/web/login",
        "login_url": "https://remotive.com/web/login",
        "focus": "Global 100% Remote software & AI jobs",
    },
]


def _click_if_visible(page, loc, timeout: int = 1200, force: bool = False) -> bool:
    """Safely clicks the first visible locator match without throwing on absent controls."""
    try:
        cnt = loc.count()
        for idx in range(min(cnt, 5)):
            item = loc.nth(idx)
            if item.is_visible(timeout=250) and item.is_enabled():
                item.click(timeout=timeout, force=force)
                return True
    except Exception:
        pass
    return False


def _load_portal_password(data_dir: str = "") -> str:
    """Loads user-configured portal password from env or gitignored data/portal_credentials.json."""
    env_pw = (os.environ.get("PORTAL_PASSWORD") or "").strip()
    if env_pw:
        return env_pw
    if not data_dir:
        data_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
    cred_path = os.path.join(data_dir, "portal_credentials.json")
    if os.path.exists(cred_path):
        try:
            with open(cred_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return str(data.get("portal_password") or "").strip()
        except Exception:
            pass
    return ""


def _fill_text_control(el, value: str, label: str, filled: list[str], mask_log: bool = False) -> bool:
    """Fills an input/textarea cleanly using Playwright fill + blur so React/Angular state updates."""
    try:
        el.scroll_into_view_if_needed(timeout=400)
        el.click(timeout=400)
        el.fill(str(value))
        try:
            el.evaluate("e => { e.dispatchEvent(new Event('input', {bubbles:true})); e.dispatchEvent(new Event('change', {bubbles:true})); }")
        except Exception:
            pass
        filled.append(f"{label}=***" if mask_log else f"{label}={value[:32]}")
        return True
    except Exception:
        return False


def prefill_public_signup_fields(page, user_data: dict, resume_path: str, portal_password: str = "") -> list[str]:
    """
    Safely pre-fills signup and onboarding profile fields (name, email, phone, optional user password,
    location, education, skills, links, bio, resume, Terms checkboxes). Never solves CAPTCHAs or OTPs.
    """
    filled = []
    if not page:
        return filled

    try:
        is_paid, reason = FreeGuard.check_page_for_paid(page)
        if is_paid:
            print(f"  🛡️ [FreeGuard] Paid wall detected ({reason}) — leaving untouched.", flush=True)
            return filled
    except Exception:
        pass

    # Upload resume if a file input is present and hasn't been uploaded yet in this DOM
    if resume_path and os.path.exists(resume_path):
        try:
            for fi in page.locator("input[type='file']").all()[:3]:
                try:
                    cur_files = fi.evaluate("el => el.files ? el.files.length : 0")
                    if cur_files == 0:
                        fi.set_input_files(resume_path)
                        filled.append(f"resume={os.path.basename(resume_path)}")
                        break
                except Exception:
                    pass
        except Exception:
            pass

    bio_text = (
        "BCA Computer Science student (Chitkara University, 2023-2026) & Software/AI Engineer "
        "experienced in Python, FastAPI, Generative AI, LangChain, SQL, and React (HastyGo & SkyBrisk)."
    )
    skills_text = "Python, FastAPI, Machine Learning, Generative AI, LangChain, SQL, PostgreSQL, React, Next.js"

    # Order matters: email/mobile MUST match before generic full name, without colliding with user_name!
    email_keys = ("email", "e-mail", "user[email]", "id_email")
    phone_keys = ("mobile", "phone", "cell_phone", "contact_no", "phonenumber", "id_cell_phone")
    skip_keys = ("password", "passcode", "otp", "captcha", "verification code", "search", "countrycode", "country_code", "query", "loc")

    exact_rules = [
        (("first name", "firstname", "first_name", "fname"), user_data.get("first_name", "Pratham")),
        (("last name", "lastname", "last_name", "surname", "lname"), user_data.get("last_name", "Sharma")),
        (("full name", "fullname", "full_name", "your name", "user[name]", "user_name", "id_name"), user_data.get("name", "Pratham Sharma")),
        (("github",), user_data.get("github_url", "https://github.com/Prathamsharma2")),
        (("linkedin",), user_data.get("linkedin_url", "https://www.linkedin.com/in/prathamsharma2")),
        (("portfolio", "website", "personal url"), user_data.get("portfolio_url", "https://github.com/Prathamsharma2")),
        (("postal", "pincode", "pin code", "zip"), user_data.get("postal_code", "136118")),
        (("current city", "city", "hometown"), user_data.get("city", "Kurukshetra")),
        (("address", "street", "locality"), user_data.get("address", "Thanesar, Kurukshetra, Haryana, India")),
        (("location",), f"{user_data.get('city', 'Kurukshetra')}, {user_data.get('state', 'Haryana')}"),
        (("state",), user_data.get("state", "Haryana")),
        (("country",), user_data.get("country", "India")),
        (("university", "college", "institute", "school"), user_data.get("university", "Chitkara University")),
        (("degree", "qualification"), user_data.get("degree", "Bachelor of Computer Applications (BCA)")),
        (("branch", "specialization", "field of study", "stream", "major", "course"), user_data.get("field_of_study", "Computer Science")),
        (("cgpa", "gpa", "percentage"), user_data.get("gpa", "8.5")),
        (("headline", "role title", "job title", "current title"), user_data.get("current_title", "Software Engineer")),
        (("company", "employer", "organization"), user_data.get("current_company", "HastyGo")),
        (("skills", "key skills"), skills_text),
    ]

    selector = (
        "input[type='text'], input[type='email'], input[type='tel'], "
        "input[type='number'], input[type='url'], input:not([type]), textarea"
    )
    try:
        for inp in page.locator(selector).all()[:30]:
            try:
                if not inp.is_visible(timeout=100) or not inp.is_enabled():
                    continue
                cur = (inp.input_value() or "").strip()
                if cur:
                    continue
                tag = (inp.evaluate("e => e.tagName.toLowerCase()") or "").strip()
                itype = (inp.get_attribute("type") or "").lower().strip()
                meta = " ".join(
                    filter(
                        None,
                        [
                            inp.get_attribute("name"),
                            inp.get_attribute("id"),
                            inp.get_attribute("placeholder"),
                            inp.get_attribute("aria-label"),
                            inp.get_attribute("autocomplete"),
                        ],
                    )
                ).lower()

                if any(bad in meta for bad in skip_keys):
                    continue

                if itype == "email" or any(k in meta for k in email_keys):
                    _fill_text_control(inp, user_data.get("email", "kkrpratham33@gmail.com"), "email", filled)
                    continue

                if itype == "tel" or any(k in meta for k in phone_keys):
                    ph_val = choose_phone_value_for_element(inp, user_data)
                    if _fill_text_control(inp, ph_val, "phone", filled):
                        try:
                            now_v = (inp.input_value() or "").strip()
                            if now_v.startswith("+7") or now_v.startswith("7 988"):
                                _fill_text_control(inp, user_data.get("phone_full", "+91 7988105180"), "phone", filled)
                        except Exception:
                            pass
                    continue

                if tag == "textarea" and any(k in meta for k in ("summary", "about", "bio", "headline", "describe", "cover")):
                    _fill_text_control(inp, bio_text, "bio", filled)
                    continue

                matched = False
                for keys, val in exact_rules:
                    if val and any(k in meta for k in keys):
                        _fill_text_control(inp, str(val), keys[0], filled)
                        matched = True
                        break
                if matched:
                    continue

                # Only match plain 'name' when it isn't username/company/file
                name_attr = (inp.get_attribute("name") or "").lower().strip()
                id_attr = (inp.get_attribute("id") or "").lower().strip()
                if name_attr == "name" or id_attr == "name" or ("your name" in meta):
                    _fill_text_control(inp, user_data.get("name", "Pratham Sharma"), "name", filled)
            except Exception:
                pass
    except Exception:
        pass

    # Fill password fields when user explicitly configured portal_password locally
    if portal_password:
        try:
            for pw in page.locator("input[type='password']").all()[:4]:
                try:
                    if pw.is_visible(timeout=80) and pw.is_enabled() and not (pw.input_value() or "").strip():
                        _fill_text_control(pw, portal_password, "password", filled, mask_log=True)
                except Exception:
                    pass
        except Exception:
            pass

    # Safely check Terms / Privacy Policy checkboxes
    try:
        for cb in page.locator("input[type='checkbox']").all()[:10]:
            try:
                if not cb.is_visible(timeout=80) or not cb.is_enabled() or cb.is_checked():
                    continue
                cb_meta = " ".join(
                    filter(
                        None,
                        [
                            cb.get_attribute("name"),
                            cb.get_attribute("id"),
                            cb.get_attribute("aria-label"),
                            cb.evaluate("e => (e.closest('label,div,p,form')?.innerText || '').slice(0, 120)"),
                        ],
                    )
                ).lower()
                if any(ok in cb_meta for ok in ("term", "privacy", "agree", "policy", "consent", "whatsapp")):
                    if "whatsapp" not in cb_meta and "promotional" not in cb_meta:
                        cb.check(force=True, timeout=400)
                        filled.append("terms_checked")
            except Exception:
                pass
    except Exception:
        pass

    return filled


def _detect_pending_user_blocker(page) -> str:
    """Returns a short Hindi/English hint when the page is genuinely waiting on user OTP/Password/CAPTCHA."""
    try:
        info = page.evaluate("""() => {
            const visible = el => el && el.offsetParent !== null && !el.disabled;
            const inputs = Array.from(document.querySelectorAll('input'));
            const emptyPw = inputs.some(i => visible(i) && i.type === 'password' && !(i.value || '').trim());
            const emptyOtp = inputs.some(i => visible(i) && !(i.value || '').trim() && /otp|code|verify/i.test((i.name||'')+(i.id||'')+(i.placeholder||'')));
            const bodyTxt = (document.body?.innerText || '').slice(0, 2000).toLowerCase();
            const hasCaptcha = /captcha|security check|verify you are human|just a moment/.test(bodyTxt) || !!document.querySelector('[name*=turnstile],[src*=recaptcha],[src*=hcaptcha]');
            const hasGoogle = Array.from(document.querySelectorAll('button,a')).some(b => visible(b) && /google/i.test(b.innerText||''));
            return { emptyPw, emptyOtp, hasCaptcha, hasGoogle };
        }""")
        if info.get("hasCaptcha"):
            return "🛡️ Security/CAPTCHA verify karein"
        if info.get("emptyOtp"):
            return "📲 OTP enter karke Verify dabao"
        if info.get("emptyPw"):
            return "🔑 Password daalein (ya Google click karein)"
        if info.get("hasGoogle"):
            return "👉 Google Sign-In / Form complete karein"
    except Exception:
        pass
    return "🤖 Auto-filling active..."


def auto_advance_portal_window(page, portal_id: str, user_data: dict, resume_path: str, wstate: dict, portal_password: str = "") -> list[str]:
    """
    Continuously fills new step fields (including user-configured portal_password) AND submits
    non-CAPTCHA signup/login steps once per page state, switching signup->login if account exists.
    """
    actions = []
    if not page:
        return actions

    done_acts = wstate.setdefault("actions_done", set())
    last_url = (page.url or "").split("?")[0]
    if wstate.get("last_url") != last_url:
        wstate["last_url"] = last_url

    # 1. Fill any newly rendered visible inputs / password / resume / terms
    filled = prefill_public_signup_fields(page, user_data, resume_path, portal_password=portal_password)
    actions.extend(filled)

    # Guard: never click Submit automatically if CAPTCHA or empty OTP box is waiting for user
    try:
        blocker_info = page.evaluate("""() => {
            const visible = el => el && el.offsetParent !== null && !el.disabled;
            const inputs = Array.from(document.querySelectorAll('input'));
            const emptyOtp = inputs.some(i => visible(i) && !(i.value || '').trim() && /otp|verify/i.test((i.name||'')+(i.id||'')+(i.placeholder||'')) && (i.name||'').toLowerCase() !== 'otpidentifier');
            const bodyTxt = (document.body?.innerText || '').slice(0, 3500).toLowerCase();
            const hasCaptcha = /captcha|security check|verify you are human|just a moment/.test(bodyTxt) || !!document.querySelector('[name*=turnstile],[src*=recaptcha],[src*=hcaptcha]');
            return { emptyOtp, hasCaptcha, bodyTxt };
        }""")
    except Exception:
        blocker_info = {"emptyOtp": False, "hasCaptcha": False, "bodyTxt": ""}

    if blocker_info.get("hasCaptcha") or blocker_info.get("emptyOtp"):
        return actions

    body_txt = blocker_info.get("bodyTxt") or ""

    # 2. Portal-specific landing/wizard clicks & submit
    try:
        if portal_id == "hirist":
            if "hirist_gotit" not in done_acts:
                if _click_if_visible(page, page.get_by_role("button", name="Got it")):
                    done_acts.add("hirist_gotit")
                    actions.append("click:Got it")
            if "hirist_register" not in done_acts and page.locator("[role='dialog'] input[name='otpIdentifier']").count() == 0:
                if _click_if_visible(page, page.locator("button:text-is('Register')"), force=True):
                    done_acts.add("hirist_register")
                    actions.append("click:Register")
                    page.wait_for_timeout(800)
            if "hirist_send_otp" not in done_acts:
                try:
                    oid = page.locator("[role='dialog'] input[name='otpIdentifier']").first
                    if oid.is_visible(timeout=200):
                        if not (oid.input_value() or "").strip():
                            _fill_text_control(oid, user_data.get("phone", "7988105180"), "mobile", actions)
                        if _click_if_visible(page, page.locator("[role='dialog'] button:has-text('Get OTP')")):
                            done_acts.add("hirist_send_otp")
                            actions.append("click:Get OTP")
                except Exception:
                    pass

        elif portal_id == "cutshort":
            if "cutshort_get_started" not in done_acts and page.locator("input[type='tel'], input[name='phone']").count() == 0:
                if _click_if_visible(page, page.get_by_role("button", name="Get started")):
                    done_acts.add("cutshort_get_started")
                    actions.append("click:Get started")
                    page.wait_for_timeout(400)
            if "cutshort_terms" not in done_acts:
                try:
                    cb = page.locator("input[type='checkbox']").first
                    if cb.is_visible(timeout=200) and not cb.is_checked():
                        cb.check(force=True)
                        done_acts.add("cutshort_terms")
                        actions.append("check:Terms")
                except Exception:
                    pass
            if "cutshort_phone_btn" not in done_acts:
                if _click_if_visible(page, page.get_by_role("button", name="Login using phone")):
                    done_acts.add("cutshort_phone_btn")
                    actions.append("click:Login using phone")
                    page.wait_for_timeout(400)
                    actions.extend(prefill_public_signup_fields(page, user_data, resume_path, portal_password=portal_password))
            if "cutshort_submit" not in done_acts:
                try:
                    ph = page.locator("input[name='phone'], input[type='tel']").first
                    em = page.locator("input[name='email']").first
                    if ph.is_visible(timeout=150) and (ph.input_value() or "").strip() and em.is_visible(timeout=150) and (em.input_value() or "").strip():
                        if _click_if_visible(page, page.get_by_role("button", name="Get login link")):
                            done_acts.add("cutshort_submit")
                            actions.append("click:Get login link")
                except Exception:
                    pass

        elif portal_id == "naukri":
            if "naukri_switch_login" not in done_acts and ("already registered" in body_txt or "email is already" in body_txt or "mobile number is already" in body_txt):
                done_acts.add("naukri_switch_login")
                page.goto("https://www.naukri.com/nlogin/login", timeout=15000, wait_until="domcontentloaded")
                actions.append("goto:nlogin")
                return actions
            if "naukri_fresher" not in done_acts:
                if _click_if_visible(page, page.locator("[data-val='fresher'], div:has-text(\"I'm a fresher\"), h2:has-text(\"I'm a fresher\")"), force=True):
                    done_acts.add("naukri_fresher")
                    actions.append("select:I'm a fresher")
            if portal_password:
                try:
                    pw = page.locator("input[type='password']").first
                    if pw.is_visible(timeout=150) and (pw.input_value() or "").strip():
                        if "nlogin" in (page.url or "").lower():
                            if "naukri_login_submit" not in done_acts:
                                if _click_if_visible(page, page.locator("button[type='submit']:has-text('Login'), button.loginButton")):
                                    done_acts.add("naukri_login_submit")
                                    actions.append("click:Login")
                        elif "naukri_submit" not in done_acts:
                            if _click_if_visible(page, page.locator("button[type='submit']:has-text('Register now'), button.submitbtn")):
                                done_acts.add("naukri_submit")
                                actions.append("click:Register now")
                except Exception:
                    pass

        elif portal_id == "wellfound":
            if "wf_switch_login" not in done_acts and ("already been taken" in body_txt or "already exists" in body_txt):
                done_acts.add("wf_switch_login")
                page.goto("https://wellfound.com/login", timeout=15000, wait_until="domcontentloaded")
                actions.append("goto:wellfound/login")
                return actions
            if portal_password:
                try:
                    pw = page.locator("input[type='password']").first
                    em = page.locator("input[type='email'], input[name='username']").first
                    if pw.is_visible(timeout=150) and (pw.input_value() or "").strip() and em.is_visible(timeout=150) and (em.input_value() or "").strip():
                        on_login = "/login" in (page.url or "").lower()
                        act_key = "wf_login_submit" if on_login else "wf_submit"
                        if act_key not in done_acts:
                            if _click_if_visible(page, page.locator("input[type='submit'], button[type='submit']:has-text('Sign up'), button[type='submit']:has-text('Log in')")):
                                done_acts.add(act_key)
                                actions.append("click:Log in" if on_login else "click:Sign up")
                except Exception:
                    pass

        elif portal_id == "instahyre":
            if "instahyre_submit" not in done_acts:
                try:
                    nm = page.locator("input[name='name']").first
                    em = page.locator("input[name='email']").first
                    cb = page.locator("input[type='checkbox']").first
                    if nm.is_visible(timeout=150) and (nm.input_value() or "").strip() and em.is_visible(timeout=150) and (em.input_value() or "").strip():
                        if cb.is_visible(timeout=150) and not cb.is_checked():
                            cb.check(force=True)
                        if _click_if_visible(page, page.locator("button:has-text('Get started')")):
                            done_acts.add("instahyre_submit")
                            actions.append("click:Get started")
                except Exception:
                    pass
            elif "instahyre_step2" not in done_acts:
                if _click_if_visible(page, page.locator("button[type='submit']:has-text('Continue'), button[type='submit']:has-text('Save'), button[type='submit']:has-text('Submit')")):
                    done_acts.add("instahyre_step2")
                    actions.append("click:Continue")

        elif portal_id == "shine":
            if "shine_submit" not in done_acts and portal_password:
                try:
                    pw = page.locator("#id_password, input[type='password']").first
                    cb = page.locator("#id_privacy, input[type='checkbox']").first
                    if pw.is_visible(timeout=150) and (pw.input_value() or "").strip():
                        if cb.is_visible(timeout=150) and not cb.is_checked():
                            cb.check(force=True)
                        if _click_if_visible(page, page.locator("#registerButton, button:has-text('Register')")):
                            done_acts.add("shine_submit")
                            actions.append("click:Register")
                except Exception:
                    pass

        elif portal_id == "internshala":
            if "internshala_submit" not in done_acts and portal_password:
                try:
                    pw = page.locator("input[type='password']").first
                    if pw.is_visible(timeout=150) and (pw.input_value() or "").strip():
                        if _click_if_visible(page, page.locator("#registration_submit, button[type='submit']:has-text('Sign up'), button[type='submit']:has-text('Register')")):
                            done_acts.add("internshala_submit")
                            actions.append("click:Sign up")
                except Exception:
                    pass

        elif portal_id == "foundit":
            if "foundit_cookie" not in done_acts:
                if _click_if_visible(page, page.locator("#acceptAll, button:has-text('Accept All')")):
                    done_acts.add("foundit_cookie")
                    actions.append("click:AcceptAll")

        elif portal_id == "unstop":
            if "unstop_role" not in done_acts:
                if _click_if_visible(page, page.locator("label:has-text('College Student'), label:has-text('Fresher'), mat-radio-button:has-text('Student')"), force=True):
                    done_acts.add("unstop_role")
                    actions.append("select:Student")
            if "unstop_submit" not in done_acts:
                try:
                    ph = page.locator("input[type='tel']").first
                    if ph.is_visible(timeout=150) and (ph.input_value() or "").strip():
                        if _click_if_visible(page, page.locator("button:has-text('Create account')")):
                            done_acts.add("unstop_submit")
                            actions.append("click:Create account")
                except Exception:
                    pass

        elif portal_id == "apna":
            if "apna_submit" not in done_acts:
                try:
                    ph = page.locator("input[type='tel'], input[placeholder*='mobile' i], input[placeholder*='number' i]").first
                    if ph.is_visible(timeout=150) and (ph.input_value() or "").strip():
                        if _click_if_visible(page, page.locator("button:has-text('Continue'), button:has-text('Verify'), button:has-text('Get OTP')")):
                            done_acts.add("apna_submit")
                            actions.append("click:Continue")
                except Exception:
                    pass
    except Exception:
        pass

    return actions


def list_portals():
    print("=" * 72)
    print(f"🌐 {len(FREE_JOB_PORTALS)} FREE JOB PORTALS — INDIVIDUAL LINKS & COMMANDS")
    print("=" * 72)
    for idx, portal in enumerate(FREE_JOB_PORTALS, 1):
        print(f" {idx:2d}. {portal['name']:<30s} [{portal['id']}] | {portal['focus']}")
        print(f"     Signup Link : {portal['url']}")
        print(f"     Login Link  : {portal['login_url']}")
        print(f"     Single Cmd  : python3 job-agent/portal_setup.py {portal['id']}")
    print("=" * 72)
    print(" Custom URL Cmd  : python3 job-agent/portal_setup.py --url \"<ANY_JOB_SITE_URL>\"")
    print("=" * 72)


def _portal_entry_from_url(custom_url: str) -> dict:
    """Builds a portal config entry for an arbitrary custom link passed via --url."""
    from urllib.parse import urlparse
    url = custom_url.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    host = (urlparse(url).netloc or "custom").lower().replace("www.", "")
    # Match known portal if domain overlaps
    for p in FREE_JOB_PORTALS:
        p_host = (urlparse(p["url"]).netloc or "").lower().replace("www.", "")
        if p_host and (p_host in host or host in p_host):
            entry = dict(p)
            entry["url"] = url
            return entry
    slug = re.sub(r"[^a-z0-9_]+", "_", host).strip("_") or "custom"
    return {
        "id": f"custom_{slug[:24]}",
        "name": f"Custom ({host})",
        "url": url,
        "login_url": url,
        "focus": "Custom portal URL",
    }


INJECT_CONTROL_BAR_JS = """(statusMsg) => {
    if (!document.body) return;
    let bar = document.getElementById('agy-portal-bar');
    if (!bar) {
        bar = document.createElement('div');
        bar.id = 'agy-portal-bar';
        bar.style.cssText = 'position:fixed;bottom:16px;right:16px;z-index:2147483647;display:flex;align-items:center;gap:8px;background:rgba(15,23,42,0.95);color:#e2e8f0;padding:8px 12px;border-radius:28px;box-shadow:0 6px 24px rgba(0,0,0,0.45);font-family:-apple-system,sans-serif;font-size:12px;';
        const lbl = document.createElement('span');
        lbl.id = 'agy-portal-msg';
        lbl.style.cssText = 'max-width:290px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding:0 4px;color:#93c5fd;font-weight:500;';
        const doneBtn = document.createElement('button');
        doneBtn.innerText = '✅ Done (Save)';
        doneBtn.style.cssText = 'background:#057642;color:#fff;border:none;border-radius:18px;padding:7px 14px;font-size:13px;font-weight:600;cursor:pointer;';
        doneBtn.onclick = () => { window.__agy_portal_status = 'done'; doneBtn.innerText = '💾 Saving...'; };
        const skipBtn = document.createElement('button');
        skipBtn.innerText = '⏭️ Skip';
        skipBtn.style.cssText = 'background:#475569;color:#fff;border:none;border-radius:18px;padding:7px 12px;font-size:13px;font-weight:600;cursor:pointer;';
        skipBtn.onclick = () => { window.__agy_portal_status = 'skip'; skipBtn.innerText = 'Skipping...'; };
        bar.appendChild(lbl);
        bar.appendChild(doneBtn);
        bar.appendChild(skipBtn);
        document.body.appendChild(bar);
    }
    const msgEl = document.getElementById('agy-portal-msg');
    if (msgEl && statusMsg) msgEl.innerText = statusMsg;
}"""


def _looks_authenticated_redirect(initial_url: str, current_url: str) -> bool:
    """True only when URL leaves auth/signup/challenge pages for a logged-in dashboard/onboarding path."""
    cur = (current_url or "").lower().split("?")[0]
    init = (initial_url or "").lower().split("?")[0]
    if not cur or cur == "about:blank" or cur == init:
        return False
    blocked_cues = (
        "login", "signin", "sign_in", "signup", "sign-up", "sign_up",
        "register", "registration", "createaccount", "auth", "joinnow",
        "challenge", "captcha", "verify", "otp", "sso", "oauth", "accounts.google"
    )
    if any(k in cur for k in blocked_cues):
        return False
    auth_cues = (
        "mnjuser", "homepage", "dashboard", "onboarding", "profile",
        "welcome", "candidate/home", "student/dashboard", "myshine", "feed"
    )
    return any(k in cur for k in auth_cues)


def _open_portal_context(p, portal: dict, portal_session_dir: str, win_x: int, win_y: int):
    """Launches an isolated persistent Chrome window cleanly with fallback retry."""
    clean_chrome_profile_state(portal_session_dir)
    launch_args = [
        "--disable-blink-features=AutomationControlled",
        "--no-sandbox",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-session-crashed-bubble",
        "--hide-crash-restore-bubble",
        "--disable-infobars",
        "--disable-dev-shm-usage",
        "--password-store=basic",
        "--use-mock-keychain",
        f"--window-position={win_x},{win_y}",
        "--window-size=1180,800",
    ]
    ua = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    try:
        return p.chromium.launch_persistent_context(
            user_data_dir=portal_session_dir,
            headless=False,
            channel="chrome",
            args=launch_args,
            user_agent=ua,
            timeout=20000,
        )
    except Exception as first_err:
        print(f"    ⚠️ [{portal['name']}] Chrome launch note ({first_err}); retrying...", flush=True)
        clean_chrome_profile_state(portal_session_dir)
        try:
            return p.chromium.launch_persistent_context(
                user_data_dir=portal_session_dir,
                headless=False,
                channel="chrome",
                args=launch_args,
                user_agent=ua,
                timeout=20000,
            )
        except Exception:
            return p.chromium.launch_persistent_context(
                user_data_dir=portal_session_dir,
                headless=False,
                args=launch_args,
                user_agent=ua,
                timeout=20000,
            )


def _merge_save_status(status_file: str, portal_id: str, entry: dict):
    """Safely read-merges a single portal status entry so concurrent runs don't overwrite each other."""
    data = {}
    if os.path.exists(status_file):
        try:
            with open(status_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}
    data[portal_id] = entry
    with open(status_file, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def run_interactive(portal_filter: str = "", batch_size: int = 5, max_wait_per_batch_sec: int = 3600, custom_url: str = "", status_file_override: str = ""):
    try:
        sys.stdout.reconfigure(line_buffering=True)
        sys.stderr.reconfigure(line_buffering=True)
    except Exception:
        pass

    def _graceful_exit(signum, frame):
        raise KeyboardInterrupt(f"Signal {signum} received")

    try:
        signal.signal(signal.SIGTERM, _graceful_exit)
    except Exception:
        pass

    script_dir = os.path.dirname(os.path.abspath(__file__))
    data_dir = os.path.join(script_dir, "data")
    status_file = status_file_override or os.path.join(data_dir, "portal_profiles.json")
    os.makedirs(data_dir, exist_ok=True)

    user_data = get_user_data_dict()
    portal_password = _load_portal_password(data_dir)
    resume_candidates = [
        os.path.join(script_dir, "resume", "MYRESUME_Updated_Dates.pdf"),
        os.path.join(script_dir, "resume", "DATASCIENCERESUME_All_Projects_GitHub_Links.pdf"),
        os.path.join(script_dir, "resume", "MYRESUME.pdf"),
        os.path.join(script_dir, "resume", "Pratham_Sharma_Resume_Improved.pdf"),
    ]
    resume_path = next((p for p in resume_candidates if os.path.exists(p)), resume_candidates[0])

    selected = FREE_JOB_PORTALS
    if custom_url:
        selected = [_portal_entry_from_url(custom_url)]
    elif portal_filter:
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
    print("🪟 HANDS-FREE MULTI-WINDOW PORTAL SETUP (AUTO-FILL + AUTO-ADVANCE)")
    print(f"👤 Candidate: {user_data['name']} | {user_data['email']} | +91-{user_data['phone']}")
    print(f"📍 Address:   {user_data['address']} ({user_data['postal_code']})")
    print(f"📄 Resume:    {os.path.basename(resume_path)} | Batch Windows: {batch_size}")
    print("=" * 72)

    batch_size = max(1, min(batch_size, 5))
    with sync_playwright() as p:
        for b_start in range(0, len(selected), batch_size):
            batch = selected[b_start : b_start + batch_size]
            print(f"\n🚀 Opening Batch ({b_start + 1}..{b_start + len(batch)} of {len(selected)}): {len(batch)} separate Chrome windows...")
            window_entries = []
            try:
                for offset, portal in enumerate(batch):
                    portal_session_dir = get_portal_session_dir(portal["id"], data_dir=data_dir)
                    win_x = 40 + (offset * 55)
                    win_y = 40 + (offset * 40)
                    print(f"  🪟 Window #{offset + 1}: {portal['name']}", flush=True)
                    ctx = _open_portal_context(p, portal, portal_session_dir, win_x, win_y)
                    time.sleep(0.35)
                    page = ctx.pages[0] if ctx.pages else ctx.new_page()
                    init_url = portal["url"]
                    wstate = {"actions_done": set(), "last_url": "", "last_bar_msg": ""}
                    try:
                        page.goto(portal["url"], timeout=25000, wait_until="domcontentloaded")
                        time.sleep(1.5)
                        init_url = page.url or portal["url"]
                        acted = auto_advance_portal_window(page, portal["id"], user_data, resume_path, wstate, portal_password=portal_password)
                        if acted:
                            print(f"    🤖 [{portal['name']}] Auto-applied: {', '.join(acted)}", flush=True)
                        bar_msg = _detect_pending_user_blocker(page)
                        wstate["last_bar_msg"] = bar_msg
                        page.evaluate(INJECT_CONTROL_BAR_JS, bar_msg)
                    except Exception as e:
                        print(f"    ⚠️ [{portal['name']}] Navigation note: {e}", flush=True)
                    window_entries.append({
                        "portal": portal,
                        "ctx": ctx,
                        "page": page,
                        "session_dir": portal_session_dir,
                        "init_url": init_url,
                        "opened_at": time.time(),
                        "wstate": wstate,
                        "done": False,
                    })

                print("\n  👉 Initial auto-fill ho chuka hai — ab bot kisi field/button ko nahi chhedega. Aap aaram se OTP / Password / Google login karein:")
                print("     • Login complete hone par window band karein YA bottom-right '✅ Done (Save)' dabayein (skip karne ke liye '⏭️ Skip').")
                batch_start_ts = time.time()
                while any(not w["done"] for w in window_entries) and (time.time() - batch_start_ts < max_wait_per_batch_sec):
                    for w in window_entries:
                        if w["done"]:
                            continue
                        portal = w["portal"]
                        ctx = w["ctx"]
                        try:
                            open_pages = [x for x in ctx.pages if not x.is_closed()]
                            if not open_pages:
                                w["done"] = True
                                was_auth = _looks_authenticated_redirect(w["init_url"], w.get("last_seen_url", ""))
                                st = "session_saved" if was_auth else "closed_before_login"
                                _merge_save_status(status_file, portal["id"], {
                                    "name": portal["name"],
                                    "session_dir": w["session_dir"],
                                    "status": st,
                                    "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                                })
                                print(f"  {'✅' if was_auth else '⚠️'} [{portal['name']}] Window closed -> {st}", flush=True)
                                continue

                            active_pg = open_pages[-1]
                            # Pure passive observer: only ensure the Save/Skip bar is visible, NEVER steal focus or click/fill while user logs in!
                            try:
                                active_pg.evaluate(INJECT_CONTROL_BAR_JS, "👉 Login complete karke '✅ Done (Save)' dabao")
                            except Exception:
                                pass

                            flag = ""
                            try:
                                flag = active_pg.evaluate("() => window.__agy_portal_status || ''")
                            except Exception:
                                pass
                            cur_u = active_pg.url or ""
                            w["last_seen_url"] = cur_u
                            auto_done = (time.time() - w["opened_at"] >= 10.0) and _looks_authenticated_redirect(w["init_url"], cur_u)
                            if flag in ("done", "skip") or auto_done:
                                w["done"] = True
                                st = "skipped" if flag == "skip" else "session_saved"
                                _merge_save_status(status_file, portal["id"], {
                                    "name": portal["name"],
                                    "session_dir": w["session_dir"],
                                    "status": st,
                                    "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                                })
                                print(f"  {'⏭️' if st == 'skipped' else '✅'} [{portal['name']}] {st} ({cur_u[:60]})", flush=True)
                                try:
                                    ctx.close()
                                except Exception:
                                    pass
                        except Exception:
                            w["done"] = True
                    time.sleep(1.5)
            finally:
                for w in window_entries:
                    try:
                        w["ctx"].close()
                    except Exception:
                        pass

    print("\n✅ Dedicated multi-window portal sessions saved ->", status_file)


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--list" in args or "--links" in args:
        list_portals()
    else:
        batch_n = 5
        custom_u = ""
        portal_arg = ""
        status_override = ""
        skip_next = False
        positional = []
        for i, a in enumerate(args):
            if skip_next:
                skip_next = False
                continue
            if a == "--batch" and i + 1 < len(args) and args[i + 1].isdigit():
                batch_n = int(args[i + 1])
                skip_next = True
            elif a.startswith("--batch=") and a.split("=", 1)[1].isdigit():
                batch_n = int(a.split("=", 1)[1])
            elif a == "--url" and i + 1 < len(args):
                custom_u = args[i + 1]
                skip_next = True
            elif a.startswith("--url="):
                custom_u = a.split("=", 1)[1]
            elif a == "--portal" and i + 1 < len(args):
                portal_arg = args[i + 1]
                skip_next = True
            elif a.startswith("--portal="):
                portal_arg = a.split("=", 1)[1]
            elif a == "--status-file" and i + 1 < len(args):
                status_override = args[i + 1]
                skip_next = True
            elif not a.startswith("-") and not a.isdigit():
                if a.startswith(("http://", "https://")) and not custom_u:
                    custom_u = a
                else:
                    positional.append(a)
        filt = portal_arg or (",".join(positional) if positional else "")
        run_interactive(portal_filter=filt, batch_size=batch_n, custom_url=custom_u, status_file_override=status_override)
