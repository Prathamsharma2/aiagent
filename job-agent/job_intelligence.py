"""Modular AI + Rule-Based Job Intelligence Engine.

Separates deterministic eligibility gates from weighted explainable scoring:
  - Technical skills match:      30 pts
  - Experience match:            20 pts
  - Job responsibilities match:  20 pts
  - Education eligibility:       10 pts
  - Location / work mode:        10 pts
  - Career relevance:            10 pts
Total:                          100 pts
"""

from __future__ import annotations

import os
import re
from typing import Any

from profile_loader import load_profile


# Common canonical skills mapped to regexes for accurate JD extraction
SKILL_PATTERNS: dict[str, str] = {
    "Python": r"\bpython\b",
    "FastAPI": r"\bfastapi\b",
    "Flask": r"\bflask\b",
    "Django": r"\bdjango\b",
    "SQL": r"\bsql\b|\bpostgresql\b|\bmysql\b|\bsqlite\b",
    "PostgreSQL": r"\bpostgres(?:ql)?\b",
    "MySQL": r"\bmysql\b",
    "MongoDB": r"\bmongodb\b",
    "JavaScript": r"\bjavascript\b|\bjs\b",
    "TypeScript": r"\btypescript\b",
    "React": r"\breact(?:\.js|js)?\b",
    "Next.js": r"\bnext(?:\.js|js)?\b",
    "Node.js": r"\bnode(?:\.js|js)?\b",
    "Express": r"\bexpress(?:\.js|js)?\b",
    "Tailwind CSS": r"\btailwind\b",
    "HTML/CSS": r"\bhtml5?\b|\bcss3?\b",
    "REST APIs": r"\brest(?:ful)?\s*apis?\b|\bapi\s+integration\b",
    "Git": r"\bgit\b|\bgithub\b",
    "Docker": r"\bdocker\b",
    "Kubernetes": r"\bkubernetes\b|\bk8s\b",
    "AWS": r"\baws\b|\bamazon web services\b",
    "Azure": r"\bazure\b",
    "GCP": r"\bgcp\b|\bgoogle cloud\b",
    "PyTorch": r"\bpytorch\b",
    "TensorFlow": r"\btensorflow\b",
    "Scikit-Learn": r"\bscikit[- ]?learn\b|\bsklearn\b",
    "Pandas": r"\bpandas\b",
    "NumPy": r"\bnumpy\b",
    "Machine Learning": r"\bmachine learning\b|\bml\b",
    "Deep Learning": r"\bdeep learning\b",
    "Generative AI": r"\bgen(?:erative)?\s*ai\b|\bllm(?:s)?\b|\brag\b|\blangchain\b",
    "NLP": r"\bnlp\b|\bnatural language processing\b",
    "Playwright": r"\bplaywright\b",
    "Selenium": r"\bselenium\b",
    "Power BI": r"\bpower\s*bi\b",
    "Tableau": r"\btableau\b",
    "Java": r"\bjava\b",
    "C++": r"\bc\+\+\b",
    "C#": r"\bc#\b|\b\.net\b",
    "Go": r"\bgolang\b|\bgo\s+developer\b",
    "SAP": r"\bsap\b|\babap\b",
    "Salesforce": r"\bsalesforce\b|\bapex\b",
    "DevOps": r"\bdevops\b|\bci/cd\b",
}

NON_SOFTWARE_DOMAINS = (
    "telecaller", "telesales", "bpo", "voice process", "customer support",
    "customer care", "call center", "collection executive", "field sales",
    "door to door", "cold calling", "real estate sales", "insurance agent",
    "accountant", "chartered accountant", "tally", "gst filing", "taxation",
    "graphic designer", "video editor", "ui/ux designer", "photoshop", "illustrator",
    "hr recruiter", "talent acquisition", "payroll", "civil engineer",
    "mechanical engineer", "electrical engineer", "chemical", "pharma",
    "nurse", "doctor", "medical coding", "content writer", "copywriter",
    "sap consultant", "oracle erp", "abap", "servicenow", "salesforce admin",
)

