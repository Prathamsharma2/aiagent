import os
import sys
import time

from analyzer import ResumeAnalyzer
from searcher import JobSearcher 
from applier import JobApplier
from naukri_applier import NaukriApplier
from wwr_applier import WWRApplier
from cover_letter import CoverLetterGenerator
from free_guard import FreeGuard

def get_user_data(cover_letter=""):
    """
    Returns authentic user data extracted directly from Pratham Sharma's Resume.
    """
    return {
        "name": "Pratham Sharma",
        "first_name": "Pratham",
        "last_name": "Sharma",
        "email": "kkrpratham33@gmail.com",
        "phone": "7988105180",
        "country": "India",
        "city": "Haryana",
        "state": "Haryana",
        "postal_code": "136118",
        "address": "Haryana, India",
        "linkedin_url": "https://www.linkedin.com/in/prathamsharma2",
        "github_url": "https://github.com/Prathamsharma2",
        "portfolio_url": "https://github.com/Prathamsharma2",

        # Education (from Resume: Chitkara University, B.E. Computer Science, 2023-2026, GPA 8.5)
        "university": "Chitkara University",
        "degree": "Bachelor of Engineering",
        "field_of_study": "Computer Science",
        "edu_start_year": "2023",
        "edu_start_month": "May",
        "edu_end_year": "2026",
        "edu_end_month": "August",
        "gpa": "8.5",

        # Work Experience (from Resume: Quikry / SkyBrisk)
        "current_company": "Quikry",
        "current_title": "Software Engineer",
        "ds_company": "SkyBrisk",
        "ds_title": "Data Science Intern",
        "work_start_year": "2025",
        "work_start_month": "April",

        # Experience Duration (Strictly 6 months; integer 1 for year inputs to avoid 'Invalid input' errors)
        "experience": "6 months",
        "experience_months": "6",
        "experience_years": "1",

        # Salary & Notice Period (Current: 0, Expected: 12 LPA / 1200000, Notice: 15 days)
        "current_salary": "0",
        "expected_salary": "1200000",
        "expected_salary_lpa": "12",
        "notice_period": "15",
        "notice_period_days": "15",

        "cover_letter": cover_letter
    }

