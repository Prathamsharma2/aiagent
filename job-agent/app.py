import os
import sys
import time
import glob
from playwright.sync_api import sync_playwright

from analyzer import ResumeAnalyzer
from searcher import JobSearcher 
from applier import JobApplier
from naukri_applier import NaukriApplier
from wwr_applier import WWRApplier
from cover_letter import CoverLetterGenerator
from free_guard import FreeGuard
from profile_loader import get_user_data_dict, load_profile
from storage import JobDatabase

def get_user_data(cover_letter="", resume_path=""):
    """
    Returns authentic user data loaded from the Single Source of Truth (`profile.json`).
    """
    return get_user_data_dict(cover_letter=cover_letter, resume_path=resume_path)


def _launch_shared_chrome(session_dir):
    """Launches one persistent Chrome window with stealth so LinkedIn & Naukri run together cleanly."""
    os.makedirs(session_dir, exist_ok=True)
    for lock_file in glob.glob(os.path.join(session_dir, "Singleton*")):
        try:
            os.remove(lock_file)
        except Exception:
            pass

    pw = sync_playwright().start()
    ctx = pw.chromium.launch_persistent_context(
        user_data_dir=session_dir,
        headless=False,
        channel="chrome",
        args=[
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox",
            "--disable-infobars",
            "--disable-dev-shm-usage",
            "--window-size=1280,850"
        ],
        user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
    return pw, ctx


def run_agent():
    print("=" * 60)
    print("🤖 AI JOB APPLICATION HUNTER (100% FREE GUARANTEE)")
    print("🛡️ FreeGuard Active: Automatically skips any paid job or service")
    print("=" * 60)

    # 1. Determine platform, track, and optional external-only start
    platform = "all"
    track = "all"  # 'ds', 'webd', or 'all'
    start_external_only = False
    if len(sys.argv) > 1:
        for arg in sys.argv[1:]:
            a = arg.lower().replace("--", "").replace("platform=", "").replace("track=", "")
            if a in ("linkedin", "naukri", "wwr", "all", "both"):
                platform = a
            elif a in ("ds", "datascience", "data", "webd", "web"):
                track = "ds" if a in ("ds", "datascience", "data") else "webd"
            elif a in ("external", "external_only", "ext"):
                start_external_only = True
    else:
        print("\nChoose platform to hunt on:")
        print("  1) LinkedIn (Easy Apply)")
        print("  2) Naukri (India 0-1 Yr Apply)")
        print("  3) We Work Remotely (WWR)")
        print("  4) Both LinkedIn + Naukri + WWR Together (Default)")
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

    print(f"\n🚀 Selected Platform Mode: {platform.upper()} | Track: {track.upper()}")

    # 2. Locate Resume
    script_dir = os.path.dirname(os.path.abspath(__file__))
    webd_resume = os.path.join(script_dir, "resume/WebDresume.pdf")
    ds_candidates = [
        os.path.join(script_dir, "resume/Pratham_Sharma_Resume_Gaps_Reduced.pdf"),
        os.path.join(script_dir, "resume/Pratham_Sharma_Resume_Final_Dated.pdf"),
        os.path.join(script_dir, "resume/Datascienceresume.pdf"),
    ]
    ds_resume = next((p for p in ds_candidates if os.path.exists(p)), ds_candidates[-1])

    if track == "webd" and os.path.exists(webd_resume):
        default_resume = webd_resume
    else:
        default_resume = ds_resume if os.path.exists(ds_resume) else webd_resume

    if not os.path.exists(default_resume):
        print(f"❌ No resume found in {os.path.join(script_dir, 'resume')}.")
        return

    print(f"📄 Active Resume: {os.path.basename(default_resume)}")

    # 3. Analyze Resume
    analyzer = ResumeAnalyzer(default_resume)
    print("🔍 Analyzing resume...")
    analysis = analyzer.analyze()
    print(f"✅ Found skills: {', '.join(analysis['top_skills'])}")

    cl_gen = CoverLetterGenerator("Pratham Sharma", analysis['top_skills'])
    searcher = JobSearcher()

    if track == "ds":
        all_target_roles = list(searcher.DATA_SCIENCE_ROLES)
    elif track == "webd":
        all_target_roles = list(searcher.WEB_DEV_ROLES)
    else:
        all_target_roles = list(dict.fromkeys(
            analysis.get('roles', []) + searcher.DATA_SCIENCE_ROLES + searcher.WEB_DEV_ROLES
        ))
    print(f"🎯 Target Roles ({len(all_target_roles)} total): {', '.join(all_target_roles[:6])}...")

    total_applied = 0
    li_applied = 0
    naukri_applied = 0
    wwr_applied = 0
    user_data = get_user_data(resume_path=default_resume)
    session_dir = os.path.join(script_dir, "data", "browser_session")

    # ==========================================
    # COMBINED MODE: LINKEDIN + NAUKRI TOGETHER (2 Tabs in 1 Chrome Window!)
    # ==========================================
    if platform in ["all", "both"]:
        print("\n" + "=" * 60)
        print("⚡ RUNNING LINKEDIN + NAUKRI TOGETHER (ROUND-ROBIN MULTI-TAB)")
        print("=" * 60)
        pw, ctx = _launch_shared_chrome(session_dir)
        try:
            li_page = ctx.pages[0] if ctx.pages else ctx.new_page()
            naukri_page = ctx.new_page()

            applier = JobApplier(use_tor=False, cover_letter_gen=cl_gen, lock_resume=(track != "all"), allow_external=True)
            applier.attach_shared_session(ctx, li_page)

            naukri = NaukriApplier(headless=False)
            naukri.attach_shared_session(ctx, naukri_page)
            naukri.ensure_login()

            target_roles = all_target_roles[:10]
            for role in target_roles:
                if total_applied >= 30:
                    print("🏆 Daily Goal Reached! Stopping combined loop.")
                    break

                # Turn A: LinkedIn Tab (switches immediately to Non-Easy Apply once Easy Apply daily limit hits)
                try:
                    li_mode = "external_only" if (applier.easy_apply_limit_reached or start_external_only) else "easy_only"
                    li_jobs = searcher._build_linkedin_jobs(role, location="India", count=25, easy_apply_only=(li_mode == "easy_only"))
                    if li_jobs:
                        print(f"\n💼 [Tab 1 - LinkedIn ({li_mode})] Hunting '{role}'...")
                        user_data["cover_letter"] = cl_gen.generate(role, "Company", li_jobs[0]["desc"])
                        added = applier.apply_all_on_search_page(
                            search_url=li_jobs[0]["url"],
                            resume_path=default_resume,
                            user_data=user_data,
                            max_apply_per_page=3,
                            mode=li_mode,
                        )
                        li_applied += added
                        total_applied += added
                        print(f"📊 Progress -> LinkedIn: {li_applied} | Naukri: {naukri_applied} | Total: {total_applied}")

                    # If Easy Apply daily limit hit right now during easy_only, immediately switch to External ATS for this role!
                    if li_mode == "easy_only" and applier.easy_apply_limit_reached and not applier.security_triggered:
                        ext_jobs = searcher._build_linkedin_jobs(role, location="India", count=50, easy_apply_only=False)
                        if ext_jobs:
                            print(f"\n🌐 [Tab 1 - LinkedIn (external_only)] Switching immediately to Non-Easy Apply for '{role}'...")
                            added_ext = applier.apply_all_on_search_page(
                                search_url=ext_jobs[0]["url"],
                                resume_path=default_resume,
                                user_data=user_data,
                                max_apply_per_page=3,
                                mode="external_only",
                            )
                            li_applied += added_ext
                            total_applied += added_ext
                            print(f"📊 Progress -> LinkedIn: {li_applied} | Naukri: {naukri_applied} | Total: {total_applied}")
                except Exception as e:
                    print(f"❌ Error in LinkedIn turn for {role}: {e}")

                # Turn B: Naukri Tab (up to 3 jobs for this role)
                try:
                    nk_jobs = searcher._build_naukri_jobs(role, location="India", experience=0)
                    if nk_jobs:
                        print(f"\n🇮🇳 [Tab 2 - Naukri] Hunting '{role}'...")
                        added = naukri.apply_all_on_search_page(
                            search_url=nk_jobs[0]["url"],
                            user_data=user_data,
                            max_apply_per_page=3
                        )
                        naukri_applied += added
                        total_applied += added
                        print(f"📊 Progress -> LinkedIn: {li_applied} | Naukri: {naukri_applied} | Total: {total_applied}")
                except Exception as e:
                    print(f"❌ Error in Naukri turn for {role}: {e}")
        finally:
            try:
                ctx.close()
            except Exception:
                pass
            try:
                pw.stop()
            except Exception:
                pass

    # ==========================================
    # SINGLE PLATFORM: LINKEDIN ONLY (Phase 1 Easy Apply -> Phase 2 External ATS)
    # ==========================================
    elif platform == "linkedin":
        print("\n" + "=" * 50)
        print("💼 STARTING LINKEDIN HUNT (Easy Apply first -> Auto External ATS)")
        print("=" * 50)
        applier = JobApplier(use_tor=False, cover_letter_gen=cl_gen, lock_resume=(track != "all"), allow_external=True)
        linkedin_easy = searcher.search_jobs_for_roles(all_target_roles[:10], location="India", count_per_role=25, platform="linkedin", easy_apply_only=True)
        linkedin_ext = searcher.search_jobs_for_roles(all_target_roles[:10], location="India", count_per_role=75, platform="linkedin", easy_apply_only=False)
        easy_applied = 0
        ext_applied = 0
        try:
            # Phase 1: Easy Apply until daily limit is hit or batch cap (20) reached
            if not start_external_only and not applier.easy_apply_limit_reached:
                for job in linkedin_easy:
                    if applier.page and applier.page.is_closed():
                        break
                    if applier.security_triggered:
                        print("\n🛑 Security Kill Switch activated! Stopping Phase 1 cleanly.")
                        break
                    if applier.easy_apply_limit_reached:
                        print("\n⚠️ Easy Apply daily limit reached! Automatically switching to Non-Easy Apply (External ATS) jobs...")
                        break
                    if easy_applied >= 20:
                        print("\n✅ Easy Apply batch cap (20) reached! Automatically switching to Non-Easy Apply (External ATS) jobs...")
                        break
                    try:
                        user_data["cover_letter"] = cl_gen.generate(job['title'], "Company", job['desc'])
                        print(f"\n⚡ [LinkedIn Easy Apply] Hunting: {job['title']}...")
                        new_applied = applier.apply_all_on_search_page(
                            search_url=job['url'],
                            resume_path=default_resume,
                            user_data=user_data,
                            max_apply_per_page=10,
                            mode="easy_only",
                        )
                        easy_applied += new_applied
                        li_applied += new_applied
                        total_applied += new_applied
                    except Exception as e:
                        print(f"❌ Error in LinkedIn Easy Apply loop: {e}")

            # Phase 2: Non-Easy Apply (External Company ATS)
            if not applier.security_triggered:
                print("\n" + "=" * 50)
                print("🌐 PHASE 2: NON-EASY APPLY / EXTERNAL COMPANY ATS HUNT")
                print("=" * 50)
                for job in linkedin_ext:
                    if applier.page and applier.page.is_closed():
                        break
                    if applier.security_triggered:
                        print("\n🛑 Security Kill Switch activated! Stopping Phase 2 cleanly.")
                        break
                    if ext_applied >= 15:
                        break
                    try:
                        user_data["cover_letter"] = cl_gen.generate(job['title'], "Company", job['desc'])
                        print(f"\n🌐 [LinkedIn External ATS] Hunting: {job['title']}...")
                        new_applied = applier.apply_all_on_search_page(
                            search_url=job['url'],
                            resume_path=default_resume,
                            user_data=user_data,
                            max_apply_per_page=8,
                            mode="external_only",
                        )
                        ext_applied += new_applied
                        li_applied += new_applied
                        total_applied += new_applied
                    except Exception as e:
                        print(f"❌ Error in LinkedIn External ATS loop: {e}")
        finally:
            applier.stop_session()

    # ==========================================
    # SINGLE PLATFORM: NAUKRI ONLY
    # ==========================================
    elif platform == "naukri":
        print("\n" + "=" * 50)
        print("🇮🇳 STARTING NAUKRI INDIA HUNT (0-1 Yr Exp)")
        print("=" * 50)
        naukri = NaukriApplier(headless=False)
        naukri_queries = searcher.search_jobs_for_roles(all_target_roles[:5], location="India", platform="naukri")
        try:
            for n_job in naukri_queries:
                try:
                    print(f"\n⚡ [Naukri] Hunting: {n_job['title']}...")
                    new_applied = naukri.apply_all_on_search_page(
                        search_url=n_job['url'],
                        user_data=user_data,
                        max_apply_per_page=10
                    )
                    naukri_applied += new_applied
                    total_applied += new_applied
                except Exception as e:
                    print(f"❌ Error in Naukri role loop: {e}")
        finally:
            naukri.stop_session()

    # ==========================================
    # WE WORK REMOTELY (WWR)
    # ==========================================
    if platform in ["wwr", "all"]:
        print("\n" + "=" * 50)
        print("🌍 STARTING WE WORK REMOTELY (WWR) HUNT")
        print("=" * 50)
        wwr = WWRApplier(headless=False)
        try:
            new_applied = wwr.process_wwr_jobs(user_data, max_apply=10)
            wwr_applied += new_applied
            total_applied += new_applied
        except Exception as e:
            print(f"❌ Error in WWR hunt: {e}")
        finally:
            wwr.stop_session()

    # ==========================================
    # SUMMARY + APPLICATION ANALYTICS
    # ==========================================
    print("\n" + "=" * 60)
    print(f"🏁 FINISHED HUNT: Total = {total_applied} (LinkedIn: {li_applied}, Naukri: {naukri_applied}, WWR: {wwr_applied})")
    print("🛡️ 100% Free Guarantee maintained. No paid services were accessed.")
    print("=" * 60)
    JobDatabase().print_analytics_report()

if __name__ == "__main__":
    args_low = [a.lower() for a in sys.argv[1:]]
    if any(a in ("--reset-limit", "reset-limit") for a in args_low):
        JobDatabase().clear_easy_apply_limit_today()
        print("✅ Cleared today's Easy Apply daily limit flag.")
    if any(a in ("--stats", "stats", "--analytics") for a in args_low):
        JobDatabase().print_analytics_report()
    elif args_low == ["--reset-limit"] or args_low == ["reset-limit"]:
        pass
    else:
        run_agent()
