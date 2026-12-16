import json
import os

_PROFILE_CACHE = None


def _profile_path() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "profile.json")


def load_profile(force_reload: bool = False) -> dict:
    """Loads the canonical candidate profile from job-agent/profile.json."""
    global _PROFILE_CACHE
    if _PROFILE_CACHE is not None and not force_reload:
        return _PROFILE_CACHE
    path = _profile_path()
    with open(path, "r", encoding="utf-8") as f:
        _PROFILE_CACHE = json.load(f)
    return _PROFILE_CACHE


def get_user_data_dict(cover_letter: str = "", resume_path: str = "") -> dict:
    """Flattens profile.json into the legacy flat user_data dict expected by appliers."""
    p = load_profile()
    edu = p.get("education", {})
    exp = p.get("experience", {})
    comp = p.get("compensation", {})
    return {
        "name": p.get("name", "Pratham Sharma"),
        "first_name": p.get("first_name", "Pratham"),
        "last_name": p.get("last_name", "Sharma"),
        "salutation": p.get("salutation", "Mr."),
        "gender": p.get("gender", "Male"),
        "pronouns": p.get("pronouns", "He/Him"),
        "email": p.get("email", "kkrpratham33@gmail.com"),
        "phone": p.get("phone", "7988105180"),
        "phone_dial_code": p.get("phone_dial_code", "+91"),
        "phone_e164": f"{p.get('phone_dial_code', '+91')}{p.get('phone', '7988105180')}",
        "phone_full": f"{p.get('phone_dial_code', '+91')} {p.get('phone', '7988105180')}",
        "country": p.get("country", "India"),
        "nationality": p.get("nationality", "Indian"),
        "locality": p.get("locality", "Thanesar"),
        "street": p.get("street", "Thanesar, Kurukshetra, Haryana"),
        "city": p.get("city", "Kurukshetra"),
        "district": p.get("district", "Kurukshetra"),
        "state": p.get("state", "Haryana"),
        "postal_code": p.get("postal_code", "136118"),
        "address": p.get("address", "Thanesar, Kurukshetra, Haryana, India"),
        "preferred_locations": p.get("preferred_locations", ["Kurukshetra", "Chandigarh", "Gurugram", "Delhi NCR", "Noida", "Remote"]),
        "linkedin_url": p.get("linkedin_url", "https://www.linkedin.com/in/prathamsharma2"),
        "github_url": p.get("github_url", "https://github.com/Prathamsharma2"),
        "portfolio_url": p.get("portfolio_url", "https://github.com/Prathamsharma2"),
        "university": edu.get("university", "Chitkara University"),
        "degree": edu.get("degree", "Bachelor of Engineering"),
        "field_of_study": edu.get("field_of_study", "Computer Science"),
        "edu_start_year": edu.get("start_year", "2023"),
        "edu_start_month": edu.get("start_month", "May"),
        "edu_end_year": edu.get("end_year", "2026"),
        "edu_end_month": edu.get("end_month", "August"),
        "gpa": edu.get("gpa", "8.5"),
        "current_company": exp.get("current_company", "HastyGo"),
        "current_title": exp.get("current_title", "Software Engineer"),
        "ds_company": exp.get("ds_company", "SkyBrisk"),
        "ds_title": exp.get("ds_title", "Data Science Intern"),
        "work_start_year": exp.get("work_start_year", "2025"),
        "work_start_month": exp.get("work_start_month", "July"),
        "experience": exp.get("total_text", "6 months"),
        "experience_months": exp.get("months", "6"),
        "experience_years": exp.get("numeric_years", "1"),
        "current_salary": comp.get("current_ctc_annual", "0"),
        "expected_salary": comp.get("expected_ctc_annual", "1200000"),
        "expected_salary_min": comp.get("expected_ctc_min_annual", "1000000"),
        "expected_salary_max": comp.get("expected_ctc_max_annual", "1500000"),
        "expected_salary_lpa": comp.get("expected_ctc_lpa", "12"),
        "expected_salary_min_lpa": comp.get("expected_ctc_min_lpa", "10"),
        "expected_salary_max_lpa": comp.get("expected_ctc_max_lpa", "15"),
        "expected_salary_range_lpa": comp.get("expected_ctc_range_lpa", "10-15"),
        "expected_salary_monthly": comp.get("expected_ctc_monthly", "100000"),
        "notice_period": comp.get("notice_period_days", "15"),
        "notice_period_days": comp.get("notice_period_days", "15"),
        "cover_letter": cover_letter,
        "resume_path": resume_path,
    }


