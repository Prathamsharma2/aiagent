import hashlib
import os
import re
import sys
import time
from playwright.sync_api import sync_playwright

from cover_letter import CoverLetterGenerator
from free_guard import FreeGuard
from job_intelligence import score_job_match
from profile_loader import choose_phone_value_for_element, get_user_data_dict
from question_answerer import QuestionAnswerer
from storage import JobDatabase, clean_chrome_profile_state, get_portal_session_dir


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SCRIPT_DIR, "data")


def _default_resume() -> str:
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


def _stable_job_id(portal_id: str, url: str, title: str, company: str) -> str:
    raw = f"{portal_id}|{url.split('?')[0]}|{title.strip().lower()}|{company.strip().lower()}"
    return f"{portal_id}_{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:14]}"


def _has_captcha_or_login_wall(page) -> str:
    try:
        info = page.evaluate("""() => {
            const titleLow = (document.title || '').toLowerCase();
            const txt = (document.body?.innerText || '').slice(0, 1500).toLowerCase();
            if (titleLow.includes('just a moment') || titleLow.includes('security check') || txt.includes('verify you are human') || txt.includes('enable javascript and cookies to continue')) {
                return 'captcha';
            }
            const chal = document.querySelector('iframe[src*="recaptcha/api2/bframe"], iframe[src*="hcaptcha"], iframe[src*="challenges.cloudflare"], [name*=cf-turnstile]');
            if (chal && chal.offsetParent !== null && chal.getBoundingClientRect().height > 80) {
                return 'captcha';
            }
            const u = location.href.toLowerCase();
            if (/\\/login|\\/signin|\\/nlogin|user_auth/.test(u)) return 'login_wall';
            return '';
        }""")
        return info or ""
    except Exception:
        return ""


def _dismiss_cookie_banners(page):
    """Safely dismisses cookie consent banners that intercept Save/Apply clicks."""
    for sel in ("#acceptAll", "#onetrust-accept-btn-handler", "#cookieBanner button", "button:has-text('Accept All')", "button:has-text('Accept Cookies')"):
        try:
            b = page.locator(sel).first
            if b.count() > 0 and b.is_visible(timeout=200):
                b.click(timeout=1000, force=True)
                page.wait_for_timeout(300)
                break
        except Exception:
            pass
    try:
        page.evaluate("() => { const cb = document.querySelector('#cookieBanner, #cookieBannerWrapper'); if (cb) cb.remove(); }")
    except Exception:
        pass


def _fill_foundit_employment_modal(page, user_data: dict) -> bool:
    """Completes Foundit's mandatory Employment Details modal if triggered on Apply Now."""
    _dismiss_cookie_banners(page)
    try:
        modal = page.locator(".modalBody, [role='dialog'], [class*='modal' i]").filter(has_text="Employment Details").first
        if modal.count() == 0 or not modal.is_visible(timeout=500):
            return False

        inps = modal.locator("input:not([type='checkbox']):not([type='hidden'])")
        cnt = inps.count()
        # Foundit requires a positive (>0) annual salary; use expected/entry figure if current_salary is 0
        raw_sal = str(user_data.get("current_salary") or "0").strip()
        sal_val = raw_sal if (raw_sal.isdigit() and int(raw_sal) > 0) else "300000"

        for i in range(cnt):
            el = inps.nth(i)
            try:
                if not el.is_visible(timeout=150):
                    continue
                cur = (el.input_value() or "").strip()
                cls = (el.get_attribute("class") or "").lower()
                if "formfield" in cls and (not cur or cur == "0"):
                    el.click(timeout=1500)
                    el.fill("")
                    el.press_sequentially(sal_val, delay=25)
                    try:
                        el.evaluate("e => { e.dispatchEvent(new Event('input', {bubbles:true})); e.dispatchEvent(new Event('change', {bubbles:true})); }")
                    except Exception:
                        pass
                    continue
                if "multiselectfield" in cls and not cur:
                    el.click(timeout=1500)
                    page.wait_for_timeout(500)
                    if "carethide" in cls:
                        leaf = modal.locator("span, div, li").filter(has_text="15 Days").last
                        if leaf.count() > 0:
                            leaf.click(force=True, timeout=1500)
                    else:
                        el.press_sequentially("Software", delay=40)
                        page.wait_for_timeout(800)
                        leaf = modal.locator("span, div, li").filter(has_text="Software").last
                        if leaf.count() > 0:
                            leaf.click(force=True, timeout=1500)
            except Exception:
                pass

        try:
            cb = modal.locator("input[type='checkbox']").first
            if cb.count() > 0 and cb.is_visible(timeout=150) and not cb.is_checked():
                cb.check(force=True)
        except Exception:
            pass

        save_btn = modal.locator("button.continueBtn, button[type='submit']:has-text('Save'), button:has-text('Save')").first
        if save_btn.count() > 0 and save_btn.is_visible(timeout=400):
            save_btn.click(timeout=2500)
            page.wait_for_timeout(2500)
            return True
    except Exception:
        pass
    return False


