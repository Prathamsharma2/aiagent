from playwright.sync_api import sync_playwright
from playwright_stealth import Stealth
import time
import os
import re
import json
import urllib.parse
from cover_letter import CoverLetterGenerator
from resume_router import ResumeRouter
from free_guard import FreeGuard
from question_answerer import QuestionAnswerer
from linkedin_premium import LinkedInPremiumTools
from external_ats_applier import ExternalATSApplier
from ai_brain import LocalAIBrain, ApplicationTracker
from job_intelligence import explain_decision, recommend_resume, score_job_match
from storage import JobDatabase, clean_chrome_profile_state

class JobApplier:
    def __init__(self, use_tor=False, cover_letter_gen=None, resume_router=None, lock_resume=False, allow_external=False):
        self.use_tor = use_tor
        self.playwright = None
        self.browser_context = None
        self.page = None
        self.owns_session = True
        self.lock_resume = lock_resume
        self.allow_external = allow_external
        self.easy_apply_limit_reached = False
        self.security_triggered = False
        self.consecutive_ea_no_modal = 0
        self.cl_gen = cover_letter_gen or CoverLetterGenerator()
        self.resume_router = None if lock_resume else (resume_router or ResumeRouter())

        script_dir = os.path.dirname(os.path.abspath(__file__))
        self.data_dir = os.path.join(script_dir, "data")
        os.makedirs(self.data_dir, exist_ok=True)
        os.makedirs(os.path.join(self.data_dir, "failures"), exist_ok=True)
        self.db = JobDatabase(data_dir=self.data_dir)
        self.easy_apply_limit_reached = self.db.is_easy_apply_limit_active_today()
        if self.easy_apply_limit_reached:
            print("\n⚠️ [SAVED LIMIT] LinkedIn Easy Apply daily limit was already reached earlier today — starting directly with Non-Easy Apply (External ATS) jobs!")
        self.premium = LinkedInPremiumTools(data_dir=self.data_dir)
        self.tracker = ApplicationTracker(data_dir=self.data_dir)
        self.applied_file = os.path.join(self.data_dir, "applied_job_ids.json")
        self.applied_ids = self._load_applied_ids() | self.db.get_applied_ids()
        self.session_skipped_ids = set(self.db.get_permanent_manual_ids())

    def _check_security_kill_switch(self, page=None) -> bool:
        """Halt immediately if LinkedIn displays a security verification, CAPTCHA, or restriction warning."""
        target = page or self.page
        if not target:
            return False
        try:
            url_low = (target.url or "").lower()
            if any(k in url_low for k in ("/checkpoint/", "/challenge/", "security-verification")):
                self.security_triggered = True
                print("\n🛑 [SECURITY KILL SWITCH] LinkedIn security/checkpoint page detected! Halting session safely to protect your account.")
                return True
            body_low = (target.locator("body").inner_text(timeout=800) or "").lower()[:1500]
            danger_cues = (
                "unusual activity", "account has been restricted", "temporarily restricted",
                "let's do a quick security check", "security verification", "verify you are human",
                "complete this puzzle",
            )
            if any(cue in body_low for cue in danger_cues):
                self.security_triggered = True
                print("\n🛑 [SECURITY KILL SWITCH] Anti-bot / restriction notice detected! Halting session immediately without bypassing.")
                return True
        except Exception:
            pass
        return False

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
        if self.db.ensure_daily_rollover():
            self.easy_apply_limit_reached = False
        self.ensure_login()

    def start_session(self, headless=False):
        """Starts a persistent browser session cleanly (no 'Restore pages?' crash bubble or stale tabs)."""
        if self.browser_context:
            return

        if not self.playwright:
            self.playwright = sync_playwright().start()
        self.owns_session = True

        session_dir = os.path.join(self.data_dir, "browser_session")
        clean_chrome_profile_state(session_dir)

        browser_args = [
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-session-crashed-bubble",
            "--hide-crash-restore-bubble",
            "--disable-infobars",
            "--disable-dev-shm-usage",
            "--window-size=1280,850",
        ]
        if self.use_tor:
            browser_args.append("--proxy-server=socks5://127.0.0.1:9050")

        self.browser_context = self.playwright.chromium.launch_persistent_context(
            user_data_dir=session_dir,
            headless=headless,
            channel="chrome",
            args=browser_args,
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        # Open a clean fresh tab and close stale restored tabs (prevents macOS about:blank startup hangs)
        old_pages = list(self.browser_context.pages)
        self.page = self.browser_context.new_page()
        for stale_p in old_pages:
            try:
                if stale_p != self.page and not stale_p.is_closed():
                    stale_p.close()
            except Exception:
                pass
        try:
            Stealth().apply_stealth_sync(self.page)
        except Exception:
            pass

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
            is_modal = False
            try:
                for ml in self.page.locator("div[role='dialog'], dialog, .artdeco-modal, .jobs-easy-apply-modal").all()[:8]:
                    if ml.is_visible(timeout=120):
                        is_modal = True
                        break
            except Exception:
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
                "div[role='dialog'] button:has-text('Got it')",
                "dialog button:has-text('Got it')",
                "button:has-text('Got it')",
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
                "div[role='dialog'] button:has-text('Got it')",
                "dialog button:has-text('Got it')",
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
        """Returns the visible LinkedIn Easy Apply dialog element (never tripped by hidden index-0 dialogs)."""
        easy_cues = ("apply to", "contact info", "email address", "mobile phone", "resume", "submit application", "review", "next", "additional questions")
        skip_cues = ("messaging", "focused", "all filters", "show results", "set alert")
        for sel in [".jobs-easy-apply-modal", ".jobs-easy-apply-content", "[data-test-modal]", ".artdeco-modal", "div[role='dialog']", "dialog"]:
            try:
                for el in page.query_selector_all(sel):
                    try:
                        if not el.is_visible():
                            continue
                        txt_low = (el.inner_text() or "").lower()[:600]
                        if any(sk in txt_low for sk in skip_cues) and "apply to" not in txt_low:
                            continue
                        if any(ec in txt_low for ec in easy_cues):
                            return el
                    except Exception:
                        pass
            except Exception:
                pass
        return page

    def _find_easy_apply_scope(self):
        """Locate the Page or Frame holding the active visible Easy Apply modal (supports Shadow/multi-dialog/iframes)."""
        scopes = [self.page]
        try:
            for fr in self.page.frames:
                if fr != self.page.main_frame:
                    fu = (fr.url or "").lower()
                    if not any(b in fu for b in ("recaptcha", "hcaptcha", "doubleclick", "googletagmanager", "about:blank")):
                        scopes.append(fr)
        except Exception:
            pass

        dialog_sels = [
            ".jobs-easy-apply-modal",
            ".jobs-easy-apply-content",
            "[data-test-modal]",
            ".artdeco-modal",
            "[role='dialog']",
            "dialog",
            "div.jobs-apply-form",
        ]
        easy_cues = ("apply to", "contact info", "email address", "mobile phone", "resume", "submit application", "submit", "review", "next", "continue", "additional")
        skip_cues = ("messaging", "all filters", "filter")

        for sc in scopes:
            for sel in dialog_sels:
                try:
                    for el in sc.locator(sel).all()[:10]:
                        if not el.is_visible(timeout=120):
                            continue
                        txt_low = (el.inner_text(timeout=150) or "").lower()[:600]
                        if any(sk in txt_low for sk in skip_cues) and "apply to" not in txt_low:
                            continue
                        if any(ec in txt_low for ec in easy_cues) or el.locator("input, select, textarea, button:has-text('Next'), button:has-text('Submit')").count() > 0:
                            return sc
                except Exception:
                    pass
            # Non-main iframe with Easy Apply content rendered directly at root (no outer [role=dialog])
            if sc != self.page:
                try:
                    body_low = (sc.locator("body").inner_text(timeout=150) or "").lower()[:600]
                    if any(ec in body_low for ec in ("apply to", "contact info", "submit application", "upload resume", "1/")) and (
                        sc.locator("button:has-text('Next'), button:has-text('Submit'), button:has-text('Review'), button:has-text('Continue')").count() > 0
                    ):
                        return sc
                except Exception:
                    pass
        return None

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
                        self._select_smart_dropdown_option(page, inp, job_context=job_context)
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
                        err_txt = (err.inner_text() or "").lower()
                        is_num = (t == "number") or ("number" in (inp.get_attribute("inputmode") or "")) or ("valid number" in err_txt)
                        ml_a = inp.get_attribute("maxlength")
                        max_c = int(ml_a) if (ml_a and ml_a.isdigit()) else 0
                        if not max_c:
                            m_err_c = re.search(r'\b\d+\s*/\s*(\d+)\b', err_txt)
                            if m_err_c:
                                max_c = int(m_err_c.group(1))
                        ans = QuestionAnswerer.answer_text_or_textarea(
                            q_text, user_data, job_context=job_context,
                            is_num=is_num, is_textarea=(tag == "textarea"), max_chars=max_c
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

            # 5. Unselected select dropdowns (Context-aware selection)
            for sel in modal.query_selector_all("select"):
                try:
                    val = sel.input_value()
                    if not val or val == "Select an option" or val == "":
                        self._select_smart_dropdown_option(page, sel, job_context=job_context)
                except Exception:
                    pass

        except Exception as e:
            print(f"  ⚠️ Error recovery attempt: {e}")

    def _check_easy_apply_daily_limit(self) -> bool:
        """
        Detects if LinkedIn is showing a daily Easy Apply submission limit banner, toast, or modal
        (including modern SDUI details pane & curly apostrophes).
        Sets self.easy_apply_limit_reached = True so the orchestrator immediately switches
        to Non-Easy Apply (External ATS) jobs.
        """
        if self.easy_apply_limit_reached:
            return True
        limit_phrases = (
            "you reached today's easy apply limit",
            "we limit easy apply submissions",
            "save this job and continue applying tomorrow",
            "continue applying tomorrow",
            "great effort applying today",
            "today's easy apply limit",
            "easy apply limit",
            "easy apply application limit",
            "daily application limit",
            "daily submission limit",
            "application limit for today",
            "today's easy apply",
            "reached your daily",
            "reached the daily",
            "you've reached the daily",
            "you have reached the daily",
            "daily limit for easy apply",
            "you've reached the easy apply",
            "you have reached the easy apply",
            "maximum number of easy apply",
            "limit daily submissions",
            "we limit daily",
            "prevent spam, we limit",
            "apply again tomorrow",
            "try again tomorrow",
            "come back tomorrow",
            "save this job and apply tomorrow",
            "saved for tomorrow",
        )
        scopes = [self.page]
        try:
            for fr in self.page.frames:
                if fr != self.page.main_frame:
                    scopes.append(fr)
        except Exception:
            pass

        try:
            for sc in scopes:
                for sel in [
                    "[role='dialog']",
                    "dialog",
                    "div[role='alert']",
                    "[role='status']",
                    "[data-test-toast]",
                    ".artdeco-toast-item__message",
                    ".artdeco-modal",
                    ".artdeco-toast-item",
                    ".artdeco-inline-feedback",
                    ".jobs-details__top-card",
                    ".jobs-s-apply",
                ]:
                    for el in sc.locator(sel).all():
                        try:
                            if el.is_visible(timeout=100):
                                txt = (el.inner_text() or "").replace("\u2019", "'").replace("\u2018", "'").lower()[:3000]
                                hit_p = next((p for p in limit_phrases if p in txt), None)
                                if hit_p:
                                    self.easy_apply_limit_reached = True
                                    self.db.mark_easy_apply_limit_today()
                                    print(f"\n⚠️ [DAILY LIMIT DETECTED] Matched '{hit_p}' inside {sel}! Switching to Normal LinkedIn jobs...")
                                    return True
                        except Exception:
                            pass

            # Deep recursive Shadow DOM check for unmistakable daily limit modals/banners
            strong_phrases = [
                "you reached today's easy apply limit",
                "we limit easy apply submissions",
                "save this job and continue applying tomorrow",
                "you've reached the easy apply",
                "you have reached the easy apply",
                "easy apply application limit",
                "limit daily submissions",
            ]
            hit_shadow = self.page.evaluate("""(phrases) => {
                const scan = (root) => {
                    if (!root) return "";
                    const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT);
                    let node = root;
                    while (node) {
                        if (node.shadowRoot) {
                            const sTxt = (node.shadowRoot.textContent || "").replace(/[\u2018\u2019]/g, "'").toLowerCase();
                            for (const p of phrases) {
                                if (sTxt.includes(p)) return p;
                            }
                            const nested = scan(node.shadowRoot);
                            if (nested) return nested;
                        }
                        node = walker.nextNode();
                    }
                    return "";
                };
                const rootTxt = (document.body ? document.body.innerText : "").replace(/[\u2018\u2019]/g, "'").toLowerCase();
                for (const p of phrases) {
                    if (rootTxt.includes(p)) return p;
                }
                return scan(document.body);
            }""", strong_phrases)
            if hit_shadow:
                self.easy_apply_limit_reached = True
                self.db.mark_easy_apply_limit_today()
                print(f"\n⚠️ [DAILY LIMIT DETECTED] Matched '{hit_shadow}' (page/shadow DOM)! Switching to Normal LinkedIn jobs...")
                return True
        except Exception:
            pass
        return False

    def _fill_and_submit_modal(self, resume_path, user_data, job_context=None):
        """
        Fills through the multi-step form and clicks submit.
        Supports multi-dialog & iframe SDUI modals, with anti-freeze guard.
        """
        active_scope = None
        for _ in range(12):
            if self._check_easy_apply_daily_limit():
                self._dismiss_modal()
                return False
            active_scope = self._find_easy_apply_scope()
            if active_scope is not None:
                break
            time.sleep(0.4)

        if active_scope is None:
            self._check_easy_apply_daily_limit()
            self.consecutive_ea_no_modal += 1
            try:
                fail_jid = (job_context or {}).get("job_id") or "no_modal"
                self.page.screenshot(path=os.path.join(self.data_dir, "failures", f"{fail_jid}_no_modal.png"))
            except Exception:
                pass
            print(f"  ℹ️ Easy Apply modal did not open on this card (missed={self.consecutive_ea_no_modal}). Continuing Easy Apply search...")
            return False
        self.consecutive_ea_no_modal = 0

        previous_dialog_text = ""
        stuck_step_count = 0

        for step in range(15):
            self._close_messaging_overlays()
            time.sleep(0.5)

            # Check for LinkedIn daily Easy Apply limit notice
            if self._check_easy_apply_daily_limit():
                self._dismiss_modal()
                return False

            # Free Guard: Guarantee 100% free application
            is_paid, reason = FreeGuard.check_page_for_paid(self.page)
            if is_paid:
                print(f"⚠️ [FREE GUARD ACTIVE]: {reason} -> Aborting application and leaving modal!")
                self._dismiss_modal()
                return False

            # Re-verify active Easy Apply modal/iframe is still open
            cur_scope = self._find_easy_apply_scope()
            if cur_scope is not None:
                active_scope = cur_scope
            else:
                if self._click_if_visible(["button:has-text('Done')", "button[aria-label*='Done']"], scope=active_scope):
                    return True
                break

            # Extract current step text for anti-freeze check
            current_text = ""
            try:
                modal_box = self._get_active_modal(active_scope)
                current_text = (modal_box.inner_text() if hasattr(modal_box, "inner_text") else active_scope.locator("body").inner_text())[:400]
            except Exception:
                pass
            if not current_text:
                try:
                    current_text = active_scope.locator("body").inner_text()[:400]
                except Exception:
                    pass

            # Anti-freeze check: did the step advance after clicking Next?
            if current_text and current_text == previous_dialog_text:
                stuck_step_count += 1
                print(f"  ⚠️ Step did not advance (stuck check {stuck_step_count}/6)... applying self-healing...")
                self._smart_handle_validation_errors(active_scope, user_data, job_context=job_context)
                if stuck_step_count >= 6:
                    try:
                        fail_jid = (job_context or {}).get("job_id") or "last_stuck_form"
                        fail_path = os.path.join(self.data_dir, "failures", f"{fail_jid}.png")
                        self.page.screenshot(path=fail_path)
                    except:
                        pass
                    print("  🧠 Smart Decision: Form requires complex manual input. Discarding cleanly to keep hunt moving!")
                    return False
            else:
                stuck_step_count = 0
                previous_dialog_text = current_text

            # Fill all fields on current step
            self._fill_all_fields(active_scope, user_data, resume_path, job_context=job_context)
            time.sleep(0.8)

            # 1. Submit application (final step)
            if self._click_if_visible([
                "[role='dialog'] button[aria-label='Submit application']",
                "[role='dialog'] button:has-text('Submit application')",
                "dialog button:has-text('Submit application')",
                "[role='dialog'] button[aria-label*='Submit' i]",
                "[role='dialog'] button:has-text('Submit')",
                "dialog button:has-text('Submit')",
                "button[aria-label='Submit application']",
                "button:has-text('Submit application')",
                "button[aria-label*='Submit']",
                "button:has-text('Submit')",
            ], timeout=1500, scope=active_scope):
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
                "[role='dialog'] button[aria-label='Review your application']",
                "[role='dialog'] button:has-text('Review')",
                "dialog button:has-text('Review')",
                "button[aria-label='Review your application']",
                "button:has-text('Review')",
                "button[aria-label*='Review']",
            ], timeout=1000, scope=active_scope):
                time.sleep(1)
                continue

            # 3. Next step
            elif self._click_if_visible([
                "[role='dialog'] button[aria-label='Continue to next step']",
                "[role='dialog'] button:has-text('Next')",
                "[role='dialog'] button:has-text('Continue')",
                "dialog button:has-text('Next')",
                "dialog button:has-text('Continue')",
                ".artdeco-modal button:has-text('Next')",
                "button[aria-label='Continue to next step']",
                ".jobs-easy-apply-footer button.artdeco-button--primary",
                "button:has-text('Next')",
                "button[aria-label*='Next']",
                "button[aria-label*='Continue']",
            ], timeout=1000, scope=active_scope):
                time.sleep(1)
                continue

            # 4. Check for 'Done'
            elif self._click_if_visible([
                "[role='dialog'] button:has-text('Done')",
                "button:has-text('Done')",
                "button[aria-label*='Done']"
            ], timeout=600, scope=active_scope):
                print("  📊 Status: APPLIED ✅ - Application completed ('Done' clicked)!")
                time.sleep(1)
                self._ensure_all_modals_closed()
                return True

            # 5. Fallback: try clicking any primary button inside active dialog
            elif self._click_if_visible([
                "[role='dialog'] button.artdeco-button--primary",
                "[role='dialog'] button[type='submit']",
                "button.artdeco-button--primary",
                "button[type='submit']"
            ], timeout=800, scope=active_scope):
                time.sleep(1)
                continue

            else:
                # If no button found, attempt error recovery once
                self._smart_handle_validation_errors(active_scope, user_data, job_context=job_context)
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

    def _navigate_resilient(self, target_url: str) -> bool:
        """
        Navigates to target_url safely. If the current tab hangs on 'about:blank' or times out,
        replaces it with a fresh tab and retries with commit -> domcontentloaded fallback.
        """
        for attempt in range(2):
            try:
                if self.page is None or self.page.is_closed():
                    self.page = self.browser_context.new_page()
                    try:
                        Stealth().apply_stealth_sync(self.page)
                    except Exception:
                        pass
                wait_mode = "domcontentloaded" if attempt == 0 else "commit"
                self.page.goto(target_url, timeout=25000, wait_until=wait_mode)
                if attempt > 0:
                    try:
                        self.page.wait_for_load_state("domcontentloaded", timeout=15000)
                    except Exception:
                        pass
                time.sleep(3)
                cur_u = (self.page.url or "").lower()
                if not cur_u or cur_u == "about:blank":
                    raise TimeoutError("Tab remained on about:blank after navigation")
                if any(k in cur_u for k in ("/login", "/uas/login", "/authwall")):
                    print("🔐 Session expired on new run/day — verifying LinkedIn login...")
                    self.ensure_login()
                    self.page.goto(target_url, timeout=25000, wait_until="domcontentloaded")
                    time.sleep(3)
                return True
            except Exception as e:
                print(f"⚠️ Navigation attempt {attempt + 1} stalled ({e}); recovering with fresh tab...")
                try:
                    old_page = self.page
                    fresh = self.browser_context.new_page()
                    try:
                        Stealth().apply_stealth_sync(fresh)
                    except Exception:
                        pass
                    self.page = fresh
                    if old_page and old_page != fresh and not old_page.is_closed():
                        old_page.close()
                except Exception as rec_err:
                    print(f"📊 Status: FAILED (Navigation Error: {rec_err})")
                    return False
        print("📊 Status: FAILED (Navigation Error: Tab failed to load after recovery)")
        return False

    def apply_all_on_search_page(self, search_url, resume_path, user_data=None, max_apply_per_page=15, mode="both"):
        """
        Navigates to search results and iterates through all discovered job cards.
        mode: 'both' | 'easy_only' | 'external_only'
        No unnecessary reloads during iteration.
        Returns the number of successfully submitted applications.
        """
        if self.db.ensure_daily_rollover():
            self.easy_apply_limit_reached = False
        if not self.browser_context:
            self.start_session()
        try:
            self.page.bring_to_front()
        except Exception:
            pass

        print(f"🚀 Navigating to: {search_url}")
        if not self._navigate_resilient(search_url):
            return 0

        # Ensure any leftover overlays or messaging windows are closed
        self._ensure_all_modals_closed()

        # Scroll left-hand job list so lazy-rendered cards (up to 25 per page) appear in DOM
        try:
            for _ in range(3):
                self.page.evaluate("""() => {
                    const list = document.querySelector('.jobs-search-results-list, .scaffold-layout__list, [class*="jobs-search-results"]');
                    if (list) list.scrollTop += 900;
                    else window.scrollBy(0, 800);
                }""")
                time.sleep(0.6)
            self.page.evaluate("""() => {
                const list = document.querySelector('.jobs-search-results-list, .scaffold-layout__list, [class*="jobs-search-results"]');
                if (list) list.scrollTop = 0;
                else window.scrollTo(0, 0);
            }""")
            time.sleep(0.5)
        except Exception:
            pass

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
                        "link": c,
                        "is_easy_card": ("easy apply" in full_text.lower()),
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
            if self.page.is_closed():
                print("ℹ️ Browser tab was closed. Stopping current search page.")
                break
            if self._check_security_kill_switch(self.page):
                break
            if mode == "easy_only" and self.easy_apply_limit_reached:
                print("⚠️ Daily Easy Apply limit reached — stopping Easy Apply scan cleanly to switch to External Apply.")
                break
            if applied_count >= max_apply_per_page:
                print(f"🎯 Target of {max_apply_per_page} applications reached on this page.")
                break

            title = LinkedInPremiumTools.clean_job_title(entry.get("title", "Job Role"))
            jid = entry.get("jid", "unknown")
            link = entry.get("link")
            eff_mode = "external_only" if (mode == "both" and self.easy_apply_limit_reached) else mode
            if eff_mode == "external_only" and entry.get("is_easy_card"):
                print(f"  ⏭️ Job #{idx+1}: '{title}' is Easy Apply — skipping in External ATS mode.")
                continue

            try:
                # 1. Quick pre-check before clicking: Already applied, handled, or irrelevant title?
                if jid != "unknown" and (jid in self.applied_ids or str(jid) in self.session_skipped_ids):
                    print(f"  ⏭️ Job #{idx+1}: '{title}' (ID: {jid}) already applied/handled. Skipping...")
                    continue

                rel_ok, rel_reason = LinkedInPremiumTools.is_relevant_job(title)
                if not rel_ok:
                    print(f"  🎯 [Premium Filter] Skipping '{title}': {rel_reason}")
                    if jid != "unknown":
                        self.session_skipped_ids.add(str(jid))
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
                        card_loc = self.page.locator(f"[componentkey*='{jid}']").first if jid != "unknown" else self.page.locator(".jobs-search-results-list").get_by_text(title).first
                        if not card_loc.is_visible(timeout=800):
                            card_loc = self.page.locator(".jobs-search-results-list").get_by_text(title).first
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

                # 5. Check if already marked 'Applied' inside the right-hand job details pane
                applied_btn = self.page.locator(
                    '.jobs-details__top-card button:has-text("Applied"), '
                    '.jobs-details__top-card a:has-text("Applied"), '
                    '.jobs-s-apply button:has-text("Applied"), '
                    '.scaffold-layout__detail button:has-text("Applied"), '
                    '.scaffold-layout__detail a:has-text("Applied")'
                ).first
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

                eff_mode = "external_only" if (mode == "both" and self.easy_apply_limit_reached) else mode

                # Check right pane banner for daily Easy Apply limit before clicking
                if self._check_easy_apply_daily_limit():
                    if eff_mode == "easy_only":
                        break
                    eff_mode = "external_only"

                # 6. Locate Easy Apply button or anchor in the details pane (skip in external_only mode)
                ea_btn = None
                if eff_mode != "external_only":
                    for _ in range(8):
                        for sel in [
                            "[aria-label*='Easy Apply to' i]",
                            "[data-view-name*='apply' i] a:has-text('Easy Apply')",
                            "[data-view-name*='apply' i] button:has-text('Easy Apply')",
                            ".scaffold-layout__detail button:has-text('Easy Apply')",
                            ".scaffold-layout__detail a:has-text('Easy Apply')",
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

                # Check if job card is Easy Apply when running in external_only mode
                # IMPORTANT: Never match top search filter chip (#searchFilter_f_AL / aria-label='Easy Apply filter')!
                if eff_mode == "external_only":
                    has_ea_btn = False
                    for ea_chk_sel in [
                        "[aria-label*='Easy Apply to' i]",
                        ".scaffold-layout__detail button:has-text('Easy Apply')",
                        ".scaffold-layout__detail a:has-text('Easy Apply')",
                        ".jobs-apply-button--top-card button:has-text('Easy Apply')",
                        ".jobs-apply-button--top-card a:has-text('Easy Apply')",
                        ".jobs-s-apply button:has-text('Easy Apply')",
                        ".jobs-s-apply a:has-text('Easy Apply')",
                    ]:
                        try:
                            for el in self.page.locator(ea_chk_sel).all()[:4]:
                                if el.is_visible(timeout=150):
                                    b_id = (el.get_attribute("id") or "").lower()
                                    b_aria = (el.get_attribute("aria-label") or "").lower()
                                    if "searchfilter" in b_id or "filter" in b_aria:
                                        continue
                                    has_ea_btn = True
                                    break
                            if has_ea_btn:
                                break
                        except Exception:
                            pass
                    if has_ea_btn:
                        print(f"  ⏭️ Job #{idx+1}: '{title}' (ID: {jid}) is Easy Apply — skipping in External ATS mode.")
                        continue

                ext_btn = None
                if not ea_btn and (eff_mode == "external_only" or (eff_mode == "both" and self.allow_external)):
                    ext_selectors = [
                        "[data-view-name*='apply' i] a:not([aria-label*='Easy Apply' i])",
                        "[data-view-name*='apply' i] button:not([aria-label*='Easy Apply' i])",
                        ".scaffold-layout__detail a[aria-label*='Apply' i]:not([aria-label*='Easy Apply' i])",
                        ".scaffold-layout__detail button[aria-label*='Apply' i]:not([aria-label*='Easy Apply' i])",
                        ".scaffold-layout__detail a:has-text('Apply'):not(:has-text('Easy Apply')):not(:has-text('Applied'))",
                        ".scaffold-layout__detail button:has-text('Apply'):not(:has-text('Easy Apply')):not(:has-text('Applied')):not(:has-text('Save')):not(:has-text('Alert'))",
                        "a.jobs-apply-button:not([aria-label*='filter' i])",
                        "button.jobs-apply-button:not([aria-label*='filter' i])",
                        "a[data-control-name*='inapply']",
                        ".jobs-apply-button--top-card a",
                        ".jobs-apply-button--top-card button",
                        ".jobs-details__top-card a:has-text('Apply')",
                        ".jobs-details__top-card button:has-text('Apply')",
                        ".jobs-s-apply a:has-text('Apply')",
                        ".jobs-s-apply button:has-text('Apply')",
                        "[componentkey*='apply'] a",
                        "[componentkey*='apply'] button",
                        "main a[href*='/redir/']",
                        "main a[aria-label*='Apply' i]:not([aria-label*='filter' i]):not([aria-label*='Easy Apply' i])",
                        "main button[aria-label*='Apply' i]:not([aria-label*='filter' i]):not([aria-label*='Easy Apply' i])",
                        "main a:has-text('Apply'):not(:has-text('Easy Apply')):not(:has-text('Applied'))",
                        "main button:has-text('Apply'):not(:has-text('Easy Apply')):not(:has-text('Applied')):not(:has-text('Save')):not(:has-text('Alert'))",
                    ]
                    for _ in range(5):
                        for sel in ext_selectors:
                            try:
                                for loc in self.page.locator(sel).all()[:12]:
                                    if loc.is_visible(timeout=150):
                                        b_id = (loc.get_attribute("id") or "").lower()
                                        b_aria = (loc.get_attribute("aria-label") or "").lower()
                                        b_txt = (loc.inner_text() or "").strip().lower()
                                        if any(bad in b_id or bad in b_aria or bad in b_txt for bad in ["searchfilter", "filter", "applied", "easy apply", "job alert", "save"]):
                                            continue
                                        if b_txt == "apply" or b_txt.startswith("apply") or "apply" in b_aria or "/redir/" in (loc.get_attribute("href") or "").lower():
                                            ext_btn = loc
                                            break
                                if ext_btn:
                                    break
                            except Exception:
                                pass
                        if ext_btn:
                            break
                        time.sleep(0.4)

                if not ea_btn and not ext_btn:
                    if self._check_easy_apply_daily_limit() and eff_mode == "easy_only":
                        break
                    print(f"  ⏭️ Job #{idx+1}: '{title}' (ID: {jid}) does not have Easy Apply or External Apply. Skipping...")
                    continue

                # Extract real company name and job description from the page
                company_name, job_desc = self._extract_job_details()
                print(f"  🏢 Company: {company_name}")

                rel_jd_ok, rel_jd_reason = LinkedInPremiumTools.is_relevant_job(title, job_desc)
                if not rel_jd_ok:
                    print(f"  🎯 [Premium Filter] Skipping '{title}': {rel_jd_reason}")
                    self.tracker.log_event(jid, "LinkedIn", company_name, title, status="skipped", match_score=10, decision="SKIP", notes=rel_jd_reason)
                    if jid != "unknown":
                        self.session_skipped_ids.add(str(jid))
                    continue

                match_info = score_job_match(title, company_name, job_desc)
                match_score = match_info.get("score", 50)
                match_decision = match_info.get("decision", "APPLY")
                print(f"  🧠 [AI Intelligence] {explain_decision(match_info)}")
                if match_decision == "SKIP":
                    self.tracker.log_event(
                        jid, "LinkedIn", company_name, title,
                        status="skipped", match_score=match_score, decision="SKIP",
                        reasons=match_info.get("reasons"),
                        matched_skills=match_info.get("matched_skills"),
                        missing_skills=match_info.get("missing_skills"),
                    )
                    if jid != "unknown":
                        self.session_skipped_ids.add(str(jid))
                    continue

                # Extract LinkedIn Premium insights (Top Applicant, Meet the hiring team)
                premium_insights = LinkedInPremiumTools.extract_premium_insights(self.page)
                if premium_insights.get("is_top_applicant"):
                    print("  ⭐ [PREMIUM] Top Applicant match detected!")
                if premium_insights.get("recruiters"):
                    rec_names = ", ".join(r.get("name", "") for r in premium_insights["recruiters"])
                    print(f"  🤝 [PREMIUM] Hiring team found: {rec_names}")

                # Dynamically recommend the best verified resume + highlight projects
                res_rec = recommend_resume(
                    title, job_desc, resume_router=self.resume_router,
                    lock_resume=self.lock_resume, default_resume=resume_path,
                )
                active_resume_path = res_rec.get("resume_path") or resume_path
                rec_track = res_rec.get("track", "Default")
                print(f"  📄 Target Resume: {rec_track} | Focus Projects: {', '.join(res_rec.get('highlighted_projects', []))}")

                # Dynamically generate tailored cover letter for this specific job
                job_user_data = dict(user_data) if user_data else {}
                if self.cl_gen:
                    tailored_letter = self.cl_gen.generate(title, company_name, job_desc)
                    job_user_data["cover_letter"] = tailored_letter
                    print(f"  ✍️ Generated tailored cover letter ({len(tailored_letter)} chars)")

                # Non-Easy Apply -> External Company ATS Flow
                if not ea_btn and ext_btn:
                    print(f"  🌐 Job #{idx+1}: '{title}' (ID: {jid}) - Opening External Company Apply...")
                    # Extract direct destination URL from LinkedIn /safety/go/?url=... when present
                    direct_url = ""
                    try:
                        raw_href = ext_btn.get_attribute("href") or ""
                        if raw_href:
                            if "url=" in raw_href:
                                qs = urllib.parse.parse_qs(urllib.parse.urlparse(raw_href).query)
                                if qs.get("url"):
                                    direct_url = qs["url"][0]
                            elif raw_href.startswith("http") and "linkedin.com" not in raw_href.lower():
                                direct_url = raw_href
                    except Exception:
                        direct_url = ""

                    if direct_url and any(dom in direct_url.lower() for dom in ExternalATSApplier.SKIP_DOMAINS):
                        dom = urllib.parse.urlparse(direct_url).netloc or direct_url
                        print(f"    ⏭️ Skipping Workday/Enterprise login portal ({dom}) without opening tab.")
                        if match_score >= 60:
                            self.db.add_manual_queue(
                                jid, company_name, title, direct_url, match_score,
                                f"Enterprise ATS ({dom})", match_info.get("missing_skills"),
                            )
                        if jid != "unknown":
                            self.session_skipped_ids.add(str(jid))
                        continue

                    before_pages = set(self.browser_context.pages)
                    ext_page = None
                    same_tab_redirect = False
                    try:
                        if direct_url:
                            ext_page = self.browser_context.new_page()
                            ext_page.goto(direct_url, wait_until="domcontentloaded", timeout=25000)
                        else:
                            try:
                                with self.browser_context.expect_page(timeout=5000) as new_p:
                                    try:
                                        ext_btn.scroll_into_view_if_needed(timeout=1000)
                                        ext_btn.click(timeout=2000)
                                    except Exception:
                                        ext_btn.click(force=True)
                                ext_page = new_p.value
                            except Exception:
                                # Retry JS click if standard click didn't fire React/anchor handler
                                try:
                                    if "linkedin.com/jobs" in (self.page.url or "").lower() and len(self.browser_context.pages) <= len(before_pages):
                                        ext_btn.evaluate("el => el.click()")
                                        time.sleep(1.5)
                                except Exception:
                                    pass
                                # LinkedIn sometimes shows an interstitial "Before you continue" / "Continue applying" dialog
                                for cont_sel in [
                                    "div[role='dialog'] a[href*='/safety/go']",
                                    "div[role='dialog'] button:has-text('Continue')",
                                    "div[role='dialog'] a:has-text('Continue')",
                                    "div[role='dialog'] button:has-text('Visit')",
                                    "div[role='dialog'] a[target='_blank']",
                                    ".artdeco-modal a[href*='http']",
                                    "button:has-text('Continue applying')",
                                ]:
                                    try:
                                        cont = self.page.locator(cont_sel).first
                                        if cont.count() > 0 and cont.is_visible(timeout=500):
                                            try:
                                                with self.browser_context.expect_page(timeout=6000) as new_p:
                                                    cont.click(timeout=2000)
                                                ext_page = new_p.value
                                            except Exception:
                                                pass
                                            break
                                    except Exception:
                                        pass

                            if not ext_page:
                                after_pages = [p for p in self.browser_context.pages if p not in before_pages]
                                if after_pages:
                                    ext_page = after_pages[-1]
                                elif "linkedin.com/jobs" not in (self.page.url or "").lower():
                                    ext_page = self.page
                                    same_tab_redirect = True

                        if ext_page:
                            submitted_ext, ext_status = ExternalATSApplier.apply_on_page(
                                ext_page, title, company_name, job_desc, job_user_data, active_resume_path
                            )
                            if submitted_ext:
                                if jid != "unknown":
                                    self.mark_job_applied(jid, title)
                                self.db.increment_daily_counter("external_applied_today")
                                applied_count += 1
                                print(f"  ✅ Externally applied to '{title}' ({ext_status})! Total on this page: {applied_count}")
                                contacted = False
                                rec_name = ""
                                if premium_insights.get("recruiters"):
                                    rec_name = premium_insights["recruiters"][0].get("name", "")
                                    contacted = self.premium.handle_post_apply_outreach(
                                        self.browser_context, premium_insights, title, company_name, job_desc,
                                        match_score=match_score,
                                    )
                                self.tracker.log_event(
                                    jid, "LinkedIn External ATS", company_name, title,
                                    url=direct_url or (ext_page.url if ext_page else ""),
                                    status="applied", match_score=match_score, decision=match_decision,
                                    resume_used=active_resume_path, recruiter_contacted=rec_name if contacted else "",
                                    reasons=match_info.get("reasons"),
                                    matched_skills=match_info.get("matched_skills"),
                                    missing_skills=match_info.get("missing_skills"),
                                )
                                time.sleep(3)
                            else:
                                if match_score >= 60:
                                    self.db.add_manual_queue(
                                        jid, company_name, title,
                                        direct_url or (ext_page.url if ext_page else self.page.url),
                                        match_score, f"External ATS ({ext_status})",
                                        match_info.get("missing_skills"),
                                    )
                                if jid != "unknown":
                                    self.session_skipped_ids.add(str(jid))
                        else:
                            print("  ⏭️ External Apply did not open a target portal tab. Skipping...")
                            if match_score >= 60:
                                self.db.add_manual_queue(
                                    jid, company_name, title,
                                    direct_url or f"https://www.linkedin.com/jobs/view/{jid}/",
                                    match_score, "External Apply tab did not open",
                                    match_info.get("missing_skills"),
                                )
                            if jid != "unknown":
                                self.session_skipped_ids.add(str(jid))
                    finally:
                        if same_tab_redirect:
                            try:
                                self.page.goto(search_url, timeout=30000, wait_until="domcontentloaded")
                                time.sleep(2)
                            except Exception:
                                pass
                        elif ext_page and ext_page != self.page and not ext_page.is_closed():
                            try:
                                ext_page.close()
                            except Exception:
                                pass
                        self._ensure_all_modals_closed()
                    continue

                # Click Easy Apply and start filling
                print(f"  ⚡ Job #{idx+1}: '{title}' (ID: {jid}) - Starting Easy Apply...")
                try:
                    ea_btn.scroll_into_view_if_needed(timeout=1000)
                    ea_btn.click(timeout=2000)
                except:
                    ea_btn.click(force=True)
                time.sleep(1)

                if self._check_easy_apply_daily_limit():
                    self._dismiss_modal()
                    if eff_mode == "easy_only":
                        break
                    continue

                job_context = {
                    "job_id": jid,
                    "title": title,
                    "company": company_name,
                    "desc": job_desc,
                }
                submitted = self._fill_and_submit_modal(active_resume_path, job_user_data, job_context=job_context)
                if submitted:
                    if jid != "unknown":
                        self.mark_job_applied(jid, title)
                    self.db.increment_daily_counter("easy_applied_today")
                    applied_count += 1
                    print(f"  ✅ Applied to '{title}'! Total on this page: {applied_count}")
                    contacted = False
                    rec_name = ""
                    if premium_insights.get("recruiters"):
                        rec_name = premium_insights["recruiters"][0].get("name", "")
                        contacted = self.premium.handle_post_apply_outreach(
                            self.browser_context, premium_insights, title, company_name, job_desc,
                            match_score=match_score,
                        )
                    self.tracker.log_event(
                        jid, "LinkedIn Easy Apply", company_name, title,
                        url=self.page.url,
                        status="applied", match_score=match_score, decision=match_decision,
                        resume_used=active_resume_path, recruiter_contacted=rec_name if contacted else "",
                        reasons=match_info.get("reasons"),
                        matched_skills=match_info.get("matched_skills"),
                        missing_skills=match_info.get("missing_skills"),
                    )
                    print("  😴 Resting for 4 seconds...")
                    time.sleep(4)
                else:
                    if self.easy_apply_limit_reached:
                        self._dismiss_modal()
                        self._ensure_all_modals_closed()
                        if eff_mode == "easy_only":
                            break
                        continue
                    if match_score >= 70:
                        self.db.add_manual_queue(
                            jid, company_name, title, self.page.url, match_score,
                            "Easy Apply form incomplete / custom validation",
                            match_info.get("missing_skills"),
                        )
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

    def _click_if_visible(self, selectors, timeout=1000, scope=None):
        """Try a list of selectors; click the first visible match (iterating beyond hidden index-0). Returns True if clicked."""
        target = scope or self.page
        for sel in selectors:
            try:
                for locator in target.locator(sel).all()[:6]:
                    if locator.is_visible(timeout=timeout):
                        try:
                            locator.click(timeout=1500, force=True)
                        except:
                            locator.dispatch_event("click")
                        return True
            except:
                pass
        return False

    def _select_smart_dropdown_option(self, page, dropdown, job_context=None):
        """Uses QuestionAnswerer.choose_best_option to select the smartest <option> on a <select>."""
        options = dropdown.query_selector_all("option")
        if not options:
            return
        q_text = self._extract_question_for_element(page, dropdown)
        opt_texts = [(opt.inner_text() or "").strip() for opt in options]
        best_idx = QuestionAnswerer.choose_best_option(q_text, opt_texts, job_context=job_context)
        target_opt = options[best_idx] if 0 <= best_idx < len(options) else options[0]
        val = target_opt.get_attribute("value")
        if val is not None:
            dropdown.select_option(value=val)
        else:
            dropdown.select_option(index=best_idx)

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
                    dropdown = page.locator(sel).first
                    if dropdown.is_visible(timeout=100):
                        for opt in dropdown.locator("option").all():
                            t = (opt.inner_text() or "").lower()
                            val = opt.get_attribute("value") or ""
                            if "india" in t or "+91" in t or val.lower() == "in" or val.lower() == "+91":
                                dropdown.select_option(value=val)
                                break
                except Exception:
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
                    p_loc = page.locator(sel).first
                    if p_loc.is_visible(timeout=100):
                        current = (p_loc.input_value() or "").strip()
                        current_digits = re.sub(r'\D', '', current)
                        if digits_target not in current_digits or len(current_digits) < 10:
                            p_loc.fill("")
                            p_loc.fill(phone_val)
                            print(f"  📞 Filled complete mobile number: {phone_val}")
                        break
                except Exception:
                    pass

            # --- 2. First Name ---
            for sel in ["input[id*='firstName']", "input[name*='firstName']"]:
                f_loc = page.locator(sel).first
                if f_loc.is_visible(timeout=50):
                    if not (f_loc.input_value() or "").strip():
                        name_parts = user_data.get("name", "Pratham Sharma").split()
                        f_loc.fill(name_parts[0])
                    break

            # --- 3. Last Name ---
            for sel in ["input[id*='lastName']", "input[name*='lastName']"]:
                l_loc = page.locator(sel).first
                if l_loc.is_visible(timeout=50):
                    if not (l_loc.input_value() or "").strip():
                        name_parts = user_data.get("name", "Pratham Sharma").split()
                        l_loc.fill(name_parts[-1] if len(name_parts) > 1 else "")
                    break

            # --- 4. Email ---
            for sel in ["input[id*='email']", "input[type='email']", "input[name*='email']"]:
                e_loc = page.locator(sel).first
                if e_loc.is_visible(timeout=50):
                    if not (e_loc.input_value() or "").strip():
                        e_loc.fill(user_data.get("email", "kkrpratham33@gmail.com"))
                    break

            # --- 5 & 6. Text / Number / Date Inputs & Textareas (Unified Job-Aware Answering) ---
            text_and_area_inputs = modal.query_selector_all(
                "input[type='text']:not([readonly]), input[type='number']:not([readonly]), input[type='date']:not([readonly]), textarea:not([readonly])"
            )
            for inp in text_and_area_inputs:
                try:
                    if not inp.is_visible():
                        continue

                    tag = inp.evaluate("el => el.tagName.toLowerCase()")
                    is_textarea = (tag == "textarea")
                    inp_type = (inp.get_attribute("type") or "").lower()
                    is_num = (inp_type == "number") or ("number" in (inp.get_attribute("inputmode") or ""))
                    is_date = (inp_type == "date")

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

                    # Extract maxlength or sibling "0/20" character-limit counter cleanly
                    max_chars = 0
                    try:
                        ml_attr = inp.get_attribute("maxlength")
                        if ml_attr and ml_attr.isdigit():
                            max_chars = int(ml_attr)
                        if not max_chars:
                            cnt_txt = inp.evaluate("""el => {
                                const c = el.closest('.fb-dash-form-element, .artdeco-text-input, fieldset');
                                return c ? c.innerText : '';
                            }""") or ""
                            m_cnt = re.search(r'\b\d+\s*/\s*(\d+)\b', cnt_txt)
                            if m_cnt:
                                max_chars = int(m_cnt.group(1))
                    except Exception:
                        max_chars = 0

                    # Detect if field already has an error OR obviously wrong value (e.g. long text in a CTC/20-char field)
                    is_invalid = (inp.get_attribute("aria-invalid") or "").lower() == "true"
                    is_short_factual = any(w in q_lower for w in ["ctc", "salary", "financial", "notice", "years of", "cgpa", "gpa"]) and not QuestionAnswerer.is_open_ended_question(q_lower, is_textarea=is_textarea)
                    has_wrong_long_val = (is_short_factual and len(val.strip()) > 35) or (max_chars > 0 and len(val.strip()) > max_chars)

                    if val.strip() and not is_invalid and not has_wrong_long_val:
                        continue  # Already properly filled

                    ans = QuestionAnswerer.answer_text_or_textarea(
                        q_text,
                        user_data,
                        job_context=job_context,
                        is_num=is_num,
                        is_textarea=is_textarea,
                        is_date=is_date,
                        max_chars=max_chars,
                    )
                    aria_auto = (inp.get_attribute("aria-autocomplete") or "").lower()
                    inp_role = (inp.get_attribute("role") or "").lower()
                    inp.fill("")
                    if aria_auto in ("list", "both") or inp_role == "combobox":
                        type_txt = "Kurukshetra" if any(k in q_lower for k in ("city", "location", "address")) else ans[:40]
                        inp.fill(type_txt)
                        time.sleep(0.7)
                        try:
                            picked_opt = None
                            for opt_el in page.locator("[role='option']").all()[:8]:
                                if opt_el.is_visible(timeout=200):
                                    ot = (opt_el.inner_text() or "").lower()
                                    if "kurukshetra" in ot or "thanesar" in ot or "haryana" in ot:
                                        picked_opt = opt_el
                                        break
                                    if not picked_opt:
                                        picked_opt = opt_el
                            if picked_opt:
                                picked_opt.click(timeout=1000)
                        except Exception:
                            pass
                    else:
                        inp.fill(ans)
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

            # --- 9. Dropdowns & Custom Comboboxes (Context-Aware via QuestionAnswerer) ---
            dropdowns = modal.query_selector_all("select")
            for dropdown in dropdowns:
                try:
                    if not dropdown.is_visible():
                        continue
                    cur_val = dropdown.input_value() or ""
                    if cur_val.strip() and "select" not in cur_val.lower() and "choose" not in cur_val.lower():
                        # Already selected unless it's country code needing India/+91 check
                        opts_text = " ".join((o.inner_text() or "").lower() for o in dropdown.query_selector_all("option")[:5])
                        if "+91" not in opts_text and "india" not in opts_text:
                            continue
                    self._select_smart_dropdown_option(page, dropdown, job_context=job_context)
                except Exception:
                    pass

            # Custom Artdeco comboboxes (Autocomplete + Smart option matching)
            comboboxes = modal.query_selector_all("div[role='combobox'], input[role='combobox']")
            for combo in comboboxes:
                try:
                    if not combo.is_visible():
                        continue
                    val = combo.input_value() if hasattr(combo, 'input_value') else ""
                    if val.strip():
                        continue

                    c_text = self._extract_question_for_element(page, combo)
                    c_ctx = c_text.lower()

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

                    if any(w in c_ctx for w in ["company", "employer"]):
                        comp = user_data.get("current_company", "HastyGo")
                        combo.click()
                        time.sleep(0.3)
                        if hasattr(combo, 'fill'):
                            combo.fill(comp)
                            time.sleep(0.4)
                        comp_opt = page.query_selector(f"div[role='option']:has-text('{comp}'), li[role='option']:has-text('{comp}')")
                        if comp_opt:
                            comp_opt.click()
                            continue

                    combo.click()
                    time.sleep(0.4)
                    open_opts = [o for o in page.query_selector_all("div[role='option'], li[role='option']") if o.is_visible()]
                    if open_opts:
                        opt_texts = [(o.inner_text() or "").strip() for o in open_opts]
                        best_idx = QuestionAnswerer.choose_best_option(c_text, opt_texts, job_context=job_context)
                        open_opts[best_idx].click()
                except Exception:
                    pass

            # --- 10. Resume Selection or File Upload ---
            self._select_or_upload_resume(page, modal, resume_path)

        except Exception as e:
            print(f"  ⚠️ Field fill error: {e}")

    def _select_or_upload_resume(self, page, modal, resume_path):
        """
        Ensures the exact target resume (e.g. Pratham_Sharma_Resume_Final_Dated.pdf) is
        selected from LinkedIn's resume cards OR uploaded fresh if not present.
        """
        if not resume_path or not os.path.exists(resume_path):
            return

        target_name = os.path.basename(resume_path).lower()
        is_webd = "web" in target_name
        is_ds = not is_webd

        # Check if modal currently shows a Resume upload/selection section
        try:
            modal_txt = (modal.inner_text() or "").lower()
        except Exception:
            modal_txt = ""
        file_inputs = modal.query_selector_all("input[type='file']")
        if "resume" not in modal_txt and ".pdf" not in modal_txt and not file_inputs:
            return

        def _find_resume_cards():
            cards = modal.query_selector_all(
                ".jobs-document-upload-redesign-card__container, "
                "[data-test-document-card], "
                "div.jobs-document-upload__document-card, "
                "div[class*='document-upload-redesign-card']"
            )
            if cards:
                return cards
            # Generic fallback: walk up from any visible .jobs-document-upload__title or '.pdf' text
            titles = modal.query_selector_all("div.jobs-document-upload__title, span[class*='document'], div[class*='document'] span")
            found = []
            seen_txt = set()
            for t_el in titles:
                try:
                    txt = (t_el.inner_text() or "").strip()
                    if ".pdf" not in txt.lower() and ".doc" not in txt.lower():
                        continue
                    parent_handle = t_el.evaluate_handle(
                        "el => el.closest('div[class*=\"card\"], div[class*=\"upload\"], li, .fb-dash-form-element') || el.parentElement"
                    )
                    p_el = parent_handle.as_element() if parent_handle else None
                    if p_el:
                        p_txt = (p_el.inner_text() or "").strip()[:100]
                        if p_txt not in seen_txt:
                            seen_txt.add(p_txt)
                            found.append(p_el)
                except Exception:
                    pass
            return found

        def _card_matches(info_low: str) -> bool:
            target_stem = os.path.splitext(target_name)[0]
            if target_name in info_low or target_stem in info_low:
                return True
            if "updated_dates" in target_stem or "all_projects_github_links" in target_stem or "myresume" in target_stem or "improved" in target_stem:
                return False
            if is_webd:
                return "web" in info_low
            # DS mode: must NOT match WebDresume or older dated resume when a newer stem is locked!
            if "web" in info_low:
                return False
            if "gaps_reduced" in target_stem:
                return "gaps_reduced" in info_low or "gaps reduced" in info_low
            return any(k in info_low for k in ["pratham_sharma_resume_final", "final_dated", "datascience", "data_science"])

        def _select_card(card_el) -> bool:
            try:
                # 1. If card already has "Selected" badge or checked radio, return True
                card_txt_low = (card_el.inner_text() or "").lower()
                radio = card_el.query_selector("input[type='radio']")
                if radio and radio.is_checked():
                    return True
                # 2. Click Choose / Select button if LinkedIn uses button cards (2025/2026 UI)
                choose_btn = card_el.query_selector("button[aria-label*='Choose'], button[aria-label*='Select'], button:has-text('Choose'), button:has-text('Select')")
                if choose_btn and choose_btn.is_visible():
                    choose_btn.scroll_into_view_if_needed(timeout=1000)
                    choose_btn.click(force=True)
                    time.sleep(0.4)
                    return True
                # 3. Click radio via label helper
                if radio:
                    if self._select_choice_input(page, radio):
                        return True
                # 4. Click card / label directly
                lbl = card_el.query_selector("label")
                if lbl:
                    lbl.click(force=True)
                else:
                    card_el.click(force=True)
                time.sleep(0.4)
                return True
            except Exception:
                return False

        # Expand collapsed resume list if "Show X more resumes" button is present
        try:
            show_more_btn = modal.query_selector("button:has-text('more resume'), button:has-text('Show more')")
            if show_more_btn and show_more_btn.is_visible():
                show_more_btn.click(force=True)
                time.sleep(0.5)
        except Exception:
            pass

        cards = _find_resume_cards()
        for card in cards:
            try:
                info_low = f"{card.inner_text() or ''} {card.get_attribute('title') or ''} {card.get_attribute('aria-label') or ''}".lower()
                if _card_matches(info_low):
                    if _select_card(card):
                        first_line = (card.inner_text() or "").strip().splitlines()[0][:55]
                        print(f"  📄 Selected target resume card: '{first_line}'")
                        return
            except Exception:
                pass

        # Target resume NOT found among saved cards -> Upload the exact file!
        if file_inputs:
            for fi in file_inputs:
                try:
                    fi.set_input_files(resume_path)
                    print(f"  📤 Uploaded target resume file: {os.path.basename(resume_path)}")
                    time.sleep(2.5)
                    # Verify/select uploaded card
                    cards_after = _find_resume_cards()
                    for card in cards_after:
                        info_low = (card.inner_text() or "").lower()
                        if _card_matches(info_low):
                            _select_card(card)
                            print(f"  📄 Confirmed uploaded resume selected: {os.path.basename(resume_path)}")
                            break
                    return
                except Exception as e:
                    print(f"  ⚠️ Resume upload attempt error: {e}")

        # Only fall back to an existing card if NOT locked to DS track
        if not self.lock_resume and cards:
            for card in cards:
                if _select_card(card):
                    return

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