SENIOR_TITLE_MARKERS = (
    "senior", "sr.", "sr ", "staff ", "principal ", "lead ", "tech lead",
    "engineering manager", "architect", "director", "vp ", "head of",
    "manager,", "III", "IV",
)

US_ONLY_PHRASES = (
    "us citizen", "u.s. citizen", "united states citizen",
    "authorized to work in the united states",
    "authorized to work in the us",
    "work authorization in the us",
    "must reside in the united states",
    "gc / citizen", "green card", "w2 only", "c2c only",
    "security clearance", "ts/sci",
)


def _normalize_skill_key(skill_name: str) -> str:
    return skill_name.lower().strip().replace(" ", "_").replace("-", "_").replace(".", "").replace("/", "_")


def extract_job_requirements(job_title: str, job_desc: str = "") -> dict[str, Any]:
    """Extract structured requirements (skills, experience, education, location) from title + JD."""
    title_low = (job_title or "").lower()
    desc_low = (job_desc or "").lower()
    combined = f"{title_low}\n{desc_low}"

    required_skills: list[str] = []
    for label, pattern in SKILL_PATTERNS.items():
        if re.search(pattern, combined, re.IGNORECASE):
            required_skills.append(label)

    # Extract explicit years of experience requested (MUST mention experience/exp or technical stack)
    min_years = 0.0
    max_years = 0.0
    exp_matches = re.findall(
        r"\b(\d{1,2})\s*(?:\+|plus|to|-|–)?\s*(\d{1,2})?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:relevant\s+|work\s+|industry\s+|professional\s+|practical\s+|hands-on\s+|software\s+|data\s+)?(?:experience|exp\b)",
        combined,
    )
    parsed_mins = []
    for lo_s, hi_s in exp_matches:
        lo = int(lo_s)
        hi = int(hi_s) if hi_s else lo
        if 0 <= lo <= 20:
            parsed_mins.append((lo, hi))
    if parsed_mins:
        min_years = min(p[0] for p in parsed_mins)
        max_years = max(p[1] for p in parsed_mins)
        # Only raise min_years via strict phrase if JD didn't already list 0-1 / 0-2 yrs entry range
        if min_years >= 2:
            strict_m = re.search(
                r"(?:minimum|at least|requires?|must have)\s+(\d{1,2})\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:[\w-]+\s+){0,3}(?:experience|exp\b)",
                combined,
            )
            if strict_m:
                min_years = max(min_years, int(strict_m.group(1)))

    # Work mode / location
    work_mode = "onsite"
    if any(k in combined for k in ("remote", "work from home", "wfh")):
        work_mode = "remote"
    elif "hybrid" in combined:
        work_mode = "hybrid"

    mentions_bachelors = bool(re.search(r"\bbachelor|\bb\.?tech|\bb\.?e\.?\b|\bbs/ms|\bundergraduate", combined))
    mentions_phd_optional = bool(re.search(r"(?:or|/|ms/)\s*ph\.?d|\bph\.?d\s*(?:preferred|plus|nice to have|optional|or equivalent)", combined))
    requires_phd = bool(
        re.search(r"(?:must have|requires?|required|mandatory|only)\s+(?:a\s+)?(?:ph\.?d|doctorate)", combined)
    ) and not mentions_bachelors and not mentions_phd_optional
    requires_masters_strict = bool(
        re.search(r"(?:must have|required|only)\s+(?:a\s+)?(?:master'?s|m\.?tech|mca|mba)", combined)
    ) and not mentions_bachelors
    us_only = any(p in combined for p in US_ONLY_PHRASES)

    return {
        "job_title": job_title,
        "required_skills": required_skills,
        "min_years": min_years,
        "max_years": max_years,
        "work_mode": work_mode,
        "requires_phd": requires_phd,
        "requires_masters_strict": requires_masters_strict,
        "us_only": us_only,
        "is_non_software": any(k in title_low for k in NON_SOFTWARE_DOMAINS),
        "is_senior_title": bool(
            re.search(
                r"\b(?:senior|sr\.?|staff|principal|lead|tech lead|technical lead|team lead|engineering manager|architect|director|vp|head of|iii|iv)\b",
                title_low,
            )
        ),
    }


