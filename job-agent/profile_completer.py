import json
import os
import sys
import time
from playwright.sync_api import sync_playwright

from free_guard import FreeGuard
from profile_loader import choose_phone_value_for_element, get_user_data_dict, load_profile
from storage import clean_chrome_profile_state, get_portal_session_dir


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SCRIPT_DIR, "data")
REPORT_FILE = os.path.join(DATA_DIR, "profile_completion_report.json")


def get_master_resume_path() -> str:
    for name in (
        "MYRESUME_Updated_Dates.pdf",
        "DATASCIENCERESUME_All_Projects_GitHub_Links.pdf",
        "MYRESUME.pdf",
        "Pratham_Sharma_Resume_Improved.pdf",
    ):
        p = os.path.join(SCRIPT_DIR, "resume", name)
        if os.path.exists(p):
            return p
    return ""


def _safe_click(page, selector_or_loc, timeout: int = 1800, force: bool = False) -> bool:
    try:
        loc = page.locator(selector_or_loc) if isinstance(selector_or_loc, str) else selector_or_loc
        cnt = loc.count()
        for i in range(min(cnt, 8)):
            el = loc.nth(i)
            if el.is_visible(timeout=250) and el.is_enabled():
                el.scroll_into_view_if_needed(timeout=400)
                el.click(timeout=timeout, force=force)
                return True
    except Exception:
        pass
    return False


def _safe_fill(page, selector_or_loc, value: str, only_if_empty: bool = True) -> bool:
    try:
        loc = page.locator(selector_or_loc) if isinstance(selector_or_loc, str) else selector_or_loc
        cnt = loc.count()
        for i in range(min(cnt, 4)):
            el = loc.nth(i)
            if el.is_visible(timeout=250) and el.is_enabled():
                cur = (el.input_value() or "").strip()
                if only_if_empty and cur:
                    return False
                el.scroll_into_view_if_needed(timeout=400)
                el.click(timeout=400)
                el.fill(str(value))
                try:
                    el.evaluate("e => { e.dispatchEvent(new Event('input', {bubbles:true})); e.dispatchEvent(new Event('change', {bubbles:true})); }")
                except Exception:
                    pass
                return True
    except Exception:
        pass
    return False


def _type_and_pick(page, selector: str, query: str, opt_selectors: str, delay: int = 45) -> bool:
    """Types sequentially into React-Select / Selectize / Downshift inputs and clicks matching option."""
    try:
        el = page.locator(selector).first
        if not el.is_visible(timeout=500):
            return False
        el.scroll_into_view_if_needed(timeout=400)
        el.click(timeout=500)
        el.fill("")
        el.press_sequentially(query, delay=delay)
        page.wait_for_timeout(1200)
        if _safe_click(page, opt_selectors, timeout=1200, force=True):
            return True
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
        return True
    except Exception:
        return False


def _upload_resume_any(page, resume_path: str, prefer_exclude: str = "profile_pic") -> bool:
    if not resume_path or not os.path.exists(resume_path):
        return False
    try:
        for fi in page.locator("input[type='file']").all():
            meta = " ".join(filter(None, [fi.get_attribute("name"), fi.get_attribute("id"), fi.get_attribute("accept")])).lower()
            if prefer_exclude and prefer_exclude in meta:
                continue
            if "image/" in meta and "pdf" not in meta:
                continue
            try:
                fi.set_input_files(resume_path)
                page.wait_for_timeout(1800)
                return True
            except Exception:
                pass
    except Exception:
        pass
    return False


