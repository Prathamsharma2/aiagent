import os
import sys
import time
import json
import random
from playwright.sync_api import sync_playwright

from free_guard import FreeGuard
from question_answerer import QuestionAnswerer
from storage import clean_chrome_profile_state, get_portal_session_dir

class NaukriApplier:
    def __init__(self, headless=False):
        self.headless = headless
        self.playwright = None
        self.browser = None
        self.page = None
        self.owns_session = True
        self.login_verified = False
        self.script_dir = os.path.dirname(os.path.abspath(__file__))
        self.session_dir = get_portal_session_dir("naukri", os.path.join(self.script_dir, "data"))
        self.applied_file = os.path.join(self.script_dir, "data", "applied_naukri_jobs.json")
        self.applied_ids = self._load_applied_ids()

    def _load_applied_ids(self):
        if os.path.exists(self.applied_file):
            try:
                with open(self.applied_file, "r") as f:
                    return set(json.load(f))
            except Exception:
                return set()
        return set()

    def _save_applied_id(self, job_id):
        self.applied_ids.add(job_id)
        try:
            with open(self.applied_file, "w") as f:
                json.dump(list(self.applied_ids), f, indent=2)
        except Exception as e:
            print(f"⚠️ Error saving applied job id: {e}")

    def attach_shared_session(self, browser_context, page=None):
        """Attach an already-running shared Playwright browser context and tab."""
        self.browser = browser_context
        self.page = page or (browser_context.pages[0] if browser_context.pages else browser_context.new_page())
        self.owns_session = False
        try:
            self.page.add_init_script("delete Object.getPrototypeOf(navigator).webdriver")
        except Exception:
            pass

    def start_session(self, playwright=None):
        if self.browser is not None:
            return
        self.owns_session = True
        self.owns_playwright = (playwright is None)

        clean_chrome_profile_state(self.session_dir)

        print("🚀 [Naukri] Launching dedicated Naukri Chrome window...")
        self.playwright = playwright if playwright is not None else sync_playwright().start()
        self.browser = self.playwright.chromium.launch_persistent_context(
            user_data_dir=self.session_dir,
            headless=self.headless,
            channel="chrome",
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--no-first-run",
                "--no-default-browser-check",
                "--password-store=basic",
                "--use-mock-keychain",
                "--disable-infobars",
                "--disable-dev-shm-usage",
                "--window-size=1280,800"
            ],
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        self.page = self.browser.new_page()
        self.page.add_init_script("delete Object.getPrototypeOf(navigator).webdriver")
        print("✅ [Naukri] Browser session ready.")

    def stop_session(self):
        if not self.owns_session:
            return
        if self.browser:
            try:
                self.browser.close()
            except Exception:
                pass
            self.browser = None
        if getattr(self, "owns_playwright", True) and self.playwright:
            try:
                self.playwright.stop()
            except Exception:
                pass
            self.playwright = None
        print("🛑 [Naukri] Browser session closed.")

    def ensure_login(self, wait_seconds: int = 300):
        """
        Verify if the user is logged into Naukri; if not, open login page and wait for login.
        """
        if self.login_verified:
            return True
        self.start_session()
        try:
            self.page.goto("https://www.naukri.com/mnjuser/homepage", timeout=20000, wait_until="domcontentloaded")
            self.page.wait_for_timeout(2500)
        except Exception:
            pass
        
        is_logged_in = False
        current_url = self.page.url.lower()
        if "mnjuser" in current_url and "login" not in current_url:
            is_logged_in = True

        profile = self.page.query_selector("a[href*='/mnjuser/profile'], .view-profile-wrapper, a[title*='profile']")
        if profile:
            is_logged_in = True

        if not is_logged_in:
            print("\n" + "="*65)
            print("🔐 NAUKRI LOGIN REQUIRED")
            print("👉 Open Chrome window mein apna Naukri account login karein.")
            print("👉 Login hote hi agent automatically apply karna shuru kar dega!")
            print("="*65 + "\n")
            try:
                self.page.goto("https://www.naukri.com/nlogin/login", timeout=30000, wait_until="commit")
            except Exception:
                pass

            polls = max(0, int(wait_seconds) // 2)
            for _ in range(polls):
                time.sleep(2)
                try:
                    c_url = self.page.url.lower()
                    if "mnjuser" in c_url and "login" not in c_url:
                        is_logged_in = True
                        break
                    if self.page.query_selector("a[href*='/mnjuser/profile'], .view-profile-wrapper"):
                        is_logged_in = True
                        break
                except Exception:
                    pass

            if is_logged_in:
                print("✅ [Naukri] Login verified successfully!")
                self.login_verified = True
            else:
                print("⚠️ [Naukri] Login wait timed out.")
            return is_logged_in
        else:
            print("✅ [Naukri] Logged in successfully!")
            self.login_verified = True
            return True

    def check_login_status(self):
        return self.ensure_login()

    def _discover_direct_jobs_on_page(self, search_url):
        """
        Loads a Naukri search URL and intercepts jobapi/v3/search to extract ONLY direct
        1-click apply jobs (skipping slow external 'Apply on company site' redirects in 0ms).
        Falls back to DOM cards if API payload wasn't intercepted.
        """
        api_payloads = []

        def _capture_api(resp):
            if "jobapi/v3/search" in resp.url:
                try:
                    api_payloads.append(resp.json())
                except Exception:
                    pass

        self.page.on("response", _capture_api)
        try:
            self.page.goto(search_url, timeout=25000, wait_until="domcontentloaded")
            self.page.wait_for_timeout(3500)
        except Exception as e:
            print(f"❌ Failed to load search page: {e}")
            return [], 0
        finally:
            try:
                self.page.remove_listener("response", _capture_api)
            except Exception:
                pass

        candidates = []
        if api_payloads:
            raw_jobs = api_payloads[-1].get("jobDetails", [])
            direct_jobs = [
                j for j in raw_jobs
                if not j.get("applyRedirectUrl") and not j.get("companyApplyJob")
            ]
            skipped_ext = len(raw_jobs) - len(direct_jobs)
            print(f"📋 API found {len(raw_jobs)} jobs -> {len(direct_jobs)} Direct Apply ({skipped_ext} external portals auto-filtered out in 0ms)")
            for j in direct_jobs:
                jd_url = j.get("jdURL") or ""
                if jd_url and not jd_url.startswith("http"):
                    jd_url = f"https://www.naukri.com{jd_url}"
                if not jd_url:
                    continue
                candidates.append({
                    "job_id": str(j.get("jobId") or jd_url.split("?")[0].split("-")[-1]),
                    "title": (j.get("title") or "Job Role").strip(),
                    "company": (j.get("companyName") or "Unknown Company").strip(),
                    "url": jd_url,
                })
            return candidates, len(raw_jobs)

        # DOM Fallback
        tuples = self.page.query_selector_all("div.srp-jobtuple-wrapper")
        print(f"📋 Found {len(tuples)} job cards on this page.")
        for t in tuples:
            try:
                title_elem = t.query_selector("a.title")
                comp_elem = t.query_selector("a.comp-name")
                if not title_elem:
                    continue
                job_url = title_elem.get_attribute("href")
                if not job_url:
                    continue
                job_title = title_elem.inner_text().strip()
                company_name = comp_elem.inner_text().strip() if comp_elem else "Unknown Company"
                job_id = job_url.split("?")[0].strip().split("-")[-1]
                if not job_id.isdigit():
                    job_id = f"{company_name}_{job_title}".replace(" ", "_")
                candidates.append({
                    "job_id": job_id,
                    "title": job_title,
                    "company": company_name,
                    "url": job_url,
                })
            except Exception:
                continue
        return candidates, len(tuples)

    def apply_all_on_search_page(self, search_url, user_data, max_apply_per_page=10):
        """
        Search and apply for jobs on Naukri with 100% Free Guarantee.
        Uses API pre-filtering + page-2 fallback to apply rapidly without opening external redirects.
        """
        self.start_session()
        self.ensure_login()
        try:
            self.page.bring_to_front()
        except Exception:
            pass

        applied_count = 0
        # Try page 1 and page 2 if page 1 didn't have enough direct apply jobs
        base_part, _, query_part = search_url.partition("?")
        page_urls = [search_url]
        if base_part and not base_part.endswith("-2"):
            p2 = f"{base_part}-2" + (f"?{query_part}" if query_part else "")
            page_urls.append(p2)

        for p_idx, cur_url in enumerate(page_urls):
            if applied_count >= max_apply_per_page:
                break
            print(f"\n🔍 [Naukri] Opening (Page {p_idx+1}): {cur_url}")
            candidates, raw_total = self._discover_direct_jobs_on_page(cur_url)
            if not candidates and raw_total == 0:
                continue

            for idx, item in enumerate(candidates):
                if applied_count >= max_apply_per_page:
                    print(f"🛑 Reached page limit of {max_apply_per_page} applications.")
                    break

                job_id = item["job_id"]
                job_title = item["title"]
                company_name = item["company"]
                job_url = item["url"]

                if job_id in self.applied_ids:
                    print(f"⏭️ Skipping already applied job: {job_title} @ {company_name}")
                    continue

                print(f"\n🎯 [{idx+1}/{len(candidates)}] Direct Apply: {job_title} @ {company_name}")

                # Open job in new tab to preserve search results page
                job_page = self.browser.new_page()
                job_page.add_init_script("delete Object.getPrototypeOf(navigator).webdriver")

                try:
                    job_page.goto(job_url, timeout=20000, wait_until="domcontentloaded")
                    job_page.wait_for_timeout(2500)

                    # 1. 100% Free Verification
                    is_paid, reason = FreeGuard.check_page_for_paid(job_page)
                    if is_paid:
                        print(f"⚠️ [FREE GUARD ACTIVE]: {reason} -> SKIPPING this job immediately!")
                        job_page.close()
                        continue

                    # 2. Check for Apply button
                    apply_btn = (
                        job_page.query_selector("#apply-button") or
                        job_page.query_selector("button.apply-button") or
                        job_page.query_selector("button:has-text('Apply')") or
                        job_page.query_selector("button:has-text('Quick Apply')")
                    )

                    if not apply_btn:
                        print("ℹ️ No direct apply button found (may already be applied or expired). Skipping.")
                        job_page.close()
                        continue

                    btn_text = apply_btn.inner_text().strip()
                    if "already applied" in btn_text.lower():
                        print("ℹ️ Already applied earlier.")
                        self._save_applied_id(job_id)
                        job_page.close()
                        continue

                    if "company site" in btn_text.lower():
                        print("⏩ External company site redirect -> Skipping.")
                        job_page.close()
                        continue

                    print(f"⚡ Clicking '{btn_text}'...")
                    apply_btn.click()
                    try:
                        job_page.wait_for_timeout(3000)
                    except Exception:
                        pass

                    if job_page.is_closed():
                        print(f"ℹ️ Job tab closed automatically after clicking Apply for {job_title}.")
                        continue

                    # 3. Post-Click Free Verification
                    is_paid, reason = FreeGuard.check_page_for_paid(job_page)
                    if is_paid:
                        print(f"⚠️ [FREE GUARD ACTIVE]: Upsell detected post-click ({reason}) -> Leaving!")
                        job_page.close()
                        continue

                    # Extract job description for contextual question answering
                    job_desc = ""
                    try:
                        jd_el = job_page.query_selector("section.styles_job-desc-container__txpYf, .job-desc, .dang-inner-html")
                        if jd_el:
                            job_desc = (jd_el.inner_text() or "")[:2000]
                    except Exception:
                        pass
                    job_context = {"title": job_title, "company": company_name, "desc": job_desc}

                    # 4. Handle chatbot drawer & questions (multi-step)
                    applied = self._handle_naukri_questions(job_page, user_data, job_context=job_context)

                    # Check for final success indicator
                    for s in [
                        "text=Tips to Improve Your Future Applies",
                        "text=Roles you might be interested in",
                        "div:has-text('successfully applied')",
                        "div:has-text('application submitted')",
                        "#apply-button:has-text('Applied')",
                        "button.apply-button:has-text('Applied')"
                    ]:
                        try:
                            if job_page.locator(s).first.is_visible(timeout=400):
                                applied = True
                                break
                        except Exception:
                            pass

                    if not applied:
                        btn_after = job_page.query_selector("#apply-button, button.apply-button")
                        if btn_after and "applied" in btn_after.inner_text().strip().lower():
                            applied = True

                    if applied:
                        print(f"🎉 SUCCESS: Applied to {job_title} @ {company_name} on Naukri!")
                        self._save_applied_id(job_id)
                        applied_count += 1
                    else:
                        print(f"⚠️ Application not completed for {job_title} (skipped to avoid false record).")

                except Exception as ex:
                    print(f"⚠️ Error applying to {job_title}: {ex}")
                finally:
                    try:
                        job_page.close()
                    except Exception:
                        pass

                time.sleep(random.uniform(1.5, 3.0))

        return applied_count

    def _handle_naukri_questions(self, page, user_data, job_context=None):
        """
        Handles multi-step Naukri chatbot drawer and screening questionnaires cleanly
        using QuestionAnswerer and verified resume data.
        """
        last_answers = []
        invalid_count = 0

        for step in range(8):
            try:
                if page.is_closed():
                    return False

                # 0. Check if already applied!
                for s in [
                    "text=Tips to Improve Your Future Applies",
                    "text=Roles you might be interested in",
                    "div:has-text('successfully applied')",
                    "div:has-text('application submitted')",
                ]:
                    try:
                        if page.locator(s).first.is_visible(timeout=300):
                            return True
                    except Exception:
                        pass

                btn_now = page.query_selector("#apply-button, button.apply-button")
                if btn_now and "applied" in btn_now.inner_text().strip().lower():
                    return True

                # 1. Handle "I'll do it later" resume prompt inside chatbot drawer
                later_btn = page.get_by_text("do it later").last
                if later_btn.count() > 0 and later_btn.is_visible(timeout=400):
                    print("  💬 Chatbot drawer detected -> Clicking \"I'll do it later\"...")
                    later_btn.click(force=True)
                    page.wait_for_timeout(2500)
                    continue

                # 2. Extract chatbot last question text if drawer is open
                drawer_q = ""
                try:
                    bot_msgs = page.query_selector_all(".botMsg, [class*='botMsg'], [class*='chatbot'] .msg, div[class*='question']")
                    if bot_msgs:
                        drawer_q = (bot_msgs[-1].inner_text() or "").strip()
                except Exception:
                    pass

                is_invalid_retry = "invalid" in drawer_q.lower()
                if is_invalid_retry:
                    invalid_count += 1
                    if invalid_count >= 3:
                        print("  ⚠️ Naukri chatbot rejected input repeatedly -> Moving on cleanly.")
                        break

                made_progress = False

                # 3. Answer visible text/number inputs or chat input box
                inputs = page.query_selector_all(
                    ".chatbot_Drawer input[type='text'], .chatbot_Drawer input[type='number'], "
                    ".chatbot_Drawer textarea, .chatbot_Drawer [contenteditable='true'], "
                    "div[class*='chatbot'] input:not([type='file']):not([type='radio']):not([type='checkbox']), "
                    "div[class*='chatbot'] textarea"
                )
                for inp in inputs:
                    try:
                        if not inp.is_visible():
                            continue
                        placeholder = (inp.get_attribute("placeholder") or "").lower()
                        data_ph = (inp.get_attribute("data-placeholder") or "").lower()
                        cls_str = (inp.get_attribute("class") or "").lower()
                        # Skip search bar in Naukri top navbar!
                        if "search jobs" in placeholder or "enter keyword" in placeholder or "suggestor-input" in cls_str:
                            continue
                        tag = inp.evaluate("el => el.tagName.toLowerCase()")
                        is_ce = (inp.get_attribute("contenteditable") or "").lower() == "true"
                        val = inp.input_value() if tag in ["input", "textarea"] else inp.inner_text()
                        if (val or "").strip() and not is_invalid_retry:
                            continue

                        parent_lbl = ""
                        try:
                            parent_lbl = inp.evaluate("el => (el.closest('.chatbot_DrawerContentWrapper, div, label')?.innerText || '').slice(0, 120)")
                        except Exception:
                            pass
                        hint = f"{placeholder} {data_ph}".strip()
                        full_q = f"{drawer_q} {hint} {parent_lbl}"
                        is_num = (inp.get_attribute("type") or "").lower() == "number"
                        ans = QuestionAnswerer.answer_text_or_textarea(
                            full_q, user_data, job_context=job_context,
                            is_num=is_num, is_textarea=(tag == "textarea" or is_ce), platform="Naukri"
                        )

                        # Smart format variation if Naukri chatbot previously marked answer invalid
                        if is_invalid_retry and last_answers:
                            prev = last_answers[-1]
                            q_low = full_q.lower()
                            if any(w in q_low for w in ["salary", "ctc", "ectc", "lakh", "lpa"]):
                                is_exp = any(w in q_low for w in ["expected", "expectation", "ectc"]) and "current" not in q_low
                                if is_exp:
                                    exp_lpa = user_data.get("expected_salary_lpa", "12")
                                    if prev == user_data.get("expected_salary", "1200000"):
                                        ans = f"{exp_lpa} lakhs" if "lakh" in hint else exp_lpa
                                    elif prev == exp_lpa:
                                        ans = f"{exp_lpa} lakhs"
                                elif prev == "0":
                                    ans = "0 lakhs" if "lakh" in hint else "0.0"
                                elif prev in ("0 lakhs", "0.0"):
                                    ans = "NA"
                            elif "for example:" in hint and prev == ans:
                                # Match example hint format (e.g. "For example: 7 lakhs" -> "12 lakhs" / "0 lakhs")
                                if "lakh" in hint:
                                    is_exp = any(w in q_low for w in ["expected", "expectation", "ectc"]) and "current" not in q_low
                                    ans = f"{user_data.get('expected_salary_lpa', '12')} lakhs" if is_exp else "0 lakhs"
                                elif "year" in hint:
                                    ans = "1 year"
                                elif "day" in hint:
                                    ans = "15 days"

                        last_answers.append(ans)
                        inp.click(force=True)
                        inp.fill("")
                        inp.fill(ans)
                        if is_ce:
                            inp.evaluate("el => el.dispatchEvent(new Event('input', {bubbles: true}))")
                        print(f"  💬 [Naukri] Q: '{QuestionAnswerer.clean_question_text(drawer_q or hint)[:48]}' -> A: '{ans[:50]}'")
                        made_progress = True
                    except Exception:
                        pass

                # 4. Radio buttons or clickable option chips in chatbot drawer
                radios = page.query_selector_all(".chatbot_Drawer input[type='radio'], div[class*='chatbot'] input[type='radio'], input[type='radio']")
                if radios:
                    opt_labels = []
                    visible_radios = []
                    for r in radios:
                        try:
                            if r.is_visible() or r.evaluate("el => Boolean(el.closest('[class*=\"chatbot\"], [class*=\"ssrc\"]'))"):
                                lbl = r.evaluate("el => (el.labels?.[0]?.innerText || el.closest('label')?.innerText || el.value || '')")
                                opt_labels.append(lbl.strip())
                                visible_radios.append(r)
                        except Exception:
                            pass
                    if visible_radios and not any(r.is_checked() for r in visible_radios):
                        idx = QuestionAnswerer.choose_best_option(drawer_q, opt_labels, job_context=job_context, platform="Naukri")
                        target = visible_radios[idx]
                        try:
                            target.evaluate("el => (el.labels?.[0] || el.closest('label') || el).click()")
                        except Exception:
                            target.click(force=True)
                        made_progress = True
                else:
                    # 4b. Clickable pill/chip options inside Naukri chatbot drawer (when no <input type='radio'> exists)
                    chips = [
                        c for c in page.query_selector_all(
                            ".chatbot_Drawer .ssrc__radio-btn-container, "
                            ".chatbot_Drawer div[class*='option'], "
                            ".chatbot_Drawer span[class*='chip'], "
                            "div[class*='chatbot'] button:not(.sendMsg)"
                        )
                        if c.is_visible()
                    ]
                    if chips:
                        chip_texts = [(c.inner_text() or "").strip() for c in chips if (c.inner_text() or "").strip()]
                        if chip_texts:
                            idx = QuestionAnswerer.choose_best_option(drawer_q, chip_texts, job_context=job_context, platform="Naukri")
                            chips[idx].click(force=True)
                            page.wait_for_timeout(1200)
                            made_progress = True

                # 5. Click Save / Submit in chatbot drawer
                for sel in [
                    ".sendMsg",
                    ".chatbot_Drawer button:has-text('Save')",
                    "button:has-text('Save and Apply')",
                    "button:has-text('Submit')",
                    "button:has-text('Send Application')",
                ]:
                    try:
                        submit_btn = page.locator(sel).last
                        if submit_btn.count() > 0 and submit_btn.is_visible(timeout=300):
                            # Check it's not the Save Job bookmark button!
                            cls_attr = submit_btn.get_attribute("class") or ""
                            if "save-job-button" in cls_attr:
                                continue
                            is_disabled = submit_btn.evaluate("el => el.disabled || el.classList.contains('disabled')")
                            if not is_disabled:
                                submit_btn.click(force=True)
                                page.wait_for_timeout(2000)
                                made_progress = True
                                break
                    except Exception:
                        pass

                if not made_progress:
                    break

            except Exception:
                break

        return False
