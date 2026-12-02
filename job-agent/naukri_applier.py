import os
import sys
import time
import json
import random
from playwright.sync_api import sync_playwright

from free_guard import FreeGuard
from question_answerer import QuestionAnswerer

class NaukriApplier:
    def __init__(self, headless=False):
        self.headless = headless
        self.playwright = None
        self.browser = None
        self.page = None
        self.owns_session = True
        self.login_verified = False
        self.script_dir = os.path.dirname(os.path.abspath(__file__))
        self.session_dir = os.path.join(self.script_dir, "data", "browser_session")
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

    def start_session(self):
        if self.browser is not None:
            return
        self.owns_session = True

        # Clean stale Singleton locks to prevent launch crashes
        import glob
        for lock_file in glob.glob(os.path.join(self.session_dir, "Singleton*")):
            try:
                os.remove(lock_file)
            except Exception:
                pass

        print("🚀 [Naukri] Launching Chrome browser with stealth...")
        self.playwright = sync_playwright().start()
        self.browser = self.playwright.chromium.launch_persistent_context(
            user_data_dir=self.session_dir,
            headless=self.headless,
            channel="chrome",
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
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
        if self.playwright:
            try:
                self.playwright.stop()
            except Exception:
                pass
            self.playwright = None
        print("🛑 [Naukri] Browser session closed.")

    def ensure_login(self):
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

            for _ in range(150):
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

    def apply_all_on_search_page(self, search_url, user_data, max_apply_per_page=10):
        """
        Search and apply for jobs on Naukri with 100% Free Guarantee.
        """
        self.start_session()
        self.ensure_login()
        try:
            self.page.bring_to_front()
        except Exception:
            pass
        print(f"\n🔍 [Naukri] Opening: {search_url}")
        
        try:
            self.page.goto(search_url, timeout=25000, wait_until="domcontentloaded")
            self.page.wait_for_timeout(3000)
        except Exception as e:
            print(f"❌ Failed to load search page: {e}")
            return 0

        # Collect job tuples
        tuples = self.page.query_selector_all("div.srp-jobtuple-wrapper")
        print(f"📋 Found {len(tuples)} job cards on this page.")
        if not tuples:
            return 0

        applied_count = 0

        for idx, t in enumerate(tuples):
            if applied_count >= max_apply_per_page:
                print(f"🛑 Reached page limit of {max_apply_per_page} applications.")
                break

            try:
                title_elem = t.query_selector("a.title")
                comp_elem = t.query_selector("a.comp-name")
                if not title_elem:
                    continue

                job_title = title_elem.inner_text().strip()
                company_name = comp_elem.inner_text().strip() if comp_elem else "Unknown Company"
                job_url = title_elem.get_attribute("href")
                if not job_url:
                    continue

                # Unique Job Identifier
                job_id = job_url.split("?")[0].strip().split("-")[-1]
                if not job_id.isdigit():
                    job_id = f"{company_name}_{job_title}".replace(" ", "_")

                if job_id in self.applied_ids:
                    print(f"⏭️ Skipping already applied job: {job_title} @ {company_name}")
                    continue

                print(f"\n🎯 [{idx+1}/{len(tuples)}] Processing: {job_title} @ {company_name}")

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

                    # If external company site
                    if "company site" in btn_text.lower():
                        print(f"ℹ️ Job redirects to external company portal ('{btn_text}').")
                        # We can either log it or click; let's record and skip to prioritize 1-click
                        print("⏩ Skipping external portal redirect to focus on direct 1-click free apply.")
                        job_page.close()
                        continue

                    print(f"⚡ Clicking '{btn_text}'...")
                    apply_btn.click()
                    job_page.wait_for_timeout(3000)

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

                    # If button text changed to Applied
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

                # Polite delay between applications
                time.sleep(random.uniform(2.0, 4.0))

            except Exception as e:
                print(f"⚠️ Error processing tuple: {e}")
                continue

        return applied_count

    def _handle_naukri_questions(self, page, user_data, job_context=None):
        """
        Handles multi-step Naukri chatbot drawer and screening questionnaires cleanly
        using QuestionAnswerer and verified resume data.
        """
        for step in range(6):
            try:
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

                made_progress = False

                # 3. Answer visible text/number inputs or chat input box
                inputs = page.query_selector_all(
                    ".chatbot_Drawer input[type='text'], .chatbot_Drawer input[type='number'], "
                    ".chatbot_Drawer textarea, .chatbot_Drawer [contenteditable='true'], "
                    "div[class*='chatbot'] input:not([type='file']):not([type='radio']):not([type='checkbox']), "
                    "div[class*='chatbot'] textarea, input[type='text'], input[type='number']"
                )
                for inp in inputs:
                    try:
                        if not inp.is_visible():
                            continue
                        placeholder = (inp.get_attribute("placeholder") or "").lower()
                        # Skip search bar in Naukri top navbar!
                        if "search jobs" in placeholder or "enter keyword" in placeholder or "search" in (inp.get_attribute("class") or "").lower():
                            continue
                        tag = inp.evaluate("el => el.tagName.toLowerCase()")
                        val = inp.input_value() if tag in ["input", "textarea"] else inp.inner_text()
                        if (val or "").strip():
                            continue

                        parent_lbl = ""
                        try:
                            parent_lbl = inp.evaluate("el => (el.closest('div, label')?.innerText || '')")
                        except Exception:
                            pass
                        full_q = f"{drawer_q} {placeholder} {parent_lbl}"
                        is_num = (inp.get_attribute("type") or "").lower() == "number"
                        ans = QuestionAnswerer.answer_text_or_textarea(
                            full_q, user_data, job_context=job_context,
                            is_num=is_num, is_textarea=(tag == "textarea"), platform="Naukri"
                        )
                        inp.fill(ans)
                        print(f"  💬 [Naukri] Q: '{full_q[:45]}' -> A: '{ans[:50]}'")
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
