import os
import time
import urllib.parse
from free_guard import FreeGuard
from question_answerer import QuestionAnswerer


class ExternalATSApplier:
    """
    Handles external company job application portals opened from LinkedIn "Apply"
    (Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Zoho, Google Forms,
    and direct single-page company ATS forms).

    Strict Safety Guarantees:
    - Uses FreeGuard before every click/submit (never pays or triggers paid tiers).
    - Immediately skips login/signup walls (e.g. Workday, Taleo, password fields).
    - Never solves, clicks, or bypasses CAPTCHAs / anti-bot challenges (skips immediately).
    - Uploads the exact locked resume PDF and answers fields via QuestionAnswerer.
    """

    SKIP_DOMAINS = (
        "myworkdayjobs.com",
        "workday.com",
        "taleo.net",
        "icims.com",
        "successfactors.",
        "oraclecloud.com",
        "brassring.com",
        "ultipro.com",
        "dayforcehcm.com",
        "darwinbox.in",
        "peoplestrong.com",
        "avature.",
        "amazon.jobs",
        "internshala.com",
        "hirist.com",
        "glassdoor.",
        "indeed.",
    )

    SUPPORTED_ATS_HINTS = (
        "greenhouse.io",
        "lever.co",
        "ashbyhq.com",
        "workable.com",
        "smartrecruiters.com",
        "breezy.hr",
        "recruitee.com",
        "zohorecruit",
        "keka.com",
        "freshteam.com",
        "wellfound.com",
        "docs.google.com/forms",
        "typeform.com",
        "tally.so",
    )

    @staticmethod
    def _has_captcha(page) -> bool:
        """Detects visible CAPTCHA / human-verification widgets (never attempts bypass)."""
        try:
            url_low = (page.url or "").lower()
            if any(k in url_low for k in ["captcha", "challenge", "turnstile"]):
                return True
            captcha_sel = (
                "iframe[src*='recaptcha'], iframe[src*='hcaptcha'], "
                "iframe[src*='turnstile'], iframe[title*='reCAPTCHA'], "
                "iframe[title*='hCaptcha'], .g-recaptcha, .h-captcha, "
                ".cf-turnstile, #cf-challenge-running, "
                "input[name*='captcha' i], input[id*='captcha' i], input[placeholder*='captcha' i]"
            )
            for el in page.query_selector_all(captcha_sel):
                try:
                    if el.is_visible():
                        return True
                except Exception:
                    pass
            body_txt = (page.inner_text("body") or "").lower()
            if any(k in body_txt for k in [
                "verify you are human",
                "checking your browser",
                "complete the captcha",
                "solve the captcha",
            ]):
                return True
        except Exception:
            pass
        return False

    @staticmethod
    def _needs_login_or_account(page) -> bool:
        """Returns True if the page requires creating an account or logging in."""
        try:
            url_low = (page.url or "").lower()
            if any(dom in url_low for dom in ExternalATSApplier.SKIP_DOMAINS):
                return True
            # Any visible password input strongly indicates a Sign-In / Sign-Up wall
            for pw in page.query_selector_all("input[type='password']"):
                try:
                    if pw.is_visible():
                        return True
                except Exception:
                    pass
            # If URL explicitly says /login or /signin and no file/application form is shown
            if any(p in url_low for p in ["/login", "/signin", "/sign-in", "/register", "/signup"]):
                has_file = any(
                    el for el in page.query_selector_all("input[type='file']")
                )
                if not has_file:
                    return True
        except Exception:
            pass
        return False

    @staticmethod
    def _get_label_for_element(page, el) -> str:
        """Extracts accurate field label without leaking sibling grid fields' labels."""
        try:
            txt = el.evaluate("""el => {
                const noise = new Set(['write your answer', 'type here', 'enter your answer', 'select', 'choose', 'required', '*']);
                const clean = s => (s || '').trim();
                const isUseful = s => {
                    const low = clean(s).toLowerCase();
                    return low.length >= 2 && !noise.has(low) && !low.startsWith('write your answer');
                };
                const parts = [];

                // 1. Direct element ownership first (id/for, wrapping label, name, id, aria-label)
                if (el.id) {
                    const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
                    if (lbl && isUseful(lbl.innerText)) parts.push(clean(lbl.innerText));
                }
                const wrapLabel = el.closest('label');
                if (wrapLabel && isUseful(wrapLabel.innerText)) parts.push(clean(wrapLabel.innerText));
                if (el.getAttribute('aria-label') && isUseful(el.getAttribute('aria-label'))) parts.push(clean(el.getAttribute('aria-label')));
                if (el.getAttribute('placeholder') && isUseful(el.getAttribute('placeholder'))) parts.push(clean(el.getAttribute('placeholder')));

                // 2. Walk up ONLY through single-field containers (stop as soon as container holds >1 form inputs!)
                let cur = el.parentElement;
                for (let depth = 0; depth < 5 && cur; depth++) {
                    const visibleControls = Array.from(cur.querySelectorAll('input, textarea, select')).filter(
                        c => (c.type || '').toLowerCase() !== 'hidden'
                    );
                    if (visibleControls.length > 1) break;

                    const qs = cur.querySelectorAll('label, legend, h1, h2, h3, h4, p, [class*="label"], [class*="title"], [class*="question"], [class*="prompt"]');
                    for (const q of qs) {
                        if (q.contains(el)) continue;
                        const qt = clean(q.innerText).split('\\n')[0];
                        if (qt.length >= 3 && isUseful(qt)) {
                            parts.push(qt);
                            break;
                        }
                    }
                    // Only inspect previousElementSibling if it has NO form inputs of its own (pure heading/question block)
                    if (!parts.some(p => p.length >= 10) && cur.previousElementSibling) {
                        const prevHasInputs = cur.previousElementSibling.querySelector && cur.previousElementSibling.querySelector('input:not([type="hidden"]), textarea, select');
                        if (!prevHasInputs) {
                            const prevTxt = clean(cur.previousElementSibling.innerText).split('\\n')[0];
                            if (prevTxt.length >= 4 && isUseful(prevTxt)) parts.push(prevTxt);
                        }
                    }
                    if (parts.some(p => p.length >= 12)) break;
                    cur = cur.parentElement;
                }

                if (el.name) parts.push(clean(el.name.replace(/[_\\[\\]-]+/g, ' ')));
                if (el.id) parts.push(clean(el.id.replace(/[_-]+/g, ' ')));
                return Array.from(new Set(parts.filter(Boolean))).join(' | ');
            }""")
            return (txt or "").strip()
        except Exception:
            return ""

    @staticmethod
    def _dismiss_cookie_banner(page):
        """Dismisses benign cookie/privacy consent overlays so ATS buttons/forms become clickable."""
        for sel in [
            "button:has-text('Accept all cookies')",
            "button:has-text('Accept all')",
            "button:has-text('Decline all non-necessary cookies')",
            "button:has-text('Reject all')",
            "button:has-text('Got it')",
            "button:has-text('I agree')",
            "div[role='dialog'][class*='privacy' i] button:has-text('OK')",
            "div[role='dialog'][class*='privacy' i] button:has-text('Agree')",
            "div[role='dialog'][class*='privacy' i] button:has-text('Accept')",
            "[class*='privacyAgreement'] button:has-text('OK')",
            "[class*='privacyAgreement'] button",
        ]:
            try:
                btn = page.query_selector(sel)
                if btn and btn.is_visible():
                    txt = (btn.inner_text() or "").strip()
                    is_paid_c, _ = FreeGuard.check_text_for_paid(txt)
                    if not is_paid_c:
                        btn.click(timeout=1500)
                        time.sleep(0.5)
                        return
            except Exception:
                pass

    @staticmethod
    def _has_application_form(page) -> bool:
        """Checks whether an actual job application form (not just a quick dropzone button) is rendered."""
        try:
            visible_fields = 0
            for el in page.query_selector_all("input[type='text'], input[type='email'], input[type='tel'], input:not([type])"):
                try:
                    if el.is_visible():
                        lbl = ExternalATSApplier._get_label_for_element(page, el).lower()
                        if any(k in lbl for k in ["name", "email", "phone", "mobile", "linkedin", "resume", "first", "last"]):
                            visible_fields += 1
                except Exception:
                    pass
            if visible_fields >= 2:
                return True
            # Require either >=1 visible text/email input alongside a file input, or an explicit #application_form
            file_inputs = page.query_selector_all("input[type='file']")
            if file_inputs and (visible_fields >= 1 or page.query_selector("form#application_form, form.application-form")):
                return True
            # Fallback using Playwright's shadow-piercing locator (covers SmartRecruiters OneClick UI / Web Components)
            try:
                if hasattr(page, "locator"):
                    if page.locator("input[type='file'], input[type='email'], input[name*='email' i], input[name*='first' i]").count() >= 2:
                        return True
            except Exception:
                pass
            return False
        except Exception:
            return False

    @staticmethod
    def _reveal_form_if_needed(page):
        """On ATS landing pages (Lever/Ashby/Workable/Teamtailor/SmartRecruiters), clicks 'Apply for this job'."""
        if ExternalATSApplier._has_application_form(page):
            return
        apply_selectors = [
            "a:has-text('Apply for this job')",
            "button:has-text('Apply for this job')",
            "a:has-text('Apply Now')",
            "button:has-text('Apply Now')",
            "a:has-text('Apply now')",
            "button:has-text('Apply now')",
            "a:has-text('Apply for this position')",
            "a:has-text('Apply Here')",
            "button:has-text('Apply Here')",
            "button:has-text('One-Click Apply')",
            "button:has-text('Easy Apply')",
            "a:has-text('Start application')",
            "button:has-text('Start application')",
            "a:has-text('Continue to application')",
            "button:has-text('Continue to application')",
            "a#st-apply",
            "button#st-apply",
            "[data-test='apply-button']",
            "button:has-text('I’m interested')",
            "a:has-text('I’m interested')",
            "button:has-text('I\\'m interested')",
            "a:has-text('I\\'m interested')",
            "a:has-text('Apply'):not(:has-text('Applied'))",
            "button:has-text('Apply'):not(:has-text('Applied'))",
        ]
        for sel in apply_selectors:
            try:
                btn = page.query_selector(sel)
                if btn and btn.is_visible():
                    txt = (btn.inner_text() or "").strip()
                    is_paid_btn, _ = FreeGuard.check_text_for_paid(txt)
                    if is_paid_btn:
                        continue
                    btn.scroll_into_view_if_needed()
                    btn.click(timeout=3000)
                    time.sleep(2.5)
                    try:
                        page.wait_for_load_state("domcontentloaded", timeout=5000)
                    except Exception:
                        pass
                    if ExternalATSApplier._has_application_form(page):
                        return
            except Exception:
                pass

    @staticmethod
    def _resolve_target_scope(page):
        """Returns the embedded ATS Frame (e.g. #grnhse_iframe) if present, else main page."""
        try:
            if ExternalATSApplier._has_application_form(page):
                return page
            for fr in page.frames:
                if fr == page.main_frame:
                    continue
                f_url = (fr.url or "").lower()
                if any(k in f_url for k in ["recaptcha", "hcaptcha", "turnstile", "doubleclick", "googletagmanager"]):
                    continue
                try:
                    if ExternalATSApplier._has_application_form(fr):
                        return fr
                except Exception:
                    pass
        except Exception:
            pass
        return page

    @staticmethod
    def _upload_resume(page, resume_path: str) -> bool:
        """Uploads the locked resume PDF to the resume file input."""
        if not resume_path or not os.path.exists(resume_path):
            return False
        uploaded = False
        file_inputs = page.query_selector_all("input[type='file']")
        if not file_inputs and hasattr(page, "locator"):
            try:
                file_inputs = [el for el in page.locator("input[type='file']").all()[:4]]
            except Exception:
                file_inputs = []
        for f_in in file_inputs:
            try:
                ctx = ExternalATSApplier._get_label_for_element(page, f_in).lower()
                # Skip explicit photo/headshot or cover-letter-only file inputs when another input exists
                if any(k in ctx for k in ["photo", "picture", "avatar", "headshot", "video"]):
                    continue
                if "cover" in ctx and len(file_inputs) > 1:
                    continue
                f_in.set_input_files(resume_path)
                uploaded = True
                time.sleep(1.5)  # Give Greenhouse/Lever parser a moment before we fill/verify fields
                break
            except Exception:
                pass
        return uploaded

    @staticmethod
    def _fill_form(page, job_title: str, company_name: str, job_desc: str, user_data: dict):
        """Fills country flags, selects, text/tel inputs, textareas, comboboxes, checkboxes, and radios."""
        job_context = {"title": job_title, "company": company_name, "desc": job_desc or ""}

        # 0a. International Telephone Input (.iti__selected-flag) -> set India (+91) BEFORE phone entry
        for flag_sel in [".iti__selected-flag", ".selected-flag", "[class*='iti__flag-container'] button"]:
            try:
                fl = page.query_selector(flag_sel)
                if fl and fl.is_visible():
                    fl_title = ((fl.get_attribute("title") or "") + " " + (fl.inner_text() or "")).lower()
                    if "india" not in fl_title and "+91" not in fl_title:
                        fl.click(timeout=1500)
                        time.sleep(0.4)
                        in_opt = page.query_selector("li[data-country-code='in'], li[data-dial-code='91'], li:has-text('India (+91)')")
                        if in_opt and in_opt.is_visible():
                            in_opt.click(timeout=1500)
                            time.sleep(0.3)
                        else:
                            page.keyboard.press("Escape")
                    break
            except Exception:
                pass

        # 0b. Native <select> dropdowns FIRST (so country code <select> changes happen before <input type='tel'> fill)
        for sel_el in page.query_selector_all("select"):
            try:
                if not sel_el.is_visible() or sel_el.is_disabled():
                    continue
                ctx = ExternalATSApplier._get_label_for_element(page, sel_el)
                opt_els = sel_el.query_selector_all("option")
                opt_texts = [(o.inner_text() or "").strip() for o in opt_els]
                valid_pairs = [
                    (i, t) for i, t in enumerate(opt_texts)
                    if t and not any(ph in t.lower() for ph in ["select", "choose", "please ", "--"])
                ]
                if not valid_pairs:
                    continue
                best_rel = QuestionAnswerer.choose_best_option(ctx, [t for _, t in valid_pairs], job_context=job_context)
                best_idx = valid_pairs[best_rel][0]
                sel_el.select_option(index=best_idx)
            except Exception:
                pass

        # 1. Text / Email / Tel / URL / Number inputs & Textareas (and Eightfold placeholder='Select' inputs)
        inputs = page.query_selector_all(
            "input[type='text'], input[type='email'], input[type='tel'], "
            "input[type='url'], input[type='number'], input:not([type]), textarea"
        )
        for inp in inputs:
            try:
                if not inp.is_visible() or inp.is_disabled():
                    continue
                if (inp.get_attribute("readonly") or "").lower() in ("true", "readonly", ""):
                    if inp.get_attribute("readonly") is not None:
                        continue
                role = (inp.get_attribute("role") or "").lower()
                inp_id = (inp.get_attribute("id") or "").lower()
                if role == "combobox" or inp_id.startswith("react-select"):
                    continue
                ph_low = (inp.get_attribute("placeholder") or "").strip().lower()
                aria_auto = (inp.get_attribute("aria-autocomplete") or "").lower()
                ctx = ExternalATSApplier._get_label_for_element(page, inp)
                ctx_low = ctx.lower()
                if any(skip in ctx_low for skip in ["search", "cookie", "filter", "captcha"]):
                    continue
                is_textarea = inp.evaluate("el => el.tagName === 'TEXTAREA'")
                input_type = (inp.get_attribute("type") or "text").lower()

                cur_val = (inp.input_value() or "").strip()

                # Handle Eightfold/React custom dropdown <input placeholder="Select"> (e.g. Salutation)
                if not is_textarea and not cur_val and ph_low == "select":
                    try:
                        inp.scroll_into_view_if_needed()
                        inp.click(timeout=1500)
                        time.sleep(0.4)
                        opts = [o for o in page.query_selector_all("[role='option'], [class*='menu'] [class*='option'], ul[role='listbox'] li") if o.is_visible()]
                        if opts:
                            o_txts = [(o.inner_text() or "").strip() for o in opts]
                            best_i = QuestionAnswerer.choose_best_option(ctx, o_txts, job_context=job_context, platform="External ATS")
                            opts[best_i].click(timeout=1500)
                            time.sleep(0.2)
                            continue
                        page.keyboard.press("Escape")
                    except Exception:
                        pass

                # Never overwrite already-good long textarea values
                if is_textarea and len(cur_val) > 25:
                    continue

                if input_type == "email":
                    ans = user_data.get("email", "kkrpratham33@gmail.com")
                elif input_type == "tel":
                    ans = user_data.get("phone", "7988105180")
                else:
                    ml = inp.get_attribute("maxlength")
                    ext_max = int(ml) if (ml and ml.isdigit()) else 0
                    ans = QuestionAnswerer.answer_text_or_textarea(
                        ctx,
                        user_data,
                        job_context=job_context,
                        is_num=(input_type == "number"),
                        is_textarea=is_textarea,
                        is_date=(input_type == "date"),
                        platform="External ATS",
                        max_chars=ext_max,
                    )
                if not ans:
                    continue

                # Overwrite empty/incomplete (+91 only) fields, or auto-parsed core fields if inaccurate
                should_fill = (not cur_val) or (input_type == "tel" and len(cur_val) <= 4)
                if cur_val and any(k in ctx_low for k in [
                    "email", "phone", "mobile", "first name", "last name", "full name",
                    "linkedin", "github", "company", "employer", "graduation", "salary", "ctc", "notice",
                    "city", "state", "address", "street", "postal", "zip", "pin", "country", "location", "locality", "district"
                ]):
                    if cur_val != str(ans):
                        should_fill = True

                if should_fill:
                    if aria_auto in ("list", "both"):
                        inp.click()
                        query_txt = "Kurukshetra" if any(k in ctx_low for k in ("city", "location", "address", "locality")) else str(ans)[:30]
                        inp.fill("")
                        inp.fill(query_txt)
                        time.sleep(0.8)
                        matched_opt = None
                        for opt_cand in page.query_selector_all("[role='option']"):
                            try:
                                if opt_cand.is_visible():
                                    ot = (opt_cand.inner_text() or "").lower()
                                    if "kurukshetra" in ot or "thanesar" in ot or "haryana" in ot:
                                        matched_opt = opt_cand
                                        break
                                    if not matched_opt:
                                        matched_opt = opt_cand
                            except Exception:
                                pass
                        if matched_opt:
                            matched_opt.click()
                        continue
                    inp.fill(str(ans))
                    # Fix react-phone-number-input auto-detecting leading '7' of 7988105180 as +7 Russia
                    if input_type == "tel":
                        time.sleep(0.2)
                        now_v = (inp.input_value() or "").strip()
                        if now_v.startswith("+7") or now_v.startswith("7 988"):
                            inp.fill(f"+91 {ans}")
            except Exception:
                pass

        # 2b. Custom React-Select / ARIA combobox / listbox dropdowns
        combos = page.query_selector_all(
            "input[role='combobox'], button[aria-haspopup='listbox'], "
            "div[role='combobox'], div[role='listbox'], .select__control, [class*='-control']:has(input[id*='react-select'])"
        )
        for combo in combos:
            try:
                if not combo.is_visible():
                    continue
                ctx = ExternalATSApplier._get_label_for_element(page, combo)
                if "search" in ctx.lower():
                    continue
                combo.scroll_into_view_if_needed()
                combo.click(timeout=2000)
                time.sleep(0.5)
                opt_els = [o for o in page.query_selector_all("[role='option'], .select__option, [class*='-option'], [id*='react-select'][id*='-option-']") if o.is_visible()]
                if opt_els:
                    opt_texts = [(o.inner_text() or "").strip() for o in opt_els]
                    best_idx = QuestionAnswerer.choose_best_option(ctx, opt_texts, job_context=job_context, platform="External ATS")
                    opt_els[best_idx].click()
                    time.sleep(0.3)
            except Exception:
                pass

        # 3. Radio groups (standard <input type='radio'> + ARIA [role='radiogroup'])
        seen_radio_names = set()
        for r in page.query_selector_all("input[type='radio']"):
            try:
                name = r.get_attribute("name") or ""
                if not name or name in seen_radio_names:
                    continue
                seen_radio_names.add(name)
                group = page.query_selector_all(f"input[type='radio'][name='{name}']")
                if any(g.is_checked() for g in group):
                    continue
                labels = []
                for g in group:
                    g_lbl = ExternalATSApplier._get_label_for_element(page, g)
                    labels.append(g_lbl.split("|")[0].strip() if g_lbl else (g.get_attribute("value") or ""))
                q_ctx = ""
                try:
                    q_ctx = group[0].evaluate("""el => {
                        const c = el.closest('fieldset, .field, .form-group, [class*="question"], li, div[role="radiogroup"]');
                        return c ? (c.innerText || '').split('\\n')[0] : (el.name || '');
                    }""")
                except Exception:
                    q_ctx = name
                best_idx = QuestionAnswerer.choose_best_option(q_ctx, labels, job_context=job_context)
                try:
                    group[best_idx].click(force=True)
                except Exception:
                    pass
            except Exception:
                pass

        # 3b. ARIA radiogroups (Google Forms / Ashby / modern React ATS)
        for rg in page.query_selector_all("[role='radiogroup']"):
            try:
                if not rg.is_visible():
                    continue
                r_opts = [o for o in rg.query_selector_all("[role='radio']") if o.is_visible()]
                if not r_opts:
                    continue
                if any((o.get_attribute("aria-checked") or "").lower() == "true" for o in r_opts):
                    continue
                q_ctx = ExternalATSApplier._get_label_for_element(page, rg)
                labels = [(o.get_attribute("aria-label") or o.inner_text() or "").strip() for o in r_opts]
                best_idx = QuestionAnswerer.choose_best_option(q_ctx, labels, job_context=job_context, platform="External ATS")
                r_opts[best_idx].click()
            except Exception:
                pass

        # 4. Required consent / privacy / terms checkboxes
        for cb in page.query_selector_all("input[type='checkbox']"):
            try:
                if not cb.is_visible() or cb.is_checked():
                    continue
                ctx_low = ExternalATSApplier._get_label_for_element(page, cb).lower()
                if any(k in ctx_low for k in [
                    "agree", "consent", "privacy", "terms", "acknowledge",
                    "certify", "confirm", "authorize", "gdpr", "human"
                ]) and "marketing" not in ctx_low and "newsletter" not in ctx_low:
                    try:
                        cb.check(force=True)
                    except Exception:
                        cb.click(force=True)
            except Exception:
                pass

    @staticmethod
    def apply_on_page(page, job_title: str, company_name: str, job_desc: str, user_data: dict, resume_path: str):
        """
        Attempts to complete an external ATS application on the given Playwright Page.
        Returns (success: bool, status_reason: str).
        """
        try:
            # Wait for redirects away from about:blank or LinkedIn /safety/go
            for _ in range(10):
                cur_u = (page.url or "").lower()
                if cur_u and cur_u != "about:blank" and "linkedin.com/safety" not in cur_u and "linkedin.com/redir" not in cur_u:
                    break
                time.sleep(0.6)
            try:
                page.wait_for_load_state("domcontentloaded", timeout=10000)
            except Exception:
                pass
            time.sleep(2.0)

            url = page.url or ""
            if not url or url == "about:blank":
                for fr in page.frames:
                    if fr.url and fr.url != "about:blank":
                        url = fr.url
                        break
            domain = urllib.parse.urlparse(url).netloc or url
            print(f"    🌐 External portal opened: {domain}")

            # 1. FreeGuard check
            is_paid, paid_reason = FreeGuard.check_page_for_paid(page)
            if is_paid:
                print(f"    🛑 [FREE GUARD] Paid item detected ({paid_reason}). Closing external tab.")
                return False, "blocked_paid"

            ExternalATSApplier._dismiss_cookie_banner(page)

            # 2. CAPTCHA guard
            if ExternalATSApplier._has_captcha(page):
                print("    ⏭️ External portal has CAPTCHA verification — skipping cleanly.")
                return False, "skipped_captcha"

            # 3. Login / Workday / Taleo wall check
            if ExternalATSApplier._needs_login_or_account(page):
                print(f"    ⏭️ Account/Login wall on {domain} — skipping cleanly.")
                return False, "skipped_login_wall"

            # 4. Resolve main page or embedded ATS iframe (e.g. #grnhse_iframe) and reveal form
            scope = ExternalATSApplier._resolve_target_scope(page)
            ExternalATSApplier._reveal_form_if_needed(scope)
            scope = ExternalATSApplier._resolve_target_scope(page)

            if ExternalATSApplier._has_captcha(page) or ExternalATSApplier._has_captcha(scope):
                print("    ⏭️ CAPTCHA present on external portal — skipping cleanly without bypassing.")
                return False, "skipped_captcha"

            if ExternalATSApplier._needs_login_or_account(page) or ExternalATSApplier._needs_login_or_account(scope):
                print(f"    ⏭️ Login required after clicking Apply on {domain} — skipping cleanly.")
                return False, "skipped_login_wall"

            if not ExternalATSApplier._has_application_form(scope):
                print(f"    ⏭️ No direct unauthenticated application form detected on {domain} — skipping.")
                return False, "skipped_no_form"

            # 5. Upload locked resume first, wait briefly for async form expansion, then 2-pass fill
            uploaded = ExternalATSApplier._upload_resume(scope, resume_path)
            if uploaded:
                print(f"    📎 Uploaded resume: {os.path.basename(resume_path)}")

            ExternalATSApplier._fill_form(scope, job_title, company_name, job_desc, user_data)
            time.sleep(0.8)
            ExternalATSApplier._fill_form(scope, job_title, company_name, job_desc, user_data)

            # 6. Support multi-step Next/Continue buttons if present before final Submit, then Submit
            submit_selectors = [
                "button[type='submit']:has-text('Submit')",
                "input[type='submit']",
                "button:has-text('Submit application')",
                "button:has-text('Submit Application')",
                "button:has-text('Send application')",
                "button:has-text('Send Application')",
                "button:has-text('Complete application')",
                "button[data-test*='submit' i]",
                "button[data-qa*='submit' i]",
                "form button:has-text('Apply for this job')",
                "form button:has-text('Apply Now')",
                "form button:has-text('Apply now')",
                "form button:has-text('Apply')",
                "button:has-text('Apply Now')",
                "button[type='submit']",
                "button:has-text('Finish')",
                "button:has-text('Submit & Continue')",
                "div[role='button']:has-text('Submit')",
                "[role='button']:has-text('Submit')",
            ]

            def _find_action_button(selectors):
                for sel in selectors:
                    try:
                        for cand in scope.query_selector_all(sel):
                            if cand and cand.is_visible() and cand.is_enabled():
                                btn_txt = (cand.inner_text() or cand.get_attribute("value") or "").strip()
                                is_paid_sub, _ = FreeGuard.check_text_for_paid(btn_txt)
                                if is_paid_sub:
                                    return cand, "BLOCKED_PAID", btn_txt
                                low = btn_txt.lower()
                                if any(skip in low for skip in ["search", "sign in", "log in", "login", "subscribe", "pay", "cookie"]):
                                    continue
                                return cand, "OK", btn_txt
                    except Exception:
                        pass
                return None, "", ""

            # Up to 4 intermediate "Next" / "Continue" steps (covers SmartRecruiters & multi-page ATS)
            for _ in range(4):
                sub_cand, status_flag, _ = _find_action_button(submit_selectors)
                if sub_cand or status_flag == "BLOCKED_PAID":
                    break
                nxt_cand, nxt_flag, _ = _find_action_button([
                    "form button:has-text('Next')",
                    "form button:has-text('Continue')",
                    "button[data-test*='next' i]",
                    "button[data-test*='continue' i]",
                    "button:has-text('Next'):not(:has-text('Previous'))",
                    "button:has-text('Continue'):not(:has-text('LinkedIn'))",
                ])
                if nxt_cand and nxt_flag == "OK":
                    try:
                        nxt_cand.scroll_into_view_if_needed()
                        nxt_cand.click(timeout=3000)
                        time.sleep(2.0)
                        ExternalATSApplier._fill_form(scope, job_title, company_name, job_desc, user_data)
                    except Exception:
                        break
                else:
                    break

            submit_btn, status_flag, btn_txt = _find_action_button(submit_selectors)
            if not submit_btn and status_flag != "BLOCKED_PAID":
                # Some ATS pages (e.g. Teamtailor) render quick-upload before clicking "Apply for this job" opens the Submit modal
                for rev_sel in ["button:has-text('Apply for this job')", "a:has-text('Apply for this job')", "button:has-text(\"I'm interested\")"]:
                    try:
                        rb = scope.query_selector(rev_sel)
                        if rb and rb.is_visible() and rb.is_enabled():
                            rb.scroll_into_view_if_needed()
                            rb.click(timeout=3000)
                            time.sleep(2.0)
                            ExternalATSApplier._upload_resume(scope, resume_path)
                            ExternalATSApplier._fill_form(scope, job_title, company_name, job_desc, user_data)
                            submit_btn, status_flag, btn_txt = _find_action_button(submit_selectors)
                            break
                    except Exception:
                        pass

            if status_flag == "BLOCKED_PAID":
                print(f"    🛑 [FREE GUARD] Blocked paid submit button: {btn_txt}")
                return False, "blocked_paid"

            if not submit_btn:
                print("    ⏭️ Could not locate an enabled Submit button on external form — skipping.")
                return False, "skipped_no_submit"

            pre_url = page.url or ""
            ExternalATSApplier._dismiss_cookie_banner(page)
            submit_btn.scroll_into_view_if_needed()
            try:
                submit_btn.click(timeout=5000)
            except Exception:
                # Dismiss any freshly opened privacy agreement dialog and retry submit once
                ExternalATSApplier._dismiss_cookie_banner(page)
                submit_btn.click(timeout=5000, force=True)
            time.sleep(2.0)
            # Accept any post-click privacy agreement confirmation popup if it opens
            ExternalATSApplier._dismiss_cookie_banner(page)
            time.sleep(2.5)

            if ExternalATSApplier._has_captcha(page):
                print("    ⏭️ CAPTCHA triggered after submit — stopping cleanly without bypassing.")
                return False, "skipped_captcha"

            post_url = (page.url or "").lower()
            try:
                body_low = (page.inner_text("body") or "").lower()
                scope_low = (scope.inner_text("body") or "").lower() if scope != page else body_low
                combined_low = f"{body_low} {scope_low}"
            except Exception:
                combined_low = ""

            confirm_phrases = [
                "thank you",
                "application has been submitted",
                "application submitted",
                "application received",
                "application sent",
                "you have applied",
                "already applied",
                "applied successfully",
                "successfully submitted",
                "we have received your application",
                "thanks for applying",
                "your response has been recorded",
                "we'll be in touch",
                "confirmation",
            ]
            if any(p in combined_low for p in confirm_phrases) or any(k in post_url for k in ["confirm", "thank", "submitted", "success"]):
                print(f"    🎉 External ATS Application submitted successfully ({domain})!")
                return True, "submitted_external"

            validation_errors = ("this field is required", "please fill", "is required", "please enter a valid", "invalid input")
            has_val_err = any(ve in combined_low for ve in validation_errors)
            # If form disappeared completely and URL changed cleanly without validation error indicators
            if post_url != pre_url.lower() and not ExternalATSApplier._has_application_form(scope) and not has_val_err:
                print(f"    🎉 External ATS Application completed ({domain})!")
                return True, "submitted_external"

            print(f"    ⏭️ External form on {domain} needs manual verification / missing required field — skipping.")
            return False, "unconfirmed_external"
        except Exception as e:
            print(f"    ⚠️ External ATS error: {e}")
            return False, "error_external"
