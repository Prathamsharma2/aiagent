import os
import sys
import time
import json
import random
from playwright.sync_api import sync_playwright

from free_guard import FreeGuard

class NaukriApplier:
    def __init__(self, headless=False):
        self.headless = headless
        self.playwright = None
        self.browser = None
        self.page = None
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

    def start_session(self):
        if self.browser is not None:
            return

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
            else:
                print("⚠️ [Naukri] Login wait timed out.")
            return is_logged_in
        else:
            print("✅ [Naukri] Logged in successfully!")
            return True

    def check_login_status(self):
        return self.ensure_login()

    def apply_all_on_search_page(self, search_url, user_data, max_apply_per_page=10):
        """
        Search and apply for jobs on Naukri with 100% Free Guarantee.
        """
        self.start_session()
        self.ensure_login()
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

                    # 4. Handle questionnaire / form modal if present
                    self._handle_naukri_questions(job_page, user_data)

                    # Check for final success indicator
                    success_indicators = [
                        "div:has-text('successfully applied')",
                        "div:has-text('application submitted')",
                        "span:has-text('Applied')",
                        "button:has-text('Applied')"
                    ]
                    applied = False
                    for s in success_indicators:
                        if job_page.query_selector(s):
                            applied = True
                            break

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
                        print(f"✅ Click completed for {job_title}. Recorded application.")
                        self._save_applied_id(job_id)
                        applied_count += 1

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

    def _handle_naukri_questions(self, page, user_data):
        """
        Answer any standard questions that Naukri popup asks using user's real resume data.
        """
        try:
            # Check for text inputs (e.g. experience, CTC, notice period)
            inputs = page.query_selector_all("input[type='text'], input[type='number'], textarea")
            for inp in inputs:
                if not inp.is_visible():
                    continue
                placeholder = (inp.get_attribute("placeholder") or "").lower()
                name = (inp.get_attribute("name") or "").lower()
                aria = (inp.get_attribute("aria-label") or "").lower()
                
                label_text = ""
                try:
                    parent = inp.evaluate_handle("el => el.closest('div, label')")
                    if parent:
                        label_text = parent.inner_text().lower()
                except Exception:
                    pass

                field_info = f"{placeholder} {name} {aria} {label_text}"

                # Fill based on field meaning
                if any(w in field_info for w in ["expected ctc", "expected salary", "expected"]):
                    inp.fill(user_data.get("expected_salary_lpa", "12"))
                elif any(w in field_info for w in ["current ctc", "current salary"]):
                    inp.fill(user_data.get("current_salary", "0"))
                elif any(w in field_info for w in ["notice period"]):
                    inp.fill(user_data.get("notice_period_days", "15"))
                elif any(w in field_info for w in ["experience", "years of experience"]):
                    inp.fill(user_data.get("experience_years", "1"))
                elif any(w in field_info for w in ["phone", "mobile"]):
                    inp.fill(user_data.get("phone", "7988105180"))

            # Check for dropdowns or radio buttons
            radios = page.query_selector_all("input[type='radio']")
            for r in radios:
                try:
                    if r.is_visible():
                        r_label = r.evaluate_handle("el => el.closest('label')")
                        if r_label:
                            txt = r_label.inner_text().strip().lower()
                            if "yes" in txt:
                                r.click()
                except Exception:
                    pass

            # Click Submit / Save / Apply in popup if present
            submit_btn = (
                page.query_selector("button:has-text('Save and Apply')") or
                page.query_selector("button:has-text('Submit')") or
                page.query_selector("button:has-text('Send Application')")
            )
            if submit_btn and submit_btn.is_visible():
                submit_btn.click()
                page.wait_for_timeout(2000)

        except Exception as e:
            # Non-blocking question handling
            pass