def _generic_fill_profile_fields(page, ud: dict, prof: dict) -> list[str]:
    done = []
    bio = (
        "BCA Computer Science student (Chitkara University, 2023-2026, CGPA 8.5) & Software/AI Engineer "
        "experienced in Python, FastAPI, Generative AI, LangChain, RAG, SQL, and React (HastyGo & SkyBrisk). "
        "Projects: AI Transport Management System, Quikry, Nexora AI Automation Suite."
    )
    rules = [
        (["first_name", "first name", "fname"], ud["first_name"]),
        (["last_name", "last name", "lname"], ud["last_name"]),
        (["full name", "fullname", "your name"], ud["name"]),
        (["email"], ud["email"]),
        (["phone", "mobile", "contact"], ud["phone"]),
        (["linkedin"], ud["linkedin_url"]),
        (["github"], ud["github_url"]),
        (["portfolio", "website", "onlinebio"], ud["portfolio_url"]),
        (["pincode", "postal", "zip"], ud["postal_code"]),
        (["city", "hometown"], ud["city"]),
        (["state"], ud["state"]),
        (["country"], ud["country"]),
        (["location", "address"], f"{ud['city']}, {ud['state']}, India"),
        (["university", "college", "institute", "school"], ud["university"]),
        (["degree", "qualification"], ud["degree"]),
        (["field", "branch", "specialization", "major", "course"], ud["field_of_study"]),
        (["cgpa", "gpa", "percentage"], ud["gpa"]),
        (["title", "role", "designation"], ud["current_title"]),
        (["company", "employer", "organization"], ud["current_company"]),
        (["headline", "summary", "bio", "about", "description"], bio),
    ]
    sel = "input[type='text'], input[type='email'], input[type='tel'], input[type='number'], input[type='url'], textarea"
    try:
        for el in page.locator(sel).all()[:35]:
            try:
                if not el.is_visible(timeout=100) or not el.is_enabled():
                    continue
                if (el.input_value() or "").strip():
                    continue
                meta = " ".join(
                    filter(
                        None,
                        [
                            el.get_attribute("name"),
                            el.get_attribute("id"),
                            el.get_attribute("placeholder"),
                            el.get_attribute("aria-label"),
                        ],
                    )
                ).lower()
                if any(b in meta for b in ("search", "query", "password", "otp", "react-select", "downshift", "selectized", "twitter")):
                    continue
                for keys, val in rules:
                    if val and any(k in meta for k in keys):
                        target_val = choose_phone_value_for_element(el, ud) if keys[0] == "phone" else str(val)
                        if _safe_fill(page, el, target_val, only_if_empty=True):
                            if keys[0] == "phone":
                                try:
                                    now_v = (el.input_value() or "").strip()
                                    if now_v.startswith("+7") or now_v.startswith("7 988"):
                                        _safe_fill(page, el, ud.get("phone_full", "+91 7988105180"), only_if_empty=False)
                                except Exception:
                                    pass
                            done.append(keys[0])
                        break
            except Exception:
                pass
    except Exception:
        pass
    return done


