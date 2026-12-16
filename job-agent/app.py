import os
import signal
import subprocess
import sys
import threading
import time
import glob
from playwright.sync_api import sync_playwright

from analyzer import ResumeAnalyzer
from searcher import JobSearcher 
from applier import JobApplier
from naukri_applier import NaukriApplier
from portal_applier import PortalApplier
from wwr_applier import WWRApplier
from cover_letter import CoverLetterGenerator
from free_guard import FreeGuard
from profile_loader import get_user_data_dict, load_profile
from storage import JobDatabase, clean_chrome_profile_state

def get_user_data(cover_letter="", resume_path=""):
    """
    Returns authentic user data loaded from the Single Source of Truth (`profile.json`).
    """
    return get_user_data_dict(cover_letter=cover_letter, resume_path=resume_path)


def _launch_shared_chrome(session_dir):
    """Launches one persistent Chrome window cleanly (no Restore-pages bubble or leftover tabs)."""
    clean_chrome_profile_state(session_dir)

    pw = sync_playwright().start()
    ctx = pw.chromium.launch_persistent_context(
        user_data_dir=session_dir,
        headless=False,
        channel="chrome",
        args=[
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-session-crashed-bubble",
            "--hide-crash-restore-bubble",
            "--disable-infobars",
            "--disable-dev-shm-usage",
            "--window-size=1280,850"
        ],
        user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
    # Open a fresh tab cleanly and close stale/about:blank restored tabs
    old_pages = list(ctx.pages)
    fresh_page = ctx.new_page()
    for stale_p in old_pages:
        try:
            if stale_p != fresh_page and not stale_p.is_closed():
                stale_p.close()
        except Exception:
            pass
    return pw, ctx


def _sigterm_handler(_signum, _frame):
    raise KeyboardInterrupt()


def _run_parallel_platforms(targets, track="all", start_external_only=False):
    """Launches every platform in its own isolated subprocess & dedicated Chrome window simultaneously."""
    script_path = os.path.abspath(__file__)
    print("\n" + "=" * 66)
    print(f"🚀 PARALLEL MULTI-WINDOW LAUNCH ({len(targets)} platforms at once!)")
    print("   🪟 Each platform opens in its own dedicated Chrome window simultaneously.")
    print("=" * 66, flush=True)

    extra_args = ["--quick-login"]
    if track in ("ds", "webd"):
        extra_args.append(track)
    if start_external_only:
        extra_args.append("external")

    procs = []
    threads = []
    print_lock = threading.Lock()

    def _stream(name, proc):
        tag = name.upper()
        try:
            for line in iter(proc.stdout.readline, ""):
                txt = line.rstrip("\r\n")
                if txt:
                    with print_lock:
                        print(f"[{tag}] {txt}", flush=True)
        except Exception:
            pass

    try:
        for i, tgt in enumerate(targets):
            if i > 0:
                time.sleep(1.5)  # Stagger Chrome launches cleanly to avoid disk/CPU spikes
            cmd = [sys.executable, "-u", script_path, tgt] + extra_args
            p = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            procs.append((tgt, p))
            t = threading.Thread(target=_stream, args=(tgt, p), daemon=True)
            t.start()
            threads.append(t)
            with print_lock:
                print(f"🪟 Started dedicated window worker: {tgt.upper()} (PID {p.pid})", flush=True)

        for tgt, p in procs:
            rc = p.wait()
            with print_lock:
                print(f"🏁 Worker finished: {tgt.upper()} (exit={rc})", flush=True)
        for t in threads:
            t.join(timeout=2)
    except (KeyboardInterrupt, SystemExit):
        print("\n🛑 Stopping all parallel platform windows...", flush=True)
        for _, p in procs:
            try:
                if p.poll() is None:
                    p.terminate()
            except Exception:
                pass
        for _, p in procs:
            try:
                p.wait(timeout=5)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
    finally:
        for _, p in procs:
            if p.poll() is None:
                try:
                    p.terminate()
                except Exception:
                    pass

    print("\n" + "=" * 66)
    print("🏁 ALL PARALLEL PLATFORM WORKERS FINISHED")
    print("=" * 66)
    JobDatabase().print_analytics_report()


def run_agent():
    try:
        signal.signal(signal.SIGTERM, _sigterm_handler)
    except Exception:
        pass
    db = JobDatabase()
    db.ensure_daily_rollover()
    daily = db.get_daily_state()
    print("=" * 60)
    print("🤖 AI JOB APPLICATION HUNTER (100% FREE GUARANTEE)")
    print("🛡️ FreeGuard Active: Automatically skips any paid job or service")
    print(f"📅 Active Date: {daily['active_date']} | Phase: {daily['current_phase']} | Easy Today: {daily['easy_applied_today']} | Ext Today: {daily['external_applied_today']} | Outreach Today: {daily['outreach_sent_today']}")
    print("=" * 60)

    # 1. Determine platform, track, and optional flags
    platform = "all"
    track = "all"  # 'ds', 'webd', or 'all'
    start_external_only = False
    quick_login = False
    sequential_mode = False
    if len(sys.argv) > 1:
        for arg in sys.argv[1:]:
            a = arg.lower().replace("--", "").replace("platform=", "").replace("track=", "")
            if a in ("linkedin", "naukri", "wwr", "portals", "hirist", "foundit", "cutshort", "yc_waas", "wellfound", "internshala", "all", "parallel", "both"):
                platform = a
            elif a in ("ds", "datascience", "data", "webd", "web"):
                track = "ds" if a in ("ds", "datascience", "data") else "webd"
            elif a in ("external", "external_only", "ext"):
                start_external_only = True
            elif a in ("quick-login", "quick_login"):
                quick_login = True
            elif a in ("sequential", "seq"):
                sequential_mode = True
    else:
        print("\nChoose platform to hunt on:")
        print("  1) LinkedIn (Easy Apply)")
        print("  2) Naukri (India 0-1 Yr Apply)")
        print("  3) We Work Remotely (WWR)")
        print("  4) Logged-In Job Portals (Hirist, Foundit, Cutshort, YC, Wellfound, Internshala)")
        print("  5) All Platforms Together in Parallel Windows (Default)")
        try:
            choice = input("\nEnter choice [1-5] (default: 5): ").strip()
            if choice == "1":
                platform = "linkedin"
            elif choice == "2":
                platform = "naukri"
            elif choice == "3":
                platform = "wwr"
            elif choice == "4":
                platform = "portals"
            else:
                platform = "all"
        except (KeyboardInterrupt, EOFError):
            platform = "all"

    if not sequential_mode:
        if platform in ("all", "parallel"):
            _run_parallel_platforms(
                ["linkedin", "naukri", "wwr", "hirist", "foundit", "cutshort", "yc_waas", "wellfound", "internshala"],
                track=track,
                start_external_only=start_external_only,
            )
            return
        if platform == "both":
            _run_parallel_platforms(["linkedin", "naukri"], track=track, start_external_only=start_external_only)
            return
        if platform == "portals":
            _run_parallel_platforms(
                ["hirist", "foundit", "cutshort", "yc_waas", "wellfound", "internshala"],
                track=track,
                start_external_only=start_external_only,
            )
            return

    print(f"\n🚀 Selected Platform Mode: {platform.upper()} | Track: {track.upper()}")
    print("📍 Home Base: Kurukshetra, Haryana (136118) | Search Order: Haryana → Chandigarh → Gurugram → India")

    # 2. Locate Resume (MYRESUME_Updated_Dates.pdf is active master resume)
    script_dir = os.path.dirname(os.path.abspath(__file__))
    primary_candidates = [
        os.path.join(script_dir, "resume/MYRESUME_Updated_Dates.pdf"),
        os.path.join(script_dir, "resume/DATASCIENCERESUME_All_Projects_GitHub_Links.pdf"),
        os.path.join(script_dir, "resume/MYRESUME.pdf"),
    ]
    primary_resume = next((p for p in primary_candidates if os.path.exists(p)), primary_candidates[0])
    webd_candidates = [
        os.path.join(script_dir, "resume/WebDresume_Improved.pdf"),
        os.path.join(script_dir, "resume/WebDresume.pdf"),
    ]
    webd_resume = next((p for p in webd_candidates if os.path.exists(p)), webd_candidates[-1])
    ds_candidates = [
        os.path.join(script_dir, "resume/MYRESUME_Updated_Dates.pdf"),
        os.path.join(script_dir, "resume/DATASCIENCERESUME_All_Projects_GitHub_Links.pdf"),
        os.path.join(script_dir, "resume/Pratham_Sharma_Resume_Improved.pdf"),
        os.path.join(script_dir, "resume/Pratham_Sharma_Resume_Gaps_Reduced.pdf"),
        os.path.join(script_dir, "resume/Pratham_Sharma_Resume_Final_Dated.pdf"),
        os.path.join(script_dir, "resume/Datascienceresume.pdf"),
    ]
    ds_resume = next((p for p in ds_candidates if os.path.exists(p)), ds_candidates[-1])

    if track == "ds" and os.path.exists(ds_resume):
        default_resume = ds_resume
    elif track == "webd" and os.path.exists(primary_resume):
        default_resume = primary_resume
    elif os.path.exists(primary_resume):
        default_resume = primary_resume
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
    portals_applied = 0
    user_data = get_user_data(resume_path=default_resume)
    session_dir = os.path.join(script_dir, "data", "browser_session")

    # ==========================================
    # COMBINED MODE: DEDICATED CHROME WINDOW PER PLATFORM
    # Window 1 -> LinkedIn only (Easy Apply / External ATS / Recruiter tabs)
    # Window 2 -> Naukri only
    # ==========================================
    if platform in ["all", "both"]:
        print("\n" + "=" * 60)
        print("🪟 RUNNING EACH PLATFORM IN ITS OWN DEDICATED CHROME WINDOW")
        print("   • Window 1: LinkedIn only | Window 2: Naukri only | Window 3: WWR only")
        print("=" * 60)
        lock_single_resume = (track != "all") or (os.path.basename(default_resume).lower() in ("myresume_updated_dates.pdf", "datascienceresume_all_projects_github_links.pdf", "myresume.pdf"))
        applier = JobApplier(use_tor=False, cover_letter_gen=cl_gen, lock_resume=lock_single_resume, allow_external=True)
        naukri = NaukriApplier(headless=False)
        naukri_ready = False
        try:
            applier.start_session()
            naukri.start_session(playwright=applier.playwright)
            naukri_ready = naukri.ensure_login(wait_seconds=12)
            if not naukri_ready:
                print("⏭️ [Naukri] Session not logged in yet — skipping Naukri turns this run so LinkedIn & Portals run smoothly.")

            # Phase 1 in Combined Mode: Strictly Easy Apply on LinkedIn (+ Naukri alongside) UNTIL Easy Apply limit is reached
            target_roles = all_target_roles[:10]
            if not start_external_only and not applier.easy_apply_limit_reached:
                print("\n📌 [PHASE 1] Easy Apply First on LinkedIn (alongside Naukri) until LinkedIn Easy Apply daily limit is reached...")
                easy_passes = [
                    ("r604800", "1,2", 50),
                    ("r2592000", "1,2,3", 75),
                ]
                for li_loc, nk_loc in zip(searcher.PRIORITY_LINKEDIN_LOCATIONS, searcher.PRIORITY_NAUKRI_LOCATIONS):
                    if applier.easy_apply_limit_reached or applier.security_triggered or (applier.page and applier.page.is_closed()):
                        break
                    for tf, ef, cnt in easy_passes:
                        if applier.easy_apply_limit_reached or applier.security_triggered:
                            break
                        eff_cnt = cnt if li_loc == "India" else 25
                        for role in target_roles:
                            if applier.easy_apply_limit_reached or applier.security_triggered:
                                break
                            if applier.page and applier.page.is_closed():
                                break
                            # Turn A: LinkedIn Easy Apply ONLY
                            try:
                                li_jobs = searcher._build_linkedin_jobs(role, location=li_loc, count=eff_cnt, time_filter=tf, exp_filter=ef, easy_apply_only=True)
                                for lj in li_jobs:
                                    if applier.easy_apply_limit_reached or applier.security_triggered:
                                        break
                                    print(f"\n💼 [Tab 1 - LinkedIn (easy_only | {li_loc})] Hunting '{role}'...")
                                    user_data["cover_letter"] = cl_gen.generate(role, "Company", lj["desc"])
                                    added = applier.apply_all_on_search_page(
                                        search_url=lj["url"],
                                        resume_path=default_resume,
                                        user_data=user_data,
                                        max_apply_per_page=15,
                                        mode="easy_only",
                                    )
                                    li_applied += added
                                    total_applied += added
                                    print(f"📊 Progress -> LinkedIn: {li_applied} | Naukri: {naukri_applied} | Total: {total_applied}")
                            except Exception as e:
                                print(f"❌ Error in LinkedIn Easy Apply turn for {role}: {e}")

                            # Turn B: Naukri Tab (up to 3 jobs for this role)
                            if naukri_ready:
                                try:
                                    nk_jobs = searcher._build_naukri_jobs(role, location=nk_loc, experience=0)
                                    if nk_jobs:
                                        print(f"\n🇮🇳 [Tab 2 - Naukri ({nk_loc})] Hunting '{role}'...")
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

            # Phase 2 in Combined Mode: ONLY runs AFTER LinkedIn Easy Apply limit is actually reached (or --external)!
            if (applier.easy_apply_limit_reached or start_external_only) and not applier.security_triggered:
                print("\n🌐 [PHASE 2] Easy Apply limit reached — now applying to Normal (Non-Easy Apply) LinkedIn jobs...")
                for li_loc, nk_loc in zip(searcher.PRIORITY_LINKEDIN_LOCATIONS, searcher.PRIORITY_NAUKRI_LOCATIONS):
                    if applier.security_triggered or (applier.page and applier.page.is_closed()):
                        break
                    for role in target_roles:
                        if applier.security_triggered or (applier.page and applier.page.is_closed()):
                            break
                        try:
                            ext_jobs = searcher._build_linkedin_jobs(role, location=li_loc, count=25, easy_apply_only=False)
                            for ej in ext_jobs[:1]:
                                print(f"\n🌐 [Tab 1 - LinkedIn (external_only | {li_loc})] Hunting '{role}'...")
                                user_data["cover_letter"] = cl_gen.generate(role, "Company", ej["desc"])
                                added_ext = applier.apply_all_on_search_page(
                                    search_url=ej["url"],
                                    resume_path=default_resume,
                                    user_data=user_data,
                                    max_apply_per_page=8,
                                    mode="external_only",
                                )
                                li_applied += added_ext
                                total_applied += added_ext
                                print(f"📊 Progress -> LinkedIn: {li_applied} | Naukri: {naukri_applied} | Total: {total_applied}")
                            # Also hunt Naukri alongside Phase 2 Normal LinkedIn jobs
                            if naukri_ready:
                                try:
                                    nk_jobs = searcher._build_naukri_jobs(role, location=nk_loc, experience=0)
                                    if nk_jobs:
                                        print(f"\n🇮🇳 [Tab 2 - Naukri ({nk_loc})] Hunting '{role}'...")
                                        added_nk = naukri.apply_all_on_search_page(
                                            search_url=nk_jobs[0]["url"],
                                            user_data=user_data,
                                            max_apply_per_page=3,
                                        )
                                        naukri_applied += added_nk
                                        total_applied += added_nk
                                        print(f"📊 Progress -> LinkedIn: {li_applied} | Naukri: {naukri_applied} | Total: {total_applied}")
                                except Exception as ne:
                                    print(f"❌ Error in Naukri turn for {role}: {ne}")
                        except Exception as e:
                            print(f"❌ Error in LinkedIn External turn for {role}: {e}")
        finally:
            try:
                naukri.stop_session()
            except Exception:
                pass
            try:
                applier.stop_session()
            except Exception:
                pass

    # ==========================================
    # SINGLE PLATFORM: LINKEDIN ONLY (Phase 1 Easy Apply -> Phase 2 External ATS)
    # ==========================================
    elif platform == "linkedin":
        print("\n" + "=" * 50)
        print("💼 STARTING LINKEDIN HUNT (Easy Apply first -> Auto External ATS)")
        print("=" * 50)
        lock_single_resume = (track != "all") or (os.path.basename(default_resume).lower() in ("myresume_updated_dates.pdf", "datascienceresume_all_projects_github_links.pdf", "myresume.pdf"))
        applier = JobApplier(use_tor=False, cover_letter_gen=cl_gen, lock_resume=lock_single_resume, allow_external=True)
        linkedin_easy = searcher.search_jobs_for_roles(all_target_roles[:10], location=searcher.PRIORITY_LINKEDIN_LOCATIONS, count_per_role=50, platform="linkedin", easy_apply_only=True)
        linkedin_ext_p1 = searcher.search_jobs_for_roles(all_target_roles[:10], location=searcher.PRIORITY_LINKEDIN_LOCATIONS, count_per_role=25, platform="linkedin", easy_apply_only=False)
        linkedin_ext_p2 = searcher.search_jobs_for_roles(all_target_roles[:10], location=["India"], count_per_role=50, platform="linkedin", easy_apply_only=False)
        linkedin_ext = linkedin_ext_p1 + [j for j in linkedin_ext_p2 if j not in linkedin_ext_p1]
        easy_applied = 0
        ext_applied = 0
        try:
            # PHASE 1 — EASY APPLY FIRST: Continue across pages/roles until Easy Apply daily limit is reached!
            if not start_external_only and not applier.easy_apply_limit_reached:
                print("\n⚡ [PHASE 1] Easy Apply First — applying until LinkedIn Easy Apply daily limit is reached...")
                for job in linkedin_easy:
                    if applier.page and applier.page.is_closed():
                        break
                    if applier.security_triggered:
                        print("\n🛑 Security Kill Switch activated! Stopping Phase 1 cleanly.")
                        break
                    if applier.easy_apply_limit_reached:
                        print("\n⚠️ Easy Apply daily limit reached! Switching to Phase 2 (Normal / Non-Easy Apply jobs)...")
                        break
                    try:
                        user_data["cover_letter"] = cl_gen.generate(job['title'], "Company", job['desc'])
                        print(f"\n⚡ [LinkedIn Easy Apply] Hunting: {job['title']}...")
                        new_applied = applier.apply_all_on_search_page(
                            search_url=job['url'],
                            resume_path=default_resume,
                            user_data=user_data,
                            max_apply_per_page=25,
                            mode="easy_only",
                        )
                        easy_applied += new_applied
                        li_applied += new_applied
                        total_applied += new_applied
                    except Exception as e:
                        print(f"❌ Error in LinkedIn Easy Apply loop: {e}")

                # If daily limit STILL not reached, expand Easy Apply search (past month + associate level) before giving up!
                if not applier.easy_apply_limit_reached and not applier.security_triggered and not (applier.page and applier.page.is_closed()):
                    print("\n🔍 Easy Apply limit not reached yet — searching broader Easy Apply jobs (30d / Entry+Associate) before any Phase 2 switch...")
                    for role in all_target_roles[:10]:
                        if applier.easy_apply_limit_reached or applier.security_triggered or (applier.page and applier.page.is_closed()):
                            break
                        broader_easy = searcher._build_linkedin_jobs(
                            role, location="India", count=75, time_filter="r2592000", exp_filter="1,2,3", easy_apply_only=True
                        )
                        for bjob in broader_easy:
                            if applier.easy_apply_limit_reached or applier.security_triggered:
                                break
                            try:
                                user_data["cover_letter"] = cl_gen.generate(bjob['title'], "Company", bjob['desc'])
                                new_applied = applier.apply_all_on_search_page(
                                    search_url=bjob['url'],
                                    resume_path=default_resume,
                                    user_data=user_data,
                                    max_apply_per_page=25,
                                    mode="easy_only",
                                )
                                easy_applied += new_applied
                                li_applied += new_applied
                                total_applied += new_applied
                            except Exception as e:
                                print(f"❌ Error in broader Easy Apply loop: {e}")

            # PHASE 2 — NORMAL LINKEDIN JOBS: Strictly ONLY runs AFTER Easy Apply daily limit is reached!
            if not applier.security_triggered and (applier.easy_apply_limit_reached or start_external_only):
                print("\n" + "=" * 50)
                print("🌐 PHASE 2: EASY APPLY LIMIT REACHED — APPLYING TO NORMAL (NON-EASY APPLY) JOBS")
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
                            max_apply_per_page=10,
                            mode="external_only",
                        )
                        ext_applied += new_applied
                        li_applied += new_applied
                        total_applied += new_applied
                    except Exception as e:
                        print(f"❌ Error in LinkedIn External ATS loop: {e}")
            elif not applier.easy_apply_limit_reached and not start_external_only and not applier.security_triggered:
                print("\nℹ️ Easy Apply limit was NOT reached yet, so staying strictly on Easy Apply rule (not switching to Normal jobs prematurely).")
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
        naukri_queries = searcher.search_jobs_for_roles(all_target_roles[:5], location=searcher.PRIORITY_NAUKRI_LOCATIONS, platform="naukri")
        try:
            naukri.start_session()
            if naukri.ensure_login(wait_seconds=12 if quick_login else 300):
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
            else:
                print("⏭️ [Naukri] Session login required — skipping Naukri run cleanly.")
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
    # MULTI-PORTALS (Hirist, Foundit, Cutshort, YC, Wellfound, Internshala)
    # ==========================================
    portal_targets = ("portals", "hirist", "foundit", "cutshort", "yc_waas", "wellfound", "internshala")
    if platform in portal_targets or platform in ["all", "both"]:
        chosen_portals = None if platform in ("portals", "all", "both") else [platform]
        pa = PortalApplier(headless=False)
        portal_res = pa.run_portals(portals=chosen_portals, user_data=user_data, max_per_portal=5)
        portals_applied = sum(portal_res.values())
        total_applied += portals_applied

    # ==========================================
    # SUMMARY + APPLICATION ANALYTICS
    # ==========================================
    print("\n" + "=" * 60)
    print(f"🏁 FINISHED HUNT: Total = {total_applied} (LinkedIn: {li_applied}, Naukri: {naukri_applied}, WWR: {wwr_applied}, Portals: {portals_applied})")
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