def run_agent():
    print("=" * 60)
    print("🤖 AI JOB APPLICATION HUNTER (100% FREE GUARANTEE)")
    print("🛡️ FreeGuard Active: Automatically skips any paid job or service")
    print("=" * 60)

    # 1. Determine platform choice
    platform = "all"
    if len(sys.argv) > 1:
        platform = sys.argv[1].lower().replace("--", "").replace("platform=", "")
    else:
        print("\nChoose platform to hunt on:")
        print("  1) LinkedIn (Easy Apply)")
        print("  2) Naukri (India 0-1 Yr Apply)")
        print("  3) We Work Remotely (WWR)")
        print("  4) All Free Platforms (Default)")
        try:
            choice = input("\nEnter choice [1-4] (default: 4): ").strip()
            if choice == "1":
                platform = "linkedin"
            elif choice == "2":
                platform = "naukri"
            elif choice == "3":
                platform = "wwr"
            else:
                platform = "all"
        except (KeyboardInterrupt, EOFError):
            platform = "all"

    print(f"\n🚀 Selected Platform Mode: {platform.upper()}")

    # 2. Locate Resume
    script_dir = os.path.dirname(os.path.abspath(__file__))
    webd_resume = os.path.join(script_dir, "resume/WebDresume.pdf")
    ds_resume = os.path.join(script_dir, "resume/Pratham_Sharma_Resume_Final_Dated.pdf")
    if not os.path.exists(ds_resume):
        ds_resume = os.path.join(script_dir, "resume/Datascienceresume.pdf")
    default_resume = ds_resume if os.path.exists(ds_resume) else webd_resume

    if not os.path.exists(default_resume):
        print(f"❌ No resume found in {os.path.join(script_dir, 'resume')}.")
        return

    # 3. Analyze Resume
    analyzer = ResumeAnalyzer(default_resume)
    print("🔍 Analyzing resume...")
    analysis = analyzer.analyze()
    print(f"✅ Found skills: {', '.join(analysis['top_skills'])}")

    cl_gen = CoverLetterGenerator("Pratham Sharma", analysis['top_skills'])
    searcher = JobSearcher()

    all_target_roles = list(dict.fromkeys(
        analysis.get('roles', []) + searcher.DATA_SCIENCE_ROLES + searcher.WEB_DEV_ROLES
    ))
    print(f"🎯 Target Roles ({len(all_target_roles)} total): {', '.join(all_target_roles[:5])}...")

    total_applied = 0
    user_data = get_user_data()

    # ==========================================
    # A. LINKEDIN EASY APPLY
    # ==========================================
    if platform in ["linkedin", "all"]:
        print("\n" + "=" * 50)
        print("💼 [1/3] STARTING LINKEDIN EASY APPLY HUNT")
        print("=" * 50)
        applier = JobApplier(use_tor=False, cover_letter_gen=cl_gen)
        linkedin_jobs = searcher.search_jobs_for_roles(all_target_roles[:4], location="India", count_per_role=25, platform="linkedin")
        
        try:
            for job in linkedin_jobs:
                if total_applied >= 20:
                    print("🏆 Daily Goal Reached! Moving to next platform.")
                    break
                try:
                    cover_letter = cl_gen.generate(job['title'], "Company", job['desc'])
                    user_data["cover_letter"] = cover_letter
                    print(f"\n⚡ [LinkedIn] Hunting: {job['title']}...")
                    new_applied = applier.apply_all_on_search_page(
                        search_url=job['url'],
                        resume_path=default_resume,
                        user_data=user_data,
                        max_apply_per_page=10
                    )
                    total_applied += new_applied
                    print(f"📈 Total Applied on LinkedIn: {total_applied}")
                except Exception as e:
                    print(f"❌ Error in LinkedIn role loop: {e}")
        finally:
            applier.stop_session()

    # ==========================================
    # B. NAUKRI (1-CLICK INDIA ROLES)
    # ==========================================
    if platform in ["naukri", "all"]:
        print("\n" + "=" * 50)
        print("🇮🇳 [2/3] STARTING NAUKRI INDIA HUNT (0-1 Yr Exp)")
        print("=" * 50)
        naukri = NaukriApplier(headless=False)
        naukri_queries = searcher.search_jobs_for_roles(all_target_roles[:4], location="India", platform="naukri")
        
        try:
            for n_job in naukri_queries:
                try:
                    print(f"\n⚡ [Naukri] Hunting: {n_job['title']}...")
                    new_applied = naukri.apply_all_on_search_page(
                        search_url=n_job['url'],
                        user_data=user_data,
                        max_apply_per_page=10
                    )
                    total_applied += new_applied
                    print(f"📈 Total Applied so far: {total_applied}")
                except Exception as e:
                    print(f"❌ Error in Naukri role loop: {e}")
        finally:
            naukri.stop_session()

    # ==========================================
    # C. WE WORK REMOTELY (WWR)
    # ==========================================
    if platform in ["wwr", "all"]:
        print("\n" + "=" * 50)
        print("🌍 [3/3] STARTING WE WORK REMOTELY (WWR) HUNT")
        print("=" * 50)
        wwr = WWRApplier(headless=False)
        try:
            new_applied = wwr.process_wwr_jobs(user_data, max_apply=10)
            total_applied += new_applied
            print(f"📈 Total Applied across all platforms: {total_applied}")
        except Exception as e:
            print(f"❌ Error in WWR hunt: {e}")
        finally:
            wwr.stop_session()

    # ==========================================
    # SUMMARY
    # ==========================================
    print("\n" + "=" * 60)
    print(f"🏁 FINISHED HUNT: Total applications submitted = {total_applied}")
    print("🛡️ 100% Free Guarantee maintained. No paid services were accessed.")
    print("=" * 60)

if __name__ == "__main__":
    run_agent()