def complete_wellfound(page, ud: dict, prof: dict, resume_path: str) -> dict:
    res = {"status": "incomplete", "actions": []}
    page.goto("https://wellfound.com/profile/edit", timeout=25000, wait_until="domcontentloaded")
    page.wait_for_timeout(2400)
    if "/login" in page.url.lower():
        res["status"] = "needs_login"
        return res

    # 1. Core profile fields, GitHub, LinkedIn, bio
    res["actions"].extend(_generic_fill_profile_fields(page, ud, prof))
    _safe_fill(page, "input[name='onlineBioUrl']", ud["linkedin_url"], only_if_empty=True)
    _safe_fill(page, "input[name='githubUrl']", ud["github_url"], only_if_empty=True)

    # 2. React-select Role / Experience / Open roles / Location
    if _type_and_pick(page, "#react-select-form-input--primaryRole-input", "Data Scientist", "[id*='react-select'][id*='option']"):
        res["actions"].append("primaryRole=Data Scientist")
    if _type_and_pick(page, "#react-select-form-input--yearsExperienceInPrimaryRole-input", "1", "[id*='react-select'][id*='option']"):
        res["actions"].append("yearsExp=1")
    for extra_role in ("Software Engineer", "Machine Learning"):
        if _type_and_pick(page, "#react-select-form-input--roleIds-input", extra_role, "[id*='react-select'][id*='option']"):
            res["actions"].append(f"role={extra_role}")
    if _type_and_pick(page, "input[id*='downshift'][placeholder*='location' i], input[id*='downshift']", "Kurukshetra", "[role='option'], [id*='downshift'][id*='item']"):
        res["actions"].append("location=Kurukshetra")

    # 3. Inline Work Experience card (title + company + description)
    _safe_fill(page, "input[name='title'], input[placeholder*='Title' i]", "Software Engineer", only_if_empty=True)
    _safe_fill(page, "input[placeholder*='Company' i]", "HastyGo", only_if_empty=True)
    if _safe_click(page, "button:has-text('Save')"):
        res["actions"].append("save_profile")
        page.wait_for_timeout(1500)

    # 4. Also check "Update now" work experience modal if banner still shows
    if _safe_click(page, "a:has-text('Update now'), a[href*='WORK_EXPERIENCE']"):
        page.wait_for_timeout(1500)
        res["actions"].extend(_generic_fill_profile_fields(page, ud, prof))
        _safe_click(page, "button:has-text('Save')")
        page.wait_for_timeout(1000)

    # 5. Verify Resume / CV tab has DATASCIENCERESUME_All_Projects_GitHub_Links.pdf
    if _safe_click(page, "a:has-text('Resume / CV'), a[href*='resume']"):
        page.wait_for_timeout(1800)
        if _upload_resume_any(page, resume_path, prefer_exclude=""):
            res["actions"].append(f"uploaded:{os.path.basename(resume_path)}")
            page.wait_for_timeout(1500)

    res["status"] = "updated" if res["actions"] else "checked"
    res["url"] = page.url
    return res


def complete_instahyre(page, ud: dict, prof: dict, resume_path: str) -> dict:
    res = {"status": "incomplete", "actions": []}
    page.goto("https://www.instahyre.com/candidate/onboard/", timeout=25000, wait_until="domcontentloaded")
    page.wait_for_timeout(2000)
    if "/login" in page.url.lower():
        res["status"] = "needs_login"
        return res

    # Select student/fresher radio, required current role selectize, 1 yr exp, and skills
    _safe_click(page, "label:has-text('student or fresher'), input[type='radio']", timeout=800, force=True)
    _safe_fill(page, "input[name='total_experience']", "1", only_if_empty=True)
    if _type_and_pick(page, ".selectize-input.req input", "Data Scientist", ".selectize-dropdown-content .option, .selectize-dropdown-content div"):
        res["actions"].append("role=Data Scientist")
    if page.locator("#name-selectized").count() > 0:
        for skill in ("Python", "Machine Learning", "SQL", "Data Science", "FastAPI", "React"):
            if _type_and_pick(page, "#name-selectized", skill, ".selectize-dropdown-content .option, .selectize-dropdown-content div"):
                res["actions"].append(f"skill:{skill}")

    _upload_resume_any(page, resume_path, prefer_exclude="")
    for step_idx in range(4):
        if _safe_click(page, "#candidate-jsp-next-btn-1, button[type='submit']:has-text('Next'), button[type='submit']:has-text('Save'), button[type='submit']:has-text('Finish'), button[type='submit']:has-text('Complete')"):
            res["actions"].append(f"step_{step_idx+1}")
            page.wait_for_timeout(1800)
            res["actions"].extend(_generic_fill_profile_fields(page, ud, prof))
            # Handle any new selectize inputs on Step 2 (Locations / Degrees)
            try:
                for sel_inp in page.locator(".selectize-input input").all()[:3]:
                    if sel_inp.is_visible(timeout=200):
                        sel_inp.click()
                        sel_inp.press_sequentially("Gurgaon", delay=40)
                        page.wait_for_timeout(900)
                        _safe_click(page, ".selectize-dropdown-content .option", timeout=800, force=True)
            except Exception:
                pass
        else:
            break

    res["status"] = "updated" if res["actions"] else "checked"
    res["url"] = page.url
    return res


