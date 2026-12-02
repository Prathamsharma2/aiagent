import os
import re
import json


class QuestionAnswerer:
    """
    Context-aware question answering engine for job application forms (LinkedIn, Naukri, etc.).
    Analyzes BOTH the specific form question AND the actual job description (title, company, JD)
    against Pratham Sharma's verified resume to produce exact, meaningful answers.
    """

    # Verified skills from Pratham Sharma's Resume
    RESUME_SKILLS = [
        "Python", "SQL", "PostgreSQL", "Machine Learning", "Data Science",
        "Data Analysis", "Data Visualization", "Pandas", "NumPy", "Scikit-learn",
        "PyTorch", "TensorFlow", "Keras", "NLP", "LangChain", "Generative AI",
        "FastAPI", "Django", "Flask", "Node.js", "React.js", "Next.js",
        "JavaScript", "C++", "Java", "PowerBI", "Tableau", "MongoDB",
        "Firebase", "Supabase", "Docker", "Git", "REST API", "OpenCV", "Hugging Face"
    ]

    OPEN_ENDED_CUES = [
        "why do you", "why would you", "why are you", "why should we",
        "why this", "what interests you", "what motivates you",
        "tell us about", "tell me about", "describe your", "describe a",
        "explain your", "explain how", "elaborate", "briefly describe",
        "how have you", "how did you", "what projects", "key achievements",
        "cover letter", "additional information", "anything else",
        "introduce yourself", "about yourself", "summary", "pitch",
        "strengths", "career goals", "why fit", "good fit", "make you suitable"
    ]

    @classmethod
    def clean_question_text(cls, raw_text: str) -> str:
        """Strip validation error strings and extra whitespace from a form label/container."""
        if not raw_text:
            return ""
        text = raw_text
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
        # Short factual labels are NEVER open-ended, even if rendered as a <textarea>
        short_factual_cues = [
            "ctc", "salary", "compensation", "package", "remuneration", "stipend",
            "notice period", "notice", "phone", "mobile", "email", "linkedin",
            "github", "portfolio", "website", "postal", "zip", "pin code",
            "cgpa", "gpa", "percentage", "graduation year", "university", "college",
            "current company", "current title", "current location", "city"
        ]
        # Only override short_factual if it explicitly asks "why" or "describe"
        has_open_cue = any(cue in q_lower for cue in cls.OPEN_ENDED_CUES)
        if not has_open_cue and any(fc in q_lower for fc in short_factual_cues):
            return False

        if has_open_cue:
            return True

        # Long question wording in a textarea (e.g. > 60 chars and not a yes/no or numeric count)
        if is_textarea and len(q_lower) > 65 and not any(
            k in q_lower for k in ["how many years", "comfortable to work", "willing to relocate", "yes or no"]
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
    ) -> str:
        """
        Returns the most accurate, meaningful answer for ANY <input> or <textarea>.
        """
        job_context = job_context or {}
        job_title = job_context.get("title") or "this role"
        company_name = job_context.get("company") or "your team"
        job_desc = job_context.get("desc") or ""

        q_clean = cls.clean_question_text(question_text)
        q = q_clean.lower()

        phone_val = (user_data.get("phone") or "7988105180").strip()

        # 1. Phone / Contact
        if any(w in q for w in ["phone", "mobile", "contact number", "cell", "telephone", "whatsapp"]):
            return phone_val

        # 2. Email
        if "email" in q or "e-mail" in q:
            return user_data.get("email", "kkrpratham33@gmail.com")

        # 3. Salary / CTC / Compensation (CRITICAL: Check BEFORE cover letter / open-ended!)
        if any(w in q for w in ["salary", "ctc", "lpa", "package", "compensation", "remuneration", "pay", "stipend", "earnings"]):
            is_current = any(w in q for w in ["current", "present", "existing", "drawn", "fixed", "last", "previous"])
            is_lpa = any(w in q for w in ["lpa", "lakh", "lac", "lakhs", "lacs"])
            if is_current:
                return user_data.get("current_salary", "0")
            if is_lpa:
                return user_data.get("expected_salary_lpa", "12")
            return user_data.get("expected_salary", "1200000")

        # 4. Notice Period / Availability
        if any(w in q for w in ["notice", "joining", "how soon can you", "earliest start", "availability to join"]):
            if is_num or "days" in q:
                return user_data.get("notice_period", "15")
            return f"{user_data.get('notice_period', '15')} days" if is_textarea else user_data.get("notice_period", "15")

        # 5. Open-ended descriptive questions (Job-Aware & Resume-Backed!)
        if cls.is_open_ended_question(q, is_textarea=is_textarea):
            return cls._generate_meaningful_answer(q_clean, job_title, company_name, job_desc, user_data)

        # 6. Numeric / Skill / Experience duration fields
        has_month = any(w in q for w in ["month", "months"])
        has_exp = any(w in q for w in [
            "year", "experience", "exp", "scale", "rating", "score", "tenure", "duration",
            "python", "react", "sql", "aws", "node", "fastapi", "django",
            "java", "javascript", "typescript", "c++", "c#", "golang",
            "machine learning", "data", "ml", "ai", "docker", "kubernetes",
            "git", "linux", "cloud", "api", "rest", "backend", "frontend",
            "html", "css", "vue", "angular", "spark", "hadoop", "pandas",
            "visualization", "deep learning", "nlp", "framework", "frameworks",
            "algorithm", "algorithms", "tableau", "powerbi", "excel", "nosql",
            "scikit", "numpy", "tensorflow", "pytorch", "keras", "opencv", "llm", "genai",
            "analytics", "statistics", "modeling", "etl", "dashboard", "bi"
        ])
        if has_exp:
            if has_month:
                return user_data.get("experience_months", "6")
            return user_data.get("experience_years", "1")

        # 7. URLs
        if "linkedin" in q:
            return user_data.get("linkedin_url", "https://www.linkedin.com/in/prathamsharma2")
        if "github" in q or "git " in q:
            return user_data.get("github_url", "https://github.com/Prathamsharma2")
        if any(w in q for w in ["website", "portfolio", "url", "blog"]):
            return user_data.get("portfolio_url", "https://github.com/Prathamsharma2")

        # 8. Location / Address
        if any(w in q for w in ["comfortable", "willing", "relocate", "commute", "hybrid", "onsite", "on-site", "shift", "travel", "authorized", "eligible"]):
            return "Yes"
        if any(w in q for w in ["country", "nation"]):
            return user_data.get("country", "India")
        if "nationality" in q:
            return "Indian"
        if "state" in q or "province" in q:
            return user_data.get("state", "Haryana")
        if "city" in q or "town" in q:
            return user_data.get("city", "Haryana")
        if any(w in q for w in ["zip", "postal", "pin"]):
            return user_data.get("postal_code", "136118")
        if any(w in q for w in ["location", "address"]):
            return user_data.get("address", "Haryana, India")

        # 9. Education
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

        # 10. Work History
        if any(w in q for w in ["employer", "organization", "most recent company", "current company", "previous company"]) or ("company" in q and "about" not in q and "size" not in q):
            return user_data.get("current_company", "Quikry")
        if any(w in q for w in ["designation", "job title", "current title", "recent title", "role title"]):
            return user_data.get("current_title", "Software Engineer")
        if "headline" in q:
            if any(k in job_title.lower() for k in ["data", "analyst", "scientist", "ml", "ai"]):
                return "Computer Science Engineer | Data Science, Python, SQL, Machine Learning & GenAI"
            return "Computer Science Engineer | Full-Stack Developer (Python, React, FastAPI, Node.js)"

        # 11. Generic fallback
        if is_num:
            return "1"
        if is_textarea:
            return cls._generate_meaningful_answer(q_clean, job_title, company_name, job_desc, user_data)
        if any(w in q for w in ["do you", "are you", "have you", "can you", "will you"]):
            return "Yes"
        return "Yes"

    @classmethod
    def _generate_meaningful_answer(cls, question_text: str, job_title: str, company_name: str, job_desc: str, user_data: dict) -> str:
        """
        Craft a meaningful, concise, job-aware response tailored to the exact question,
        the company, the job description, and Pratham Sharma's real resume.
        """
        q = (question_text or "").lower()
        company = company_name.strip() if company_name and company_name.lower() not in ["company", "linkedin", "unknown company"] else "your team"
        matched_skills = cls.extract_matching_skills(question_text, job_title, job_desc)
        skills_str = ", ".join(matched_skills[:5])

        combined_jd = f"{question_text} {job_title} {job_desc}".lower()
        is_ds_or_analytics = any(k in combined_jd for k in [
            "data analyst", "data scientist", "analytics", "sql", "pandas",
            "powerbi", "tableau", "eda", "statistics", "forecasting", "modeling"
        ])
        is_genai = any(k in combined_jd for k in [
            "genai", "generative ai", "llm", "langchain", "rag", "pinecone", "nlp", "agent"
        ])
        is_web = any(k in combined_jd for k in [
            "react", "node", "full stack", "fullstack", "frontend", "backend", "fastapi", "django", "web"
        ])

        # Explicitly asks for a full cover letter
        if "cover letter" in q:
            return user_data.get("cover_letter", "").strip() or (
                f"Dear Hiring Team at {company},\n\n"
                f"I am excited to apply for the {job_title} role. With hands-on experience at Quikry and SkyBrisk "
                f"working across {skills_str}, I am eager to contribute measurable impact and am available on a 15-day notice period.\n\n"
                f"Sincerely,\nPratham Sharma | 7988105180"
            )

        # Pick strongest relevant proof point from Pratham's real resume
        if is_genai:
            proof = (
                "As a Software Engineer at Quikry and creator of the Nexora AI Automation Suite, I built a GenAI "
                "medical assistant, fine-tuned LLMs on real datasets, and deployed LangChain + Pinecone + FastAPI pipelines "
                "that improved workflow efficiency by 50%."
            )
        elif is_ds_or_analytics:
            proof = (
                "As a Data Science Intern at SkyBrisk, I performed end-to-end data cleaning, exploratory data analysis (EDA) "
                "using Python, Pandas, NumPy, and SQL, and built machine learning models that translated raw datasets into "
                "actionable business insights and dashboards."
            )
        elif is_web:
            proof = (
                "Through my roles at Quikry and Launched Global, I built scalable React.js frontends and high-performance "
                "FastAPI/Django/Node.js backend APIs, including an AI Transport Management platform with 60+ operational views."
            )
        else:
            proof = (
                "Across my work at Quikry (Software Engineer) and SkyBrisk (Data Science Intern), I have built production "
                "Python backends, data analytics pipelines, and ML-powered automation tools."
            )

        # Tailor opening directly to what the question asks
        article = "an" if job_title[:1].lower() in ("a", "e", "i", "o", "u") else "a"
        if any(w in q for w in ["why do you want", "why are you interested", "why " + company.lower(), "why this role", "why join"]):
            return (
                f"I am excited to join {company} as {article} {job_title} because the role directly aligns with my background "
                f"in {skills_str}. {proof} I am eager to bring this hands-on execution mindset to {company}'s projects "
                f"and deliver fast, reliable results."
            )

        if any(w in q for w in ["why should we hire", "good fit", "make you suitable", "strengths", "add value"]):
            return (
                f"I bring a strong blend of {skills_str} backed by real production delivery. {proof} "
                f"I adapt quickly to new engineering and analytical workflows, write clean maintainable code, and can join within 15 days."
            )

        if any(w in q for w in ["project", "achievement", "built", "worked on"]):
            return (
                f"For the {job_title} role, a key relevant experience is my work using {skills_str}: {proof}"
            )

        if any(w in q for w in ["describe your", "experience with", "explain your", "how have you", "tell us about"]):
            return (
                f"I have practical hands-on experience applying {skills_str} in production environments. {proof} "
                f"This directly prepares me to contribute to the {job_title} responsibilities at {company}."
            )

        # Default meaningful job-aware summary
        return (
            f"For the {job_title} position at {company}, I bring practical skills in {skills_str}. {proof} "
            f"I am pursuing my B.E. in Computer Science at Chitkara University (8.5 GPA) and am available to join within 15 days."
        )

    @classmethod
    def choose_best_radio_option(cls, question_text: str, option_texts: list, job_context: dict = None) -> int:
        """
        Given a radio group's question text and option labels, returns the 0-based index
        of the smartest option matching Pratham's real profile and the job context.
        """
        if not option_texts:
            return 0

        q = cls.clean_question_text(question_text).lower()
        opts_lower = [o.strip().lower() for o in option_texts]

        # 1. Visa / Sponsorship / Work Permit -> Prefer "No"
        if any(w in q for w in ["sponsor", "visa", "immigration", "work permit"]):
            for i, o in enumerate(opts_lower):
                if o == "no" or o.startswith("no ") or "do not" in o or "not require" in o:
                    return i

        # 2. Disability / Veteran / Demographic -> Prefer "Decline" / "Prefer not" / "No"
        if any(w in q for w in ["disability", "veteran", "gender", "race", "ethnicity", "diversity"]):
            for i, o in enumerate(opts_lower):
                if any(d in o for d in ["decline", "prefer not", "wish not", "don't wish", "no"]):
                    return i

        # 3. Notice Period / Availability questions (e.g. Below 30 days, Above 30 days, Immediate Joiner)
        if any(w in q for w in ["notice", "join", "serving", "availability"]) or any(
            any(k in o for k in ["30 days", "15 days", "immediate", "days"]) for o in opts_lower
        ):
            for kw in ["immediate", "15 days", "below 30", "less than 30", "0-15", "0 to 15", "0-30", "within 30", "1 month", "30 days"]:
                for i, o in enumerate(opts_lower):
                    if kw in o:
                        return i

        # 4. Experience range radio buttons (0-1 years, < 1 year, 6 months, 1-2 years)
        if any(w in q for w in ["experience", "years"]) or any("year" in o or "month" in o for o in opts_lower):
            for kw in ["0-1", "0 - 1", "0 to 1", "6 month", "less than 1", "< 1", "<1", "fresher", "1 year", "0-2", "1-2"]:
                for i, o in enumerate(opts_lower):
                    if kw in o:
                        return i

        # 5. Degree / Education radio buttons
        if any(w in q for w in ["degree", "education", "qualification", "graduate"]):
            for kw in ["bachelor", "b.e", "b.tech", "undergraduate", "yes"]:
                for i, o in enumerate(opts_lower):
                    if kw in o:
                        return i

        # 6. Willingness / Relocation / Work from City / Hybrid / Onsite / Skills / General Yes-No
        # Note: Only check "no" for night shift or bond if user prefers; usually "Yes" is needed to pass screening
        for i, o in enumerate(opts_lower):
            if o == "yes" or o.startswith("yes,") or o.startswith("yes ") or "authorized" in o or "i agree" in o or "i consent" in o:
                return i

        return 0
