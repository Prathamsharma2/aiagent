import json
import os
import re
import time
import urllib.request


class LocalAIBrain:
    """
    Lightweight Local AI Brain powered by Ollama (MacBook M1 8GB friendly, zero cost)
    with fast deterministic scoring & Application Intelligence Tracker fallback.

    Direct localhost ProxyHandler({}) ensures system HTTP_PROXY never intercepts 127.0.0.1:11434.
    """

    RESUME_FACTS = (
        "Candidate: Pratham Sharma | Male | Kurukshetra, Haryana, India | Phone: +91-7988105180 | Email: kkrpratham33@gmail.com\n"
        "Education: Chitkara University, B.E. Computer Science (May 2023 - Aug 2026, GPA 8.5/10).\n"
        "Work Experience (~6 months total, fresher/entry-level):\n"
        "- Software Engineer / Full-Stack Developer at HastyGo (July 2025 - Present): Built GenAI medical assistant for patient data insights; fine-tuned LLM & ML models on real healthcare datasets.\n"
        "- Founder & Software Developer at Best Deal (July 2025 - Aug 2025): End-to-end backend APIs, data analysis, automated workflows & AI agents.\n"
        "- Data Science Intern at SkyBrisk (Aug 2025 - Present): Data preprocessing, cleaning, EDA (Pandas, NumPy), ML prediction/pattern models & visualization reports.\n"
        "Projects: AI Transport Management System (Electron.js, React, Python, Supabase - 60+ features), Quikry (Python/Django, Node.js, Talend Spoon, React Native), Nexora (Python, Pinecone, LangChain, FastAPI - 50% efficiency gain), LinkedIn Auto Job Agent (Playwright, Agentic AI).\n"
        "Certifications: Oracle OCI 2025 Certified Generative AI Professional, TATA GenAI Data Analytics, TATA Data Visualisation, Deloitte Data Analytics, JPMorgan Software Engineering, LinkedIn Learning Data Analytics (Dec 2026).\n"
        "Skills: Python, C++, JavaScript, Java, React.js, Next.js, Flask, Django, Node.js, FastAPI, SQL, PostgreSQL, MongoDB, TensorFlow, PyTorch, Keras, Scikit-learn, OpenCV, Hugging Face, Pandas, NumPy, NLP, Computer Vision, LangChain, Power BI, Tableau, n8n, Git.\n"
        "Compensation & Logistics: Current CTC = 0 INR | Expected CTC = 1200000 INR/year (12 LPA, 100000 INR/month) | Notice Period = 15 days | Authorized to work in India = Yes | Authorized in US/UK/EU/Canada = No | Requires Visa Sponsorship = No."
    )

    _opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    _cached_model = None
    _model_checked = False

    @classmethod
    def get_ollama_model(cls, force_refresh: bool = False):
        """Returns the best available local Ollama model on 127.0.0.1:11434, bypassing proxies."""
        if cls._model_checked and not force_refresh:
            return cls._cached_model
        cls._model_checked = True
        try:
            req = urllib.request.Request("http://127.0.0.1:11434/api/tags", method="GET")
            with cls._opener.open(req, timeout=1.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                models = [m.get("name") for m in (data.get("models") or []) if m.get("name")]
                # Prefer qwen2.5 / llama3.2 / phi3 / gemma2 small fast models for M1 8GB
                preferred_order = ["qwen2.5:3b", "qwen2.5:1.5b", "llama3.2:3b", "llama3.2:1b", "gemma2:2b", "phi3"]
                for pref in preferred_order:
                    for m in models:
                        if pref in m:
                            cls._cached_model = m
                            return cls._cached_model
                if models:
                    cls._cached_model = models[0]
        except Exception:
            cls._cached_model = None
        return cls._cached_model

    @classmethod
    def ask_ollama(cls, prompt: str, max_tokens: int = 180, temperature: float = 0.2, timeout: int = 12) -> str:
        """Queries local Ollama bypassing proxy; returns None immediately if unavailable."""
        model = cls.get_ollama_model()
        if not model:
            return None
        try:
            payload = json.dumps({
                "model": model,
                "prompt": prompt,
                "stream": False,
                "options": {
                    "temperature": temperature,
                    "num_predict": max_tokens,
                    "num_ctx": 2048,
                },
            }).encode("utf-8")
            req = urllib.request.Request(
                "http://127.0.0.1:11434/api/generate",
                data=payload,
                headers={"Content-Type": "application/json"},
            )
            with cls._opener.open(req, timeout=timeout) as resp:
                res = json.loads(resp.read().decode("utf-8"))
                txt = (res.get("response") or "").strip()
                return txt if txt else None
        except Exception:
            return None

    @classmethod
    def score_job_match(cls, job_title: str, company_name: str, job_desc: str = "") -> dict:
        """
        Scores job fit (0-100) and decision ('APPLY' | 'REVIEW' | 'SKIP') against Pratham's profile.
        Combines deterministic skill/seniority intelligence with fast validation.
        """
        t_low = (job_title or "").lower()
        jd_low = (job_desc or "").lower()
        combined = f"{t_low} {jd_low}"

        # Hard seniority / domain mismatch checks
        sen_match = re.search(r'(?:minimum|at least|requires?)\s+([4-9]|1[0-5])\s*\+?\s*(?:years|yrs)', jd_low[:1500])
        if sen_match and not any(k in t_low for k in ["intern", "fresher", "junior", "associate", "entry"]):
            yrs = int(sen_match.group(1))
            if yrs >= 5:
                return {"score": 15, "decision": "SKIP", "reason": f"Requires {yrs}+ years experience", "matched_skills": []}

        # Skill overlap calculation across verified resume stack
        skills_map = [
            ("Python", ["python"]), ("SQL", ["sql", "postgresql", "mysql"]),
            ("Machine Learning", ["machine learning", "ml"]), ("Data Science", ["data science", "data scientist"]),
            ("GenAI/LLM", ["genai", "generative ai", "llm", "rag", "langchain"]),
            ("Pandas/NumPy", ["pandas", "numpy"]), ("PyTorch/TF", ["pytorch", "tensorflow", "keras", "scikit"]),
            ("Analytics/BI", ["power bi", "powerbi", "tableau", "eda", "visualization", "analytics"]),
            ("FastAPI/Django", ["fastapi", "django", "flask"]), ("React/Node", ["react", "node.js", "nodejs", "next.js"]),
            ("NLP/CV", ["nlp", "computer vision", "opencv", "hugging face"]),
        ]
        matched = [name for name, keys in skills_map if any(re.search(r'(?<!\w)' + re.escape(k) + r'(?!\w)', combined) for k in keys)]

        score = 35
        if any(k in t_low for k in ["data", "scientist", "analyst", "ml", "ai", "genai", "python", "software", "developer", "engineer", "intern", "associate"]):
            score += 25
        if any(k in t_low for k in ["intern", "fresher", "junior", "entry", "graduate", "trainee", "associate", "i ", " i", "2026", "founding"]):
            score += 15
        score += min(len(matched) * 6, 25)
        score = max(0, min(100, score))

        decision = "APPLY" if score >= 50 else ("REVIEW" if score >= 35 else "SKIP")
        return {
            "score": score,
            "decision": decision,
            "reason": f"Matched {len(matched)} skill areas ({', '.join(matched[:4])})" if matched else "Role title alignment",
            "matched_skills": matched,
        }

    @classmethod
    def answer_screening_question(cls, question_text: str, job_title: str, company_name: str, job_desc: str = "", max_chars: int = 0, is_num: bool = False) -> str:
        """
        Uses local Ollama (M1 8GB) to truly understand an unfamiliar screening question
        and produce a strictly factual, constraint-aware answer (obeying max_chars & is_num).
        """
        if not cls.get_ollama_model():
            return None
        constraint_parts = []
        if is_num:
            constraint_parts.append("Output ONLY a plain integer or number (no units, no words, no symbols).")
        elif max_chars and max_chars > 0:
            constraint_parts.append(f"STRICT LIMIT: Under {max_chars} characters total.")
        else:
            constraint_parts.append("Keep answer concise (1-3 crisp sentences, plain text, zero markdown).")

        prompt = (
            f"You are candidate Pratham Sharma applying for a job. Answer in 2 crisp, complete sentences (first person).\n"
            f"STRICT RULES:\n"
            f"- Mention ONLY verified employers (HastyGo, Best Deal, SkyBrisk) & Chitkara University.\n"
            f"- NEVER claim you already worked at {company_name}! {company_name} is the company you are applying to.\n"
            f"- NEVER invent percentages or fake numbers (only verified metrics: Nexora 50% efficiency gain, 60+ features in AI Transport Management, 8.5 GPA).\n"
            f"- { ' '.join(constraint_parts) }\n\n"
            f"{cls.RESUME_FACTS}\n"
            f"TARGET ROLE APPLYING TO: {job_title} at {company_name}\n"
            f"Target JD context: {(job_desc or '')[:400]}\n"
            f"Question: {question_text}\n"
            f"Answer:"
        )
        ans = cls.ask_ollama(prompt, max_tokens=110, temperature=0.1, timeout=10)
        if not ans:
            return None
        ans = ans.strip().strip('"').strip("'")
        if is_num:
            m = re.search(r'\d+(?:\.\d+)?', ans)
            return m.group(0) if m else None
        if max_chars and max_chars > 0 and len(ans) > max_chars:
            sliced = ans[:max_chars]
            last_dot = max(sliced.rfind(". "), sliced.rfind("! "))
            if last_dot >= 35:
                ans = sliced[:last_dot + 1].strip()
            else:
                ans = sliced.rsplit(" ", 1)[0].strip() or sliced
        return ans

    @classmethod
    def pick_best_option_ai(cls, question_text: str, options: list, job_title: str = "", company_name: str = "") -> int:
        """Uses local Ollama to pick the most truthful 0-based index for unfamiliar dropdowns/radios."""
        if not options or not cls.get_ollama_model():
            return None
        numbered = "\n".join(f"{i}: {opt}" for i, opt in enumerate(options[:20]))
        prompt = (
            f"Pick the single most accurate option index (0 to {len(options[:20])-1}) for candidate Pratham Sharma.\n"
            f"Facts: Male (Mr.), Kurukshetra Haryana India (+91-7988105180), Chitkara B.E. CS 2026 (8.5 GPA), "
            f"6 months experience (1 yr if integer required), Current CTC 0, Expected 12 LPA, Notice 15 days, "
            f"Not US/UK/EU/Canada work-authorized, India work-authorized Yes, Not a veteran, No disability/felony/relatives.\n"
            f"Role: {job_title} at {company_name}\n"
            f"Question: {question_text}\n"
            f"Options:\n{numbered}\n"
            f"Reply with ONLY the integer index:"
        )
        raw = cls.ask_ollama(prompt, max_tokens=12, temperature=0.0, timeout=8)
        if not raw:
            return None
        m = re.search(r'\b(\d+)\b', raw)
        if m:
            idx = int(m.group(1))
            if 0 <= idx < len(options):
                return idx
        return None


class ApplicationTracker:
    """
    Structured Application Intelligence Tracker (`job-agent/data/application_history.json`).
    Records every application's company, role, platform, match score, resume, status, and outreach.
    """

    def __init__(self, data_dir=None):
        if not data_dir:
            data_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
        os.makedirs(data_dir, exist_ok=True)
        self.history_file = os.path.join(data_dir, "application_history.json")

    def log_event(
        self,
        job_id: str,
        platform: str,
        company: str,
        title: str,
        url: str = "",
        status: str = "applied",
        match_score: int = 0,
        decision: str = "APPLY",
        resume_used: str = "",
        recruiter_contacted: str = "",
        notes: str = "",
    ):
        entries = []
        if os.path.exists(self.history_file):
            try:
                with open(self.history_file, "r", encoding="utf-8") as f:
                    entries = json.load(f)
                    if not isinstance(entries, list):
                        entries = []
            except Exception:
                entries = []

        entries.append({
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "job_id": str(job_id or ""),
            "platform": platform,
            "company": company,
            "title": title,
            "url": url,
            "status": status,
            "match_score": match_score,
            "decision": decision,
            "resume_used": os.path.basename(resume_used) if resume_used else "",
            "recruiter_contacted": recruiter_contacted,
            "notes": notes,
        })
        try:
            with open(self.history_file, "w", encoding="utf-8") as f:
                json.dump(entries[-1000:], f, indent=2)
        except Exception:
            pass