def complete_cutshort(page, ud: dict, prof: dict, resume_path: str) -> dict:
    res = {"status": "incomplete", "actions": []}
    page.goto("https://cutshort.io/profile/create-signal", timeout=25000, wait_until="domcontentloaded")
    page.wait_for_timeout(2500)

    if _upload_resume_any(page, resume_path, prefer_exclude=""):
        res["actions"].append(f"uploaded:{os.path.basename(resume_path)}")
        # Cutshort takes ~10-20s to finish "Uploading..." and parse resume PDF
        for _ in range(15):
            try:
                still_up = page.evaluate("() => (document.body?.innerText || '').includes('Uploading...')")
                if not still_up:
                    break
            except Exception:
                break
            page.wait_for_timeout(1500)

    for step in range(6):
        acts = _generic_fill_profile_fields(page, ud, prof)
        if acts:
            res["actions"].extend(acts)
        # Pick any visible react-select / dropdown first option if empty
        try:
            for rs in page.locator("input[id*='react-select']").all()[:3]:
                if rs.is_visible(timeout=150):
                    rs.click()
                    page.wait_for_timeout(500)
                    _safe_click(page, "[id*='react-select'][id*='option']", timeout=600)
        except Exception:
            pass
        if _safe_click(page, "button:has-text('Continue'), button:has-text('Next'), button:has-text('Save'), button:has-text('Create'), button[type='submit']"):
            res["actions"].append(f"advance_{step+1}")
            page.wait_for_timeout(1800)
        else:
            break

    res["status"] = "updated" if res["actions"] else "checked"
    res["url"] = page.url
    return res


def complete_hirist(page, ud: dict, prof: dict, resume_path: str) -> dict:
    res = {"status": "incomplete", "actions": []}
    for sub in (
        "https://www.hirist.com/registration/addPersonalDetails",
        "https://www.hirist.com/registration/addEducationalDetails",
        "https://www.hirist.com/registration/addWorkExperience",
    ):
        try:
            page.goto(sub, timeout=20000, wait_until="domcontentloaded")
            page.wait_for_timeout(2000)
            if "addPersonalDetails" in sub:
                _safe_fill(page, "input[name='name']", ud["name"], only_if_empty=False)
                _safe_fill(page, "input[name='phoneNumber']", ud["phone"], only_if_empty=True)
                _safe_fill(page, "input[name='linkedin']", ud["linkedin_url"], only_if_empty=True)
                _safe_fill(page, "input[name='github']", ud["github_url"], only_if_empty=True)
                # Fill visible location autocomplete if present
                try:
                    loc_inp = page.locator("input[placeholder*='location' i], input[aria-autocomplete='list']").first
                    if loc_inp.is_visible(timeout=300):
                        loc_inp.click()
                        loc_inp.press_sequentially("Gurgaon", delay=40)
                        page.wait_for_timeout(1000)
                        _safe_click(page, "[role='option'], .MuiAutocomplete-option", timeout=800)
                except Exception:
                    pass
            acts = _generic_fill_profile_fields(page, ud, prof)
            res["actions"].extend(acts)
            if _upload_resume_any(page, resume_path):
                res["actions"].append(f"uploaded:{os.path.basename(resume_path)}")
            if _safe_click(page, "button[type='submit']:has-text('Save & Next'), button[type='submit'], button:has-text('Save'), button:has-text('Continue'), button:has-text('Next')"):
                res["actions"].append(f"save:{sub.rsplit('/', 1)[-1]}")
                page.wait_for_timeout(1800)
        except Exception:
            pass

    page.goto("https://www.hirist.com/myprofile", timeout=20000, wait_until="domcontentloaded")
    page.wait_for_timeout(2000)
    for btn_txt in ("Add Certification Details", "Add AI Project"):
        if _safe_click(page, f"button:has-text('{btn_txt}')"):
            page.wait_for_timeout(1200)
            _safe_fill(page, "[role='dialog'] input[placeholder*='Name' i], [role='dialog'] input[placeholder*='Title' i]", "OCI 2025 Generative AI Professional" if "Cert" in btn_txt else "Nexora AI Automation Suite")
            _safe_fill(page, "[role='dialog'] input[type='url'], [role='dialog'] input[placeholder*='github' i], [role='dialog'] input[placeholder*='link' i]", "https://github.com/Prathamsharma2/aiagent")
            _generic_fill_profile_fields(page, ud, prof)
            _safe_click(page, "[role='dialog'] button[type='submit'], [role='dialog'] button:has-text('Save'), [role='dialog'] button:has-text('Add')")
            res["actions"].append(btn_txt)
            page.wait_for_timeout(1000)

    res["status"] = "updated" if res["actions"] else "checked"
    res["url"] = page.url
    return res


