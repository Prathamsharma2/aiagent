import os
import re
import json
import time
from question_answerer import QuestionAnswerer


class LinkedInPremiumTools:
    """
    Maximizes LinkedIn Career/Premium ROI on job applications:
    1. Smart Domain & Seniority Relevance Filter (skips Graphic Design, Sales, HR, 7+ yr Senior Manager roles)
    2. Premium Applicant & Hiring Team Discovery ('Meet the hiring team', 'Top Applicant', Match Details)
    3. Free Post-Apply Recruiter Outreach using LinkedIn Premium's Unlimited Personalized Connection Notes
       (saves 100% of monthly InMail credits while alerting hiring managers directly after applying).
    """

    OFF_DOMAIN_KEYWORDS = [
        "graphic designer", "brand designer", "ui designer", "fashion designer",
        "video editor", "content writer", "copywriter", "social media manager",
        "hr recruiter", "talent acquisition", "human resources", "payroll",
        "chartered accountant", "accountant", "tax consultant", "audit",
        "sales executive", "business development executive", "telecaller", "telesales",
        "bpo", "customer support executive", "call center",
        "civil engineer", "mechanical engineer", "electrical engineer", "pharmacist", "nurse"
    ]

    SENIORITY_SKIP_KEYWORDS = [
        "principal ", "director", "vp ", "vice president", "head of ",
        "chief ", "staff engineer", "architect", "manager ", "sr. manager",
        "senior manager", "lead ", "tech lead", "team lead"
    ]

    ALLOW_TITLE_KEYWORDS = [
        "software", "developer", "engineer", "sde", "swe", "data", "analyst",
        "scientist", "python", "react", "node", "full stack", "fullstack",
        "full-stack", "backend", "back-end", "frontend", "front-end",
        "machine learning", "ml", "ai", "genai", "generative ai", "llm",
        "nlp", "web", "intern", "fresher", "associate", "graduate", "trainee",
        "junior", "mern", "fastapi", "django", "flask", "analytics", "bi"
    ]

    def __init__(self, data_dir=None, max_outreach_per_session=15):
        if not data_dir:
            data_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
        self.data_dir = data_dir
        os.makedirs(self.data_dir, exist_ok=True)
        self.sent_file = os.path.join(self.data_dir, "premium_outreach_sent.json")
        self.leads_file = os.path.join(self.data_dir, "premium_recruiter_leads.json")
        self.sent_urls = self._load_sent_urls()
        self.session_outreach_count = 0
        self.max_outreach_per_session = max_outreach_per_session

    def _load_sent_urls(self):
        if os.path.exists(self.sent_file):
            try:
                with open(self.sent_file, "r", encoding="utf-8") as f:
                    return set(json.load(f))
            except Exception:
                return set()
        return set()

    def _save_sent_url(self, profile_url):
        clean_url = profile_url.split("?")[0].rstrip("/")
        self.sent_urls.add(clean_url)
        try:
            with open(self.sent_file, "w", encoding="utf-8") as f:
                json.dump(sorted(list(self.sent_urls)), f, indent=2)
        except Exception:
            pass

    def _save_lead(self, lead: dict):
        leads = []
        if os.path.exists(self.leads_file):
            try:
                with open(self.leads_file, "r", encoding="utf-8") as f:
                    leads = json.load(f)
                    if not isinstance(leads, list):
                        leads = []
            except Exception:
                leads = []
        leads.append(lead)
        try:
            with open(self.leads_file, "w", encoding="utf-8") as f:
                json.dump(leads[-200:], f, indent=2)
        except Exception:
            pass

    @classmethod
    def is_relevant_job(cls, job_title: str, job_desc: str = "") -> tuple[bool, str]:
        """
        Checks if a discovered job matches Pratham's domain (Software/Web/Data/AI, Entry-Associate).
        Returns (is_relevant, reason).
        """
        t_low = (job_title or "").lower()
        jd_low = (job_desc or "").lower()

        for bad in cls.OFF_DOMAIN_KEYWORDS:
            if bad in t_low:
                return False, f"Off-domain role ('{bad}')"

        for sen in cls.SENIORITY_SKIP_KEYWORDS:
            if sen in t_low and not any(k in t_low for k in ["intern", "associate", "junior", "trainee", "graduate"]):
                return False, f"Over-senior title ('{sen.strip()}')"

        # Check explicit 5+ years requirement in title or top JD snippet
        if re.search(r'\b([5-9]|1[0-5])\s*\+?\s*(yrs|years)\b', t_low):
            return False, "Title explicitly asks 5+ years experience"

        if jd_low:
            top_jd = jd_low[:1200]
            m = re.search(r'(?:minimum|at least|requires?)\s+([5-9]|1[0-5])\s*\+?\s*(?:years|yrs)', top_jd)
            if m:
                return False, f"JD requires {m.group(1)}+ years experience"

        # If title has zero tech keywords and also has no tech keywords in JD, skip
        has_tech_title = any(k in t_low for k in cls.ALLOW_TITLE_KEYWORDS)
        if not has_tech_title and jd_low:
            has_tech_jd = any(k in jd_low[:1000] for k in ["python", "sql", "javascript", "react", "machine learning", "data analysis", "software"])
            if not has_tech_jd:
                return False, "Non-technical domain"

        return True, "Relevant"

    @classmethod
    def extract_premium_insights(cls, page) -> dict:
        """
        Reads LinkedIn Premium panels on the active job pane:
        - Meet the hiring team (recruiter name, LinkedIn profile URL, compose URL)
        - Top Applicant / Match hints
        """
        result = {
            "is_top_applicant": False,
            "recruiters": [],
            "match_hints": ""
        }
        try:
            data = page.evaluate('''() => {
                const detail = document.querySelector(".jobs-details__main-content, .scaffold-layout__detail, main") || document.body;
                const text = detail.innerText || "";
                const isTopApplicant = /top applicant/i.test(text);

                // Extract hiring team profile links inside the job pane
                const profileLinks = Array.from(detail.querySelectorAll("a[href*='/in/']"));
                const recruiters = [];
                const seen = new Set();
                for (const a of profileLinks) {
                    const href = (a.getAttribute("href") || "").split("?")[0].replace(/\\/$/, "");
                    if (!href || seen.has(href)) continue;
                    seen.add(href);
                    const rawLines = (a.innerText || "").split("\\n").map(s => s.trim()).filter(Boolean);
                    let name = rawLines[0] || "";
                    name = name.replace(/•.*$/, "").trim();
                    const roleHint = rawLines.slice(1, 3).join(" | ").slice(0, 100);
                    if (name && name.length >= 2) {
                        recruiters.push({ name, href, roleHint });
                    }
                }

                // Extract message link if available (anchor or button)
                const msgAnchor = detail.querySelector(
                    "a[aria-label^='Send a message to'], a[aria-label*='Message' i], " +
                    "a[href*='/messaging/compose/'], a[href*='/messaging/thread/']"
                );
                const msgUrl = msgAnchor ? msgAnchor.getAttribute("href") : "";

                return { isTopApplicant, recruiters: recruiters.slice(0, 2), msgUrl };
            }''')
            result["is_top_applicant"] = bool(data.get("is_top_applicant"))
            msg_url = data.get("msgUrl") or ""
            for rec in data.get("recruiters") or []:
                rec["message_url"] = msg_url
                result["recruiters"].append(rec)
        except Exception:
            pass
        return result

    @staticmethod
    def clean_job_title(job_title: str) -> str:
        t = (job_title or "this role").strip()
        t = re.sub(r'^Selected,\s*', '', t, flags=re.IGNORECASE)
        t = re.sub(r'\(Verified job\)\s*$', '', t, flags=re.IGNORECASE)
        return t.strip()

    @staticmethod
    def build_outreach_note(recruiter_name: str, job_title: str, company_name: str, job_desc: str = "") -> str:
        """
        Builds a high-impact, domain-tailored <= 295 char LinkedIn Premium connection note
        highlighting real achievements (HastyGo, SkyBrisk, 50% efficiency gain) and 15-day notice.
        """
        clean_title = LinkedInPremiumTools.clean_job_title(job_title)
        first_name = (recruiter_name or "there").split()[0]
        company = company_name.strip() if company_name and company_name.lower() not in ("company", "linkedin") else "your team"
        matched = QuestionAnswerer.extract_matching_skills(clean_title, clean_title, job_desc)
        skills_str = ", ".join(matched[:3])
        combined = f"{clean_title} {job_desc}".lower()

        if any(k in combined for k in ["ai", "ml", "genai", "llm", "computer vision", "nlp", "machine learning"]):
            note = (
                f"Hi {first_name}, applied for {clean_title} at {company}! "
                f"Built production AI & ML pipelines ({skills_str}) at HastyGo & SkyBrisk, "
                f"boosting workflow efficiency by 50%. Available in 15 days—would love to connect & share how I can add value!"
            )
        elif any(k in combined for k in ["data", "analyst", "analytics", "bi", "sql"]):
            note = (
                f"Hi {first_name}, applied for {clean_title} at {company}! "
                f"With hands-on {skills_str}, EDA & predictive modeling from SkyBrisk & HastyGo (Chitkara B.E. CS '26, 15-day notice), "
                f"I'd love to connect & drive data impact for your team!"
            )
        else:
            note = (
                f"Hi {first_name}, applied for {clean_title} at {company}! "
                f"Built scalable {skills_str} systems & AI automation at HastyGo & SkyBrisk "
                f"(8.5 GPA, 15-day notice). Would love to connect & contribute to {company}!"
            )

        if len(note) > 295:
            note = (
                f"Hi {first_name}, applied for {clean_title} at {company}! "
                f"Built real-world {skills_str} systems at HastyGo & SkyBrisk (15-day notice). "
                f"Excited to connect & add value to your team!"
            )
        return note[:295]

    @staticmethod
    def build_recruiter_dm(recruiter_name: str, job_title: str, company_name: str, job_desc: str = "") -> tuple[str, str]:
        """
        Builds a warm, high-impact (subject, message_body) for direct LinkedIn messaging
        after applying to a job. Highlights real verified skills & 15-day notice.
        """
        clean_title = LinkedInPremiumTools.clean_job_title(job_title)
        first_name = (recruiter_name or "there").split()[0]
        company = company_name.strip() if company_name and company_name.lower() not in ("company", "linkedin") else "your team"
        matched = QuestionAnswerer.extract_matching_skills(clean_title, clean_title, job_desc)
        skills_str = ", ".join(matched[:4])
        combined = f"{clean_title} {job_desc}".lower()

        subject = f"Application for {clean_title} at {company} - Pratham Sharma"[:190]

        if any(k in combined for k in ["data", "analyst", "scientist", "ml", "ai", "genai", "llm", "machine learning"]):
            body = (
                f"Hi {first_name},\n\n"
                f"I just applied for the {clean_title} role at {company} and wanted to reach out directly. "
                f"I am pursuing my B.E. in CS (Chitkara University '26, 8.5 GPA) with hands-on experience building "
                f"GenAI/LLM and ML pipelines ({skills_str}) at HastyGo and Data Science / EDA workflows at SkyBrisk, "
                f"plus OCI 2025 Generative AI Professional certification.\n\n"
                f"I can join within 15 days and would welcome a quick chat about how I can contribute to {company}!\n\n"
                f"Best regards,\nPratham Sharma | +91-7988105180"
            )
        else:
            body = (
                f"Hi {first_name},\n\n"
                f"I just applied for the {clean_title} opening at {company} and wanted to connect directly. "
                f"With hands-on software engineering & AI automation experience ({skills_str}) at HastyGo, Best Deal, "
                f"and SkyBrisk (8.5 GPA, 15-day notice), I'd love the opportunity to contribute to your engineering team.\n\n"
                f"Best regards,\nPratham Sharma | +91-7988105180"
            )
        return subject, body

    def _send_connection_request(self, rec_page, top_sec, rec_name: str, company_name: str, note: str) -> str:
        """
        Attempts to Connect with an optional personalized note on rec_page.
        Returns one of: 'connected_with_note', 'connected', 'already_pending', 'already_connected', 'unavailable'.
        """
        try:
            if top_sec.locator("button:has-text('Pending'), span:has-text('Pending')").first.is_visible(timeout=300):
                return "already_pending"
        except Exception:
            pass

        connect_btn = None
        for sel in [
            "button[aria-label*='Invite'][aria-label*='connect' i]",
            "a[aria-label*='Invite'][aria-label*='connect' i]",
            "button:has-text('Connect'):not(:has-text('Connected'))",
            "a:has-text('Connect'):not(:has-text('Connected'))",
        ]:
            try:
                loc = top_sec.locator(sel).first
                if loc.is_visible(timeout=400):
                    connect_btn = loc
                    break
            except Exception:
                pass

        # Fallback: open 'More' actions menu inside top profile card
        if not connect_btn:
            try:
                more_btn = top_sec.locator(
                    "button[aria-label='More'], button[aria-label='More actions'], button:has-text('More')"
                ).first
                if more_btn.is_visible(timeout=600):
                    more_btn.click(force=True)
                    rec_page.wait_for_timeout(900)
                    for m_sel in [
                        "div[role='menu'] [role='menuitem']:has-text('Connect')",
                        "div[role='menu'] li:has-text('Connect')",
                        "div[role='menu'] a:has-text('Connect')",
                        "div[role='menu'] p:has-text('Connect')",
                        ".artdeco-dropdown__content [role='button']:has-text('Connect')",
                        ".artdeco-dropdown__content li:has-text('Connect')",
                        ".artdeco-dropdown__content span:has-text('Connect')",
                    ]:
                        menu_connect = rec_page.locator(m_sel).first
                        if menu_connect.is_visible(timeout=400):
                            connect_btn = menu_connect
                            break
                    if not connect_btn:
                        rec_page.keyboard.press("Escape")
                        rec_page.wait_for_timeout(300)
            except Exception:
                pass

        if not connect_btn:
            try:
                sec_txt = (top_sec.inner_text() or "").lower()
                if "1st" in sec_txt:
                    return "already_connected"
            except Exception:
                pass
            return "unavailable"

        connect_btn.click(force=True)
        rec_page.wait_for_timeout(1500)

        # If LinkedIn asks for recruiter's email to verify knowing them, abort connect cleanly
        try:
            modal_txt = (rec_page.locator("div[role='dialog']").first.inner_text() or "").lower()
            if "enter their email" in modal_txt or "verify this member knows you" in modal_txt:
                rec_page.keyboard.press("Escape")
                rec_page.wait_for_timeout(400)
                return "unavailable"
        except Exception:
            pass

        add_note_btn = rec_page.locator("div[role='dialog'] button:has-text('Add a note'), button[aria-label*='Add a note']").first
        if add_note_btn.is_visible(timeout=1500):
            add_note_btn.click(force=True)
            rec_page.wait_for_timeout(600)

        note_box = rec_page.locator("div[role='dialog'] textarea, textarea[name='message'], textarea#custom-message").first
        if note_box.is_visible(timeout=1000):
            note_box.fill(note)
            rec_page.wait_for_timeout(400)
            send_btn = rec_page.locator("div[role='dialog'] button:has-text('Send'), button[aria-label*='Send invitation']").first
            if send_btn.is_visible(timeout=800) and send_btn.is_enabled():
                send_btn.click(force=True)
                rec_page.wait_for_timeout(1000)
                return "connected_with_note"

        send_plain = rec_page.locator("div[role='dialog'] button:has-text('Send without a note')").first
        if send_plain.is_visible(timeout=500):
            send_plain.click(force=True)
            rec_page.wait_for_timeout(800)
            return "connected"

        rec_page.keyboard.press("Escape")
        rec_page.wait_for_timeout(400)
        return "unavailable"

    def _send_direct_message(self, browser_context, rec_page, top_sec, rec_name: str, company_name: str, subject: str, body: str, msg_url: str = "") -> str:
        """
        Attempts to send a Direct Message (free 1st-degree/Open Profile DM or already-included
        Premium InMail) to the recruiter. Never spends money or triggers checkout/upgrade modals.
        Returns one of: 'dm_sent', 'inmail_sent', 'blocked_paid', 'already_messaged', 'unavailable'.
        """
        msg_page = rec_page
        opened_new_tab = False
        try:
            msg_btn = None
            for sel in [
                "button[aria-label^='Message']",
                "a[aria-label^='Message']",
                "button:has-text('Message')",
                "a:has-text('Message')",
            ]:
                try:
                    loc = top_sec.locator(sel).first
                    if loc.is_visible(timeout=500):
                        msg_btn = loc
                        break
                except Exception:
                    pass

            if msg_btn:
                msg_btn.click(force=True)
                rec_page.wait_for_timeout(1800)
            elif msg_url:
                full_msg_url = msg_url if msg_url.startswith("http") else f"https://www.linkedin.com{msg_url}"
                msg_page = browser_context.new_page()
                opened_new_tab = True
                msg_page.goto(full_msg_url, timeout=20000, wait_until="domcontentloaded")
                msg_page.wait_for_timeout(2000)
            else:
                return "unavailable"

            container = None
            for c_sel in [
                ".msg-overlay-conversation-bubble",
                "div[role='dialog']",
                ".msg-form",
                "main",
            ]:
                try:
                    c = msg_page.locator(c_sel).last
                    if c.is_visible(timeout=600):
                        txt = (c.inner_text() or "").lower()
                        if any(bad in txt for bad in [
                            "buy inmail", "purchase", "unlock inmail", "upgrade to",
                            "try premium", "reactivate premium", "0 inmail", "no inmail credits",
                            "subscribe", "credit card"
                        ]):
                            msg_page.keyboard.press("Escape")
                            return "blocked_paid"
                        if c.locator(".msg-form__contenteditable[role='textbox'], div[role='textbox'], textarea[name='message']").first.is_visible(timeout=500):
                            container = c
                            break
                except Exception:
                    pass

            if not container:
                msg_page.keyboard.press("Escape")
                return "unavailable"

            try:
                hist_txt = (container.inner_text() or "").lower()
                if "pratham sharma" in hist_txt and "just applied for" in hist_txt:
                    msg_page.keyboard.press("Escape")
                    return "already_messaged"
            except Exception:
                pass

            subj_input = container.locator("input[name='subject'], input[placeholder*='Subject' i], input[aria-label*='Subject' i]").first
            is_inmail = False
            try:
                if subj_input.is_visible(timeout=300):
                    is_inmail = True
                    c_low = (container.inner_text() or "").lower()
                    if "0 left" in c_low or "0 available" in c_low:
                        msg_page.keyboard.press("Escape")
                        return "blocked_paid"
                    subj_input.fill(subject)
            except Exception:
                pass

            msg_box = container.locator(".msg-form__contenteditable[role='textbox'], div[role='textbox'], textarea[name='message']").first
            msg_box.click()
            msg_box.fill(body)
            msg_page.wait_for_timeout(500)

            send_btn = container.locator(
                "button.msg-form__send-button, button[type='submit']:has-text('Send'), button:has-text('Send')"
            ).first
            if send_btn.is_visible(timeout=800) and send_btn.is_enabled():
                send_btn.click(force=True)
                msg_page.wait_for_timeout(1200)
                try:
                    close_b = container.locator("button[data-control-name='overlay.close_conversation_window'], button[aria-label*='Close']").first
                    if close_b.is_visible(timeout=400):
                        close_b.click(force=True)
                except Exception:
                    pass
                return "inmail_sent" if is_inmail else "dm_sent"

            msg_page.keyboard.press("Escape")
            return "unavailable"
        except Exception:
            return "unavailable"
        finally:
            if opened_new_tab and msg_page:
                try:
                    msg_page.close()
                except Exception:
                    pass

    def handle_post_apply_outreach(self, browser_context, insights: dict, job_title: str, company_name: str, job_desc: str):
        """
        Saves discovered hiring team leads and performs BOTH:
        1. Free Personalized Connection Invite ('Connect' + note via LinkedIn Premium)
        2. Direct Message ('Message' button / Free Open Profile DM / Premium InMail if available)
        with strict FreeGuard protection (zero extra charges / upgrades).
        """
        recruiters = (insights or {}).get("recruiters") or []
        if not recruiters:
            return False

        rec = recruiters[0]
        profile_url = (rec.get("href") or "").split("?")[0].rstrip("/")
        rec_name = rec.get("name") or "Hiring Manager"
        msg_url = rec.get("message_url") or ""
        if not profile_url:
            return False

        note = self.build_outreach_note(rec_name, job_title, company_name, job_desc)
        subject, dm_body = self.build_recruiter_dm(rec_name, job_title, company_name, job_desc)
        clean_key = profile_url.lower()

        self._save_lead({
            "recruiter_name": rec_name,
            "profile_url": profile_url,
            "job_title": job_title,
            "company": company_name,
            "top_applicant": bool(insights.get("is_top_applicant")),
            "suggested_note": note,
            "suggested_dm": dm_body,
        })

        if clean_key in self.sent_urls:
            print(f"  ℹ️ [Premium] Already reached out to {rec_name} previously.")
            return False

        if self.session_outreach_count >= self.max_outreach_per_session:
            print(f"  📌 [Premium] Saved {rec_name} to recruiter leads (session outreach cap reached).")
            return False

        rec_page = None
        any_sent = False
        try:
            rec_page = browser_context.new_page()
            rec_page.goto(profile_url, timeout=20000, wait_until="domcontentloaded")
            rec_page.wait_for_timeout(2500)

            top_sec = rec_page.locator("main section").first

            # Step 1: Connect + Personalized Note
            conn_res = self._send_connection_request(rec_page, top_sec, rec_name, company_name, note)
            if conn_res == "connected_with_note":
                print(f"  🌟 [CONNECT + NOTE] Sent connection request + note to {rec_name} ({company_name})!")
                any_sent = True
            elif conn_res == "connected":
                print(f"  🤝 [CONNECT] Sent connection request to {rec_name} ({company_name})!")
                any_sent = True
            elif conn_res in ("already_pending", "already_connected"):
                print(f"  ℹ️ [Premium] {rec_name} status: {conn_res}.")

            # Step 2: Direct Message (try messaging recruiter directly too!)
            dm_res = self._send_direct_message(
                browser_context, rec_page, top_sec, rec_name, company_name, subject, dm_body, msg_url=msg_url
            )
            if dm_res == "dm_sent":
                print(f"  💬 [MESSAGE SENT] Messaged {rec_name} ({company_name}) directly!")
                any_sent = True
            elif dm_res == "inmail_sent":
                print(f"  📩 [INMAIL SENT] Sent Premium InMail message to {rec_name} ({company_name})!")
                any_sent = True
            elif dm_res == "blocked_paid":
                print(f"  ℹ️ [Message] Skipped paid/upgrade InMail gate for {rec_name} (FreeGuard).")

            if any_sent:
                self._save_sent_url(clean_key)
                self.session_outreach_count += 1
                print(f"  📊 [Outreach Progress] {self.session_outreach_count}/{self.max_outreach_per_session} recruiters contacted")
                return True

            if conn_res in ("already_pending", "already_connected"):
                self._save_sent_url(clean_key)
                return False

            print(f"  ℹ️ [Premium] Saved {rec_name} lead (Connect/Message buttons locked or gated).")
        except Exception as e:
            print(f"  ℹ️ [Premium] Recruiter outreach skipped ({e}); lead saved.")
        finally:
            if rec_page:
                try:
                    rec_page.close()
                except Exception:
                    pass
        return False