def _fill_apply_modal(page, user_data: dict, resume_path: str, job_title: str, company: str, job_desc: str, qa_ctx: dict):
    """Fills cover note, phone (+91), text inputs, radios, and resume uploads inside an open apply modal."""
    if _fill_foundit_employment_modal(page, user_data):
        return
    try:
        for fi in page.locator("input[type='file']").all()[:2]:
            try:
                fi.set_input_files(resume_path)
            except Exception:
                pass
    except Exception:
        pass

    cl_text = user_data.get("cover_letter") or (
        f"Hi {company} team, I am applying for {job_title}. "
        "I am a CS undergrad with hands-on software engineering and AI/ML experience at HastyGo and SkyBrisk, "
        "building Python/FastAPI backends, LLM/RAG workflows, and React apps. "
        "Available on 15-day notice. Contact: +91 7988105180."
    )

    try:
        for ta in page.locator("textarea").all()[:4]:
            if ta.is_visible(timeout=150) and ta.is_enabled() and not (ta.input_value() or "").strip():
                ta.fill(cl_text[:1200])
    except Exception:
        pass

    try:
        for inp in page.locator("input[type='text'], input[type='tel'], input[type='email'], input[type='number']").all()[:15]:
            if not inp.is_visible(timeout=120) or not inp.is_enabled():
                continue
            if (inp.input_value() or "").strip():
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
            if any(bad in meta for bad in ("search", "query", "password", "otp")):
                continue
            if "phone" in meta or "mobile" in meta or (inp.get_attribute("type") or "").lower() == "tel":
                val = choose_phone_value_for_element(inp, user_data)
                inp.fill(val)
            elif "email" in meta:
                inp.fill(user_data.get("email", "kkrpratham33@gmail.com"))
            elif "name" in meta:
                inp.fill(user_data.get("name", "Pratham Sharma"))
            elif "city" in meta or "location" in meta:
                inp.fill("Kurukshetra, Haryana")
            else:
                is_num = (inp.get_attribute("type") or "").lower() == "number"
                ans = QuestionAnswerer.answer_text_or_textarea(
                    meta or job_title,
                    user_data,
                    job_context=qa_ctx,
                    is_num=is_num,
                    platform=(qa_ctx or {}).get("platform", "Portal"),
                )
                if ans:
                    inp.fill(str(ans)[:120])
    except Exception:
        pass


def _verify_applied_state(page, btn=None) -> bool:
    try:
        if btn is not None:
            try:
                bt = (btn.inner_text() or "").strip().lower()
                if "applied" in bt:
                    return True
            except Exception:
                pass
        txt = (page.evaluate("() => (document.body?.innerText || '').slice(0, 4000).toLowerCase()") or "")
        return any(k in txt for k in ("successfully applied", "application submitted", "application sent", "already applied", "thanks for applying", "you have applied"))
    except Exception:
        return False


def _is_too_senior_or_high_exp(text: str, max_years: int = 2) -> str:
    low = (text or "").lower()
    if any(w in low for w in ("head ", " head", "vp", "avp", "director", "principal", "staff ", "architect", "manager", "team lead", "tech lead", "senior ", "sr.", "sr ")):
        return "Senior/Head/Lead title unsuitable for entry-level"
    m = re.search(r"\b(\d{1,2})\s*(?:[-–]|to|\+)?\s*\d{0,2}\s*(?:yrs?|years?)\b", low)
    if m and int(m.group(1)) > max_years:
        return f"Requires {m.group(1)}+ yrs experience"
    return ""