def check_eligibility(reqs: dict[str, Any], profile: dict[str, Any] | None = None) -> dict[str, Any]:
    """Hard eligibility gate BEFORE scoring: returns {eligible, reasons}."""
    prof = profile or load_profile()
    reasons: list[str] = []

    if reqs.get("is_non_software"):
        reasons.append(f"Off-domain / non-software role: {reqs.get('job_title')}")

    if reqs.get("us_only"):
        reasons.append("Requires US citizenship / work authorization (profile authorized for India only)")

    if reqs.get("requires_phd"):
        reasons.append("Requires PhD (profile has B.E. Computer Science)")

    cand_years = float(prof.get("experience", {}).get("total_years", 1))
    min_req_years = float(reqs.get("min_years", 0))
    max_auto_gap = float(prof.get("safety", {}).get("hard_reject_min_years", 4))

    if min_req_years >= max_auto_gap:
        reasons.append(f"Requires {int(min_req_years)}+ yrs experience (profile has {cand_years:g} yr)")
    elif reqs.get("is_senior_title") and min_req_years >= 2:
        reasons.append(f"Senior title requiring {int(min_req_years)}+ yrs experience")
    elif reqs.get("is_senior_title") and "intern" not in reqs.get("job_title", "").lower():
        reasons.append(f"Senior / lead role unsuitable for entry-level / 1 yr experience")

    return {
        "eligible": len(reasons) == 0,
        "reasons": reasons,
    }


def _candidate_skill_lookup(profile: dict[str, Any]) -> dict[str, float]:
    """Build normalized lowercase skill -> years lookup from verified profile."""
    raw = profile.get("skills_experience", {}) or {}
    lookup: dict[str, float] = {}
    for k, v in raw.items():
        try:
            yrs = float(v)
        except (TypeError, ValueError):
            yrs = 0.0
        lookup[_normalize_skill_key(k)] = yrs

    # Add known verified synonyms with >0 experience from primary lists
    aliases = {
        "rest_apis": "rest_api",
        "html_css": "html",
        "scikit_learn": "scikit_learn",
        "generative_ai": "generative_ai",
        "machine_learning": "machine_learning",
        "deep_learning": "deep_learning",
        "tailwind_css": "tailwind",
        "next_js": "nextjs",
        "node_js": "nodejs",
    }
    for alias, canon in aliases.items():
        if canon in lookup and alias not in lookup:
            lookup[alias] = lookup[canon]
    return lookup


def calculate_skill_match(reqs: dict[str, Any], profile: dict[str, Any] | None = None) -> dict[str, Any]:
    """Compare JD required skills against verified skills_experience (30-pt weight)."""
    prof = profile or load_profile()
    lookup = _candidate_skill_lookup(prof)
    req_skills = reqs.get("required_skills", [])

    matched: list[str] = []
    missing: list[str] = []
    for sk in req_skills:
        nk = _normalize_skill_key(sk)
        if lookup.get(nk, 0.0) > 0:
            matched.append(sk)
        else:
            missing.append(sk)

    if not req_skills:
        # Infer from software role keywords
        score = 21
    else:
        ratio = len(matched) / max(len(req_skills), 1)
        # Reward hitting 3+ core skills strongly even if JD lists nice-to-haves
        if len(matched) >= 4 and ratio >= 0.55:
            score = 30
        elif len(matched) >= 2 and ratio >= 0.45:
            score = round(18 + 12 * ratio)
        else:
            score = round(30 * ratio)
        score = max(0, min(30, score))

    return {
        "score": score,
        "matched_skills": matched,
        "missing_skills": missing,
    }