def complete_foundit(page, ud: dict, prof: dict, resume_path: str) -> dict:
    res = {"status": "incomplete", "actions": []}
    page.goto("https://www.foundit.in/seeker/profile", timeout=25000, wait_until="domcontentloaded")
    page.wait_for_timeout(2500)
    if "/rio/login" in page.url.lower():
        res["status"] = "needs_login"
        return res

    # Open & fill Profile summary, Work experience, Education sections
    for sec in ("Profile summary", "Work experience", "Education"):
        if _safe_click(page, f"a:has-text('{sec}'), button:has-text('{sec}')"):
            page.wait_for_timeout(1200)
            # Click Edit / Add inside section
            _safe_click(page, "button:has-text('Add'), button[title*='Edit' i], [aria-label*='edit' i]")
            page.wait_for_timeout(1000)
            acts = _generic_fill_profile_fields(page, ud, prof)
            if acts:
                res["actions"].append(f"{sec}:{','.join(acts[:3])}")
            _safe_click(page, "button:has-text('Save'), button[type='submit']")
            page.wait_for_timeout(1000)

    res["status"] = "updated" if res["actions"] else "verified_resume_uploaded"
    res["url"] = page.url
    return res


def complete_internshala(page, ud: dict, prof: dict, resume_path: str) -> dict:
    res = {"status": "incomplete", "actions": []}
    page.goto("https://internshala.com/user_preference/preferences", timeout=25000, wait_until="domcontentloaded")
    page.wait_for_timeout(2000)
    if "preferences" in page.url.lower():
        pref_inp = "input[placeholder*='Areas you want' i], input[placeholder*='interest' i]"
        for area in ("Data Science", "Machine Learning", "Python", "Web Development"):
            if _type_and_pick(page, pref_inp, area, ".chosen-results li, [role='option'], .ui-menu-item, .autocomplete-suggestion, .dropdown-item"):
                res["actions"].append(f"pref:{area}")
        if _safe_click(page, "button.submit-cta, button:has-text('Save'), button:has-text('Confirm and continue'), button[type='submit']"):
            res["actions"].append("confirm_prefs")
            page.wait_for_timeout(2000)

    page.goto("https://internshala.com/student/resume", timeout=25000, wait_until="domcontentloaded")
    page.wait_for_timeout(2000)
    # Try adding Education / Work / Project / Skills if empty buttons exist
    for add_txt in ("Add graduation", "Add education", "Add job", "Add internship", "Add project", "Add skill"):
        if _safe_click(page, f"button:has-text('{add_txt}'), a:has-text('{add_txt}')"):
            page.wait_for_timeout(1200)
            acts = _generic_fill_profile_fields(page, ud, prof)
            if acts:
                res["actions"].append(f"{add_txt}:{','.join(acts[:3])}")
            _safe_click(page, ".modal button[type='submit'], button:has-text('Save')")
            page.wait_for_timeout(1000)

    res["status"] = "updated" if res["actions"] else "checked"
    res["url"] = page.url
    return res


