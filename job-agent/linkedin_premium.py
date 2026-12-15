import os
import re
import json
import time
from question_answerer import QuestionAnswerer
from profile_loader import load_profile
from storage import JobDatabase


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
        "junior", "mern", "fastapi", "django", "flask", "analytics", "bi",
        "artificial intelligence", "deep learning", "data science", "computer vision"
    ]

    def __init__(self, data_dir=None, max_outreach_per_session=None):
        if not data_dir:
            data_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
        self.data_dir = data_dir
        os.makedirs(self.data_dir, exist_ok=True)
        safety = load_profile().get("safety", {})
        self.db = JobDatabase(data_dir=self.data_dir)
        self.sent_file = os.path.join(self.data_dir, "premium_outreach_sent.json")
        self.leads_file = os.path.join(self.data_dir, "premium_recruiter_leads.json")
        self.sent_urls = self._load_sent_urls()
        self.session_outreach_count = 0
        self.max_outreach_per_session = (
            max_outreach_per_session if max_outreach_per_session is not None
            else int(safety.get("max_daily_recruiter_outreach", 8))
        )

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

                // Extract hiring team profile links inside the job pane (excluding self profile)
                const profileLinks = Array.from(detail.querySelectorAll("a[href*='/in/']"));
                const recruiters = [];
                const seen = new Set();
                for (const a of profileLinks) {
                    const href = (a.getAttribute("href") || "").split("?")[0].replace(/\\/$/, "");
                    if (!href || seen.has(href) || href.toLowerCase().includes("prathamsharma2")) continue;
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
    def _analyze_job_for_outreach(job_title: str, company_name: str, job_desc: str = "") -> dict:
        """
        Deeply analyzes the job title and description to match Pratham's exact relevant
        tech stack, domain experience, and achievements from Pratham_Sharma_Resume_Gaps_Reduced.pdf.
        """
        clean_title = LinkedInPremiumTools.clean_job_title(job_title)
        company = company_name.strip() if company_name and company_name.lower() not in ("company", "linkedin", "unknown company") else "your team"
        combined = f"{clean_title} {job_desc or ''}".lower()

        resume_tech = [
            ("Python", ["python"]),
            ("SQL", ["sql", "mysql"]),
            ("PostgreSQL", ["postgresql", "postgres"]),
            ("PyTorch", ["pytorch"]),
            ("TensorFlow", ["tensorflow"]),
            ("Scikit-learn", ["scikit-learn", "sklearn", "scikit"]),
            ("Pandas", ["pandas"]),
            ("NumPy", ["numpy"]),
            ("LangChain", ["langchain", "langgraph"]),
            ("Hugging Face", ["hugging face", "huggingface", "transformers"]),
            ("OpenCV", ["opencv"]),
            ("NLP", ["nlp", "natural language"]),
            ("Computer Vision", ["computer vision"]),
            ("Generative AI / LLMs", ["genai", "generative ai", "llm", "rag", "agentic"]),
            ("Power BI", ["power bi", "powerbi"]),
            ("Tableau", ["tableau"]),
            ("FastAPI", ["fastapi"]),
            ("Django", ["django"]),
            ("Flask", ["flask"]),
            ("React.js", ["react"]),
            ("Next.js", ["next.js", "nextjs"]),
            ("Node.js", ["node.js", "nodejs"]),
            ("Supabase", ["supabase"]),
            ("MongoDB", ["mongodb"]),
            ("n8n", ["n8n"]),
        ]
        matched_skills = [label for label, aliases in resume_tech if any(a in combined for a in aliases)]
        if not matched_skills:
            if any(k in combined for k in ["data", "analyst", "analytics", "bi"]):
                matched_skills = ["Python", "SQL", "Pandas", "Power BI", "Scikit-learn"]
            elif any(k in combined for k in ["ai", "ml", "machine learning", "scientist", "llm"]):
                matched_skills = ["Python", "PyTorch", "TensorFlow", "Scikit-learn", "LangChain"]
            else:
                matched_skills = ["Python", "FastAPI", "Django", "React.js", "SQL"]

        # Choose track-specific focus & proof from Pratham's verified resume
        is_genai = any(k in combined for k in ["genai", "generative ai", "llm", "rag", "langchain", "agentic", "prompt"])
        is_cv = any(k in combined for k in ["computer vision", "opencv", "image processing", "object detection"])
        is_analytics = any(k in combined for k in ["analyst", "analytics", "power bi", "powerbi", "tableau", "dashboard", "reporting", "bi ", "mis", "excel", "etl"])
        is_ml = any(k in combined for k in ["data scientist", "machine learning", "deep learning", "ml ", "predictive", "forecasting", "pytorch", "tensorflow", "scikit"])

        if is_genai:
            focus = "Generative AI, LLM workflows, and agentic pipelines"
            proof = (
                "At HastyGo, I built a GenAI medical assistant for patient insights and fine-tuned LLMs & ML models on "
                "real healthcare datasets, and also created the Nexora AI Automation Suite (LangChain, Pinecone, FastAPI) "
                "achieving a 50% workflow efficiency gain alongside my OCI 2025 Generative AI Professional certification."
            )
            short_hook = "Built a GenAI assistant & fine-tuned LLMs at HastyGo + Nexora (50% efficiency gain, OCI GenAI Certified)"
        elif is_cv:
            focus = "Computer Vision and deep learning models"
            proof = (
                "I bring hands-on experience building ML & vision models with OpenCV, PyTorch, and TensorFlow across "
                "HastyGo and SkyBrisk, translating real datasets into reliable production pipelines."
            )
            short_hook = "Built production ML & vision workflows at HastyGo & SkyBrisk"
        elif is_analytics and not is_ml:
            focus = "data cleaning, SQL/EDA analytics, and actionable BI reporting"
            proof = (
                "During my Data Science Internship at SkyBrisk, I performed end-to-end preprocessing, cleaning, and EDA "
                "using Python, Pandas, NumPy, and SQL and turned findings into decision-ready visualizations & reports "
                "(backed by Deloitte Data Analytics, TATA Data Visualisation, and LinkedIn Learning Data Analytics)."
            )
            short_hook = "Hands-on EDA, SQL & BI reporting from SkyBrisk + Deloitte/TATA Data Analytics"
        elif is_ml:
            focus = "machine learning, EDA, and predictive modeling"
            proof = (
                "At SkyBrisk (Data Science Intern) and HastyGo (Software Engineer), I built ML prediction and pattern "
                "recognition pipelines using Python, Pandas, NumPy, Scikit-learn, and PyTorch/TensorFlow on real-world datasets."
            )
            short_hook = "Built real-world ML & predictive models at SkyBrisk & HastyGo"
        else:
            focus = "scalable backend APIs, full-stack engineering, and AI automation"
            proof = (
                "As Software Engineer at HastyGo and Founder at Best Deal, plus projects like Quikry (Python/Django, Node.js) "
                "and the AI Transport Management System (Electron.js, React, Python, Supabase — 60+ features), I ship end-to-end systems."
            )
            short_hook = "Shipped full-stack Python/React & AI systems at HastyGo, Best Deal & Quikry"

        # Detect specific industry/domain nuance from JD text
        domain_line = ""
        jd_head = (job_desc or "")[:2500].lower()
        if any(d in jd_head for d in ["healthcare", "medical", "patient", "clinical", "health"]):
            domain_line = "Your healthcare focus closely matches my work building a GenAI patient-insights assistant at HastyGo."
        elif any(d in jd_head for d in ["logistics", "transport", "fleet", "supply chain", "delivery"]):
            domain_line = "Your logistics & route-optimization domain aligns with Quikry and my AI Transport Management platform (60+ features)."
        elif any(d in jd_head for d in ["automation", "agent", "workflow"]):
            domain_line = "Your emphasis on AI workflow automation aligns directly with my Nexora automation suite and n8n/AI agent builds."
        elif any(d in jd_head for d in ["fintech", "finance", "banking", "risk", "credit"]):
            domain_line = "My TATA GenAI Data Analytics delinquency-prediction work aligns well with data-driven financial modeling."

        return {
            "clean_title": clean_title,
            "company": company,
            "matched_skills": matched_skills,
            "focus": focus,
            "proof": proof,
            "short_hook": short_hook,
            "domain_line": domain_line,
        }

    @staticmethod
    def build_outreach_note(recruiter_name: str, job_title: str, company_name: str, job_desc: str = "") -> str:
        """
        Builds a concise (<= 295 chars), JD-analyzed LinkedIn Premium connection note.
        """
        info = LinkedInPremiumTools._analyze_job_for_outreach(job_title, company_name, job_desc)
        first_name = (recruiter_name or "there").split()[0]
        skills_str = ", ".join(info["matched_skills"][:3])

        note = (
            f"Hi {first_name}, applied for {info['clean_title']} at {info['company']}! "
            f"{info['short_hook']} ({skills_str}; 15-day notice). Would love to connect!"
        )
        if len(note) > 295:
            note = (
                f"Hi {first_name}, applied for {info['clean_title']} at {info['company']}! "
                f"Hands-on with {skills_str} at HastyGo & SkyBrisk (B.E. CS '26, 15-day notice). Let's connect!"
            )
        return note[:295]

    @staticmethod
    def build_recruiter_dm(recruiter_name: str, job_title: str, company_name: str, job_desc: str = "") -> tuple[str, str]:
        """
        Analyzes the job title and description to generate a personalized, thoughtful
        (subject, message_body) tailored specifically to the role's requirements.
        """
        info = LinkedInPremiumTools._analyze_job_for_outreach(job_title, company_name, job_desc)
        first_name = (recruiter_name or "there").split()[0]
        skills_str = ", ".join(info["matched_skills"][:5])

        subject = f"Application: {info['clean_title']} at {info['company']} ({', '.join(info['matched_skills'][:3])})"[:190]

        domain_sentence = f" {info['domain_line']}" if info["domain_line"] else ""

        # Optional free local/Gemini LLM synthesis when configured
        llm_prompt = (
            f"Write ONLY a short, crisp LinkedIn Direct Message (3-4 complete sentences max, NO 'Subject:' line, start with 'Hi {first_name},', end with '+91-7988105180') "
            f"to recruiter {first_name} at {info['company']} after applying for {info['clean_title']}.\n"
            f"STRICT: Do NOT claim you worked at {info['company']}. Cite only verified facts below.\n"
            f"Matched JD skills: {skills_str}.\n"
            f"Candidate verified proof: {info['proof']}\n"
            f"Domain link: {domain_sentence}\n"
            f"Education/Availability: Chitkara B.E. CS '26 (8.5 GPA), 15-day notice, Pratham Sharma | +91-7988105180."
        )
        llm_msg = QuestionAnswerer._ask_llm_if_available(llm_prompt)
        if llm_msg:
            llm_msg = re.sub(r'^Subject:.*?\n+', '', llm_msg.strip(), flags=re.IGNORECASE).strip()
            # Ensure message ends cleanly at last complete sentence if long
            if len(llm_msg) > 60 and "[" not in llm_msg and llm_msg[-1] in ".!0123456789":
                if "pratham sharma" not in llm_msg.lower():
                    llm_msg += "\n\nBest regards,\nPratham Sharma | +91-7988105180"
                return subject, llm_msg

        body = (
            f"Hi {first_name},\n\n"
            f"I just applied for the {info['clean_title']} position at {info['company']} after reviewing the role's focus on "
            f"{info['focus']} ({skills_str}).{domain_sentence}\n\n"
            f"{info['proof']}\n\n"
            f"I am completing my B.E. in Computer Science at Chitkara University (8.5 GPA) and can join within 15 days. "
            f"Would appreciate connecting or sharing how I can add immediate value to {info['company']}!\n\n"
            f"Best regards,\nPratham Sharma | +91-7988105180"
        )
        return subject, body

    @staticmethod
    def _dismiss_profile_dialogs(page):
        """Closes any leftover invite / note / confirmation dialogs so they never block Messaging."""
        for _ in range(3):
            closed_any = False
            for d_sel in ["div[role='dialog']", "dialog", ".artdeco-modal"]:
                try:
                    for dlg in page.locator(d_sel).all():
                        if not dlg.is_visible(timeout=100):
                            continue
                        for btn_sel in [
                            "button[aria-label*='Dismiss' i]",
                            "button.artdeco-modal__dismiss",
                            "button[data-test-modal-close-btn]",
                            "button:has-text('Not now')",
                            "button:has-text('Cancel')",
                            "button:has-text('Close')",
                        ]:
                            b = dlg.locator(btn_sel).first
                            if b.is_visible(timeout=120):
                                b.click(force=True)
                                closed_any = True
                                page.wait_for_timeout(300)
                                break
                except Exception:
                    pass
            try:
                page.keyboard.press("Escape")
            except Exception:
                pass
            if not closed_any:
                break

    @staticmethod
    def _iter_roots(page):
        """Yields main page plus any accessible non-about:blank child frames (SDUI modals)."""
        yield page
        try:
            for fr in page.frames:
                if fr != page.main_frame and not fr.is_detached():
                    yield fr
        except Exception:
            pass

    @classmethod
    def _visible_dialog(cls, page, text_hint: str = ""):
        """Returns the visible dialog locator across page and SDUI iframes matching optional hint."""
        for root in cls._iter_roots(page):
            for d_sel in ["div[role='dialog']", "dialog", ".artdeco-modal"]:
                try:
                    for dlg in root.locator(d_sel).all():
                        if not dlg.is_visible(timeout=150):
                            continue
                        txt = (dlg.inner_text(timeout=150) or "").lower()
                        if not text_hint or text_hint in txt:
                            return dlg
                except Exception:
                    pass
        return None

    def _send_connection_request(self, rec_page, top_sec, rec_name: str, company_name: str, note: str) -> str:
        """
        Attempts to Connect with an optional personalized note on rec_page,
        verifies modal closure & absence of LinkedIn invitation limits, and cleans up dialogs.
        Returns: 'connected_with_note' | 'connected' | 'already_pending' | 'already_connected' | 'invite_limit' | 'unavailable'.
        """
        try:
            if top_sec.locator("button:has-text('Pending'), span:has-text('Pending')").first.is_visible(timeout=300):
                return "already_pending"
        except Exception:
            pass

        connect_btn = None

        def _is_valid_connect_el(loc):
            try:
                if not loc.is_visible(timeout=300):
                    return False
                txt = (loc.inner_text() or "").strip().lower()
                first_line = txt.split("\n")[0].strip() if txt else ""
                clean_first = re.sub(r'^[+\s]+', '', first_line)
                clean_txt = re.sub(r'^[+\s]+', '', txt)
                aria = (loc.get_attribute("aria-label") or "").strip().lower()
                combined = f"{txt} {aria}"
                if any(bad in combined for bad in [
                    "connected", "remove connection", "disconnect", "pending",
                    "mutual connection", "followers", "following"
                ]):
                    return False
                return (
                    clean_first == "connect"
                    or clean_txt == "connect"
                    or ("invite" in aria and "connect" in aria)
                    or ("connect" in aria and not txt)
                )
            except Exception:
                return False

        search_scopes = [top_sec]
        try:
            main_loc = rec_page.locator("main").first
            if main_loc.count() > 0:
                search_scopes.append(main_loc)
        except Exception:
            pass

        for scope in search_scopes:
            for sel in [
                "button[aria-label*='Invite'][aria-label*='connect' i]",
                "a[aria-label*='Invite'][aria-label*='connect' i]",
                "div[role='button'][aria-label*='Invite'][aria-label*='connect' i]",
                "button:has-text('Connect'):not(:has-text('Connected'))",
                "a:has-text('Connect'):not(:has-text('Connected'))",
            ]:
                try:
                    for loc in scope.locator(sel).all()[:4]:
                        if _is_valid_connect_el(loc):
                            connect_btn = loc
                            break
                    if connect_btn:
                        break
                except Exception:
                    pass
            if connect_btn:
                break

        # Fallback: open 'More' (...) actions menu inside top profile card / main
        if not connect_btn:
            for scope in search_scopes:
                try:
                    for more_sel in [
                        "button[aria-label='More actions']",
                        "button[aria-label='More']",
                        "button[aria-label*='More actions' i]",
                        "button[aria-label*='More' i]:not([aria-label*='notification' i]):not([aria-label*='profile' i])",
                        "button:has(svg[id*='overflow' i]), button:has(svg[data-test-icon*='overflow' i])",
                        "div[role='button'][aria-label*='More' i]",
                        "button:has-text('More')",
                    ]:
                        for more_btn in scope.locator(more_sel).all()[:3]:
                            if not more_btn.is_visible(timeout=400):
                                continue
                            more_btn.click(force=True)
                            rec_page.wait_for_timeout(900)
                            for _ in range(3):
                                for m_sel in [
                                    "[role='menu'] [aria-label*='Invite'][aria-label*='connect' i]",
                                    "[role='menu'] [role='menuitem']:has-text('Connect')",
                                    "[role='menu'] a[href*='custom-invite']",
                                    "[role='menu'] li:has-text('Connect')",
                                    "[role='menu'] a:has-text('Connect')",
                                    "[role='menu'] div:has-text('Connect')",
                                    "[role='menu'] span:has-text('Connect')",
                                    ".artdeco-dropdown__content [aria-label*='Invite'][aria-label*='connect' i]",
                                    ".artdeco-dropdown__content [role='button']:has-text('Connect')",
                                    ".artdeco-dropdown__content .artdeco-dropdown__item:has-text('Connect')",
                                    ".artdeco-dropdown__content li:has-text('Connect')",
                                    ".artdeco-dropdown__content div:has-text('Connect')",
                                    ".artdeco-dropdown__content span:has-text('Connect')",
                                    "a[href*='/preload/custom-invite/']",
                                    "main ~ div [role='button']:has-text('Connect'), div[id*='artdeco'] [role='menuitem']:has-text('Connect')",
                                ]:
                                    for root in self._iter_roots(rec_page):
                                        for menu_connect in root.locator(m_sel).all()[:5]:
                                            if _is_valid_connect_el(menu_connect):
                                                connect_btn = menu_connect
                                                break
                                        if connect_btn:
                                            break
                                    if connect_btn:
                                        break
                                if connect_btn:
                                    break
                                rec_page.wait_for_timeout(400)
                            if connect_btn:
                                break
                            rec_page.keyboard.press("Escape")
                            rec_page.wait_for_timeout(300)
                        if connect_btn:
                            break
                    if connect_btn:
                        break
                except Exception:
                    pass

        if not connect_btn:
            try:
                sec_txt = (top_sec.inner_text() or "").lower()
                if "1st" in sec_txt:
                    return "already_connected"
            except Exception:
                pass
            print(f"  🔎 [Connect Debug] {rec_name}: Connect button not visible in top card or More menu.")
            return "unavailable"

        try:
            connect_btn.click(force=True)

            # Wait up to 3.5s for the invitation dialog across main page or frames
            dlg = None
            for _ in range(7):
                rec_page.wait_for_timeout(500)
                dlg = (
                    self._visible_dialog(rec_page, "invitation")
                    or self._visible_dialog(rec_page, "add a note")
                    or self._visible_dialog(rec_page, "knows you")
                )
                if dlg:
                    break
                # Also check direct visible note controls across page/frames even if dialog role differs
                found_ctrl = False
                for root in self._iter_roots(rec_page):
                    try:
                        if root.locator("button:has-text('Add a note'), textarea#custom-message, button:has-text('Send without a note')").first.is_visible(timeout=120):
                            found_ctrl = True
                            break
                    except Exception:
                        pass
                if found_ctrl:
                    break

            if dlg:
                modal_txt = (dlg.inner_text() or "").lower()
                if any(k in modal_txt for k in ("weekly invitation limit", "invitation limit", "reached the weekly")):
                    return "invite_limit"
                if "enter their email" in modal_txt or "verify this member knows you" in modal_txt:
                    return "unavailable"

            def _click_visible_note_btn() -> bool:
                for root in self._iter_roots(rec_page):
                    for sel in [
                        "div[role='dialog'] button:has-text('Add a note')",
                        "dialog button:has-text('Add a note')",
                        ".artdeco-modal button:has-text('Add a note')",
                        "button[aria-label*='Add a note' i]",
                        "button:has-text('Add a note')",
                    ]:
                        try:
                            for b in root.locator(sel).all()[:4]:
                                if b.is_visible(timeout=200):
                                    try:
                                        b.click(timeout=1500)
                                    except Exception:
                                        b.click(force=True)
                                    return True
                        except Exception:
                            pass
                # Recursive Shadow DOM fallback across page/frames
                for root in self._iter_roots(rec_page):
                    try:
                        clicked = bool(root.evaluate("""() => {
                            const clickNote = (node) => {
                                if (!node) return false;
                                for (const el of node.querySelectorAll('button, a')) {
                                    const t = (el.innerText || el.getAttribute('aria-label') || '').trim().toLowerCase();
                                    if (t === 'add a note' || t.includes('add a note')) {
                                        el.click();
                                        return true;
                                    }
                                }
                                for (const el of node.querySelectorAll('*')) {
                                    if (el.shadowRoot && clickNote(el.shadowRoot)) return true;
                                }
                                return false;
                            };
                            return clickNote(document);
                        }"""))
                        if clicked:
                            return True
                    except Exception:
                        pass
                return False

            # Try up to 4 times to click 'Add a note' and reveal the textarea across page/frames
            note_box = None
            note_selectors = [
                "textarea#custom-message",
                "textarea[name='message']",
                "div[role='dialog'] textarea",
                "dialog textarea",
                ".artdeco-modal textarea",
                "textarea[placeholder*='note' i]",
            ]
            for _ in range(4):
                for root in self._iter_roots(rec_page):
                    for ns in note_selectors:
                        try:
                            cand = root.locator(ns).first
                            if cand.is_visible(timeout=200):
                                note_box = cand
                                break
                        except Exception:
                            pass
                    if note_box:
                        break
                if note_box:
                    break
                if _click_visible_note_btn():
                    rec_page.wait_for_timeout(800)
                else:
                    rec_page.wait_for_timeout(450)

            if note_box:
                note_box.click()
                note_box.fill("")
                note_box.fill(note)
                try:
                    # Trigger native input/change events (and keyboard fallback if React kept value empty)
                    if len((note_box.input_value() or "").strip()) < 5:
                        note_box.click()
                        rec_page.keyboard.insert_text(note)
                    note_box.evaluate("el => { el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); }")
                except Exception:
                    pass
                rec_page.wait_for_timeout(500)

                send_selectors = [
                    "div[role='dialog'] button[aria-label*='Send invitation' i]",
                    "div[role='dialog'] button[aria-label*='Send now' i]",
                    "div[role='dialog'] button:has-text('Send'):not(:has-text('without'))",
                    "dialog button:has-text('Send'):not(:has-text('without'))",
                    ".artdeco-modal button[aria-label*='Send invitation' i]",
                    ".artdeco-modal button:has-text('Send'):not(:has-text('without'))",
                    "button[aria-label*='Send invitation' i]",
                    "button[aria-label*='Send now' i]",
                    "button[aria-label='Send' i]",
                    "button:has-text('Send'):not(:has-text('without')):not(:has-text('message'))",
                ]
                for attempt_idx in range(2):
                    for root in self._iter_roots(rec_page):
                        for ss in send_selectors:
                            try:
                                for sb in root.locator(ss).all()[:4]:
                                    if not sb.is_visible(timeout=250):
                                        continue
                                    sb_txt = (sb.inner_text() or "").strip().lower()
                                    sb_aria = (sb.get_attribute("aria-label") or "").strip().lower()
                                    if "without" in sb_txt or "without" in sb_aria:
                                        continue
                                    if ss.startswith("button:has-text") and sb_txt not in ("send", "send invitation", "send now"):
                                        continue
                                    if sb.is_enabled():
                                        try:
                                            sb.click(timeout=1500)
                                        except Exception:
                                            sb.click(force=True)
                                        rec_page.wait_for_timeout(1500)
                                        if not self._visible_dialog(rec_page, "invitation") and not self._visible_dialog(rec_page, "add a note"):
                                            return "connected_with_note"
                                        rec_page.wait_for_timeout(800)
                                        if not self._visible_dialog(rec_page, "invitation") and not self._visible_dialog(rec_page, "add a note"):
                                            return "connected_with_note"
                            except Exception:
                                pass
                    # If first pass failed (e.g. React still disabled Send), re-type note with keyboard on retry
                    if attempt_idx == 0:
                        try:
                            note_box.click()
                            note_box.press("ControlOrMeta+a")
                            note_box.press("Backspace")
                            rec_page.keyboard.insert_text(note)
                            rec_page.wait_for_timeout(500)
                        except Exception:
                            pass
                print(f"  🔎 [Connect Debug] {rec_name}: Filled note textarea but Send button unavailable or modal stayed open.")
            else:
                print(f"  🔎 [Connect Debug] {rec_name}: Clicked Connect, but Add a note textarea did not open.")

            # Only send without a note if 'Add a note' was genuinely not offered on this profile
            has_add_note = False
            for root in self._iter_roots(rec_page):
                try:
                    if root.locator("button:has-text('Add a note')").first.is_visible(timeout=200):
                        has_add_note = True
                        break
                except Exception:
                    pass
            if not note_box and not has_add_note:
                for root in self._iter_roots(rec_page):
                    sent_plain = False
                    for p_sel in [
                        "div[role='dialog'] button:has-text('Send without a note')",
                        "dialog button:has-text('Send without a note')",
                        "button:has-text('Send without a note')",
                    ]:
                        try:
                            send_plain = root.locator(p_sel).first
                            if send_plain.is_visible(timeout=400) and send_plain.is_enabled():
                                send_plain.click(timeout=1500)
                                rec_page.wait_for_timeout(1200)
                                if not self._visible_dialog(rec_page, "invitation"):
                                    return "connected"
                                sent_plain = True
                                break
                        except Exception:
                            pass
                    if sent_plain:
                        break

            # Direct Pending state confirmation on top card even if LinkedIn sent immediately without dialog
            try:
                if top_sec.locator("button:has-text('Pending'), span:has-text('Pending')").first.is_visible(timeout=400):
                    return "connected"
            except Exception:
                pass
            print(f"  🔎 [Connect Debug] {rec_name}: Invitation flow did not confirm Pending or modal closure.")
            return "unavailable"
        finally:
            self._dismiss_profile_dialogs(rec_page)

    def _close_open_chat_bubbles(self, page):
        """Closes previously open right-hand chat bubbles so newly opened recruiter box cannot be confused with old chats."""
        try:
            for close_sel in [
                "button[data-control-name='overlay.close_conversation_window']",
                ".msg-overlay-conversation-bubble button[aria-label*='Close' i]",
            ]:
                for cb in page.locator(close_sel).all()[:6]:
                    if cb.is_visible(timeout=100):
                        cb.click(force=True)
                        page.wait_for_timeout(150)
        except Exception:
            pass

    def _send_direct_message(self, browser_context, rec_page, top_sec, rec_name: str, company_name: str, subject: str, body: str, msg_url: str = "") -> str:
        """
        Attempts to send a Direct Message / included Premium InMail with strict verification:
        - Clears stray invite modals & pre-existing chat popups first
        - Populates React contenteditable reliably (fill + insert_text fallback)
        - Verifies composer cleared or message appeared in thread AFTER clicking Send (never claims false success!)
        Returns: 'dm_sent' | 'inmail_sent' | 'blocked_paid' | 'connection_required' | 'already_messaged' | 'failed_unconfirmed' | 'unavailable'.
        """
        msg_page = rec_page
        opened_new_tab = False
        first_name_low = (rec_name or "").split()[0].lower() if rec_name else ""
        try:
            # Ensure no leftover Connect modal sits above the Message button
            self._dismiss_profile_dialogs(rec_page)
            self._close_open_chat_bubbles(rec_page)

            msg_btn = None
            for sel in [
                "button[aria-label^='Message']",
                "a[aria-label^='Message']",
                "button:has-text('Message')",
                "a:has-text('Message')",
            ]:
                try:
                    for loc in top_sec.locator(sel).all()[:4]:
                        if loc.is_visible(timeout=400):
                            msg_btn = loc
                            break
                    if msg_btn:
                        break
                except Exception:
                    pass

            if msg_btn:
                if not msg_btn.is_enabled():
                    return "connection_required"
                msg_btn.click(force=True)
                rec_page.wait_for_timeout(2000)
            elif msg_url:
                full_msg_url = msg_url if msg_url.startswith("http") else f"https://www.linkedin.com{msg_url}"
                msg_page = browser_context.new_page()
                opened_new_tab = True
                msg_page.goto(full_msg_url, timeout=20000, wait_until="domcontentloaded")
                msg_page.wait_for_timeout(2200)
            else:
                return "unavailable"

            container = None
            for _ in range(3):
                for c_sel in [
                    ".msg-overlay-conversation-bubble",
                    "div[role='dialog']:has(.msg-form__contenteditable, [role='textbox'], textarea[name='message'])",
                    ".msg-form",
                    "main:has(.msg-form__contenteditable, textarea[name='message'])",
                ]:
                    try:
                        for c in msg_page.locator(c_sel).all():
                            if not c.is_visible(timeout=400):
                                continue
                            txt = (c.inner_text() or "").lower()
                            if "add a note to your invitation" in txt:
                                continue
                            has_editable_tb = False
                            try:
                                tb_probe = c.locator(
                                    ".msg-form__contenteditable, div[role='textbox'], textarea[name='message']"
                                ).first
                                has_editable_tb = tb_probe.count() > 0 and tb_probe.is_visible(timeout=250)
                            except Exception:
                                has_editable_tb = False
                            strict_paywall = any(bad in txt for bad in [
                                "0 inmail", "0 left", "0 available", "no inmail credits",
                                "out of inmail", "buy inmail credits", "purchase inmail",
                                "unlock inmail"
                            ])
                            soft_paywall = (not has_editable_tb) and any(bad in txt for bad in [
                                "buy inmail", "purchase", "upgrade to",
                                "try premium", "reactivate premium", "subscribe", "credit card"
                            ])
                            if strict_paywall or soft_paywall:
                                msg_page.keyboard.press("Escape")
                                return "blocked_paid"
                            # Skip stale/unrelated chat bubbles belonging to a different person
                            if first_name_low and len(first_name_low) >= 3:
                                hdr_low = ""
                                for hsel in ("header", "h2", "h3", ".msg-overlay-bubble-header__title", ".msg-entity-lockup__entity-title"):
                                    try:
                                        hl = c.locator(hsel).first
                                        if hl.is_visible(timeout=100):
                                            hdr_low += " " + (hl.inner_text() or "").lower()
                                    except Exception:
                                        pass
                                if hdr_low.strip() and first_name_low not in hdr_low and "new message" not in hdr_low and "inmail" not in hdr_low:
                                    continue
                            tb = c.locator(".msg-form__contenteditable[role='textbox'], div[role='textbox'], textarea[name='message']").first
                            if tb.is_visible(timeout=300):
                                container = c
                                break
                        if container:
                            break
                    except Exception:
                        pass
                if container:
                    break
                msg_page.wait_for_timeout(600)

            if not container:
                # Check if an upgrade / connection-required modal appeared instead
                dlg = self._visible_dialog(msg_page)
                if dlg:
                    dt = (dlg.inner_text() or "").lower()
                    if any(k in dt for k in ("buy inmail", "upgrade", "premium", "credits")):
                        msg_page.keyboard.press("Escape")
                        return "blocked_paid"
                    if "connect" in dt or "1st" in dt:
                        msg_page.keyboard.press("Escape")
                        return "connection_required"
                msg_page.keyboard.press("Escape")
                return "unavailable"

            try:
                hist_txt = (container.inner_text() or "").lower()
                if "pratham sharma" in hist_txt and "just applied for" in hist_txt and company_name.lower() in hist_txt:
                    msg_page.keyboard.press("Escape")
                    return "already_messaged"
                # If messaging an unrelated thread accidentally, abort cleanly
                if first_name_low and len(first_name_low) >= 3:
                    hdr_txt = ""
                    for hsel in ("header", "h2", "h3", ".msg-overlay-bubble-header__title", ".msg-entity-lockup__entity-title"):
                        try:
                            hl = container.locator(hsel).first
                            if hl.is_visible(timeout=100):
                                hdr_txt += " " + (hl.inner_text() or "").lower()
                        except Exception:
                            pass
                    if hdr_txt.strip() and first_name_low not in hdr_txt and "new message" not in hdr_txt and "inmail" not in hdr_txt:
                        print(f"  ⚠️ [DM Safety] Open chat header '{hdr_txt.strip()[:40]}' != recruiter '{rec_name}' — skipping to avoid misdirected DM.")
                        return "unavailable"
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
            msg_box.click(force=True)
            msg_page.wait_for_timeout(200)
            try:
                msg_box.fill("")
                msg_box.fill(body)
            except Exception:
                pass
            msg_page.wait_for_timeout(250)

            # Fallback for React/ProseMirror contenteditable if .fill() didn't populate state
            try:
                entered = (msg_box.inner_text() or "").strip() if msg_box.evaluate("el => el.tagName.toLowerCase()") != "textarea" else (msg_box.input_value() or "").strip()
            except Exception:
                entered = ""
            if len(entered) < 15:
                msg_box.click(force=True)
                try:
                    msg_page.keyboard.insert_text(body)
                except Exception:
                    msg_page.keyboard.type(body[:400])
                msg_page.wait_for_timeout(300)

            send_btn = container.locator(
                "button.msg-form__send-button, button[type='submit']:has-text('Send'), "
                "form button:has-text('Send'):not(:has-text('without a note')), "
                "button[aria-label='Send']:not(:has-text('without a note'))"
            ).first
            if not (send_btn.is_visible(timeout=800) and send_btn.is_enabled()):
                msg_page.keyboard.press("Escape")
                return "unavailable"

            send_btn.click(force=True)
            msg_page.wait_for_timeout(1500)

            # POST-SEND VERIFICATION: confirm delivery before claiming sent!
            snippet = body.strip().splitlines()[0][:28].lower()
            verified = False
            for _ in range(4):
                try:
                    page_err = (msg_page.locator("[role='alert'], .artdeco-inline-feedback--error, .msg-s-event-listitem--error").first.inner_text(timeout=150) or "").lower()
                    if any(err in page_err for err in ("couldn't be sent", "failed to send", "unable to send", "something went wrong", "message limit")):
                        print(f"  ❌ [DM Error] LinkedIn rejected message: {page_err[:80]}")
                        return "failed_unconfirmed"
                except Exception:
                    pass

                # Signal 1: InMail dialog closed or composer disappeared
                try:
                    if not msg_box.is_visible(timeout=200):
                        verified = True
                        break
                except Exception:
                    verified = True
                    break

                # Signal 2: Composer cleared after Send
                try:
                    rem = (msg_box.inner_text() or "").strip() if msg_box.evaluate("el => el.tagName.toLowerCase()") != "textarea" else (msg_box.input_value() or "").strip()
                    if len(rem) == 0:
                        verified = True
                        break
                except Exception:
                    pass

                # Signal 3: Sent snippet visible inside thread list
                try:
                    list_txt = (container.locator(".msg-s-message-list, .msg-s-message-list-container").first.inner_text(timeout=150) or "").lower()
                    if snippet and snippet in list_txt:
                        verified = True
                        break
                except Exception:
                    pass

                msg_page.wait_for_timeout(450)

            if not verified:
                print(f"  ⚠️ [DM Unconfirmed] Clicked Send for {rec_name} but composer did not clear / message not confirmed in thread.")
                return "failed_unconfirmed"

            try:
                close_b = container.locator("button[data-control-name='overlay.close_conversation_window'], button[aria-label*='Close']").first
                if close_b.is_visible(timeout=400):
                    close_b.click(force=True)
            except Exception:
                pass
            return "inmail_sent" if is_inmail else "dm_sent"
        except Exception as e:
            print(f"  ⚠️ [DM Exception] {rec_name}: {e}")
            return "unavailable"
        finally:
            if opened_new_tab and msg_page:
                try:
                    msg_page.close()
                except Exception:
                    pass

    def handle_post_apply_outreach(
        self,
        browser_context,
        insights: dict,
        job_title: str,
        company_name: str,
        job_desc: str,
        match_score: int = 100,
        outreach_mode: str = None,
    ):
        """
        Saves discovered hiring team leads and performs safety-gated outreach:
        - Requires match_score >= min_match_score_for_outreach (default 70)
        - Enforces daily cap via SQLite JobDatabase (`max_daily_recruiter_outreach`)
        - In `semi_auto` mode, writes ready-to-review draft to `data/outreach_drafts.md` instead of auto-sending.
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

        safety = load_profile().get("safety", {})
        min_score = int(safety.get("min_match_score_for_outreach", 70))
        max_daily = int(safety.get("max_daily_recruiter_outreach", 8))
        eff_mode = outreach_mode or safety.get("outreach_mode", "auto")

        note = self.build_outreach_note(rec_name, job_title, company_name, job_desc)
        subject, dm_body = self.build_recruiter_dm(rec_name, job_title, company_name, job_desc)
        clean_key = profile_url.lower()

        self._save_lead({
            "recruiter_name": rec_name,
            "profile_url": profile_url,
            "job_title": job_title,
            "company": company_name,
            "match_score": match_score,
            "top_applicant": bool(insights.get("is_top_applicant")),
            "suggested_note": note,
            "suggested_dm": dm_body,
        })

        if match_score < min_score:
            print(f"  🛡️ [Outreach Guard] Skipped auto-DM to {rec_name}: match {match_score} < {min_score} threshold.")
            return False

        if clean_key in self.sent_urls:
            print(f"  ℹ️ [Premium] Already reached out to {rec_name} previously.")
            return False

        if eff_mode == "semi_auto":
            self.db.record_outreach(
                profile_url=clean_key,
                recruiter_name=rec_name,
                company=company_name,
                job_title=job_title,
                action_type="draft",
                note_text=note,
                dm_text=dm_body,
                status="draft",
            )
            print(f"  📝 [Semi-Auto] Saved personalized note & DM draft for {rec_name} -> data/outreach_drafts.md")
            return False

        # Ensure daily rollover happens cleanly if run spans midnight or starts on a new day
        self.db.ensure_daily_rollover()
        today_sent = self.db.get_today_outreach_count()
        if today_sent >= max_daily or self.session_outreach_count >= self.max_outreach_per_session:
            self.db.record_outreach(
                profile_url=clean_key,
                recruiter_name=rec_name,
                company=company_name,
                job_title=job_title,
                action_type="cap_deferred",
                note_text=note,
                dm_text=dm_body,
                status="draft",
            )
            print(f"  🛡️ [Outreach Guard] Daily cap reached ({today_sent}/{max_daily}). Saved {rec_name} draft to outreach_drafts.md.")
            return False

        rec_page = None
        conn_sent = False
        dm_sent = False
        conn_res = "unavailable"
        dm_res = "unavailable"
        try:
            rec_page = browser_context.new_page()
            rec_page.goto(profile_url, timeout=20000, wait_until="domcontentloaded")

            # Wait up to ~5.0s for strong LinkedIn SPA top profile card / action buttons to hydrate.
            # Never match weak fallback banners inside the wait loop — wait for real profile actions or h1+buttons.
            top_sec = None
            strong_selectors = [
                "main section:has(button[aria-label*='Invite'][aria-label*='connect' i])",
                "main section:has(button:has-text('Connect'))",
                "main section:has(button:has-text('Pending'))",
                "main section:has(button[aria-label^='Message' i])",
                "main div[componentkey]:has(button[aria-label*='connect' i], button:has-text('Connect'), button:has-text('Pending'), button:has-text('Message'))",
                "main section:has(h1):has(button[aria-label^='Message' i], button[aria-label*='More' i], button:has-text('Connect'), button:has-text('Pending'), button:has-text('More'), button:has-text('Follow'))",
            ]
            for _ in range(12):
                for t_sel in strong_selectors:
                    try:
                        for cand in rec_page.locator(t_sel).all()[:3]:
                            if cand.is_visible(timeout=180):
                                top_sec = cand
                                break
                        if top_sec:
                            break
                    except Exception:
                        pass
                if top_sec:
                    break
                rec_page.wait_for_timeout(450)

            if not top_sec:
                for weak_sel in [
                    "main section:has(h1)",
                    "main section.artdeco-card:has(button)",
                    "main",
                    "body",
                ]:
                    try:
                        cand = rec_page.locator(weak_sel).first
                        if cand.count() > 0 and cand.is_visible(timeout=200):
                            top_sec = cand
                            break
                    except Exception:
                        pass
            if not top_sec:
                top_sec = rec_page.locator("main, body").first
            try:
                top_sec.scroll_into_view_if_needed(timeout=1000)
            except Exception:
                pass
            self._close_open_chat_bubbles(rec_page)

            # Step 1: Connect + Personalized Note
            conn_res = self._send_connection_request(rec_page, top_sec, rec_name, company_name, note)
            if conn_res == "connected_with_note":
                print(f"  🌟 [CONNECT + NOTE] Verified invitation + note sent to {rec_name} ({company_name})!")
                conn_sent = True
            elif conn_res == "connected":
                print(f"  🤝 [CONNECT] Verified invitation sent to {rec_name} ({company_name})!")
                conn_sent = True
            elif conn_res == "invite_limit":
                print(f"  ⚠️ [CONNECT BLOCKED] LinkedIn weekly invitation limit reached while contacting {rec_name}.")
            elif conn_res in ("already_pending", "already_connected"):
                print(f"  ℹ️ [Premium] {rec_name} connection status: {conn_res}.")
            else:
                print(f"  ℹ️ [CONNECT] Could not connect with {rec_name} (status: {conn_res}).")

            # Step 2: Direct Message (verified post-send delivery)
            dm_res = self._send_direct_message(
                browser_context, rec_page, top_sec, rec_name, company_name, subject, dm_body, msg_url=msg_url
            )
            if dm_res == "dm_sent":
                print(f"  💬 [MESSAGE VERIFIED] Delivered DM to {rec_name} ({company_name})!")
                dm_sent = True
            elif dm_res == "inmail_sent":
                print(f"  📩 [INMAIL VERIFIED] Delivered Premium InMail to {rec_name} ({company_name})!")
                dm_sent = True
            elif dm_res == "blocked_paid":
                print(f"  ℹ️ [Message] Skipped paid/upgrade InMail gate for {rec_name} (FreeGuard).")
            elif dm_res == "connection_required":
                print(f"  ℹ️ [Message] Messaging {rec_name} requires 1st-degree connection.")
            elif dm_res == "already_messaged":
                print(f"  ℹ️ [Message] Already messaged {rec_name} earlier in this thread.")
            else:
                print(f"  ⚠️ [MESSAGE NOT SENT] DM to {rec_name} failed or unconfirmed ({dm_res}).")

            if conn_sent and dm_sent:
                action_type = "connect_and_dm"
            elif dm_sent:
                action_type = "dm_only"
            elif conn_sent:
                action_type = "connect_only"
            else:
                action_type = f"failed:{conn_res}/{dm_res}"

            if conn_sent or dm_sent:
                if dm_sent or (conn_sent and dm_res in ("blocked_paid", "connection_required")):
                    self._save_sent_url(clean_key)
                self.session_outreach_count += 1
                self.db.record_outreach(
                    profile_url=clean_key,
                    recruiter_name=rec_name,
                    company=company_name,
                    job_title=job_title,
                    action_type=action_type,
                    note_text=note,
                    dm_text=dm_body,
                    status="sent",
                )
                self.db.increment_daily_counter("outreach_sent_today")
                print(f"  📊 [Outreach Progress] {self.session_outreach_count}/{self.max_outreach_per_session} | Action: {action_type}")
                return True

            if dm_res == "already_messaged" or (conn_res in ("already_pending", "already_connected") and dm_res in ("blocked_paid", "connection_required")):
                self._save_sent_url(clean_key)
                return False

            if conn_res == "unavailable":
                try:
                    fail_dir = os.path.join(self.data_dir, "failures")
                    os.makedirs(fail_dir, exist_ok=True)
                    slug = "".join(c if c.isalnum() else "_" for c in (rec_name or "recruiter"))[:32]
                    rec_page.screenshot(path=os.path.join(fail_dir, f"recruiter_outreach_{slug}.png"))
                except Exception:
                    pass

            # Honest failure logging (never claims 'sent')
            self.db.record_outreach(
                profile_url=clean_key,
                recruiter_name=rec_name,
                company=company_name,
                job_title=job_title,
                action_type=action_type,
                note_text=note,
                dm_text=dm_body,
                status="failed",
            )
            print(f"  ℹ️ [Premium] Saved {rec_name} lead as failed ({conn_res} / {dm_res}); NOT marked as sent.")
        except Exception as e:
            print(f"  ℹ️ [Premium] Recruiter outreach error ({e}); lead saved without marking sent.")
        finally:
            if rec_page:
                try:
                    rec_page.close()
                except Exception:
                    pass
        return False