def format_resume_facts() -> str:
    """Renders a concise verified fact sheet directly from profile.json for LLM prompts."""
    p = load_profile()
    edu = p.get("education", {})
    exp = p.get("experience", {})
    comp = p.get("compensation", {})
    known_skills = [k for k, v in (p.get("skills_experience") or {}).items() if v > 0]
    proj_lines = "; ".join(
        f"{pr['name']} ({', '.join(pr.get('stack', [])[:3])}: {pr['highlight']})"
        for pr in p.get("projects", [])
    )
    certs = ", ".join(p.get("certifications", []))
    return (
        f"Candidate: {p['name']} | {p['gender']} | {p['city']}, {p['state']}, {p['country']} | Phone: +91-{p['phone']} | Email: {p['email']}\n"
        f"Education: {edu['university']}, {edu['degree']} in {edu['field_of_study']} ({edu['start_month']} {edu['start_year']} - {edu['end_month']} {edu['end_year']}, GPA {edu['gpa']}/10).\n"
        f"Experience ({exp['total_text']} total, entry-level): {exp['current_title']} at {exp['current_company']} ({exp['work_start_month']} {exp['work_start_year']} - Present: GenAI medical assistant, fine-tuned LLM/ML on healthcare datasets); Founder at Best Deal (API integrations, workflows, AI agents); {exp['ds_title']} at {exp['ds_company']} (Aug 2025 - Present: EDA, Pandas/NumPy, ML prediction models).\n"
        f"Projects: {proj_lines}\n"
        f"Certifications: {certs}\n"
        f"Verified Skills: {', '.join(known_skills)}\n"
        f"Compensation & Logistics: Current CTC = {comp['current_ctc_annual']} | Expected CTC = {comp.get('expected_ctc_range_lpa', '10-15')} LPA ({comp['expected_ctc_annual']} annual midpoint, {comp['expected_ctc_monthly']} monthly) | Notice Period = {comp['notice_period_days']} days | Authorized in India = Yes | Authorized in US/UK/EU/Canada = No | Requires Sponsorship = No."
    )


def choose_phone_value_for_element(el, user_data: dict) -> str:
    """
    Returns '7988105180' when a separate +91 country-code prefix/box or maxlength<=10 is present,
    and '+91 7988105180' when international/+1/+7 E.164 format is expected.
    """
    raw10 = str(user_data.get("phone") or "7988105180").strip()
    dial = str(user_data.get("phone_dial_code") or "+91").strip()
    full_num = f"{dial} {raw10}".strip()
    try:
        max_len = el.get_attribute("maxlength")
        if max_len and str(max_len).isdigit() and int(max_len) <= 10:
            return raw10
        parent_txt = (el.evaluate("e => (e.closest('div,label,td,form')?.innerText || '').slice(0, 120)") or "").strip()
        placeholder = (el.get_attribute("placeholder") or "").lower()
        # Separate +91 prefix already shown beside the input -> fill 10 digits only
        if "+91" in parent_txt and "+91" not in (el.input_value() or "") and not placeholder.startswith("+"):
            return raw10
        # Global tel inputs (especially ones starting with +1 / + / intl-tel-input / YC / Wellfound)
        itype = (el.get_attribute("type") or "").lower()
        if itype == "tel" or placeholder.startswith("+") or "+1" in parent_txt:
            return full_num
    except Exception:
        pass
    return raw10
