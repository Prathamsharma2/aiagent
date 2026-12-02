from playwright.sync_api import sync_playwright
from playwright_stealth import Stealth
import time
import os
import re
import json
from cover_letter import CoverLetterGenerator
from resume_router import ResumeRouter
from free_guard import FreeGuard
from question_answerer import QuestionAnswerer

class JobApplier:
    def __init__(self, use_tor=False, cover_letter_gen=None, resume_router=None):
        self.use_tor = use_tor
        self.playwright = None
        self.browser_context = None
        self.page = None
        self.owns_session = True
        self.cl_gen = cover_letter_gen or CoverLetterGenerator()
        self.resume_router = resume_router or ResumeRouter()

        script_dir = os.path.dirname(os.path.abspath(__file__))
        self.data_dir = os.path.join(script_dir, "data")
        os.makedirs(self.data_dir, exist_ok=True)
        self.applied_file = os.path.join(self.data_dir, "applied_job_ids.json")
        self.applied_ids = self._load_applied_ids()
        self.session_skipped_ids = set()

    def _load_applied_ids(self):
        """Loads previously applied job IDs from local disk."""
        if os.path.exists(self.applied_file):
            try:
                with open(self.applied_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    return set(data) if isinstance(data, list) else set(data.keys())
            except Exception as e:
                print(f"⚠️ Error loading applied jobs file: {e}")
        return set()

    def mark_job_applied(self, job_id, job_title=""):
        """Saves a job ID to the persistent applied jobs file so it is never re-attempted."""
        if not job_id or job_id == "unknown":
            return
        self.applied_ids.add(str(job_id))
        try:
            with open(self.applied_file, "w", encoding="utf-8") as f:
                json.dump(sorted(list(self.applied_ids)), f, indent=2)
        except Exception as e:
            print(f"⚠️ Error saving applied job id: {e}")

    def attach_shared_session(self, browser_context, page=None):
        """Attach an already-running shared Playwright browser context and tab."""
        self.browser_context = browser_context
        self.page = page or (browser_context.pages[0] if browser_context.pages else browser_context.new_page())
        self.owns_session = False
        try:
            Stealth().apply_stealth_sync(self.page)
        except Exception:
            pass
        self.ensure_login()

    def start_session(self, headless=False):
        """Starts a persistent browser session and keeps it open."""
        if self.browser_context:
            return

        if not self.playwright:
            self.playwright = sync_playwright().start()
        self.owns_session = True
        
        session_dir = os.path.join(self.data_dir, "browser_session")
        import glob
        for lock_file in glob.glob(os.path.join(session_dir, "Singleton*")):
            try:
                os.remove(lock_file)
            except Exception:
                pass
        
        browser_args = ["--disable-blink-features=AutomationControlled"]
        if self.use_tor:
            browser_args.append("--proxy-server=socks5://127.0.0.1:9050")

        self.browser_context = self.playwright.chromium.launch_persistent_context(
            user_data_dir=session_dir,
            headless=headless,
            channel="chrome",
            args=browser_args,
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        self.page = self.browser_context.pages[0] if self.browser_context.pages else self.browser_context.new_page()
        Stealth().apply_stealth_sync(self.page)
        
        self.ensure_login()

    def ensure_login(self):
        """Verifies if the user is logged into LinkedIn; if not, pauses and waits for user to log in."""
        cookies = self.browser_context.cookies("https://www.linkedin.com")
        has_li_at = any(c.get("name") == "li_at" for c in cookies)
        
        if not has_li_at:
            print("\n" + "="*65)
            print("🔐 LINKEDIN LOGIN REQUIRED")
            print("Aapka browser khul chuka hai. Kripya apna LinkedIn login karein.")
            print("Login complete hote hi agent automatically continue karega!")
            print("="*65 + "\n")
            try:
                self.page.goto("https://www.linkedin.com/login", wait_until="domcontentloaded", timeout=30000)
            except Exception:
                pass

            for _ in range(150):
                time.sleep(2)
                try:
                    cookies = self.browser_context.cookies("https://www.linkedin.com")
                    if any(c.get("name") == "li_at" for c in cookies) or "feed" in self.page.url:
                        print("✅ LinkedIn login detected! Continuing job search...")
                        has_li_at = True
                        break
                except Exception:
                    pass
        else:
            print("✅ LinkedIn session verified (Logged in).")

    def _screenshot(self, name):
        """Save a debug screenshot."""
        pass

    def _close_messaging_overlays(self):
        """Minimizes or closes LinkedIn messaging popup bubbles if they obstruct buttons."""
        try:
            close_btns = self.page.locator(
                "button[data-control-name='overlay.close_conversation_window'], "
                "button.msg-overlay-bubble-header__control--close, "
                ".msg-overlay-bubble-header__button[aria-label*='Close']"
            ).all()
            for btn in close_btns:
                if btn.is_visible(timeout=200):
                    btn.click()
        except:
            pass

    def _ensure_all_modals_closed(self):
        """Ensures that any modal, popup, or overlay is completely dismissed before proceeding."""
        self._close_messaging_overlays()

        # Only attempt to dismiss if an actual modal/dialog is visible on screen
        for _ in range(3):
            modal_locator = self.page.locator("div[role='dialog'], .artdeco-modal, .jobs-easy-apply-modal").first
            is_modal = False
            try:
                is_modal = modal_locator.is_visible(timeout=150)
            except:
                pass

            if not is_modal:
                break

            # Click dismiss or discard buttons STRICTLY SCOPED INSIDE THE MODAL (never page-wide!)
            for sel in [
                "div[role='dialog'] button:has-text('Not now')",
                "div[role='dialog'] button.artdeco-modal__dismiss",
                "div[role='dialog'] button[data-test-modal-close-btn]",
                "div[role='dialog'] button[aria-label*='Dismiss']",
                "div[role='dialog'] button:has-text('Discard')",
                "div[role='dialog'] button:has-text('Done')",
                "div[role='dialog'] button:has-text('Close')",
                ".artdeco-modal button.artdeco-modal__dismiss",
                ".artdeco-modal button[data-test-modal-close-btn]",
                ".artdeco-modal button:has-text('Not now')",
                ".artdeco-modal button:has-text('Discard')",
                "[data-test-dialog-primary-btn]"
            ]:
                try:
                    b = self.page.locator(sel).first
                    if b.is_visible(timeout=250):
                        try:
                            b.click(timeout=1500, force=True)
                        except:
                            b.dispatch_event("click")
                        time.sleep(0.4)
                        break
                except:
                    pass

            try:
                self.page.keyboard.press("Escape")
            except:
                pass
            time.sleep(0.3)

    def _dismiss_modal(self):
        """Cleanly dismiss an open Easy Apply modal and confirm discard."""
        try:
            # 1. Close button on dialog (STRICTLY SCOPED INSIDE DIALOG)
            for sel in [
                "div[role='dialog'] button:has-text('Not now')",
                "div[role='dialog'] button.artdeco-modal__dismiss",
                "div[role='dialog'] button[data-test-modal-close-btn]",
                "div[role='dialog'] button[aria-label*='Dismiss']",
                "div[role='dialog'] button:has-text('Done')",
                "div[role='dialog'] button:has-text('Close')",
                ".artdeco-modal button.artdeco-modal__dismiss",
                ".artdeco-modal button[data-test-modal-close-btn]"
            ]:
                try:
                    b = self.page.locator(sel).first
                    if b.is_visible(timeout=300):
                        try:
                            b.click(timeout=1500, force=True)
                        except:
                            b.dispatch_event("click")
                        time.sleep(0.5)
                        break
                except:
                    pass

            try:
                self.page.keyboard.press("Escape")
            except:
                pass
            time.sleep(0.4)

            # 2. Confirm discard if prompt appears
            for discard_sel in [
                "button:has-text('Discard')",
                "[data-test-dialog-primary-btn]",
                "button[data-control-name='discard_application_confirm_btn']",
                ".artdeco-modal__confirm-dialog-btn"
            ]:
                try:
                    b = self.page.locator(discard_sel).first
                    if b.is_visible(timeout=400):
                        try:
                            b.click(timeout=1500, force=True)
                        except:
                            b.dispatch_event("click")
                        time.sleep(0.5)
                        break
                except:
                    pass
        except Exception as e:
            print(f"  ⚠️ Error dismissing modal: {e}")

    def _get_active_modal(self, page):
        """Returns the visible LinkedIn Easy Apply dialog element, or page as fallback."""
        for sel in [".jobs-easy-apply-modal", "div[role='dialog']", "[data-test-modal]"]:
            try:
                el = page.query_selector(sel)
                if el and el.is_visible():
                    return el
            except Exception:
                pass
        return page

    def _extract_question_for_element(self, page, elem):
        """Extracts clean label/question text for a form element without error strings."""
        try:
            raw = elem.evaluate('''el => {
                let parts = [];
                if (el.id) {
                    const lbl = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
                    if (lbl && lbl.innerText) parts.push(lbl.innerText);
                }
                if (el.labels && el.labels.length > 0) {
                    for (const l of el.labels) {
                        if (l.innerText) parts.push(l.innerText);
                    }
                }
                const wrapper = el.closest('.fb-dash-form-element, .jobs-easy-apply-form-section__grouping, .artdeco-text-input, fieldset');
                if (wrapper) {
                    const legend = wrapper.querySelector('legend, .fb-dash-form-element__label, span[aria-hidden="true"], label');
                    if (legend && legend.innerText) parts.push(legend.innerText);
                    const clone = wrapper.cloneNode(true);
                    clone.querySelectorAll('.artdeco-inline-feedback, [data-test-form-builder-error], option').forEach(n => n.remove());
                    if (clone.innerText) parts.push(clone.innerText);
                }
                parts.push(el.getAttribute('aria-label') || '');
                parts.push(el.getAttribute('placeholder') || '');
                parts.push(el.getAttribute('name') || '');
                return parts.join(' | ');
            }''')
            return QuestionAnswerer.clean_question_text(raw)
        except Exception:
            aria = (elem.get_attribute("aria-label") or "").strip()
            ph = (elem.get_attribute("placeholder") or "").strip()
            return QuestionAnswerer.clean_question_text(f"{aria} {ph}")

    def _select_choice_input(self, page, input_elem):
        """Reliably checks a LinkedIn radio or checkbox by clicking its <label> and verifying state."""
        try:
            if input_elem.is_checked():
                return True
        except Exception:
            pass

        # 1. Try clicking the associated <label> (Ember/React listens on label click!)
        try:
            lbl_handle = input_elem.evaluate_handle('''el => {
                if (el.labels && el.labels.length > 0) return el.labels[0];
                if (el.id) {
                    const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
                    if (l) return l;
                }
                return el.closest('label');
            }''')
            lbl_el = lbl_handle.as_element() if lbl_handle else None
            if lbl_el:
                try:
                    lbl_el.scroll_into_view_if_needed(timeout=1500)
                except Exception:
                    pass
                try:
                    lbl_el.click(timeout=1500, force=True)
                except Exception:
                    lbl_el.evaluate("el => el.click()")
                time.sleep(0.15)
        except Exception:
            pass

        try:
            if input_elem.is_checked():
                return True
        except Exception:
            pass

        # 2. Fallback: Playwright check + JS click + synthetic events
        try:
            input_elem.scroll_into_view_if_needed(timeout=1500)
        except Exception:
            pass
        try:
            input_elem.check(force=True, timeout=1500)
        except Exception:
            try:
                input_elem.click(force=True, timeout=1500)
            except Exception:
                pass
        try:
            if not input_elem.is_checked():
                input_elem.evaluate('''el => {
                    el.click();
                    if (!el.checked) el.checked = true;
                    el.dispatchEvent(new Event('input', {bubbles: true}));
                    el.dispatchEvent(new Event('change', {bubbles: true}));
                }''')
            return input_elem.is_checked()
        except Exception:
            return False

    def _smart_handle_validation_errors(self, page, user_data, job_context=None):
        """Finds fields that have validation error classes or missing inputs and auto-fills them."""
        try:
            modal = self._get_active_modal(page)
            phone_val = (user_data.get("phone") or "7988105180").strip()

            # 1. Elements marked invalid with aria-invalid="true"
            for inp in modal.query_selector_all("[aria-invalid='true']"):
                try:
                    tag = inp.evaluate("el => el.tagName.toLowerCase()")
                    t = (inp.get_attribute("type") or "").lower()
                    q_text = self._extract_question_for_element(page, inp)

                    if t in ["radio", "checkbox"]:
                        self._select_choice_input(page, inp)
                    elif tag == "select":
                        opts = inp.query_selector_all("option")
                        if len(opts) > 1:
                            inp.select_option(index=1)
                    else:
                        is_num = (t == "number") or ("number" in (inp.get_attribute("inputmode") or ""))
                        ans = QuestionAnswerer.answer_text_or_textarea(
                            q_text, user_data, job_context=job_context,
                            is_num=is_num, is_textarea=(tag == "textarea")
                        )
                        inp.fill("")
                        inp.fill(ans)
                except Exception:
                    pass

            # 2. LinkedIn inline feedback error messages
            error_elements = modal.query_selector_all(".artdeco-inline-feedback--error, [data-test-form-builder-error]")
            for err in error_elements:
                try:
                    parent = err.query_selector(
                        "xpath=ancestor::div[contains(@class, 'fb-dash-form-element') or contains(@class, 'jobs-easy-apply-form-section') or contains(@class, 'artdeco-text-input')] | ancestor::fieldset"
                    ) or err.query_selector("xpath=..")
                    if not parent:
                        continue
                    inps = parent.query_selector_all("input, select, textarea")
                    radios_in_err = [i for i in inps if (i.get_attribute("type") or "").lower() == "radio"]
                    if radios_in_err and not any(r.is_checked() for r in radios_in_err):
                        q_text = QuestionAnswerer.clean_question_text(parent.inner_text() or "")
                        opt_texts = [self._extract_question_for_element(page, r) for r in radios_in_err]
                        best_idx = QuestionAnswerer.choose_best_radio_option(q_text, opt_texts, job_context=job_context)
                        self._select_choice_input(page, radios_in_err[best_idx])
                        continue

                    for inp in inps:
                        t = (inp.get_attribute("type") or "").lower()
                        tag = inp.evaluate("el => el.tagName.toLowerCase()")
                        if t == "radio":
                            continue
                        if t == "checkbox":
                            self._select_choice_input(page, inp)
                            continue
                        if tag == "select":
                            opts = inp.query_selector_all("option")
                            if len(opts) > 1:
                                inp.select_option(index=1)
                            continue
                        q_text = self._extract_question_for_element(page, inp)
                        is_num = (t == "number") or ("number" in (inp.get_attribute("inputmode") or ""))
                        ans = QuestionAnswerer.answer_text_or_textarea(
                            q_text, user_data, job_context=job_context,
                            is_num=is_num, is_textarea=(tag == "textarea")
                        )
                        inp.fill("")
                        inp.fill(ans)
                except Exception:
                    pass

            # 3. Any unchecked radio buttons inside the modal
            self._fill_radio_groups(page, modal, job_context=job_context)

            # 4. Any unchecked required/consent checkboxes inside the modal
            for chk in modal.query_selector_all("input[type='checkbox']"):
                try:
                    if not chk.is_checked():
                        q_text = self._extract_question_for_element(page, chk).lower()
                        if any(w in q_text for w in ["consent", "agree", "terms", "policy", "acknowledge", "certify", "confirm", "understand", "declare", "privacy", "sms", "authorize", "*"]):
                            self._select_choice_input(page, chk)
                except Exception:
                    pass

            # 5. Unselected select dropdowns (India-first priority)
            for sel in modal.query_selector_all("select"):
                try:
                    val = sel.input_value()
                    if not val or val == "Select an option" or val == "":
                        opts = sel.query_selector_all("option")
                        selected_in = False
                        for opt in opts:
                            t = opt.inner_text().lower()
                            v = opt.get_attribute("value") or ""
                            if "india" in t or "+91" in t or v.lower() == "in" or v.lower() == "+91":
                                sel.select_option(value=v)
                                selected_in = True
                                break
                        if not selected_in and len(opts) > 1:
                            sel.select_option(index=1)
                except Exception:
                    pass

        except Exception as e:
            print(f"  ⚠️ Error recovery attempt: {e}")

    def _fill_and_submit_modal(self, resume_path, user_data, job_context=None):
        """
        Fills through the multi-step form and clicks submit.
        Includes anti-freeze guard: detects if stuck on the same step and auto-recovers.
        """
        modal_appeared = False
        for _ in range(10):
            for modal_sel in [
                ".jobs-easy-apply-content",
                ".jobs-easy-apply-modal",
                "[data-test-modal]",
                ".artdeco-modal__content",
                ".artdeco-modal",
                "div[role='dialog']",
                "button[aria-label*='Submit']",
                "button:has-text('Submit application')",
                "button[aria-label*='Review']",
                "button:has-text('Review')",
                "button[aria-label*='Continue']",
                "button:has-text('Next')",
                "footer button",
            ]:
                try:
                    if self.page.locator(modal_sel).first.is_visible(timeout=250):
                        modal_appeared = True
                        break
                except:
                    pass
            if modal_appeared:
                break
            time.sleep(0.5)

        if not modal_appeared:
            return False

        previous_dialog_text = ""
        stuck_step_count = 0

        for step in range(15):
            self._close_messaging_overlays()
            time.sleep(0.5)

            # Free Guard: Guarantee 100% free application
            is_paid, reason = FreeGuard.check_page_for_paid(self.page)
            if is_paid:
                print(f"⚠️ [FREE GUARD ACTIVE]: {reason} -> Aborting application and leaving modal!")
                self._dismiss_modal()
                return False

            # Check if form/modal is still active
            form_active = False
            for active_sel in [
                "button[aria-label*='Submit']",
                "button:has-text('Submit application')",
                "button:has-text('Submit')",
                "button[aria-label*='Review']",
                "button:has-text('Review')",
                "button[aria-label*='Continue']",
                "button[aria-label*='Next']",
                "button:has-text('Next')",
                "button:has-text('Done')",
                ".jobs-easy-apply-content",
                ".jobs-easy-apply-modal",
                "div[role='dialog']",
                "[data-test-modal]",
                ".artdeco-modal",
                "footer button.artdeco-button--primary",
                ".jobs-easy-apply-footer",
                "div.jobs-apply-form"
            ]:
                try:
                    if self.page.locator(active_sel).first.is_visible(timeout=150):
                        form_active = True
                        break
                except:
                    pass

            if not form_active:
                if self._click_if_visible(["button:has-text('Done')", "button[aria-label*='Done']"]):
                    return True
                break

            # Extract current step text for anti-freeze check
            current_text = ""
            for c_sel in [
                ".jobs-easy-apply-content",
                "div[role='dialog']",
                ".jobs-easy-apply-modal",
                "[data-test-modal]",
                ".artdeco-modal",
                ".scaffold-layout__main",
                "form"
            ]:
                try:
                    c = self.page.locator(c_sel).first
                    if c.is_visible(timeout=100):
                        t = c.inner_text()[:400]
                        if t.strip():
                            current_text = t
                            break
                except:
                    pass
            if not current_text:
                try:
                    current_text = self.page.locator("body").inner_text()[:400]
                except:
                    pass

            # Anti-freeze check: did the step advance after clicking Next?
            if current_text and current_text == previous_dialog_text:
                stuck_step_count += 1
                print(f"  ⚠️ Step did not advance (stuck check {stuck_step_count}/6)... applying self-healing...")
                self._smart_handle_validation_errors(self.page, user_data, job_context=job_context)
                if stuck_step_count >= 6:
                    try:
                        self.page.screenshot(path="job-agent/data/last_stuck_form.png")
                    except:
                        pass
                    print("  🧠 Smart Decision: Form requires complex manual input. Discarding cleanly to keep hunt moving!")
                    return False
            else:
                stuck_step_count = 0
                previous_dialog_text = current_text

            # Fill all fields on current step
            self._fill_all_fields(self.page, user_data, resume_path, job_context=job_context)
            time.sleep(0.8)

            # 1. Submit application (final step)
            if self._click_if_visible([
                "button[aria-label='Submit application']",
                "footer button:has-text('Submit application')",
                "button:has-text('Submit application')",
                "button[aria-label*='Submit']",
                "button:has-text('Submit')",
            ], timeout=1500):
                print("  📊 Status: APPLIED ✅ - Application submitted successfully!")
                time.sleep(2)

                # Actively dismiss post-submission upsell dialog ("Not now", "Done", etc.)
                for _ in range(8):
                    try:
                        self.page.evaluate('''() => {
                            for (const b of document.querySelectorAll("div[role='dialog'] button, .artdeco-modal button, button")) {
                                const t = (b.innerText || "").trim().toLowerCase();
                                const a = (b.getAttribute("aria-label") || "").trim().toLowerCase();
                                if (t === "not now" || t === "done" || t === "maybe later" || t === "no thanks" || a.includes("dismiss") || a.includes("close")) {
                                    b.click();
                                    return true;
                                }
                            }
                            return false;
                        }''')
                    except:
                        pass

                    clicked = self._click_if_visible([
                        "div[role='dialog'] button:has-text('Not now')",
                        "button:has-text('Not now')",
                        "button[aria-label*='Not now']",
                        "button:has-text('Done')",
                        "button[aria-label*='Done']",
                        "div[role='dialog'] button[aria-label*='Dismiss']",
                        "button[aria-label*='Dismiss']",
                        "button.artdeco-modal__dismiss",
                        "button[data-test-modal-close-btn]",
                        "button:has-text('Maybe later')",
                        "button:has-text('No thanks')",
                        "button[aria-label*='Close']",
                        "button:has-text('Close')",
                    ], timeout=500)
                    if clicked:
                        print("  ✨ Dismissed post-apply popup ('Not now' / 'Done')!")
                        time.sleep(1)
                        break
                    try:
                        self.page.keyboard.press("Escape")
                    except:
                        pass
                    time.sleep(0.5)

                self._ensure_all_modals_closed()
                return True

            # 2. Review
            elif self._click_if_visible([
                "button[aria-label='Review your application']",
                "footer button:has-text('Review')",
                "button:has-text('Review')",
                "button[aria-label*='Review']",
            ], timeout=1000):
                time.sleep(1)
                continue

            # 3. Next step
            elif self._click_if_visible([
                "button[aria-label='Continue to next step']",
                "footer button:has-text('Next')",
                "button:has-text('Next')",
                "button[aria-label*='Next']",
                "button[aria-label*='Continue']",
                "footer button.artdeco-button--primary",
                ".jobs-easy-apply-footer button.artdeco-button--primary",
            ], timeout=1000):
                time.sleep(1)
                continue

            # 4. Check for 'Done'
            elif self._click_if_visible([
                "button:has-text('Done')",
                "button[aria-label*='Done']"
            ], timeout=600):
                print("  📊 Status: APPLIED ✅ - Application completed ('Done' clicked)!")
                time.sleep(1)
                self._ensure_all_modals_closed()
                return True

            # 5. Fallback: try clicking any primary button
            elif self._click_if_visible([
                "button.artdeco-button--primary",
                "button[type='submit']"
            ], timeout=800):
                time.sleep(1)
                continue

            else:
                # If no button found, attempt error recovery once
                self._smart_handle_validation_errors(self.page, user_data, job_context=job_context)
                time.sleep(0.5)

        return False

    def _extract_job_details(self):
        """Extracts the company name and full job description from the currently active job pane."""
        company_name = "Company"
        for sel in [
            'a[href*="/company/"]',
            '.job-details-jobs-unified-top-card__company-name a',
            '.jobs-unified-top-card__company-name',
            '.job-card-container__company-name'
        ]:
            try:
                matches = self.page.locator(sel).all()
                for m in matches:
                    t = m.inner_text().strip().split('\n')[0].strip()
                    if t and t.lower() not in ['company', 'linkedin', 'home', 'jobs', 'for business']:
                        company_name = t
                        break
                if company_name != "Company":
                    break
            except:
                pass

        job_desc = ""
        try:
            body_text = self.page.locator('body').inner_text()
            if "About the job" in body_text:
                idx = body_text.index("About the job")
                job_desc = body_text[idx + len("About the job"):].strip()
                for stop_phrase in ["About the company", "Similar jobs", "People also viewed", "How you match", "Show more"]:
                    if stop_phrase in job_desc:
                        job_desc = job_desc.split(stop_phrase)[0].strip()
        except:
            pass

        return company_name, job_desc

    def apply_all_on_search_page(self, search_url, resume_path, user_data=None, max_apply_per_page=15):
        """
        Navigates to search results and iterates through all discovered job cards.
        No unnecessary reloads during iteration.
        Returns the number of successfully submitted applications.
        """
        if not self.browser_context:
            self.start_session()
        try:
            self.page.bring_to_front()
        except Exception:
            pass

        print(f"🚀 Navigating to: {search_url}")
        try:
            self.page.goto(search_url, timeout=45000, wait_until="domcontentloaded")
            time.sleep(3)
        except Exception as e:
            print(f"📊 Status: FAILED (Navigation Error: {e})")
            return 0

        # Ensure any leftover overlays or messaging windows are closed
        self._ensure_all_modals_closed()

        # Discover all job entries on the page
        job_entries = []
        seen_jids = set()

        # 1. Modern LinkedIn AI-Search cards (div[componentkey*='job-card-component-ref-'])
        try:
            modern_cards = self.page.locator("[componentkey*='job-card-component-ref-']").all()
            for c in modern_cards:
                try:
                    ck = c.get_attribute("componentkey") or ""
                    m = re.search(r'job-card-component-ref-(\d+)', ck)
                    jid = m.group(1) if m else "unknown"
                    if jid != "unknown" and jid in seen_jids:
                        continue
                    full_text = c.inner_text().strip()
                    lines = [line.strip() for line in full_text.split('\n') if line.strip()]
                    t = lines[0] if lines else "Job"
                    if t.lower() in ["applied", "viewed", "promoted", "new", "actively reviewing applicants"] and len(lines) > 1:
                        t = lines[1]
                    if jid != "unknown":
                        seen_jids.add(jid)

                    job_entries.append({
                        "title": t,
                        "jid": jid,
                        "link": c
                    })
                except:
                    pass
        except:
            pass

        # 2. Classic fallback if modern cards not found
        if not job_entries:
            links = self.page.locator("a.job-card-list__title--link, a.job-card-container__link, .jobs-search-results-list a[href*='/jobs/view/']").all()
            for l in links:
                try:
                    href = l.get_attribute("href") or ""
                    m = re.search(r'/jobs/view/(\d+)', href)
                    jid = m.group(1) if m else "unknown"
                    t = l.inner_text().strip().split('\n')[0].strip()
                    if not t:
                        continue
                    if jid != "unknown" and jid in seen_jids:
                        continue
                    if jid != "unknown":
                        seen_jids.add(jid)

                    job_entries.append({
                        "title": t,
                        "jid": jid,
                        "link": l
                    })
                except:
                    pass

        # 3. Additional classic container fallback
        if not job_entries:
            cards = self.page.locator(".jobs-search-results-list li, .scaffold-layout__list-container li, li.jobs-search-results__list-item, div.job-card-container").all()
            for c in cards:
                try:
                    title_elem = c.locator("a[href*='/jobs/view/'], a.job-card-list__title--link, a.job-card-container__link, strong").first
                    if title_elem.is_visible(timeout=100):
                        t = title_elem.inner_text().strip().split('\n')[0].strip()
                        c_jid = c.get_attribute("data-occludable-job-id") or c.get_attribute("data-job-id") or "unknown"
                        if t and (c_jid == "unknown" or c_jid not in seen_jids):
                            if c_jid != "unknown":
                                seen_jids.add(c_jid)
                            job_entries.append({
                                "title": t,
                                "jid": c_jid,
                                "link": title_elem
                            })
                except:
                    pass

        print(f"📋 Discovered {len(job_entries)} jobs on this search page.")

        applied_count = 0

        for idx, entry in enumerate(job_entries):
            if applied_count >= max_apply_per_page:
                print(f"🎯 Target of {max_apply_per_page} applications reached on this page.")
                break

            title = entry.get("title", "Job Role")
            jid = entry.get("jid", "unknown")
            link = entry.get("link")

            try:
                # 1. Quick pre-check before clicking: Already applied or handled?
                if jid != "unknown" and (jid in self.applied_ids or str(jid) in self.session_skipped_ids):
                    print(f"  ⏭️ Job #{idx+1}: '{title}' (ID: {jid}) already applied/handled. Skipping...")
                    continue

                # Ensure no stray popup or overlay is blocking clicks
                self._ensure_all_modals_closed()

                # 2. Click the job card link to open details in the right pane
                opened = False
                if link:
                    try:
                        link.scroll_into_view_if_needed(timeout=1500)
                        time.sleep(0.3)
                        link.click(timeout=2000)
                        opened = True
                    except Exception:
                        try:
                            link.click(timeout=1500, force=True)
                            opened = True
                        except:
                            try:
                                link.dispatch_event("click")
                                opened = True
                            except:
                                pass

                if not opened:
                    try:
                        card_loc = self.page.locator(f"[componentkey*='{jid}'], .jobs-search-results-list text='{title}'").first
                        card_loc.scroll_into_view_if_needed(timeout=1500)
                        card_loc.click(timeout=2000, force=True)
                        opened = True
                    except Exception as e:
                        print(f"  ⏭️ Job #{idx+1}: '{title}' could not be clicked ({e}). Skipping...")
                        continue

                time.sleep(1.8)

                # 3. Extract Job ID from page URL if it was unknown
                if jid == "unknown":
                    m = re.search(r'currentJobId=(\d+)', self.page.url) or re.search(r'/jobs/view/(\d+)', self.page.url)
                    jid = m.group(1) if m else "unknown"

                if jid != "unknown" and (jid in self.applied_ids or str(jid) in self.session_skipped_ids):
                    print(f"  ⏭️ Job #{idx+1}: '{title}' (ID: {jid}) already applied/handled. Skipping...")
                    continue

                # 4. Check if the job details pane says "Unable to load the page" or job removed
                pane_text = ""
                try:
                    pane_loc = self.page.locator(".jobs-details__main-content, .scaffold-layout__detail, body").first
                    pane_text = (pane_loc.inner_text() or "").lower()
                except:
                    pass

                if "unable to load the page" in pane_text or "job posting has been removed" in pane_text:
                    print(f"  ⚠️ Job #{idx+1}: '{title}' (ID: {jid}) has been removed or unable to load. Skipping...")
                    if jid != "unknown":
                        self.session_skipped_ids.add(str(jid))
                    continue

                # 4b. Free Guard check: skip any paid posting or billing screen
                is_paid, reason = FreeGuard.check_page_for_paid(self.page)
                if is_paid:
                    print(f"  ⚠️ [FREE GUARD ACTIVE]: {reason} -> SKIPPING '{title}' immediately!")
                    if jid != "unknown":
                        self.session_skipped_ids.add(str(jid))
                    continue

                # 5. Check if already marked 'Applied' on LinkedIn
                applied_btn = self.page.locator('.jobs-details__top-card button:has-text("Applied"), .jobs-details__top-card a:has-text("Applied"), .jobs-s-apply button:has-text("Applied"), button:has-text("Applied"), a:has-text("Applied")').first
                is_applied_btn = applied_btn.is_visible(timeout=200) if applied_btn else False
                applied_badge = self.page.locator('.jobs-s-apply__applied-badge, .jobs-details__top-card .artdeco-inline-feedback--success').first
                is_applied_badge = applied_badge.is_visible(timeout=200) if applied_badge else False

                applied_text = False
                top_actions = self.page.locator('.jobs-apply-button--top-card, .jobs-s-apply, .jobs-details__top-card').all()
                for ta in top_actions:
                    if 'applied' in ta.inner_text().lower():
                        applied_text = True
                        break

                if is_applied_btn or is_applied_badge or applied_text:
                    print(f"  ⏭️ Job #{idx+1}: '{title}' (ID: {jid}) is ALREADY APPLIED on LinkedIn! Skipping...")
                    if jid != "unknown":
                        self.mark_job_applied(jid, title)
                    continue

                # 6. Locate Easy Apply button or anchor in the details pane
                ea_btn = None
                for _ in range(8):
                    for sel in [
                        "[aria-label*='Easy Apply to this job']",
                        "a[aria-label*='Easy Apply']",
                        "button[aria-label*='Easy Apply']",
                        "a:has-text('Easy Apply'):not(#searchFilter_f_AL):not([aria-label*='filter'])",
                        "button:has-text('Easy Apply'):not(#searchFilter_f_AL):not([aria-label*='filter'])",
                        ".jobs-apply-button--top-card a",
                        ".jobs-apply-button--top-card button",
                        ".jobs-details__top-card a",
                        ".jobs-details__top-card button",
                        ".jobs-s-apply a",
                        ".jobs-s-apply button",
                        "a.jobs-apply-button",
                        "button.jobs-apply-button",
                        "div.jobs-apply-button--top-card button",
                        "div.jobs-apply-button--top-card a",
                    ]:
                        try:
                            loc = self.page.locator(sel).first
                            if loc.is_visible(timeout=250):
                                b_id = loc.get_attribute("id") or ""
                                b_aria = (loc.get_attribute("aria-label") or "").lower()
                                b_txt = (loc.inner_text() or "").lower()
                                if "searchfilter" not in b_id.lower() and "filter" not in b_aria:
                                    if "easy apply" in b_txt or "easy apply" in b_aria:
                                        ea_btn = loc
                                        break
                        except:
                            pass
                    if ea_btn:
                        break
                    time.sleep(0.3)

                if not ea_btn:
                    print(f"  ⏭️ Job #{idx+1}: '{title}' (ID: {jid}) does not have Easy Apply in details pane. Skipping...")
                    continue

                # Extract real company name and job description from the page
                company_name, job_desc = self._extract_job_details()
                print(f"  🏢 Company: {company_name}")

                # Dynamically choose the best resume (Web Development vs Data Science)
                active_resume_path = resume_path
                if self.resume_router:
                    chosen_path, resume_type = self.resume_router.get_resume_for_job(title, job_desc)
                    if chosen_path:
                        active_resume_path = chosen_path
                    print(f"  📄 Target Resume: {resume_type}")

                # Dynamically generate tailored cover letter for this specific job
                job_user_data = dict(user_data) if user_data else {}
                if self.cl_gen:
                    tailored_letter = self.cl_gen.generate(title, company_name, job_desc)
                    job_user_data["cover_letter"] = tailored_letter
                    print(f"  ✍️ Generated tailored cover letter ({len(tailored_letter)} chars)")

                # Click Easy Apply and start filling
                print(f"  ⚡ Job #{idx+1}: '{title}' (ID: {jid}) - Starting Easy Apply...")
                try:
                    ea_btn.scroll_into_view_if_needed(timeout=1000)
                    ea_btn.click(timeout=2000)
                except:
                    ea_btn.click(force=True)
                time.sleep(1)

                job_context = {
                    "title": title,
                    "company": company_name,
                    "desc": job_desc,
                }
                submitted = self._fill_and_submit_modal(active_resume_path, job_user_data, job_context=job_context)
                if submitted:
                    if jid != "unknown":
                        self.mark_job_applied(jid, title)
                    applied_count += 1
                    print(f"  ✅ Applied to '{title}'! Total on this page: {applied_count}")
                    print("  😴 Resting for 4 seconds...")
                    time.sleep(4)
                else:
                    print(f"  ⚠️ Form could not be auto-completed (custom questions). Discarding...")
                    self._dismiss_modal()
                    if jid != "unknown":
                        self.session_skipped_ids.add(str(jid))

                # Always ensure all popups and modals are dismissed before next job
                self._ensure_all_modals_closed()

            except Exception as e:
                print(f"  ⚠️ Error processing job '{title}': {e}. Moving to next...")
                self._ensure_all_modals_closed()
                if jid != "unknown":
                    self.session_skipped_ids.add(str(jid))
                continue

        return applied_count

    # Backwards compatibility
    def apply_to_job(self, job_url, resume_path, user_data=None):
        return self.apply_all_on_search_page(job_url, resume_path, user_data, max_apply_per_page=1) > 0

    def _click_if_visible(self, selectors, timeout=1000):
        """Try a list of selectors; click the first visible one. Returns True if clicked."""
        for sel in selectors:
            try:
                locator = self.page.locator(sel).first
                if locator.is_visible(timeout=timeout):
                    try:
                        locator.click(timeout=1500, force=True)
                    except:
                        locator.dispatch_event("click")
                    return True
            except:
                pass
        return False

    def _fill_radio_groups(self, page, modal, job_context=None):
        """Groups all radio inputs in the active modal and selects the smartest option via label clicks."""
        all_radios = modal.query_selector_all("input[type='radio']")
        groups = []
        seen_keys = set()

        for r in all_radios:
            try:
                # Skip resume card selection radios (handled separately in step 10)
                in_resume = r.evaluate("el => Boolean(el.closest('.jobs-document-upload__title, [data-test-document-card], .jobs-document-upload-redesign-card__container'))")
                if in_resume:
                    continue

                r_name = r.get_attribute("name") or ""
                if r_name:
                    key = f"name:{r_name}"
                else:
                    key = r.evaluate('''el => {
                        const fs = el.closest('fieldset, .fb-dash-form-element, .jobs-easy-apply-form-section__grouping');
                        return fs ? ('text:' + (fs.innerText || '').slice(0, 60)) : ('id:' + (el.id || Math.random()));
                    }''')

                if key in seen_keys:
                    continue
                seen_keys.add(key)

                if r_name:
                    group = [rad for rad in all_radios if rad.get_attribute("name") == r_name]
                else:
                    group = [r]
                groups.append(group)
            except Exception:
                continue

        for group in groups:
            try:
                if any(rad.is_checked() for rad in group):
                    continue

                parent_text = ""
                try:
                    parent_text = group[0].evaluate('''el => {
                        const p = el.closest('fieldset, .fb-dash-form-element, .jobs-easy-apply-form-section__grouping');
                        if (!p) return '';
                        const clone = p.cloneNode(true);
                        clone.querySelectorAll('.artdeco-inline-feedback, [data-test-form-builder-error]').forEach(n => n.remove());
                        return clone.innerText || '';
                    }''')
                except Exception:
                    pass

                opt_texts = []
                for rad in group:
                    try:
                        opt_t = rad.evaluate('''el => {
                            let lbl = (el.labels && el.labels[0]) || (el.id ? document.querySelector('label[for="' + CSS.escape(el.id) + '"]') : null) || el.closest('label');
                            return (lbl ? lbl.innerText : '') || el.getAttribute('aria-label') || el.value || '';
                        }''')
                    except Exception:
                        opt_t = rad.get_attribute("value") or ""
                    opt_texts.append((opt_t or "").strip())

                best_idx = QuestionAnswerer.choose_best_radio_option(parent_text, opt_texts, job_context=job_context)
                target = group[best_idx] if 0 <= best_idx < len(group) else group[0]
                self._select_choice_input(page, target)
            except Exception:
                pass

    def _fill_all_fields(self, page, user_data, resume_path, job_context=None):
        """
        Intelligently fills every field type in LinkedIn Easy Apply forms:
        - Text & Number fields & Textareas via QuestionAnswerer (job-aware & context-checked)
        - Radio buttons with label clicks & smart question understanding
        - Checkboxes (terms, agreements, data privacy, consent)
        - Native and custom dropdowns / comboboxes
        - Resume file upload & pre-uploaded resume selection
        """
        if not user_data:
            return
        try:
            modal = self._get_active_modal(page)
            # --- 1. Country Code & Phone (India +91) ---
            phone_val = (user_data.get("phone") or "7988105180").strip()
            digits_target = re.sub(r'\D', '', phone_val)

            for sel in [
                "select[id*='countryCode']",
                "select[id*='phoneNumber-country']",
                "select[name*='countryCode']",
                "select[name*='country']",
                "select[id*='country']",
                "select[aria-label*='country' i]",
                "select[aria-label*='code' i]"
            ]:
                try:
                    if page.is_visible(sel, timeout=100):
                        dropdown = page.locator(sel).first
                        options = dropdown.query_selector_all("option")
                        for opt in options:
                            t = opt.inner_text().lower()
                            val = opt.get_attribute("value") or ""
                            if "india" in t or "+91" in t or val.lower() == "in" or val.lower() == "+91":
                                dropdown.select_option(value=val)
                                break
                except:
                    pass

            for sel in [
                "input[id*='phoneNumber']",
                "input[type='tel']",
                "input[name*='phone' i]",
                "input[id*='phone' i]",
                "input[aria-label*='phone' i]",
                "input[aria-label*='mobile' i]",
                "input[placeholder*='phone' i]",
                "input[placeholder*='mobile' i]"
            ]:
                try:
                    if page.is_visible(sel, timeout=100):
                        current = (page.input_value(sel) or "").strip()
                        current_digits = re.sub(r'\D', '', current)
                        if digits_target not in current_digits or len(current_digits) < 10:
                            page.fill(sel, "")
                            page.fill(sel, phone_val)
                            print(f"  📞 Filled complete mobile number: {phone_val}")
                        break
                except:
                    pass

            # --- 2. First Name ---
            for sel in ["input[id*='firstName']", "input[name*='firstName']"]:
                if page.is_visible(sel, timeout=50):
                    current = page.input_value(sel)
                    if not current.strip():
                        name_parts = user_data.get("name", "Pratham Sharma").split()
                        page.fill(sel, name_parts[0])
                    break

            # --- 3. Last Name ---
            for sel in ["input[id*='lastName']", "input[name*='lastName']"]:
                if page.is_visible(sel, timeout=50):
                    current = page.input_value(sel)
                    if not current.strip():
                        name_parts = user_data.get("name", "Pratham Sharma").split()
                        page.fill(sel, name_parts[-1] if len(name_parts) > 1 else "")
                    break

            # --- 4. Email ---
            for sel in ["input[id*='email']", "input[type='email']", "input[name*='email']"]:
                if page.is_visible(sel, timeout=50):
                    current = page.input_value(sel)
                    if not current.strip():
                        page.fill(sel, user_data.get("email", "kkrpratham33@gmail.com"))
                    break

            # --- 5 & 6. Text / Number Inputs & Textareas (Unified Job-Aware Answering) ---
            text_and_area_inputs = modal.query_selector_all(
                "input[type='text']:not([readonly]), input[type='number']:not([readonly]), textarea:not([readonly])"
            )
            for inp in text_and_area_inputs:
                try:
                    if not inp.is_visible():
                        continue

                    tag = inp.evaluate("el => el.tagName.toLowerCase()")
                    is_textarea = (tag == "textarea")
                    inp_type = (inp.get_attribute("type") or "").lower()
                    is_num = (inp_type == "number") or ("number" in (inp.get_attribute("inputmode") or ""))

                    q_text = self._extract_question_for_element(page, inp)
                    q_lower = q_text.lower()
                    val = inp.input_value() or ""

                    # Check phone FIRST even if partially pre-filled with '+91'
                    is_phone = any(w in q_lower for w in ["phone", "mobile", "contact number", "cell", "telephone", "whatsapp"])
                    if is_phone:
                        val_digits = re.sub(r'\D', '', val)
                        if digits_target not in val_digits or len(val_digits) < 10:
                            inp.fill("")
                            inp.fill(phone_val)
                            print(f"  📞 Filled complete phone number: {phone_val}")
                        continue

                    # Detect if field already has an error OR obviously wrong value (e.g. long text in a CTC field)
                    is_invalid = (inp.get_attribute("aria-invalid") or "").lower() == "true"
                    is_short_factual = any(w in q_lower for w in ["ctc", "salary", "notice", "years of", "cgpa", "gpa"]) and not QuestionAnswerer.is_open_ended_question(q_lower, is_textarea=is_textarea)
                    has_wrong_long_val = is_short_factual and len(val.strip()) > 35

                    if val.strip() and not is_invalid and not has_wrong_long_val:
                        continue  # Already properly filled

                    ans = QuestionAnswerer.answer_text_or_textarea(
                        q_text,
                        user_data,
                        job_context=job_context,
                        is_num=is_num,
                        is_textarea=is_textarea,
                    )
                    inp.fill("")
                    inp.fill(ans)
                    if is_textarea or QuestionAnswerer.is_open_ended_question(q_lower, is_textarea=is_textarea):
                        short_q = q_text.split("|")[0].strip()[:45]
                        short_a = ans.replace("\n", " ")[:60]
                        print(f"  💬 Answered '{short_q}': '{short_a}'")
                except Exception:
                    pass

            # --- 7. Radio Buttons (Label-click + Context-Aware Answering for ALL radio groups) ---
            self._fill_radio_groups(page, modal, job_context=job_context)

            # --- 8. Checkboxes (Terms, Policies, Consents, Required) ---
            checkboxes = modal.query_selector_all("input[type='checkbox']")
            for chk in checkboxes:
                try:
                    if not chk.is_checked():
                        c_text = self._extract_question_for_element(page, chk).lower()
                        is_req = (chk.get_attribute("required") is not None) or ((chk.get_attribute("aria-required") or "").lower() == "true") or ("*" in c_text)
                        if is_req or any(w in c_text for w in [
                            "agree", "consent", "terms", "policy", "acknowledge", "certify",
                            "confirm", "understand", "certifies", "i have", "i authorize",
                            "declare", "privacy", "sms", "follow"
                        ]):
                            # Avoid unchecking/checking marketing follow unless consent/required; check consent & required ones!
                            if "follow" in c_text and not any(w in c_text for w in ["consent", "agree", "privacy", "terms", "declare", "*"]):
                                continue
                            self._select_choice_input(page, chk)
                except Exception:
                    pass

            # --- 9. Dropdowns & Custom Comboboxes (India-First & Experience) ---
            dropdowns = page.query_selector_all("select")
            for dropdown in dropdowns:
                try:
                    if not dropdown.is_visible():
                        continue
                    options = dropdown.query_selector_all("option")

                    # Step A: Check if India or +91 is an option in this dropdown
                    selected = False
                    for opt in options:
                        t = opt.inner_text().lower()
                        val = opt.get_attribute("value") or ""
                        if "india" in t or "+91" in t or val.lower() == "in" or val.lower() == "+91":
                            dropdown.select_option(value=val)
                            selected = True
                            break

                    if selected:
                        continue

                    # Step B: If this dropdown asks about Experience, select 6 months / 0-1 years option
                    d_id = dropdown.get_attribute("id") or ""
                    d_name = dropdown.get_attribute("name") or ""
                    d_aria = (dropdown.get_attribute("aria-label") or "").lower()
                    d_label = page.query_selector(f"label[for='{d_id}']")
                    d_lbl_text = (d_label.inner_text() if d_label else "").lower()
                    d_ctx = f"{d_id} {d_name} {d_aria} {d_lbl_text}"

                    if any(w in d_ctx for w in ["experience", "exp", "tenure", "total"]):
                        for opt in options:
                            t = opt.inner_text().lower()
                            val = opt.get_attribute("value") or ""
                            if any(k in t for k in ["6 month", "0-1", "0 - 1", "0 to 1", "less than 1", "< 1", "<1", "fresher", "entry", "1 year"]):
                                dropdown.select_option(value=val)
                                selected = True
                                break

                    if selected:
                        continue

                    # Step C: If this dropdown asks about Salary / Compensation
                    if any(w in d_ctx for w in ["salary", "ctc", "compensation", "remuneration", "package"]):
                        is_current = any(w in d_ctx for w in ["current", "present", "existing", "drawn"])
                        if is_current:
                            for opt in options:
                                t = opt.inner_text().lower()
                                val = opt.get_attribute("value") or ""
                                if any(k in t for k in ["0-", "0 -", "< 3", "<3", "less than 3", "fresher", "0 lpa", "0 lac", "0"]):
                                    dropdown.select_option(value=val)
                                    selected = True
                                    break
                        else:
                            for opt in options:
                                t = opt.inner_text().lower()
                                val = opt.get_attribute("value") or ""
                                if any(k in t for k in ["12", "10-15", "10 - 15", "10-12", "12-15", "12 lpa", "1200000"]):
                                    dropdown.select_option(value=val)
                                    selected = True
                                    break

                    if selected:
                        continue

                    # Step D: If this dropdown asks about Education / Degree
                    if any(w in d_ctx for w in ["degree", "education", "qualification", "highest"]):
                        for opt in options:
                            t = opt.inner_text().lower()
                            val = opt.get_attribute("value") or ""
                            if any(k in t for k in ["bachelor", "undergraduate", "b.e", "b.tech", "engineering", "graduate"]):
                                dropdown.select_option(value=val)
                                selected = True
                                break

                    if selected:
                        continue

                    # Step E: If this dropdown asks about Graduation / End Year
                    if any(w in d_ctx for w in ["graduation", "completion", "end year", "to year"]):
                        for opt in options:
                            t = opt.inner_text().lower()
                            val = opt.get_attribute("value") or ""
                            if "2026" in t or "2026" in val:
                                dropdown.select_option(value=val)
                                selected = True
                                break

                    if selected:
                        continue

                    # Step F: Otherwise pick first valid non-placeholder option
                    for opt in options:
                        val = opt.get_attribute("value") or ""
                        text = opt.inner_text().lower()
                        if val.strip() and "select" not in text and "choose" not in text:
                            dropdown.select_option(value=val)
                            break
                except:
                    pass

            # Custom Artdeco comboboxes (Search India first, or Experience/Salary/Education options)
            comboboxes = page.query_selector_all("div[role='combobox'], input[role='combobox']")
            for combo in comboboxes:
                try:
                    if not combo.is_visible():
                        continue
                    val = combo.input_value() if hasattr(combo, 'input_value') else ""
                    if val.strip():
                        continue

                    c_aria = (combo.get_attribute("aria-label") or "").lower()
                    c_ph = (combo.get_attribute("placeholder") or "").lower()
                    c_ctx = f"{c_aria} {c_ph}"

                    # If it's a Country or Location combobox
                    if any(w in c_ctx for w in ["country", "nation", "citizenship"]):
                        combo.click()
                        time.sleep(0.3)
                        if hasattr(combo, 'fill'):
                            combo.fill("India")
                            time.sleep(0.4)
                        in_opt = page.query_selector("div[role='option']:has-text('India'), li[role='option']:has-text('India')")
                        if in_opt:
                            in_opt.click()
                            continue

                    # If it's an Experience combobox
                    if any(w in c_ctx for w in ["experience", "exp", "tenure"]):
                        combo.click()
                        time.sleep(0.3)
                        exp_opt = page.query_selector("div[role='option']:has-text('6 month'), li[role='option']:has-text('6 month'), div[role='option']:has-text('0-1'), li[role='option']:has-text('0-1'), div[role='option']:has-text('1 year'), li[role='option']:has-text('1 year')")
                        if exp_opt:
                            exp_opt.click()
                            continue

                    # If it's a Salary / Compensation combobox
                    if any(w in c_ctx for w in ["salary", "ctc", "compensation", "remuneration", "package"]):
                        is_current = any(w in c_ctx for w in ["current", "present", "existing", "drawn"])
                        combo.click()
                        time.sleep(0.3)
                        if is_current:
                            sal_opt = page.query_selector("div[role='option']:has-text('0'), li[role='option']:has-text('0'), div[role='option']:has-text('Fresher'), li[role='option']:has-text('Fresher')")
                        else:
                            sal_opt = page.query_selector("div[role='option']:has-text('12'), li[role='option']:has-text('12'), div[role='option']:has-text('10-15'), li[role='option']:has-text('10-15')")
                        if sal_opt:
                            sal_opt.click()
                            continue

                    # If it's a University / School combobox
                    if any(w in c_ctx for w in ["university", "school", "college", "institution"]):
                        combo.click()
                        time.sleep(0.3)
                        if hasattr(combo, 'fill'):
                            combo.fill(user_data.get("university", "Chitkara University"))
                            time.sleep(0.4)
                        uni_opt = page.query_selector("div[role='option']:has-text('Chitkara'), li[role='option']:has-text('Chitkara')")
                        if uni_opt:
                            uni_opt.click()
                            continue

                    # If it's a Degree combobox
                    if any(w in c_ctx for w in ["degree", "qualification"]):
                        combo.click()
                        time.sleep(0.3)
                        if hasattr(combo, 'fill'):
                            combo.fill(user_data.get("degree", "Bachelor of Engineering"))
                            time.sleep(0.4)
                        deg_opt = page.query_selector("div[role='option']:has-text('Bachelor'), li[role='option']:has-text('Bachelor')")
                        if deg_opt:
                            deg_opt.click()
                            continue

                    # If it's a Field of Study combobox
                    if any(w in c_ctx for w in ["field of study", "major", "stream"]):
                        combo.click()
                        time.sleep(0.3)
                        if hasattr(combo, 'fill'):
                            combo.fill(user_data.get("field_of_study", "Computer Science"))
                            time.sleep(0.4)
                        fos_opt = page.query_selector("div[role='option']:has-text('Computer Science'), li[role='option']:has-text('Computer Science')")
                        if fos_opt:
                            fos_opt.click()
                            continue

                    # If it's a Company / Employer combobox
                    if any(w in c_ctx for w in ["company", "employer"]):
                        combo.click()
                        time.sleep(0.3)
                        if hasattr(combo, 'fill'):
                            combo.fill(user_data.get("current_company", "Quikry"))
                            time.sleep(0.4)
                        comp_opt = page.query_selector("div[role='option']:has-text('Quikry'), li[role='option']:has-text('Quikry')")
                        if comp_opt:
                            comp_opt.click()
                            continue

                    combo.click()
                    time.sleep(0.4)
                    first_opt = page.query_selector("div[role='option'], li[role='option']")
                    if first_opt and first_opt.is_visible():
                        first_opt.click()
                except:
                    pass

            # --- 10. Resume Selection or File Upload ---
            target_resume_name = os.path.basename(resume_path).lower() if resume_path else ""
            is_webd = "web" in target_resume_name
            is_ds = not is_webd

            resume_selected = False
            resume_cards = page.query_selector_all("div.jobs-document-upload__title, [data-test-document-card]")
            if resume_cards:
                # 1. Look for the card specifically matching the target resume
                for card in resume_cards:
                    try:
                        card_text = card.inner_text().lower()
                        title_attr = (card.get_attribute("title") or "").lower()
                        full_info = f"{card_text} {title_attr}"

                        match_target = False
                        if is_webd and "web" in full_info:
                            match_target = True
                        elif is_ds and any(k in full_info for k in ["data", "pratham", "final", "dated"]):
                            match_target = True

                        if match_target:
                            radio = card.query_selector("input[type='radio']")
                            if radio:
                                try:
                                    radio.check(force=True)
                                except:
                                    try:
                                        card.click(force=True)
                                    except:
                                        pass
                                resume_selected = True
                                break
                    except:
                        pass

                # 2. Fallback: select first resume if no specific card matched
                if not resume_selected:
                    for card in resume_cards:
                        try:
                            radio = card.query_selector("input[type='radio']")
                            if radio and not radio.is_checked():
                                radio.check()
                                resume_selected = True
                                break
                        except:
                            pass

            # If file input is present and needs file upload
            file_inputs = page.query_selector_all("input[type='file']")
            for file_input in file_inputs:
                try:
                    if resume_path and os.path.exists(resume_path):
                        file_input.set_input_files(resume_path)
                        time.sleep(1)
                except:
                    pass

        except Exception as e:
            print(f"  ⚠️ Field fill error: {e}")

    def stop_session(self):
        if not self.owns_session:
            return
        try:
            if self.browser_context:
                self.browser_context.close()
        except:
            pass
        try:
            if self.playwright:
                self.playwright.stop()
        except:
            pass