class PortalApplier:
    """
    Multi-portal automated job applier using isolated per-portal Chrome sessions (`data/browser_sessions/<portal>`),
    `job_intelligence` scoring, `FreeGuard`, `MYRESUME_Updated_Dates.pdf`, and `JobDatabase` persistence.
    """

    PORTAL_SEARCHES = {
        "hirist": [
            "https://www.hirist.com/k/python-jobs?minexp=0&maxexp=2",
            "https://www.hirist.com/k/machine-learning-jobs?minexp=0&maxexp=2",
            "https://www.hirist.com/k/generative-ai-jobs?minexp=0&maxexp=2",
            "https://www.hirist.com/k/data-science-jobs?minexp=0&maxexp=2",
        ],
        "foundit": [
            "https://www.foundit.in/srp/results?query=Python+Developer&experienceRanges=0~1&locations=Gurgaon%2C+Delhi%2C+Chandigarh",
            "https://www.foundit.in/srp/results?query=Data+Scientist&experienceRanges=0~1&locations=Gurgaon%2C+Delhi%2C+Remote",
            "https://www.foundit.in/srp/results?query=AI+Engineer&experienceRanges=0~1",
        ],
        "cutshort": [
            "https://cutshort.io/jobs/python-jobs",
            "https://cutshort.io/jobs/machine-learning-jobs",
            "https://cutshort.io/jobs/data-science-jobs",
            "https://cutshort.io/jobs/ai-jobs",
        ],
        "yc_waas": [
            "https://www.workatastartup.com/jobs",
        ],
        "wellfound": [
            "https://wellfound.com/jobs",
        ],
        "internshala": [
            "https://internshala.com/jobs/python-jobs/",
            "https://internshala.com/jobs/data-science-jobs/",
            "https://internshala.com/internships/machine-learning-internship/",
        ],
    }

    def __init__(self, headless: bool = False):
        self.headless = headless
        self.db = JobDatabase()
        self.applied_ids = self.db.get_applied_ids()
        self.resume_path = _default_resume()
        self.cl_gen = CoverLetterGenerator("Pratham Sharma", ["python", "fastapi", "sql", "machine learning", "generative ai", "react"])

    def _open_context(self, playwright, portal_id: str):
        sdir = get_portal_session_dir(portal_id, DATA_DIR)
        clean_chrome_profile_state(sdir)
        return playwright.chromium.launch_persistent_context(
            user_data_dir=sdir,
            headless=self.headless,
            channel="chrome",
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--no-first-run",
                "--no-default-browser-check",
                "--password-store=basic",
                "--use-mock-keychain",
                "--window-size=1260,840",
            ],
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            timeout=20000,
        )

    def _apply_portal_page(self, page, portal_id: str, search_url: str, user_data: dict, max_apply: int) -> int:
        applied_count = 0
        print(f"\n🌐 [{portal_id.upper()}] Opening: {search_url}", flush=True)
        try:
            page.goto(search_url, timeout=25000, wait_until="domcontentloaded")
            page.wait_for_timeout(2500)
            _dismiss_cookie_banners(page)
        except Exception as e:
            print(f"  ⚠️ [{portal_id.upper()}] Navigation failed: {e}", flush=True)
            return 0

        is_paid, reason = FreeGuard.check_page_for_paid(page)
        if is_paid:
            print(f"  🛡️ [FreeGuard] Paid wall on {portal_id} ({reason}) — skipping.", flush=True)
            return 0

        wall = _has_captcha_or_login_wall(page)
        if wall:
            print(f"  ⏭️ [{portal_id.upper()}] {wall} detected — skipping cleanly without bypassing.", flush=True)
            return 0

        # Extract candidate Apply buttons + surrounding card text (excluding filter bars)
        cards = page.evaluate("""() => {
            const btns = Array.from(document.querySelectorAll("button, a")).filter(el => {
                if (el.offsetParent === null) return false;
                const t = (el.innerText || "").trim().toLowerCase();
                if (!t || t === "applied" || t.includes("premium") || t.includes("upgrade") || t.includes("post")) return false;
                return t === "apply" || t === "apply now" || t === "quick apply" || t === "easy apply" || /^apply\\b/.test(t);
            });
            const out = [];
            btns.slice(0, 25).forEach((b, idx) => {
                b.setAttribute("data-agy-apply-idx", String(idx));
                let card = b.closest("article, li, [class*='card' i], [class*='job' i], [class*='srp' i], div");
                for (let k = 0; k < 4 && card && (card.innerText || "").length < 40; k++) {
                    card = card.parentElement;
                }
                const txt = (card ? card.innerText : b.parentElement?.innerText || "").replace(/\\s+/g, " ").trim().slice(0, 420);
                const low = txt.toLowerCase();
                if (low.includes("any exp. level") || low.includes("any location") || low.startsWith("filters")) return;
                const href = b.getAttribute("href") || "";
                out.push({ idx, txt, href, btnText: (b.innerText || "").trim() });
            });
            return out;
        }""")

        # On Hirist/Foundit, listings are job detail links (/j/ or /job/) whose Apply button sits on the detail page
        if not cards and portal_id in ("hirist", "foundit", "yc_waas"):
            job_links = page.evaluate("""() => {
                return Array.from(document.querySelectorAll("a[href*='/j/'], a[href*='/job/'], a[href*='/jobs/']")).filter(a => {
                    const h = (a.getAttribute('href') || '');
                    const txt = (a.innerText || '').trim();
                    return txt.length > 5 && !/all-jobs|by-location|by-skill|jobs\\/?$/.test(h);
                }).slice(0, 12).map(a => ({
                    href: a.href,
                    title: (a.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 100),
                }));
            }""")
            if job_links:
                print(f"  🔗 Found {len(job_links)} job detail links on {portal_id}.", flush=True)
                for jl in job_links:
                    if applied_count >= max_apply:
                        break
                    title = jl["title"]
                    sr_reason = _is_too_senior_or_high_exp(title)
                    if sr_reason:
                        print(f"  🧠 [{portal_id.upper()}] [SKIP] 0/100 | {title[:45]} | {sr_reason}", flush=True)
                        continue
                    jid = _stable_job_id(portal_id, jl["href"], title, portal_id.title())
                    if jid in self.applied_ids:
                        continue
                    intel = score_job_match(title, title)
                    if intel.get("decision") == "SKIP":
                        print(f"  🧠 [{portal_id.upper()}] [SKIP] {intel.get('match_score', 0)}/100 | {title[:45]}", flush=True)
                        continue
                    try:
                        print(f"    🔎 Checking: {title[:45]} -> {jl['href'][:55]}", flush=True)
                        page.goto(jl["href"], timeout=15000, wait_until="domcontentloaded")
                        page.wait_for_timeout(1500)
                        if _has_captcha_or_login_wall(page):
                            print("    ⏭️ Gate detected on detail page.", flush=True)
                            continue
                        body_txt = (page.evaluate("() => (document.body?.innerText || '').slice(0, 2500)") or "")
                        intel2 = score_job_match(title, body_txt)
                        if intel2.get("decision") == "SKIP":
                            print(f"    🧠 [SKIP] {intel2.get('match_score', 0)}/100 | {', '.join(intel2.get('reasons', [])[:1])}", flush=True)
                            continue
                        apply_btn = page.locator("button:text-is('Apply'), button:has-text('Apply Now'), button:has-text('Quick Apply'), a:text-is('Apply')").first
                        if apply_btn.count() > 0 and apply_btn.is_visible(timeout=1200) and apply_btn.is_enabled():
                            user_data["cover_letter"] = self.cl_gen.generate(title, portal_id.title(), body_txt)
                            apply_btn.click(timeout=3000)
                            page.wait_for_timeout(1800)
                            _fill_apply_modal(page, user_data, self.resume_path, title, portal_id.title(), body_txt, {"title": title, "company": portal_id.title(), "desc": body_txt})
                            for sub_sel in ("[role='dialog'] button[type='submit']", "button:has-text('Submit')", "button:has-text('Confirm')"):
                                sb = page.locator(sub_sel).first
                                if sb.count() > 0 and sb.is_visible(timeout=200) and sb.is_enabled():
                                    sb.click(timeout=2000)
                                    page.wait_for_timeout(1500)
                                    break
                            if _verify_applied_state(page, apply_btn):
                                applied_count += 1
                                self.applied_ids.add(jid)
                                self.db.record_application(
                                    job_id=jid, platform=portal_id.title(), company=portal_id.title(),
                                    title=title, url=jl["href"], status="applied",
                                    match_score=int(intel2.get("match_score") or 0),
                                    decision=intel2.get("decision") or "APPLY",
                                    reasons=intel2.get("reasons"), matched_skills=intel2.get("matched_skills"),
                                    missing_skills=intel2.get("missing_skills"), resume_used=self.resume_path,
                                )
                                print(f"  ✅ [{portal_id.upper()}] APPLIED ({applied_count}/{max_apply}): '{title[:40]}'", flush=True)
                            else:
                                print(f"    ℹ️ [{portal_id.upper()}] Apply clicked — awaiting extra confirmation/step.", flush=True)
                        else:
                            print("    ⏭️ No active Apply button on detail page.", flush=True)
                    except Exception as e:
                        print(f"    ⚠️ Detail error: {str(e)[:70]}", flush=True)
                return applied_count

        seen_keys = set()
        for _turn in range(25):
            if applied_count >= max_apply:
                break
            cards = page.evaluate("""() => {
                const btns = Array.from(document.querySelectorAll("button, a")).filter(el => {
                    if (el.offsetParent === null) return false;
                    const t = (el.innerText || "").trim().toLowerCase();
                    if (!t || t === "applied" || t.includes("premium") || t.includes("upgrade") || t.includes("post")) return false;
                    return t === "apply" || t === "apply now" || t === "quick apply" || t === "easy apply" || /^apply\\b/.test(t);
                });
                const out = [];
                btns.slice(0, 25).forEach((b, idx) => {
                    b.setAttribute("data-agy-apply-idx", String(idx));
                    let card = b.closest("article, li, [class*='card' i], [class*='job' i], [class*='srp' i], div");
                    for (let k = 0; k < 4 && card && (card.innerText || "").length < 40; k++) {
                        card = card.parentElement;
                    }
                    const txt = (card ? card.innerText : b.parentElement?.innerText || "").replace(/\\s+/g, " ").trim().slice(0, 420);
                    const low = txt.toLowerCase();
                    if (low.includes("any exp. level") || low.includes("any location") || low.startsWith("filters")) return;
                    const href = b.getAttribute("href") || "";
                    out.push({ idx, txt, href, btnText: (b.innerText || "").trim() });
                });
                return out;
            }""")
            if _turn == 0:
                print(f"  📋 Found {len(cards)} native Apply candidates on page.", flush=True)

            picked = None
            for item in cards:
                raw_txt = item.get("txt") or "Software / AI Role"
                sig = raw_txt[:100].lower()
                if sig in seen_keys:
                    continue
                seen_keys.add(sig)
                if "already applied" in raw_txt.lower() or "linkedin.com" in (item.get("href") or "").lower():
                    continue
                picked = item
                break

            if not picked:
                break

            raw_txt = picked.get("txt") or "Software / AI Role"
            parts = [p.strip() for p in re.split(r"\s{2,}|\n|\|", raw_txt) if p.strip()]
            title = (parts[0] if parts else raw_txt)[:90]
            company = (parts[1] if len(parts) > 1 else portal_id.title())[:60]
            job_url = page.url
            jid = _stable_job_id(portal_id, picked.get("href") or job_url, title, company)
            if jid in self.applied_ids:
                continue

            # AI Intelligence scoring + experience check
            sr_reason = _is_too_senior_or_high_exp(f"{title} {raw_txt}")
            if sr_reason:
                print(f"  🧠 [{portal_id.upper()}] [SKIP] 0/100 | {title[:45]} | {sr_reason}", flush=True)
                continue
            intel = score_job_match(title, raw_txt)
            score = int(intel.get("match_score") or 0)
            decision = intel.get("decision") or "SKIP"
            if decision == "SKIP":
                print(f"  🧠 [{portal_id.upper()}] [SKIP] {score}/100 | {title[:45]} | {', '.join(intel.get('reasons', [])[:1])}", flush=True)
                continue

            print(f"  🧠 [{portal_id.upper()}] [{decision}] {score}/100 | {title[:45]} @ {company[:25]}", flush=True)
            qa_ctx = {"title": title, "company": company, "desc": raw_txt}
            user_data["cover_letter"] = self.cl_gen.generate(title, company, raw_txt)

            btn = page.locator(f"[data-agy-apply-idx='{picked['idx']}']").first
            try:
                if not btn.is_visible(timeout=500):
                    continue
                btn.scroll_into_view_if_needed(timeout=800)
                before_url = page.url
                btn.click(timeout=3000)
                page.wait_for_timeout(1800)

                if _has_captcha_or_login_wall(page):
                    print(f"  ⏭️ [{portal_id.upper()}] Auth/CAPTCHA gate on '{title[:35]}' — skipping.", flush=True)
                    page.goto(search_url, timeout=20000, wait_until="domcontentloaded")
                    page.wait_for_timeout(1500)
                    continue

                is_paid_m, p_reason = FreeGuard.check_page_for_paid(page)
                if is_paid_m:
                    print(f"  🛡️ [FreeGuard] Paid wall ({p_reason}) — skipping.", flush=True)
                    continue

                # Handle modal or dedicated apply page form
                if _fill_foundit_employment_modal(page, user_data):
                    page.wait_for_timeout(1500)
                    # Re-click Apply Now if saving Employment Details dismissed the modal without auto-submitting
                    if not _verify_applied_state(page, btn if page.url == before_url else None):
                        try:
                            if btn.is_visible(timeout=400) and "applied" not in (btn.inner_text() or "").lower():
                                btn.click(timeout=2500)
                                page.wait_for_timeout(1800)
                        except Exception:
                            pass
                _fill_apply_modal(page, user_data, self.resume_path, title, company, raw_txt, qa_ctx)
                for sub_sel in (
                    "[role='dialog'] button[type='submit']",
                    "[role='dialog'] button:has-text('Submit')",
                    "[role='dialog'] button:has-text('Confirm')",
                    "[role='dialog'] button:has-text('Send')",
                    "[role='dialog'] button:has-text('Continue')",
                    "[role='dialog'] button:has-text('Apply')",
                    "form button[type='submit']:has-text('Apply')",
                    "button:has-text('Submit application')",
                    "button:has-text('Send application')",
                ):
                    try:
                        sbtn = page.locator(sub_sel).first
                        if sbtn.count() > 0 and sbtn.is_visible(timeout=250) and sbtn.is_enabled():
                            sbtn.click(timeout=2000)
                            page.wait_for_timeout(1800)
                            break
                    except Exception:
                        pass

                verified = _verify_applied_state(page, btn if page.url == before_url else None)
                if verified:
                    applied_count += 1
                    self.applied_ids.add(jid)
                    self.db.record_application(
                        job_id=jid,
                        platform=portal_id.title(),
                        company=company,
                        title=title,
                        url=page.url or search_url,
                        status="applied",
                        match_score=score,
                        decision=decision,
                        reasons=intel.get("reasons"),
                        matched_skills=intel.get("matched_skills"),
                        missing_skills=intel.get("missing_skills"),
                        resume_used=self.resume_path,
                    )
                    print(f"  ✅ [{portal_id.upper()}] APPLIED ({applied_count}/{max_apply}): '{title[:40]}'", flush=True)
                else:
                    print(f"  ℹ️ [{portal_id.upper()}] '{title[:38]}' opened extra steps or requires review — not marking applied.", flush=True)

                try:
                    page.keyboard.press("Escape")
                except Exception:
                    pass
                if page.url.split("#")[0] != before_url.split("#")[0]:
                    page.goto(search_url, timeout=20000, wait_until="domcontentloaded")
                    page.wait_for_timeout(1500)
            except Exception as e:
                print(f"  ⚠️ [{portal_id.upper()}] Apply step note on '{title[:35]}': {str(e)[:70]}", flush=True)

        return applied_count

    def run_portals(self, portals=None, user_data=None, max_per_portal: int = 5) -> dict:
        ud = dict(user_data or get_user_data_dict(resume_path=self.resume_path))
        selected = portals or list(self.PORTAL_SEARCHES.keys())
        summary = {}
        print("=" * 66, flush=True)
        print(f"🚀 MULTI-PORTAL JOB HUNTER ({len(selected)} portals)")
        print(f"📄 Resume: {os.path.basename(self.resume_path)} | Max/Portal: {max_per_portal}")
        print("=" * 66, flush=True)

        with sync_playwright() as p:
            for pid in selected:
                urls = self.PORTAL_SEARCHES.get(pid)
                if not urls:
                    continue
                portal_total = 0
                ctx = None
                try:
                    ctx = self._open_context(p, pid)
                    pg = ctx.pages[0] if ctx.pages else ctx.new_page()
                    for u in urls:
                        if portal_total >= max_per_portal:
                            break
                        portal_total += self._apply_portal_page(pg, pid, u, ud, max_per_portal - portal_total)
                except Exception as e:
                    print(f"⚠️ [{pid.upper()}] Portal session error: {e}", flush=True)
                finally:
                    if ctx:
                        try:
                            ctx.close()
                        except Exception:
                            pass
                summary[pid] = portal_total
                print(f"📊 [{pid.upper()}] Total Applied This Run: {portal_total}", flush=True)

        return summary


if __name__ == "__main__":
    cli = [a.strip().lower() for a in sys.argv[1:] if a.strip() and not a.startswith("-")]
    chosen = []
    for tok in cli:
        chosen.extend([x.strip() for x in tok.split(",") if x.strip()])
    pa = PortalApplier(headless=False)
    res = pa.run_portals(chosen if chosen else None, max_per_portal=5)
    print("\n🏁 Multi-Portal Summary:", res, flush=True)