def calculate_experience_match(reqs: dict[str, Any], profile: dict[str, Any] | None = None) -> dict[str, Any]:
    """Score experience compatibility out of 20 points."""
    prof = profile or load_profile()
    cand_years = float(prof.get("experience", {}).get("total_years", 1))
    min_req = float(reqs.get("min_years", 0))
    title_low = reqs.get("job_title", "").lower()

    if any(k in title_low for k in ("intern", "fresher", "trainee", "graduate", "junior", "associate", "entry")):
        return {"score": 20, "compatible": True, "note": "Entry/junior/intern level aligns with 1 yr exp"}
    if min_req == 0:
        return {"score": 18, "compatible": True, "note": "No strict min years specified"}
    if min_req <= cand_years:
        return {"score": 20, "compatible": True, "note": f"Meets {int(min_req)} yr minimum requirement"}
    if min_req <= cand_years + 1.0:
        return {"score": 14, "compatible": True, "note": f"Stretch role ({int(min_req)} yrs vs {cand_years:g} yr)"}
    return {"score": 5, "compatible": False, "note": f"Experience gap ({int(min_req)} yrs required)"}


def _score_responsibilities_and_career(
    job_title: str,
    job_desc: str,
    matched_skills: list[str],
    profile: dict[str, Any],
) -> tuple[int, int, str]:
    """Return (responsibilities_score/20, career_relevance_score/10, reason)."""
    combined = f"{job_title} {job_desc}".lower()
    target_roles = [r.lower() for r in profile.get("target_roles", [])]

    # Responsibilities fit (0-20)
    resp_keywords = (
        "backend", "api", "fastapi", "flask", "django", "full stack", "full-stack",
        "react", "next", "node", "python", "ai", "llm", "rag", "ml",
        "data science", "analytics", "automation", "testing", "database", "sql",
    )
    hits = sum(1 for kw in resp_keywords if kw in combined)
    resp_score = min(20, 8 + hits * 2) if hits else (14 if matched_skills else 6)

    # Career relevance (0-10)
    title_low = job_title.lower()
    if any(r in title_low or title_low in r for r in target_roles):
        rel_score = 10
        reason = "Directly matches target software/AI/data role"
    elif any(k in title_low for k in ("software", "developer", "engineer", "python", "ai", "data", "full stack", "backend", "frontend", "react", "web")):
        rel_score = 9
        reason = "Strong alignment with B.E. CS software/AI career track"
    else:
        rel_score = 5
        reason = "Moderate adjacent engineering relevance"

    return resp_score, rel_score, reason


def _score_education_and_location(reqs: dict[str, Any], job_desc: str, profile: dict[str, Any]) -> tuple[int, int]:
    """Return (education_score/10, location_score/10)."""
    edu_score = 4 if reqs.get("requires_masters_strict") else 10

    combined = f"{reqs.get('job_title', '')} {job_desc}".lower()
    mode = reqs.get("work_mode", "onsite")
    local_haryana_ncr = (
        "kurukshetra", "haryana", "chandigarh", "mohali", "panchkula", "ambala",
        "karnal", "panipat", "faridabad", "gurugram", "gurgaon", "delhi", "noida", "ncr", "remote",
    )
    pan_india_hubs = ("bengaluru", "bangalore", "hyderabad", "pune", "mumbai", "chennai")
    if mode in ("remote", "hybrid") or any(c in combined for c in local_haryana_ncr):
        loc_score = 10
    elif "india" in combined:
        loc_score = 9
    elif any(c in combined for c in pan_india_hubs):
        loc_score = 8
    elif not combined.strip():
        loc_score = 8
    else:
        loc_score = 7
    return edu_score, loc_score