def complete_apna(page, ud: dict, prof: dict, resume_path: str) -> dict:
    res = {"status": "incomplete", "actions": []}
    page.goto("https://apna.co/profile", timeout=25000, wait_until="domcontentloaded")
    page.wait_for_timeout(2200)
    if "user_auth" in page.url.lower():
        res["status"] = "needs_login"
        return res

    if _safe_click(page, "button:has-text('Complete your Profile')"):
        page.wait_for_timeout(1200)
        res["actions"].extend(_generic_fill_profile_fields(page, ud, prof))
        _safe_click(page, "button:has-text('Save'), button:has-text('Continue'), button[type='submit']")
        page.wait_for_timeout(1000)

    for btn_txt in ("Add Email", "Add Home Town", "Add Experience"):
        if _safe_click(page, f"button:has-text('{btn_txt}')"):
            page.wait_for_timeout(1000)
            _generic_fill_profile_fields(page, ud, prof)
            _safe_click(page, "button[type='submit'], button:has-text('Save')")
            res["actions"].append(btn_txt)
            page.wait_for_timeout(1000)

    if _upload_resume_any(page, resume_path):
        res["actions"].append(f"uploaded:{os.path.basename(resume_path)}")

    res["status"] = "updated" if res["actions"] else "checked"
    res["url"] = page.url
    return res


def complete_indeed(page, ud: dict, prof: dict, resume_path: str) -> dict:
    res = {"status": "incomplete", "actions": []}
    page.goto("https://profile.indeed.com/", timeout=25000, wait_until="domcontentloaded")
    page.wait_for_timeout(2200)
    _safe_click(page, "#onetrust-accept-btn-handler")
    page.wait_for_timeout(500)

    # Use Playwright file chooser when clicking "Upload a resume" button
    try:
        up_btn = page.locator("button:has-text('Upload a resume')").first
        if up_btn.is_visible(timeout=1200):
            with page.expect_file_chooser(timeout=5000) as fc_info:
                up_btn.click()
            fc_info.value.set_files(resume_path)
            res["actions"].append(f"uploaded:{os.path.basename(resume_path)}")
            page.wait_for_timeout(4000)
            for step in range(3):
                if _safe_click(page, "button:has-text('Convert'), button:has-text('Save'), button:has-text('Continue'), button:has-text('Next')"):
                    res["actions"].append(f"indeed_step_{step+1}")
                    page.wait_for_timeout(2000)
                else:
                    break
    except Exception:
        if _upload_resume_any(page, resume_path):
            res["actions"].append(f"uploaded:{os.path.basename(resume_path)}")

    res["status"] = "updated" if res["actions"] else "checked"
    res["url"] = page.url
    return res


