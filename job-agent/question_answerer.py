import os
import re
import json
import datetime
import urllib.request
from ai_brain import LocalAIBrain
from profile_loader import format_resume_facts, load_profile
from storage import JobDatabase


class QuestionAnswerer:
    """
    Context-aware question answering engine for job application forms (LinkedIn, Naukri, etc.).
    Uses profile.json as Single Source of Truth + deterministic skills_experience lookup,
    SQLite qa_cache consistency, and unknown_questions logging for uncertain fields.
    """

    RESUME_SKILLS = load_profile().get("skills_primary", [])
    RESUME_SUMMARY = format_resume_facts()
    _db_instance = None

    @classmethod
    def _get_db(cls) -> JobDatabase:
        if cls._db_instance is None:
            cls._db_instance = JobDatabase()
        return cls._db_instance

    OPEN_ENDED_CUES = [
        "why do you", "why would you", "why are you", "why should we",
        "why this", "what interests you", "what motivates you", "what excites you",
        "tell us about", "tell me about", "describe your", "describe a", "describe how",
        "explain your", "explain how", "elaborate", "briefly describe",
        "how have you", "how did you", "how do you", "how would you",
        "what projects", "key achievements", "major achievement", "proud of",
        "cover letter", "additional information", "anything else",
        "introduce yourself", "about yourself", "summary", "pitch",
        "strengths", "career goals", "why fit", "good fit", "make you suitable",
        "reason for", "looking for a change", "expectations from", "challenging"
    ]

    _ollama_model_checked = False
    _ollama_model_name = None

    @classmethod
    def _get_local_ollama_model(cls):
        """Checks once per run if a local free Ollama model is running on localhost:11434 (bypassing HTTP proxies)."""
        return LocalAIBrain.get_ollama_model()

    @classmethod
    def _ask_llm_if_available(cls, prompt: str) -> str:
        """
        Optional 100% free local/user-key LLM reasoning for truly novel open-ended questions.
        Routes through LocalAIBrain (ProxyHandler({}) so system proxy never blocks localhost Ollama).
        """
        # 1. Local Ollama (100% Free, private, zero API key)
        ollama_txt = LocalAIBrain.ask_ollama(prompt, max_tokens=240, temperature=0.2, timeout=12)
        if ollama_txt:
            return ollama_txt

        # 2. Gemini API if user provided GEMINI_API_KEY
        gemini_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if gemini_key:
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={gemini_key}"
                payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
                req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=6) as r:
                    res = json.loads(r.read().decode("utf-8"))
                    txt = res["candidates"][0]["content"]["parts"][0]["text"].strip()
                    if txt:
                        return txt
            except Exception:
                pass

        return None

    @classmethod
    def _has_any_word(cls, text: str, words: list) -> bool:
        """Checks for whole-word / whole-phrase matches so substrings like 'mumbai' never match 'ai'."""
        for w in words:
            if re.search(r'(?<!\w)' + re.escape(w) + r'(?!\w)', text):
                return True
        return False

    @classmethod
    def clean_question_text(cls, raw_text: str) -> str:
        """Strip validation error strings and extra whitespace from a form label/container."""
        if not raw_text:
            return ""
        text = raw_text
        # Strip Naukri's inline error prefix
        text = re.sub(r'the input seems invalid\.?', '', text, flags=re.IGNORECASE)
        noise_phrases = [
            "this field is required",
            "please enter a valid answer",
            "invalid input",
            "enter a whole number",
            "enter a decimal number",
            "must be a valid",
            "required",
        ]
        lines = []
        for line in text.splitlines():
            l_clean = line.strip()
            l_lower = l_clean.lower()
            if not l_clean:
                continue
            if any(l_lower == np or l_lower.startswith(np) for np in noise_phrases):
                continue
            lines.append(l_clean)
        return " ".join(lines).strip()

    @classmethod
    def extract_matching_skills(cls, question_text: str, job_title: str = "", job_desc: str = "") -> list:
        """Find which of Pratham's real resume skills match the question and job description."""
        combined = f"{question_text} {job_title} {job_desc}".lower()
        matched = [s for s in cls.RESUME_SKILLS if s.lower() in combined]
        if not matched:
            title_l = (job_title or "").lower()
            if any(k in title_l for k in ["data", "analyst", "scientist", "ml", "ai"]):
                matched = ["Python", "SQL", "Machine Learning", "Pandas", "PowerBI"]
            else:
                matched = ["Python", "FastAPI", "React.js", "Node.js", "SQL"]
        return matched[:6]

    @classmethod
    def is_open_ended_question(cls, q_lower: str, is_textarea: bool = False) -> bool:
        """
        Determine whether a question expects a descriptive paragraph vs a short factual value.
        CRITICAL: Never confuse 'Current CTC*' or 'Expected CTC*' textareas with open-ended questions!
        """
        short_factual_cues = [
            "ctc", "ectc", "cctc", "salary", "compensation", "package", "remuneration", "stipend",
            "financial expectation", "financial expectations", "monthly gross", "in lpa", "in lakhs",
            "notice period", "notice", "phone", "mobile", "email", "linkedin",
            "github", "portfolio", "website", "postal", "zip", "pin code",
            "cgpa", "gpa", "percentage", "graduation year", "university", "college",
            "current company", "current title", "current location", "city",
            "hours per week", "languages known", "referred by"
        ]
        has_open_cue = any(cue in q_lower for cue in cls.OPEN_ENDED_CUES)
        if not has_open_cue and any(fc in q_lower for fc in short_factual_cues):
            return False

        if has_open_cue:
            return True

        if is_textarea and len(q_lower) > 55 and not any(
            k in q_lower for k in [
                "how many years", "how many months", "comfortable to work", "comfortable relocating",
                "willing to relocate", "open for a full time", "open for full time", "yes or no",
                "do you have exp", "do you have experience"
            ]
        ):
            return True

        return False

    @classmethod
    def answer_text_or_textarea(
        cls,
        question_text: str,
        user_data: dict,
        job_context: dict = None,
        is_num: bool = False,
        is_textarea: bool = False,
        is_date: bool = False,
        platform: str = "LinkedIn",
        max_chars: int = 0,
    ) -> str:
        """
        Returns the most accurate, thoughtful answer for ANY <input> or <textarea>.
        """
        job_context = job_context or {}
        job_title = job_context.get("title") or "this role"
        company_name = job_context.get("company") or "your team"
        job_desc = job_context.get("desc") or ""

        q_clean = cls.clean_question_text(question_text)
        q = q_clean.lower()

        # Guard: Never fill LinkedIn search bars if accidentally passed
        if any(s in q for s in ["search messages", "search connections", "type to search", "search jobs"]):
            return ""

        # Split date parts (day | DD, month | MM, year | YYYY)
        if re.search(r'\bday\s*\|\s*dd\b', q) or q.strip() in ("dd", "day"):
            return "01"
        if re.search(r'\bmonth\s*\|\s*mm\b', q) or q.strip() in ("mm", "month"):
            return "08"
        if re.search(r'\byear\s*\|\s*yyyy\b', q) or q.strip() in ("yyyy",):
            return "2025"

        # 0. Date input fields
        if is_date:
            if any(w in q for w in ["graduation", "completion", "end"]):
                return "2026-08-01"
            if any(w in q for w in ["start", "join", "available"]):
                return (datetime.date.today() + datetime.timedelta(days=15)).strftime("%Y-%m-%d")
            return (datetime.date.today() + datetime.timedelta(days=15)).strftime("%Y-%m-%d")

        phone_val = (user_data.get("phone") or "7988105180").strip()

        # 1. Phone / Email / Candidate Name
        if any(w in q for w in ["phone", "mobile", "contact number", "cell", "telephone", "whatsapp"]):
            return phone_val

        if "email" in q or "e-mail" in q:
            return user_data.get("email", "kkrpratham33@gmail.com")

        if any(w in q for w in ["middle name", "middlename"]):
            return ""
        if any(w in q for w in ["first name", "given name"]):
            return user_data.get("first_name", "Pratham")
        if any(w in q for w in ["last name", "family name", "surname"]):
            return user_data.get("last_name", "Sharma")
        is_generic_name = (
            q.strip() == "name"
            or "systemfield name" in q
            or any(w in q for w in ["full name", "your name", "candidate name"])
        ) and not any(
            x in q for x in ["company", "employer", "university", "college", "school", "referrer", "manager", "user", "file", "project", "job"]
        )
        if is_generic_name:
            return user_data.get("name", "Pratham Sharma")

        # 3. Salary / CTC / ECTC / Compensation / Financial Expectations (CRITICAL: Check BEFORE cover letter / open-ended!)
        if any(w in q for w in [
            "salary", "ctc", "ectc", "cctc", "lpa", "package", "compensation", "remuneration", "pay", "stipend",
            "earnings", "financial expectation", "financial expectations", "monthly gross"
        ]):
            has_expected_cue = any(w in q for w in ["expected", "expectation", "ectc", "desired", "asking", "target"])
            is_current = any(w in q for w in ["current", "present", "existing", "drawn", "fixed", "last", "previous", "cctc"])
            is_lpa = any(w in q for w in ["lpa", "lakh", "lac", "lakhs", "lacs"])
            is_monthly = any(w in q for w in ["monthly", "per month", "p.m", "/month"])
            is_min = any(w in q for w in ["minimum", "min ", "min.", "starting", "lower"])
            is_max = any(w in q for w in ["maximum", "max ", "max.", "upper", "upto", "up to"])
            is_range = (not is_num) and any(w in q for w in ["range", "band", "bracket", "from - to", "min - max", "min-max"])
            if is_current and has_expected_cue and not is_num:
                cur_val = user_data.get("current_salary", "0")
                rng_lpa = user_data.get("expected_salary_range_lpa", "10-15")
                return f"Current: {cur_val} | Expected: {rng_lpa} LPA"
            if is_current and not has_expected_cue:
                return user_data.get("current_salary", "0")
            if is_monthly:
                return user_data.get("expected_salary_monthly", "100000")
            if is_range:
                if is_lpa:
                    return f"{user_data.get('expected_salary_range_lpa', '10-15')} LPA"
                return f"{user_data.get('expected_salary_min', '1000000')}-{user_data.get('expected_salary_max', '1500000')}"
            if is_min:
                return user_data.get("expected_salary_min_lpa", "10") if is_lpa else user_data.get("expected_salary_min", "1000000")
            if is_max:
                return user_data.get("expected_salary_max_lpa", "15") if is_lpa else user_data.get("expected_salary_max", "1500000")
            if is_lpa:
                return user_data.get("expected_salary_lpa", "12")
            return user_data.get("expected_salary", "1200000")

        # 4. Combined multi-part Education summary OR Graduation Years / Employer Join Year!
        if ("college" in q or "university" in q) and any(k in q for k in ["passing year", "graduation", "cgpa", "gpa"]):
            return "Chitkara University | B.E. CS (2026) | 8.5 CGPA"
        if any(w in q for w in ["graduate", "graduated", "graduation", "completion year", "end year", "graduating", "to year", "attended to", "passing year", "year did you graduate", "year did u graduate"]):
            return user_data.get("edu_end_year", "2026")
        if any(w in q for w in ["start year", "from year", "attended from"]):
            return user_data.get("edu_start_year", "2023")
        if any(w in q for w in ["when did you join", "join your current employer", "joining date with current"]):
            if is_num:
                return "2025"
            if any(fmt in q for fmt in ["year/month", "yyyy/mm", "yyyy-mm"]):
                return "2025/07"
            if any(fmt in q for fmt in ["month/year", "mm/yyyy", "mm-yyyy"]):
                return "07/2025"
            return "July 2025"

        # 5. Notice Period / Availability (NEVER match 'interested in joining'!)
        if not any(w in q for w in ["why are you", "why do you", "interested in joining", "joining us", "joining our"]) and any(
            w in q for w in ["notice", "how soon can you", "earliest start", "availability to join", "availability to start", "when can you join", "start date", "earliest joining"]
        ):
            if is_num or "days" in q:
                return user_data.get("notice_period", "15")
            return f"{user_data.get('notice_period', '15')} days" if is_textarea else user_data.get("notice_period", "15")

        # 5b. Photo / Profile Picture text field
        if cls._has_any_word(q, ["photo", "picture", "headshot", "avatar"]):
            return user_data.get("linkedin_url", "https://www.linkedin.com/in/prathamsharma2")

        # 5c. Rating scale questions ("Rate your proficiency in X on a scale of 1-10")
        if any(w in q for w in ["rate your", "scale of", "on a scale"]):
            if "1-5" in q or "out of 5" in q or "to 5" in q:
                return "4"
            return "8"

        # 5d. Employers list / Referral BEFORE open-ended fallback
        if any(w in q for w in ["name your employers", "employers till date", "past employers", "previous employers"]):
            return "HastyGo | SkyBrisk | Best Deal"
        if any(w in q for w in ["referred by", "who referred", "referrer", "were referred"]):
            return "None"

        # 5. Negative/Conditional questions that should clearly be "No"
        if any(w in q for w in [
            "other offer", "another offer", "hold any offer", "holding any offer",
            "visa sponsorship", "require sponsorship", "need sponsorship",
            "currently serving notice", "serving notice",
            "convict", "felony", "criminal", "conflict of interest", "non-compete", "noncompete",
            "previously worked", "former employee", "worked for ", "worked with us", "relative",
            "family member", "government official", "accommodation", "hispanic", "latino"
        ]):
            return "No"

        # 6. Open-ended descriptive questions (Job-Aware & Resume-Backed!)
        if cls.is_open_ended_question(q, is_textarea=is_textarea):
            return cls._generate_meaningful_answer(q_clean, job_title, company_name, job_desc, user_data, max_chars=max_chars)

        has_month = cls._has_any_word(q, ["month", "months"])
        has_year = cls._has_any_word(q, ["year", "years"])
        has_duration_cue = has_month or has_year or cls._has_any_word(q, ["how long", "how many"])
        if any(w in q for w in [
            "do you have exp", "do you have experience", "experience in ", "experience with "
        ]) and not has_duration_cue and not any(w in q for w in ["describe", "explain", "elaborate"]):
            if any(k in q for k in ["langchain", "langgraph", "rag", "llm", "genai", "agent", "ai", "ml", "python"]):
                return "Yes — built LangChain, Pinecone, FastAPI RAG/automation pipelines (Nexora) and fine-tuned GenAI/LLM healthcare models at HastyGo."
            return "Yes — hands-on practical experience from Software Engineering at HastyGo and Data Science work at SkyBrisk."
        if not has_duration_cue and any(w in q for w in [
            "key skills", "top skills", "technical skills", "tech stack", "skills do you have", "primary skills",
            "list the primary", "primary technologies", "tools, platforms", "tools and technologies",
            "technologies you", "technologies have you", "which tools", "which technologies"
        ]):
            matched = cls.extract_matching_skills(q_clean, job_title, job_desc)
            return ", ".join(matched)

        # 8. Location / Residence check BEFORE numeric skill duration check
        if any(w in q for w in [
            "reside", "where do you live", "where are you located", "where are you currently located",
            "where are you currently based", "where do you stay", "current location", "currently located",
            "based in", "based out", "currently based", "presently based", "where are you based",
            "living in", "hometown", "home town", "current residence", "your location"
        ]) and not any(w in q for w in ["comfortable", "willing", "relocate", "commute"]):
            return user_data.get("address", "Thanesar, Kurukshetra, Haryana, India")

        # 9. Numeric / Skill / Experience duration fields (word-boundary matched!)
        if any(w in q for w in ["hours per week", "weekly hours", "hours a week"]):
            return "40"

        # Ambiguous combined field like "Total Work Experience: Years / Months" -> explicit string
        if has_year and has_month and not is_num and any(w in q for w in ["total work experience", "total experience", "work experience"]):
            return "0 Years 6 Months"

        # Exact Single-Source-of-Truth lookup for per-skill years (`profile.json["skills_experience"]`)
        prof = load_profile()
        skills_exp = prof.get("skills_experience", {}) or {}
        if has_duration_cue or "experience" in q or cls._has_any_word(q, ["year", "years", "exp", "tenure"]):
            # Check longer skill names first (e.g. 'machine learning' before 'ai')
            sorted_skills = sorted(skills_exp.items(), key=lambda kv: len(kv[0]), reverse=True)
            for sk_key, sk_yrs in sorted_skills:
                sk_phrase = sk_key.replace("_", " ").strip()
                aliases = [sk_phrase]
                if sk_key == "nodejs":
                    aliases.append("node.js")
                elif sk_key == "nextjs":
                    aliases.append("next.js")
                elif sk_key == "scikit_learn":
                    aliases.append("scikit-learn")
                elif sk_key == "rest_api":
                    aliases.extend(["rest apis", "restful api"])
                elif sk_key == "power_bi":
                    aliases.append("powerbi")
                if cls._has_any_word(q, aliases) and not any(w in q for w in ["where", "city", "location", "reside", "live"]):
                    yrs_int = int(sk_yrs) if float(sk_yrs).is_integer() else sk_yrs
                    if yrs_int == 0:
                        return "0"
                    if has_month:
                        return str(prof.get("experience", {}).get("total_months", 6))
                    return str(yrs_int)

        # Unfamiliar niche domain -> answer 0 honestly
        unfamiliar_domains = [
            "electronic trading", "algorithmic trading", "high frequency trading", "hft",
            "sap", "salesforce", "cobol", "mainframe", "abap", "peoplesoft",
            "ruby on rails", "php", "laravel", "ios", "swift", "kotlin", "flutter"
        ]
        if any(u in q for u in unfamiliar_domains):
            return "0"

        exp_words = [
            "year", "years", "experience", "exp", "rating", "score", "tenure", "duration",
            "python", "react", "sql", "aws", "node", "node.js", "fastapi", "django",
            "java", "javascript", "typescript", "c++", "c#", "golang",
            "machine learning", "data science", "ml", "ai", "docker", "kubernetes",
            "git", "linux", "cloud", "api", "rest", "backend", "frontend",
            "html", "css", "vue", "angular", "spark", "hadoop", "pandas",
            "visualization", "deep learning", "nlp", "framework", "frameworks",
            "algorithm", "algorithms", "tableau", "powerbi", "excel", "nosql",
            "scikit", "numpy", "tensorflow", "pytorch", "keras", "opencv", "llm", "genai",
            "analytics", "statistics", "modeling", "etl", "dashboard", "bi"
        ]
        if cls._has_any_word(q, exp_words) and not any(w in q for w in ["where", "city", "location", "reside", "live"]):
            if has_month:
                return user_data.get("experience_months", "6")
            return user_data.get("experience_years", "1")

        # 9. URLs (Leave optional third-party social handles blank instead of pasting a paragraph!)
        if any(s in q for s in ["twitter", "x (fka", "fka twitter", "facebook", "instagram", "medium", "behance", "dribbble", "stack overflow", "stackoverflow"]):
            return ""
        if "linkedin" in q:
            return user_data.get("linkedin_url", "https://www.linkedin.com/in/prathamsharma2")
        if "github" in q or "git " in q:
            return user_data.get("github_url", "https://github.com/Prathamsharma2")
        if any(w in q for w in ["website", "portfolio", "url", "blog", "project link"]):
            return user_data.get("portfolio_url", "https://github.com/Prathamsharma2")

        # 10. Languages / Shift / Source / Referral / Preferred Location
        if any(w in q for w in ["language", "languages"]):
            return "English, Hindi"
        if any(w in q for w in ["preferred shift", "shift preference"]):
            return "Day Shift / Flexible"
        if any(w in q for w in ["hear about", "how did you find", "source"]):
            return platform
        if any(w in q for w in ["referred by", "referral", "referrer"]):
            return "None"
        if any(w in q for w in ["preferred location", "preferred city", "preferred work location"]):
            prefs = user_data.get("preferred_locations") or load_profile().get("preferred_locations") or [
                "Kurukshetra", "Chandigarh", "Gurugram", "Delhi NCR", "Noida", "Remote"
            ]
            return ", ".join(prefs) if isinstance(prefs, (list, tuple)) else str(prefs)

        # 11. Work Authorization (Country-aware for Indian candidate), Location, Address & Demographics
        foreign_countries = ["united states", "u.s.", "usa", "in the us", "in us", "in the u.s", "united kingdom", "uk", "canada", "europe", "european union", "eu", "australia", "germany", "singapore"]
        if any(w in q for w in ["authorized", "eligible", "legally", "work permit", "citizenship"]) and any(
            cls._has_any_word(q, [fc]) for fc in foreign_countries
        ) and not cls._has_any_word(q, ["india"]):
            return "No"
        if any(w in q for w in ["hispanic", "latino"]):
            return "No"
        if any(w in q for w in ["time zone", "timezone"]):
            return "IST (Asia/Kolkata, UTC+05:30)"
        if any(w in q for w in ["country code", "dial code", "phone code"]):
            return "+91"
        if any(w in q for w in ["comfortable", "willing", "relocate", "relocating", "commute", "hybrid", "onsite", "on-site", "shift", "travel", "authorized", "eligible", "open for a full", "open for full"]):
            if is_textarea:
                return "Yes — available on a 15-day notice period and open to full-time onsite/hybrid work and relocation."
            return "Yes"
        if any(w in q for w in ["country", "nation"]):
            return user_data.get("country", "India")
        if any(w in q for w in ["continent", "region", "territory"]):
            return "Asia / India"
        if any(w in q for w in ["salutation", "prefix", "honorific"]):
            return "Mr."
        if "pronoun" in q:
            return "He/Him"
        if "gender" in q:
            return "Male"
        if "nationality" in q:
            return "Indian"
        if "state" in q or "province" in q:
            return user_data.get("state", "Haryana")
        if any(w in q for w in ["address line 2", "address 2", "tehsil", "taluka", "suburb", "sub-locality", "locality", "landmark", "sector"]):
            return user_data.get("locality", "Thanesar")
        if any(w in q for w in ["street", "address line 1", "address 1", "residential address", "permanent address", "mailing address", "current address", "house no", "house number", "flat"]):
            return user_data.get("street", "Thanesar, Kurukshetra, Haryana")
        if any(w in q for w in ["city", "town", "district", "county", "municipality"]):
            return user_data.get("city", "Kurukshetra")
        if any(w in q for w in ["zip", "postal", "pin"]):
            return user_data.get("postal_code", "136118")
        if any(w in q for w in ["location", "address"]) or ("located" in q and "where" in q):
            return user_data.get("address", "Thanesar, Kurukshetra, Haryana, India")

        # 12. Education
        if any(w in q for w in ["school", "university", "college", "institution", "academy"]):
            return user_data.get("university", "Chitkara University")
        if any(w in q for w in ["degree", "qualification"]) and "agree" not in q:
            return user_data.get("degree", "Bachelor of Engineering")
        if any(w in q for w in ["field of study", "major", "stream", "branch", "specialization"]):
            return user_data.get("field_of_study", "Computer Science")
        if any(w in q for w in ["graduation", "completion year", "end year", "graduating", "to year", "attended to", "passing year"]):
            return user_data.get("edu_end_year", "2026")
        if any(w in q for w in ["start year", "from year", "attended from"]):
            return user_data.get("edu_start_year", "2023")
        if any(w in q for w in ["percentage", "%"]):
            return "85"
        if any(w in q for w in ["gpa", "cgpa", "grade", "marks"]):
            return user_data.get("gpa", "8.5")

        # 13. Work History & Profile Headline
        if any(w in q for w in ["employer", "organization", "most recent company", "current company", "previous company"]) or ("company" in q and "about" not in q and "size" not in q):
            return user_data.get("current_company", "HastyGo")
        if any(w in q for w in ["designation", "job title", "current title", "recent title", "role title"]):
            return user_data.get("current_title", "Software Engineer")
        if "headline" in q:
            if any(k in job_title.lower() for k in ["data", "analyst", "scientist", "ml", "ai", "quant", "research", "analytics"]):
                return "Computer Science Engineer | Data Science, Python, SQL, Machine Learning & GenAI"
            return "Computer Science Engineer | Full-Stack Developer (Python, React, FastAPI, Node.js)"
        if any(w in q for w in ["certification", "certifications", "certificate"]):
            return "Oracle Certified Generative AI Professional (OCI 2025), TATA GenAI Data Analytics, TATA Data Visualisation, Deloitte Data Analytics, JPMorgan Chase Software Engineering, LinkedIn Learning Career Skills in Data Analytics."

        # 14. Check QA cache for recurring unfamiliar non-textarea questions, else Local LLM / safe fallback + unknown logger
        # Guard: never ask Ollama on raw UUID / opaque DOM hashes (e.g. 'b6932cb2 5ce2 ...')
        looks_like_uuid = bool(re.match(r"^[0-9a-f]{6,}(?:[\s_-]+[0-9a-f]{4,})+$", q.strip())) or not re.search(r"[a-z]{3,}", q)
        if looks_like_uuid:
            return "0" if is_num else ""

        db = cls._get_db()
        norm_key = re.sub(r"\s+", " ", q).strip()[:240]
        if norm_key and not is_textarea:
            cached_ans, cached_conf = db.get_cached_answer(norm_key)
            if cached_ans is not None and cached_conf >= 0.7:
                return cached_ans

        if LocalAIBrain.get_ollama_model() and (is_textarea or "?" in q_clean or len(q_clean.split()) >= 4):
            ai_ans = LocalAIBrain.answer_screening_question(
                q_clean, job_title, company_name, job_desc, max_chars=max_chars, is_num=is_num
            )
            if ai_ans:
                non_cacheable = any(k in norm_key for k in [
                    "street", "address", "city", "state", "postal", "zip", "pincode", "pin code",
                    "locality", "location", "name", "email", "phone", "(+91)", "occupation",
                    "supporting work", "last working day", "employee id"
                ])
                if norm_key and not is_textarea and not non_cacheable:
                    db.cache_answer(norm_key, ai_ans, source="ollama", confidence=0.75)
                db.log_unknown_question(
                    q_clean, job_title=job_title, company=company_name,
                    field_type=("number" if is_num else ("textarea" if is_textarea else "text")),
                    fallback_answer=ai_ans,
                )
                return ai_ans

        if is_num:
            db.log_unknown_question(q_clean, job_title=job_title, company=company_name, field_type="number", fallback_answer="0")
            return "0"
        if is_textarea and (not max_chars or max_chars > 40):
            ans_txt = cls._generate_meaningful_answer(q_clean, job_title, company_name, job_desc, user_data)
            return ans_txt[:max_chars].rsplit(" ", 1)[0].strip() if (max_chars and len(ans_txt) > max_chars) else ans_txt
        negative_yn_cues = [
            "convict", "felony", "criminal", "conflict of interest", "non-compete", "noncompete",
            "previously worked", "former employee", "worked for ", "worked with us", "relative",
            "family member", "government official", "accommodation", "hispanic", "latino"
        ]
        if any(q.startswith(w) or f" {w} " in q for w in ["do you", "are you", "have you", "can you", "will you", "would you", "is it"]):
            ans_yn = "No" if any(neg in q for neg in negative_yn_cues) else "Yes"
            db.log_unknown_question(q_clean, job_title=job_title, company=company_name, field_type="yes_no", fallback_answer=ans_yn)
            return ans_yn
        if "?" in q_clean and len(q_clean.split()) >= 6 and (not max_chars or max_chars > 40):
            return cls._generate_meaningful_answer(q_clean, job_title, company_name, job_desc, user_data)
        db.log_unknown_question(q_clean, job_title=job_title, company=company_name, field_type="unknown_text", fallback_answer="")
        return ""

    @classmethod
    def _generate_meaningful_answer(cls, question_text: str, job_title: str, company_name: str, job_desc: str, user_data: dict, max_chars: int = 0) -> str:
        """
        Craft a meaningful, concise, job-aware response tailored to the exact question,
        the company, the job description, and Pratham Sharma's real resume.
        Respects max_chars cleanly when specified.
        """
        def _fit(text: str) -> str:
            t = (text or "").strip()
            if max_chars and max_chars > 0 and len(t) > max_chars:
                sliced = t[:max_chars]
                last_dot = max(sliced.rfind(". "), sliced.rfind("! "))
                if last_dot >= 35:
                    return sliced[:last_dot + 1].strip()
                t = sliced.rsplit(" ", 1)[0].strip() or sliced
            return t

        q = (question_text or "").lower()
        company = company_name.strip() if company_name and company_name.lower() not in ["company", "linkedin", "unknown company"] else "your team"
        matched_skills = cls.extract_matching_skills(question_text, job_title, job_desc)
        skills_str = ", ".join(matched_skills[:5])

        # Explicitly asks for a full cover letter
        if "cover letter" in q:
            return _fit(user_data.get("cover_letter", "").strip() or (
                f"Dear Hiring Team at {company},\n\n"
                f"I am excited to apply for the {job_title} role. With hands-on experience at HastyGo and SkyBrisk "
                f"working across {skills_str}, I am eager to contribute measurable impact and am available on a 15-day notice period.\n\n"
                f"Sincerely,\nPratham Sharma | +91 7988105180"
            ))

        # Optional free local/Gemini LLM synthesis for truly bespoke questions
        limit_hint = f" (under {max_chars} chars, 1-2 crisp complete sentences)" if (max_chars and max_chars > 0) else " (2 crisp complete sentences)"
        llm_prompt = (
            f"Answer this job application question concisely{limit_hint} as Pratham Sharma.\n"
            f"STRICT TRUTHFULNESS: You are APPLYING to {company} (do NOT say you worked at {company}). "
            f"Only cite verified experience at HastyGo, Best Deal, SkyBrisk, and Nexora (50% efficiency gain). No invented percentages.\n"
            f"Target Role: {job_title} at {company}\n"
            f"JD Context: {(job_desc or '')[:500]}\n"
            f"{cls.RESUME_SUMMARY}\n"
            f"Question: {question_text}\n"
            f"Answer:"
        )
        llm_ans = cls._ask_llm_if_available(llm_prompt)
        if llm_ans and len(llm_ans) > 15:
            return _fit(llm_ans)

        # Deterministic Deep Semantic Matching against Question + Job Description + Resume
        combined_jd = f"{question_text} {job_title} {job_desc}".lower()
        is_ds_or_analytics = any(k in combined_jd for k in [
            "data analyst", "data scientist", "analytics", "sql", "pandas",
            "powerbi", "tableau", "eda", "statistics", "forecasting", "modeling", "excel", "visualization"
        ])
        is_genai = any(k in combined_jd for k in [
            "genai", "generative ai", "llm", "langchain", "rag", "pinecone", "nlp", "agent", "prompt"
        ])
        is_web = any(k in combined_jd for k in [
            "react", "node", "full stack", "fullstack", "frontend", "backend", "fastapi", "django", "web", "api"
        ])

        # Specific question-topic proofs from Pratham's verified resume
        if any(k in q for k in ["sql", "database", "postgres", "mongodb", "query"]):
            proof = (
                "I regularly use SQL, PostgreSQL, and MongoDB alongside Python/Pandas to query, clean, and structure "
                "real-world datasets at SkyBrisk and build scalable data layers in projects like my AI Transport Management System."
            )
        elif any(k in q for k in ["powerbi", "tableau", "visualization", "dashboard", "eda", "excel"]):
            proof = (
                "During my Data Science Internship at SkyBrisk and Deloitte/TATA Data Analytics simulations, I performed "
                "exploratory data analysis (EDA) with Pandas/NumPy and built clear PowerBI and Tableau visualizations to turn raw data into business insights."
            )
        elif is_genai or any(k in q for k in ["llm", "rag", "langchain", "nlp", "generative"]):
            proof = (
                "As a Software Engineer at HastyGo and creator of the Nexora AI Automation Suite, I built a GenAI "
                "medical assistant, fine-tuned LLMs and ML models on real healthcare datasets, and deployed LangChain + Pinecone + FastAPI pipelines "
                "that improved workflow efficiency by 50%."
            )
        elif is_ds_or_analytics:
            proof = (
                "As a Data Science Intern at SkyBrisk, I performed end-to-end data cleaning, exploratory data analysis (EDA) "
                "using Python, Pandas, NumPy, and SQL, and built machine learning models that translated raw datasets into "
                "actionable business insights and reports."
            )
        elif is_web:
            proof = (
                "Through my work at HastyGo and Best Deal, I built responsive React.js/React Native frontends and high-performance "
                "FastAPI/Django/Node.js backend APIs, including Quikry and an AI Transport Management desktop/web platform with 60+ operational features."
            )
        else:
            proof = (
                "Across my work at HastyGo (Software Engineer) and SkyBrisk (Data Science Intern), I have built production "
                "Python backends, data analytics pipelines, and ML-powered automation tools."
            )

        article = "an" if job_title[:1].lower() in ("a", "e", "i", "o", "u") else "a"
        role_ref = "this role" if job_title.lower() == "this role" else f"the {job_title} role"

        # Tailor opening directly to the intent of the question
        if any(w in q for w in ["why do you want", "why are you interested", "why " + company.lower(), "why this role", "why join", "what excites", "what interests"]):
            return _fit(
                f"I am excited to join {company} as {article} {job_title} because the role directly aligns with my background "
                f"in {skills_str}. {proof} I look forward to bringing this hands-on execution mindset to {company}'s projects."
            )

        if any(w in q for w in ["why should we hire", "good fit", "make you suitable", "strengths", "add value"]):
            return _fit(
                f"I bring practical proficiency in {skills_str} backed by real production delivery. {proof} "
                f"I adapt quickly to new engineering and analytical workflows, write clean maintainable code, and can join within 15 days."
            )

        if any(w in q for w in ["reason for", "looking for a change", "why leaving"]):
            return _fit(
                f"I am seeking a full-time {job_title} opportunity at a growth-oriented organization like {company} where I can apply "
                f"my skills in {skills_str} to solve larger, production-scale challenges."
            )

        if any(w in q for w in ["challenging", "challenge", "problem you solved", "difficult"]):
            return _fit(
                f"A key challenge I solved was automating multi-step workflows and noisy real-world data processing using {skills_str}. "
                f"{proof} By structuring clean pipelines and iterative evaluation, we achieved measurable gains in accuracy and 50% higher efficiency."
            )

        if any(w in q for w in ["project", "achievement", "built", "worked on", "proud"]):
            return _fit(
                f"For {role_ref}, a directly relevant highlight is my work using {skills_str}: {proof}"
            )

        if any(w in q for w in ["describe your", "experience with", "explain your", "how have you", "how do you", "how would you", "tell us about"]):
            return _fit(
                f"I have hands-on experience applying {skills_str} in production environments. {proof} "
                f"This directly prepares me to contribute to {company}'s team."
            )

        return _fit(
            f"For {role_ref} at {company}, I bring practical skills in {skills_str}. {proof} "
            f"I am completing my B.E. in Computer Science at Chitkara University (8.5 GPA) and am available within 15 days."
        )

    @classmethod
    def choose_best_option(cls, question_text: str, option_texts: list, job_context: dict = None, platform: str = "LinkedIn") -> int:
        """
        Unified intelligent option selector for Radio Buttons, <select> Dropdowns, and Artdeco Comboboxes.
        Returns the 0-based index of the best option matching Pratham's profile and the question intent.
        """
        if not option_texts:
            return 0

        q = cls.clean_question_text(question_text).lower()
        opts_lower = [o.strip().lower() for o in option_texts]

        def _is_placeholder(o_txt):
            return not o_txt or o_txt in ("select", "select an option", "choose", "choose an option", "-- select --", "please select")

        # 1. Country / Phone code -> India / +91 (works even when label text is blank/missing)
        has_india_opt = any(re.search(r'\bindia\b', o) or "+91" in o for o in opts_lower)
        has_country_peers = any(re.search(r'\b(united states|canada|united kingdom|afghanistan|australia)\b', o) or "+1" in o or "+44" in o for o in opts_lower)
        if any(w in q for w in ["country", "phone country", "country code", "dial code", "citizenship", "nationality"]) or (
            has_india_opt and (has_country_peers or len(opts_lower) >= 5)
        ):
            for i, o in enumerate(opts_lower):
                if o == "india" or "india (+91)" in o or "+91" in o:
                    return i
            for i, o in enumerate(opts_lower):
                if re.search(r'\bindia\b', o) or o == "indian" or o == "in":
                    return i

        # 1b. Timezone dropdown -> IST / Asia/Kolkata
        if any(w in q for w in ["time zone", "timezone"]) or any("kolkata" in o or "+05:30" in o or "utc+5:30" in o for o in opts_lower):
            for kw in ["asia/kolkata", "kolkata", "+05:30", "5:30", "ist", "indian standard"]:
                for i, o in enumerate(opts_lower):
                    if kw in o:
                        return i

        # 1c. City / State / Province / Region dropdown -> Thanesar / Kurukshetra / Haryana / Chandigarh / India / APAC
        if any(w in q for w in ["city", "town", "district", "locality"]) or any(o in ("thanesar", "kurukshetra", "chandigarh", "ambala", "karnal", "panchkula", "gurugram", "gurgaon") for o in opts_lower):
            for kw in ["kurukshetra", "thanesar", "chandigarh", "panchkula", "ambala", "karnal", "gurugram", "gurgaon", "new delhi", "delhi", "noida", "haryana"]:
                for i, o in enumerate(opts_lower):
                    if kw in o:
                        return i

        if any(w in q for w in ["state", "province", "region", "territory", "continent"]) or (any(o == "alabama" or o == "haryana" or o == "asia" for o in opts_lower)):
            for kw in ["haryana", "chandigarh", "kurukshetra", "india", "south asia", "asia-pacific", "asia pacific", "apac", "asia", "outside us", "non-us", "outside the united states", "international", "other", "not applicable"]:
                for i, o in enumerate(opts_lower):
                    if kw in o:
                        return i

        # 2. Visa / Sponsorship / Work Permit & Foreign Work Authorization -> "No" (India -> "Yes")
        foreign_countries = ["united states", "u.s.", "usa", "in the us", "in us", "in the u.s", "united kingdom", "uk", "canada", "europe", "european union", "eu", "australia", "germany", "singapore"]
        is_foreign_work_auth = (
            any(w in q for w in ["authorized", "eligible", "legally", "work permit", "citizen"])
            and any(cls._has_any_word(q, [fc]) for fc in foreign_countries)
            and not cls._has_any_word(q, ["india"])
        )
        if is_foreign_work_auth or any(w in q for w in ["sponsor", "visa", "immigration", "work permit"]):
            for i, o in enumerate(opts_lower):
                if not _is_placeholder(o) and (o == "no" or o.startswith("no ") or o.startswith("no,") or "do not" in o or "not require" in o):
                    return i

        # 3. Negative-intent Yes/No questions -> Prefer "No"
        if any(w in q for w in [
            "other offer", "another offer", "hold any offer", "currently serving",
            "hispanic", "latino", "convict", "felony", "criminal", "conflict of interest",
            "non-compete", "noncompete", "previously worked", "former employee",
            "relative", "family member", "government official", "accommodation"
        ]):
            for i, o in enumerate(opts_lower):
                if not _is_placeholder(o) and (o == "no" or o.startswith("no ") or "not hispanic" in o or "do not" in o or "not " in o):
                    return i

        # 4. Disability / Veteran / Diversity -> Prefer "Decline" / "Prefer not" / "Not a veteran" / "No"
        if any(w in q for w in ["disability", "veteran", "race", "ethnicity", "diversity"]):
            for d in ["i am not a", "not a protected", "not a veteran", "decline", "prefer not", "wish not", "don't wish", "do not wish", "no"]:
                for i, o in enumerate(opts_lower):
                    if d in o or o == "no":
                        return i

        # 5. Gender, Salutation / Prefix (Mr.), & Pronouns
        norm_opts = [re.sub(r'[^a-z]', '', o) for o in opts_lower]
        if any(n in ("mr", "mrs", "ms", "miss", "mister") for n in norm_opts) or any(
            w in q for w in ["salutation", "prefix", "honorific"]
        ):
            for i, n in enumerate(norm_opts):
                if n in ("mr", "mister"):
                    return i
        if "pronoun" in q or any("he/him" in o or "she/her" in o for o in opts_lower):
            for i, o in enumerate(opts_lower):
                if "he/him" in o or o == "he" or o.startswith("he/"):
                    return i
        if "gender" in q:
            for kw in ["male", "prefer not", "decline"]:
                for i, o in enumerate(opts_lower):
                    if (kw == "male" and (o == "male" or o == "man")) or (kw != "male" and kw in o):
                        return i

        # 6. Notice Period / Availability questions (e.g. Below 30 days, Above 30 days, Immediate Joiner)
        if any(w in q for w in ["notice", "join", "serving", "availability", "earliest"]) or any(
            any(k in o for k in ["30 days", "15 days", "immediate", "60 days", "90 days"]) for o in opts_lower
        ):
            for kw in ["immediate", "15 days", "below 30", "less than 30", "0-15", "0 to 15", "0-30", "within 30", "1 month", "30 days"]:
                for i, o in enumerate(opts_lower):
                    if kw in o:
                        return i

        # 7. Current vs Expected Salary / CTC dropdowns (10 to 15 LPA ECTC)
        if any(w in q for w in ["salary", "ctc", "ectc", "cctc", "compensation", "remuneration", "package", "lpa", "lakh"]):
            has_expected_cue = any(w in q for w in ["expected", "expectation", "ectc", "desired", "asking", "target"])
            is_current = any(w in q for w in ["current", "present", "existing", "drawn", "fixed", "cctc"]) and not has_expected_cue
            if is_current:
                for kw in ["0 lpa", "0 lac", "0-", "0 -", "< 3", "<3", "less than 3", "fresher", "0"]:
                    for i, o in enumerate(opts_lower):
                        if kw in o and not _is_placeholder(o):
                            return i
            else:
                for kw in [
                    "10-15", "10 - 15", "10 to 15", "10l - 15l", "10l-15l", "10 - 15 l", "10-15 l",
                    "10,00,000 - 15,00,000", "1000000 - 1500000", "1000000-1500000",
                    "12-15", "12 - 15", "12 to 15", "10-12", "10 - 12", "10 to 12",
                    "12 lpa", "12 lakh", "12l", "1200000", "12,00,000", "12",
                    "10 lpa", "10 lakh", "10l", "1000000", "10,00,000",
                    "15 lpa", "15 lakh", "15l", "1500000", "15,00,000",
                    "10", "15"
                ]:
                    for i, o in enumerate(opts_lower):
                        if kw in o and not _is_placeholder(o):
                            return i

        # 7b. Rating scale options (1-10 or 1-5)
        if any(w in q for w in ["rate your", "scale of", "on a scale", "proficiency"]) and any(o in ("8", "9", "10", "4", "5") for o in opts_lower):
            pref_list = ["4", "5", "3"] if ("5" in opts_lower and "10" not in opts_lower) else ["8", "7", "9", "6"]
            for p in pref_list:
                for i, o in enumerate(opts_lower):
                    if o == p or o.startswith(f"{p} "):
                        return i

        # 8. Experience range (0-1 years, < 1 year, 6 months, 1 year)
        if any(w in q for w in ["experience", "years", "tenure", "total exp"]) or any("year" in o or "month" in o for o in opts_lower):
            if any(u in q for u in ["electronic trading", "algorithmic trading", "sap", "salesforce", "cobol", "mainframe"]):
                for i, o in enumerate(opts_lower):
                    if o == "0" or o.startswith("0 ") or "no " in o or o == "none":
                        return i
            for kw in ["0-1", "0 - 1", "0 to 1", "6 month", "less than 1", "< 1", "<1", "fresher", "entry", "1 year", "0-2", "1-2"]:
                for i, o in enumerate(opts_lower):
                    if kw in o and not _is_placeholder(o):
                        return i
            for i, o in enumerate(opts_lower):
                if o == "1" or o.startswith("1 "):
                    return i

        # 9. Degree / Education
        if any(w in q for w in ["degree", "education", "qualification", "highest"]):
            for kw in ["bachelor", "b.e", "b.tech", "undergraduate", "engineering", "graduate", "yes"]:
                for i, o in enumerate(opts_lower):
                    if kw in o and not _is_placeholder(o):
                        return i

        # 10. Graduation Year
        if any(w in q for w in ["graduation", "completion", "end year", "to year", "passing"]):
            for i, o in enumerate(opts_lower):
                if "2026" in o:
                    return i

        # 11. Language / Skill Proficiency -> Professional / Fluent / Advanced (NEVER "None"!)
        if any(w in q for w in ["proficiency", "fluency", "english", "language", "level of", "skill level"]):
            for kw in ["native", "bilingual", "full professional", "professional", "fluent", "advanced", "intermediate", "working"]:
                for i, o in enumerate(opts_lower):
                    if kw in o:
                        return i

        # 12. Source / How did you hear about us
        if any(w in q for w in ["hear about", "how did you", "source"]):
            for kw in [platform.lower(), "linkedin", "naukri", "job board", "website", "career", "online", "other"]:
                for i, o in enumerate(opts_lower):
                    if kw in o:
                        return i

        # 13. Willingness / Relocation / Work from City / Hybrid / Onsite / Authorization / General Yes-No
        # If asking about work with secondary languages (C++/Java), prefer 'Yes, occasionally' over 'Yes, extensively'
        if any(w in q for w in ["do you work with c++", "c++ in your current", "do you work with java"]):
            for i, o in enumerate(opts_lower):
                if "occasionally" in o or "sometimes" in o or o == "yes":
                    return i
        for i, o in enumerate(opts_lower):
            if _is_placeholder(o):
                continue
            if o == "yes" or o.startswith("yes,") or o.startswith("yes ") or "authorized" in o or "i agree" in o or "i consent" in o:
                return i

        # 14. AI reasoning on unfamiliar multiple-choice before generic fallback
        jc = job_context or {}
        ai_choice = LocalAIBrain.pick_best_option_ai(
            q, option_texts, job_title=jc.get("title", ""), company_name=jc.get("company", "")
        )
        if ai_choice is not None:
            return ai_choice

        # Last fallback: first non-placeholder option (skipping "None" if better choices exist)
        for i, o in enumerate(opts_lower):
            if not _is_placeholder(o) and o != "none":
                return i
        for i, o in enumerate(opts_lower):
            if not _is_placeholder(o):
                return i
        return 0

    @classmethod
    def choose_best_radio_option(cls, question_text: str, option_texts: list, job_context: dict = None) -> int:
        """Backwards-compatible alias for choose_best_option."""
        return cls.choose_best_option(question_text, option_texts, job_context=job_context)