def score_job_match(
    job_title: str,
    company_name: str,
    job_desc: str = "",
    profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute structured 6-factor explainable match score and decision.

    Returns dict compatible with callers checking either `score` or `match_score`.
    """
    prof = profile or load_profile()
    reqs = extract_job_requirements(job_title, job_desc)
    elig = check_eligibility(reqs, prof)
    skills = calculate_skill_match(reqs, prof)
    exp = calculate_experience_match(reqs, prof)

    if not elig["eligible"]:
        result = {
            "job_title": job_title,
            "company": company_name,
            "score": 0,
            "match_score": 0,
            "eligible": False,
            "decision": "SKIP",
            "matched_skills": skills["matched_skills"],
            "missing_skills": skills["missing_skills"],
            "experience_match": False,
            "breakdown": {
                "skills": 0,
                "experience": 0,
                "responsibilities": 0,
                "education": 0,
                "location": 0,
                "career_relevance": 0,
            },
            "reasons": elig["reasons"],
        }
        return result

    resp_score, rel_score, rel_reason = _score_responsibilities_and_career(
        job_title, job_desc, skills["matched_skills"], prof
    )
    edu_score, loc_score = _score_education_and_location(reqs, job_desc, prof)

    total = skills["score"] + exp["score"] + resp_score + edu_score + loc_score + rel_score
    total = max(0, min(100, int(total)))

    if total >= 82:
        decision = "HIGH_PRIORITY"
    elif total >= 60:
        decision = "APPLY"
    elif total >= 45:
        decision = "REVIEW"
    else:
        decision = "SKIP"

    reasons = []
    if skills["matched_skills"]:
        reasons.append(f"Matched verified skills: {', '.join(skills['matched_skills'][:6])}")
    if skills["missing_skills"]:
        reasons.append(f"Missing JD skills: {', '.join(skills['missing_skills'][:4])}")
    reasons.append(exp["note"])
    reasons.append(rel_reason)

    return {
        "job_title": job_title,
        "company": company_name,
        "score": total,
        "match_score": total,
        "eligible": True,
        "decision": decision,
        "matched_skills": skills["matched_skills"],
        "missing_skills": skills["missing_skills"],
        "experience_match": exp["compatible"],
        "breakdown": {
            "skills": skills["score"],
            "experience": exp["score"],
            "responsibilities": resp_score,
            "education": edu_score,
            "location": loc_score,
            "career_relevance": rel_score,
        },
        "reasons": reasons,
    }


def explain_decision(result: dict[str, Any]) -> str:
    """Format a concise 1-line terminal summary for an intelligence decision."""
    score = result.get("match_score", result.get("score", 0))
    decision = result.get("decision", "SKIP")
    matched = ", ".join(result.get("matched_skills", [])[:4]) or "General SWE"
    missing = result.get("missing_skills", [])
    miss_str = f" | Missing: {', '.join(missing[:3])}" if missing else ""
    reason = result.get("reasons", [""])[0]
    return f"[{decision}] {score}/100 | Matched: {matched}{miss_str} | {reason}"


def recommend_resume(
    job_title: str,
    job_desc: str = "",
    profile: dict[str, Any] | None = None,
    resume_router=None,
    lock_resume: bool = False,
    default_resume: str = "",
) -> dict[str, Any]:
    """Recommend best resume track + project highlights without inventing experience."""
    prof = profile or load_profile()
    combined = f"{job_title} {job_desc}".lower()

    if lock_resume and default_resume:
        base_name = os.path.basename(default_resume)
        base_low = base_name.lower()
        track = f"Master Resume ({base_name})" if base_low in ("myresume_updated_dates.pdf", "datascienceresume_all_projects_github_links.pdf", "myresume.pdf") else "WebD / SWE (Locked)"
        path = default_resume
    elif resume_router is not None:
        path, r_type = resume_router.get_resume_for_job(job_title, job_desc)
        path = path or default_resume
        track = "Data Science / AI" if ("data" in (r_type or "").lower() or "science" in os.path.basename(path).lower()) else (r_type or "WebD / Full-Stack SWE")
    else:
        ds_hits = sum(1 for k in ("data scien", "machine learning", "pytorch", "deep learning", "nlp", "ml ", "analytics") if k in combined)
        track = "Data Science / AI" if ds_hits >= 2 else "WebD / Full-Stack SWE"
        path = prof.get("resume", {}).get("default_path", default_resume)

    # Pick most relevant verified projects from profile.json
    projects = prof.get("projects", [])
    highlighted: list[str] = []
    for p in projects:
        tech_hits = sum(1 for t in p.get("tech", []) if t.lower() in combined)
        if tech_hits > 0:
            highlighted.append(p["name"])
    if not highlighted and projects:
        highlighted = [projects[0]["name"]]

    return {
        "track": track,
        "resume_path": path,
        "highlighted_projects": highlighted[:2],
    }