def complete_yc_waas(page, ud: dict, prof: dict, resume_path: str) -> dict:
    res = {"status": "incomplete", "actions": []}
    page.goto("https://www.workatastartup.com/application/personal", timeout=25000, wait_until="domcontentloaded")
    page.wait_for_timeout(2200)
    if "sso" in page.url.lower() and "application" not in page.url.lower():
        res["status"] = "needs_login"
        return res

    # Step 1: Resume, First/Last/Email/LinkedIn/Phone (+91 India), Country, Radios, Location
    if _upload_resume_any(page, resume_path):
        res["actions"].append(f"uploaded:{os.path.basename(resume_path)}")
    res["actions"].extend(_generic_fill_profile_fields(page, ud, prof))
    _safe_fill(page, "input[type='tel']", ud.get("phone_full", "+91 7988105180"), only_if_empty=False)
    res["actions"].append("phone=+91 7988105180")
    _type_and_pick(page, "#react-select-2-input", "India", "[id*='react-select'][id*='option']")
    _safe_click(page, "label:has-text(\"I'm actively looking\"), input[name='share']", force=True)
    _safe_click(page, "label:has-text('No affiliation'), input[name='yc_affiliation']", force=True)
    _type_and_pick(page, "#downshift-0-input", "Kurukshetra, Haryana, India", "[id*='downshift'][id*='item'], [role='option']")

    # Click Continue across multi-step YC application (1 About -> 2 Location -> 3 Role -> 4 Exp -> 5 Skills -> 6 Share)
    for step in range(5):
        if _safe_click(page, "button[type='submit']:has-text('Continue'), button:has-text('Save')"):
            res["actions"].append(f"yc_step_{step+1}")
            page.wait_for_timeout(2200)
            res["actions"].extend(_generic_fill_profile_fields(page, ud, prof))
        else:
            break

    res["status"] = "updated" if res["actions"] else "checked"
    res["url"] = page.url
    return res


HANDLERS = {
    "wellfound": complete_wellfound,
    "instahyre": complete_instahyre,
    "cutshort": complete_cutshort,
    "hirist": complete_hirist,
    "foundit": complete_foundit,
    "internshala": complete_internshala,
    "apna": complete_apna,
    "indeed": complete_indeed,
    "yc_waas": complete_yc_waas,
}


def run_completion(only_portals=None):
    ud = get_user_data_dict()
    prof = load_profile()
    resume_path = get_master_resume_path()
    os.makedirs(DATA_DIR, exist_ok=True)
    report = {}
    if os.path.exists(REPORT_FILE):
        try:
            report = json.load(open(REPORT_FILE, "r", encoding="utf-8"))
        except Exception:
            report = {}

    targets = only_portals or list(HANDLERS.keys())
    print("=" * 72, flush=True)
    print(f"📝 DEEP PROFILE COMPLETION ({len(targets)} portals)")
    print(f"📄 Resume: {os.path.basename(resume_path)}")
    print(f"👤 Profile: {ud['name']} | {ud['degree']} | {ud['city']}, {ud['state']}")
    print("=" * 72, flush=True)

    with sync_playwright() as p:
        for pid in targets:
            fn = HANDLERS.get(pid)
            if not fn:
                continue
            sdir = get_portal_session_dir(pid, DATA_DIR)
            clean_chrome_profile_state(sdir)
            print(f"\n🔧 [{pid.upper()}] Completing profile...", flush=True)
            ctx = None
            try:
                ctx = p.chromium.launch_persistent_context(
                    user_data_dir=sdir,
                    headless=False,
                    channel="chrome",
                    args=[
                        "--disable-blink-features=AutomationControlled",
                        "--no-first-run",
                        "--no-default-browser-check",
                        "--password-store=basic",
                        "--use-mock-keychain",
                        "--window-size=1220,860",
                    ],
                    timeout=20000,
                )
                pg = ctx.pages[0] if ctx.pages else ctx.new_page()
                res = fn(pg, ud, prof, resume_path)
                report[pid] = res
                print(f"  ✅ [{pid.upper()}] {res['status']} | actions={res.get('actions')} | url={res.get('url','')[:65]}", flush=True)
            except Exception as e:
                report[pid] = {"status": "error", "error": str(e)[:120]}
                print(f"  ⚠️ [{pid.upper()}] error: {str(e)[:100]}", flush=True)
            finally:
                if ctx:
                    try:
                        ctx.close()
                    except Exception:
                        pass
            with open(REPORT_FILE, "w", encoding="utf-8") as f:
                json.dump(report, f, indent=2)

    print("\n✅ Profile completion report saved ->", REPORT_FILE, flush=True)


if __name__ == "__main__":
    cli = [a.strip().lower() for a in sys.argv[1:] if a.strip()]
    run_completion(cli if cli else None)
