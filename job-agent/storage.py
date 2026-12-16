import glob
import json
import os
import re
import signal
import sqlite3
import subprocess
import time


def _stop_profile_browsers(abs_session_dir: str):
    """Terminates any live Chrome/Chromium process holding locks on `abs_session_dir`."""
    candidate_pids = set()
    lock_link = os.path.join(abs_session_dir, "SingletonLock")
    if os.path.islink(lock_link):
        try:
            target = os.readlink(lock_link)
            pid_part = target.rsplit("-", 1)[-1]
            if pid_part.isdigit():
                candidate_pids.add(int(pid_part))
        except Exception:
            pass

    try:
        out = subprocess.check_output(
            ["pgrep", "-f", f"--user-data-dir={abs_session_dir}"],
            stderr=subprocess.DEVNULL,
            text=True,
        )
        for line in out.splitlines():
            line = line.strip()
            if line.isdigit():
                candidate_pids.add(int(line))
    except Exception:
        pass

    candidate_pids.discard(os.getpid())
    if not candidate_pids:
        return

    verified_pids = []
    for pid in sorted(candidate_pids):
        try:
            cmd = subprocess.check_output(
                ["ps", "-p", str(pid), "-o", "command="],
                stderr=subprocess.DEVNULL,
                text=True,
            ).strip()
            exact_flag = re.search(rf"--user-data-dir={re.escape(abs_session_dir)}(?:\s|$)", cmd)
            if cmd and ("Chrome" in cmd or "Chromium" in cmd) and exact_flag:
                verified_pids.append(pid)
                os.kill(pid, signal.SIGTERM)
        except Exception:
            pass

    if not verified_pids:
        return

    deadline = time.time() + 2.5
    while time.time() < deadline:
        alive = []
        for pid in verified_pids:
            try:
                os.kill(pid, 0)
                alive.append(pid)
            except OSError:
                pass
        if not alive:
            break
        time.sleep(0.15)

    for pid in verified_pids:
        try:
            os.kill(pid, 0)
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    time.sleep(0.2)


def clean_chrome_profile_state(session_dir: str):
    """Stops stale same-profile Chrome locks and clears crash flags so Chrome never shows profile error or 'Restore pages?' modals."""
    if not session_dir:
        return
    abs_session_dir = os.path.abspath(session_dir)
    os.makedirs(abs_session_dir, exist_ok=True)
    _stop_profile_browsers(abs_session_dir)

    for lock_file in glob.glob(os.path.join(abs_session_dir, "Singleton*")):
        try:
            os.remove(lock_file)
        except Exception:
            pass

    local_state_path = os.path.join(abs_session_dir, "Local State")
    if os.path.exists(local_state_path):
        try:
            with open(local_state_path, "r", encoding="utf-8") as f:
                json.load(f)
        except Exception:
            try:
                os.remove(local_state_path)
            except Exception:
                pass

    prefs_path = os.path.join(abs_session_dir, "Default", "Preferences")
    if os.path.exists(prefs_path):
        try:
            with open(prefs_path, "r", encoding="utf-8") as f:
                prefs = json.load(f)
            if isinstance(prefs, dict):
                prof = prefs.setdefault("profile", {})
                prof["exit_type"] = "Normal"
                prof["exited_cleanly"] = True
                with open(prefs_path, "w", encoding="utf-8") as f:
                    json.dump(prefs, f)
        except Exception:
            try:
                os.remove(prefs_path)
            except Exception:
                pass


def get_portal_session_dir(portal_id: str, data_dir: str = None) -> str:
    """
    Returns an isolated Chrome profile directory per platform so every website opens
    in its own dedicated Chrome window (with zero cross-site tab collision).
    LinkedIn keeps the legacy `data/browser_session` dir to preserve existing auth.
    """
    import re
    if not data_dir:
        data_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
    clean_id = re.sub(r"[^a-z0-9_-]", "_", (portal_id or "default").strip().lower())
    if clean_id == "linkedin":
        session_dir = os.path.join(data_dir, "browser_session")
    else:
        session_dir = os.path.join(data_dir, "browser_sessions", clean_id)
    os.makedirs(session_dir, exist_ok=True)
    return session_dir


class JobDatabase:
    """
    Crash-safe SQLite storage layer (`job-agent/data/jobs.db`) replacing brittle
    append-only JSON files while automatically migrating existing JSON history on startup.

    Tracks:
    - applications: Full lifecycle, explainable match score, missing skills, & outcome learning
    - manual_queue: High-value jobs skipped for Workday/Oracle/CAPTCHA -> data/manual_queue.md
    - qa_cache: Consistent question -> verified answer cache
    - unknown_questions: Unfamiliar questions flagged for review -> data/unknown_questions.json
    - outreach_log: Recruiter outreach ledger for daily rate safety & semi-auto drafts
    """

    def __init__(self, data_dir: str = None):
        if not data_dir:
            data_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
        self.data_dir = data_dir
        os.makedirs(self.data_dir, exist_ok=True)
        self.db_path = os.path.join(self.data_dir, "jobs.db")
        self.manual_queue_path = os.path.join(self.data_dir, "manual_queue.md")
        self.unknown_json_path = os.path.join(self.data_dir, "unknown_questions.json")
        self.drafts_md_path = os.path.join(self.data_dir, "outreach_drafts.md")
        self._init_schema()
        self._migrate_legacy_json()

    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=30)
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA busy_timeout=30000;")
        except Exception:
            pass
        return conn

    def _init_schema(self):
        with self._connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS applications (
                    job_id TEXT PRIMARY KEY,
                    platform TEXT,
                    company TEXT,
                    title TEXT,
                    url TEXT,
                    match_score INTEGER DEFAULT 0,
                    decision TEXT,
                    reasons_json TEXT,
                    matched_skills_json TEXT,
                    missing_skills_json TEXT,
                    resume_used TEXT,
                    recruiter_contacted TEXT,
                    status TEXT,
                    response_received INTEGER DEFAULT 0,
                    interview_received INTEGER DEFAULT 0,
                    rejection_reason TEXT,
                    applied_at TEXT
                );
                CREATE TABLE IF NOT EXISTS manual_queue (
                    job_id TEXT PRIMARY KEY,
                    company TEXT,
                    title TEXT,
                    url TEXT,
                    match_score INTEGER DEFAULT 0,
                    skip_reason TEXT,
                    missing_skills_json TEXT,
                    created_at TEXT
                );
                CREATE TABLE IF NOT EXISTS qa_cache (
                    question_norm TEXT PRIMARY KEY,
                    answer TEXT,
                    source TEXT,
                    confidence REAL DEFAULT 1.0,
                    updated_at TEXT
                );
                CREATE TABLE IF NOT EXISTS unknown_questions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    question_text TEXT,
                    job_title TEXT,
                    company TEXT,
                    field_type TEXT,
                    fallback_answer TEXT,
                    created_at TEXT,
                    UNIQUE(question_text, field_type)
                );
                CREATE TABLE IF NOT EXISTS outreach_log (
                    profile_url TEXT PRIMARY KEY,
                    recruiter_name TEXT,
                    company TEXT,
                    job_title TEXT,
                    action_type TEXT,
                    note_text TEXT,
                    dm_text TEXT,
                    status TEXT,
                    created_at TEXT
                );
                CREATE TABLE IF NOT EXISTS daily_flags (
                    flag_key TEXT PRIMARY KEY,
                    flag_date TEXT,
                    flag_value TEXT
                );
                CREATE TABLE IF NOT EXISTS daily_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    active_date TEXT,
                    easy_apply_limit_hit INTEGER DEFAULT 0,
                    easy_applied_today INTEGER DEFAULT 0,
                    external_applied_today INTEGER DEFAULT 0,
                    outreach_sent_today INTEGER DEFAULT 0,
                    current_phase TEXT DEFAULT 'PHASE_1_EASY_APPLY',
                    updated_at TEXT
                );
            """)
        self.ensure_daily_rollover()

    def _migrate_legacy_json(self):
        """Migrates existing applied_job_ids.json, application_history.json, and outreach JSON once."""
        try:
            with self._connect() as conn:
                ids_file = os.path.join(self.data_dir, "applied_job_ids.json")
                if os.path.exists(ids_file):
                    try:
                        with open(ids_file, "r", encoding="utf-8") as f:
                            ids = json.load(f)
                        if isinstance(ids, list):
                            for jid in ids:
                                conn.execute(
                                    "INSERT OR IGNORE INTO applications (job_id, platform, status, applied_at) VALUES (?, 'LinkedIn', 'applied', ?)",
                                    (str(jid), time.strftime("%Y-%m-%d %H:%M:%S")),
                                )
                    except Exception:
                        pass

                hist_file = os.path.join(self.data_dir, "application_history.json")
                if os.path.exists(hist_file):
                    try:
                        with open(hist_file, "r", encoding="utf-8") as f:
                            hist = json.load(f)
                        if isinstance(hist, list):
                            for row in hist:
                                jid = str(row.get("job_id") or "")
                                if not jid:
                                    continue
                                conn.execute(
                                    """INSERT OR IGNORE INTO applications
                                    (job_id, platform, company, title, url, match_score, decision, resume_used, recruiter_contacted, status, applied_at)
                                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                                    (
                                        jid,
                                        row.get("platform", "LinkedIn"),
                                        row.get("company", ""),
                                        row.get("title", ""),
                                        row.get("url", ""),
                                        int(row.get("match_score") or 0),
                                        row.get("decision", ""),
                                        row.get("resume_used", ""),
                                        row.get("recruiter_contacted", ""),
                                        row.get("status", "applied"),
                                        row.get("timestamp", time.strftime("%Y-%m-%d %H:%M:%S")),
                                    ),
                                )
                    except Exception:
                        pass

                sent_file = os.path.join(self.data_dir, "premium_outreach_sent.json")
                if os.path.exists(sent_file):
                    try:
                        with open(sent_file, "r", encoding="utf-8") as f:
                            sent_urls = json.load(f)
                        if isinstance(sent_urls, list):
                            for u in sent_urls:
                                conn.execute(
                                    "INSERT OR IGNORE INTO outreach_log (profile_url, action_type, status, created_at) VALUES (?, 'connect', 'sent', ?)",
                                    (str(u).split("?")[0].rstrip("/").lower(), time.strftime("%Y-%m-%d %H:%M:%S")),
                                )
                    except Exception:
                        pass
        except Exception:
            pass

    def get_applied_ids(self) -> set:
        try:
            with self._connect() as conn:
                rows = conn.execute("SELECT job_id FROM applications WHERE status = 'applied'").fetchall()
                return {r[0] for r in rows if r[0]}
        except Exception:
            return set()

    def get_permanent_manual_ids(self) -> set:
        """IDs already queued for unbypassable Enterprise Login Walls / CAPTCHAs."""
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT job_id FROM manual_queue WHERE skip_reason LIKE 'Enterprise ATS%' OR skip_reason LIKE '%captcha%' OR skip_reason LIKE '%login_wall%'"
                ).fetchall()
                return {str(r[0]) for r in rows if r[0]}
        except Exception:
            return set()

    def record_application(
        self,
        job_id: str,
        platform: str,
        company: str,
        title: str,
        url: str = "",
        status: str = "applied",
        match_score: int = 0,
        decision: str = "APPLY",
        reasons: list = None,
        matched_skills: list = None,
        missing_skills: list = None,
        resume_used: str = "",
        recruiter_contacted: str = "",
    ):
        jid = str(job_id or f"anon-{int(time.time()*1000)}")
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO applications
                (job_id, platform, company, title, url, match_score, decision, reasons_json,
                 matched_skills_json, missing_skills_json, resume_used, recruiter_contacted, status, applied_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    status=excluded.status,
                    match_score=MAX(applications.match_score, excluded.match_score),
                    decision=excluded.decision,
                    reasons_json=excluded.reasons_json,
                    matched_skills_json=excluded.matched_skills_json,
                    missing_skills_json=excluded.missing_skills_json,
                    resume_used=CASE WHEN excluded.resume_used != '' THEN excluded.resume_used ELSE applications.resume_used END,
                    recruiter_contacted=CASE WHEN excluded.recruiter_contacted != '' THEN excluded.recruiter_contacted ELSE applications.recruiter_contacted END,
                    applied_at=excluded.applied_at
                """,
                (
                    jid,
                    platform,
                    company,
                    title,
                    url,
                    int(match_score or 0),
                    decision,
                    json.dumps(reasons or []),
                    json.dumps(matched_skills or []),
                    json.dumps(missing_skills or []),
                    os.path.basename(resume_used) if resume_used else "",
                    recruiter_contacted or "",
                    status,
                    now,
                ),
            )

    def add_manual_queue(self, job_id: str, company: str, title: str, url: str, match_score: int, skip_reason: str, missing_skills: list = None):
        jid = str(job_id or "")
        if not jid:
            return
        with self._connect() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO manual_queue
                (job_id, company, title, url, match_score, skip_reason, missing_skills_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (jid, company, title, url, int(match_score or 0), skip_reason, json.dumps(missing_skills or []), time.strftime("%Y-%m-%d %H:%M:%S")),
            )
        self._export_manual_queue_md()

    def _export_manual_queue_md(self):
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT match_score, company, title, skip_reason, url, missing_skills_json, job_id FROM manual_queue ORDER BY match_score DESC, created_at DESC LIMIT 100"
                ).fetchall()
            lines = [
                "# Manual Application Queue (Sorted by Match Score)",
                "",
                "High-match jobs skipped cleanly due to Enterprise Login Walls (Workday/Oracle/SuccessFactors) or CAPTCHA:",
                "",
                "| Score | Company | Role | Skip Reason | Missing Skills | Direct Apply Link |",
                "| :---: | :--- | :--- | :--- | :--- | :--- |",
            ]
            for score, comp, title, reason, url, miss_j, jid in rows:
                try:
                    miss = ", ".join(json.loads(miss_j or "[]")[:4])
                except Exception:
                    miss = ""
                link = url or f"https://www.linkedin.com/jobs/view/{jid}/"
                c_clean = (comp or "").replace("|", "-")
                t_clean = (title or "").replace("|", "-")
                r_clean = (reason or "").replace("|", "-")
                lines.append(f"| **{score}** | {c_clean} | {t_clean} | {r_clean} | {miss or '-'} | [Apply]({link}) |")
            with open(self.manual_queue_path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except Exception:
            pass

    def get_cached_answer(self, question_norm: str):
        try:
            with self._connect() as conn:
                row = conn.execute("SELECT answer, confidence FROM qa_cache WHERE question_norm = ?", (question_norm,)).fetchone()
                if row:
                    return row[0], float(row[1] or 1.0)
        except Exception:
            pass
        return None, 0.0

    def cache_answer(self, question_norm: str, answer: str, source: str = "rule", confidence: float = 1.0):
        if not question_norm or not answer:
            return
        try:
            with self._connect() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO qa_cache (question_norm, answer, source, confidence, updated_at) VALUES (?, ?, ?, ?, ?)",
                    (question_norm[:300], str(answer), source, float(confidence), time.strftime("%Y-%m-%d %H:%M:%S")),
                )
        except Exception:
            pass

    def log_unknown_question(self, question_text: str, job_title: str = "", company: str = "", field_type: str = "text", fallback_answer: str = ""):
        q_clean = (question_text or "").strip()
        if not q_clean:
            return
        try:
            with self._connect() as conn:
                conn.execute(
                    """INSERT OR IGNORE INTO unknown_questions
                    (question_text, job_title, company, field_type, fallback_answer, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)""",
                    (q_clean[:400], job_title[:120], company[:120], field_type, fallback_answer[:200], time.strftime("%Y-%m-%d %H:%M:%S")),
                )
                rows = conn.execute(
                    "SELECT question_text, job_title, company, field_type, fallback_answer, created_at FROM unknown_questions ORDER BY id DESC LIMIT 200"
                ).fetchall()
            data = [
                {"question": r[0], "job_title": r[1], "company": r[2], "field_type": r[3], "fallback_used": r[4], "seen_at": r[5]}
                for r in rows
            ]
            with open(self.unknown_json_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception:
            pass

    def get_today_outreach_count(self, target_date: str = None) -> int:
        today = target_date or time.strftime("%Y-%m-%d")
        try:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT COUNT(*) FROM outreach_log WHERE status IN ('sent', 'dm_sent', 'inmail_sent', 'connected_with_note', 'connected') AND created_at LIKE ?",
                    (f"{today}%",),
                ).fetchone()
                return int(row[0] or 0) if row else 0
        except Exception:
            return 0

    def record_outreach(self, profile_url: str, recruiter_name: str, company: str, job_title: str, action_type: str, note_text: str, dm_text: str, status: str):
        clean_url = (profile_url or "").split("?")[0].rstrip("/").lower()
        if not clean_url:
            return
        try:
            with self._connect() as conn:
                conn.execute(
                    """INSERT OR REPLACE INTO outreach_log
                    (profile_url, recruiter_name, company, job_title, action_type, note_text, dm_text, status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (clean_url, recruiter_name, company, job_title, action_type, note_text, dm_text, status, time.strftime("%Y-%m-%d %H:%M:%S")),
                )
            if status == "draft":
                self._export_outreach_drafts_md()
        except Exception:
            pass

    def _export_outreach_drafts_md(self):
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT recruiter_name, company, job_title, profile_url, note_text, dm_text, created_at FROM outreach_log WHERE status = 'draft' ORDER BY created_at DESC LIMIT 50"
                ).fetchall()
            lines = ["# Semi-Auto Recruiter Outreach Drafts", ""]
            for name, comp, title, url, note, dm, ts in rows:
                lines.extend([
                    f"## {name} — {comp} ({title})",
                    f"- **Profile**: {url}",
                    f"- **Drafted At**: {ts}",
                    f"- **Connection Note (`<=295` chars)**: `{note}`",
                    "- **Direct Message**:",
                    "```text",
                    dm or "",
                    "```",
                    "",
                ])
            with open(self.drafts_md_path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines))
        except Exception:
            pass

    def update_application_outcome(self, job_id: str, response_received: bool = None, interview_received: bool = None, rejection_reason: str = None, status: str = None):
        """Updates real interview / response outcomes for weekly learning analysis."""
        with self._connect() as conn:
            if response_received is not None:
                conn.execute("UPDATE applications SET response_received = ? WHERE job_id = ?", (1 if response_received else 0, str(job_id)))
            if interview_received is not None:
                conn.execute("UPDATE applications SET interview_received = ? WHERE job_id = ?", (1 if interview_received else 0, str(job_id)))
            if rejection_reason is not None:
                conn.execute("UPDATE applications SET rejection_reason = ? WHERE job_id = ?", (rejection_reason, str(job_id)))
            if status is not None:
                conn.execute("UPDATE applications SET status = ? WHERE job_id = ?", (status, str(job_id)))

    def get_analytics_report(self) -> dict:
        """Computes platform performance, score distribution, repeated missing skills, & response metrics."""
        report = {
            "total_applied": 0,
            "total_skipped": 0,
            "manual_queue_count": 0,
            "unknown_questions_count": 0,
            "avg_applied_score": 0.0,
            "by_platform": {},
            "responses": 0,
            "interviews": 0,
            "top_missing_skills": [],
            "today_outreach_count": self.get_today_outreach_count(),
        }
        try:
            with self._connect() as conn:
                report["total_applied"] = conn.execute("SELECT COUNT(*) FROM applications WHERE status = 'applied'").fetchone()[0]
                report["total_skipped"] = conn.execute("SELECT COUNT(*) FROM applications WHERE status = 'skipped'").fetchone()[0]
                report["manual_queue_count"] = conn.execute("SELECT COUNT(*) FROM manual_queue").fetchone()[0]
                report["unknown_questions_count"] = conn.execute("SELECT COUNT(*) FROM unknown_questions").fetchone()[0]
                avg_row = conn.execute("SELECT AVG(match_score) FROM applications WHERE status = 'applied' AND match_score > 0").fetchone()
                report["avg_applied_score"] = round(float(avg_row[0] or 0.0), 1)
                report["responses"] = conn.execute("SELECT COUNT(*) FROM applications WHERE response_received = 1").fetchone()[0]
                report["interviews"] = conn.execute("SELECT COUNT(*) FROM applications WHERE interview_received = 1").fetchone()[0]
                for plat, cnt in conn.execute("SELECT platform, COUNT(*) FROM applications WHERE status = 'applied' GROUP BY platform").fetchall():
                    report["by_platform"][plat or "Unknown"] = cnt
                miss_freq = {}
                for (mj,) in conn.execute("SELECT missing_skills_json FROM applications WHERE missing_skills_json IS NOT NULL AND missing_skills_json != '[]'").fetchall():
                    try:
                        for s in json.loads(mj):
                            miss_freq[s] = miss_freq.get(s, 0) + 1
                    except Exception:
                        pass
                report["top_missing_skills"] = sorted(miss_freq.items(), key=lambda x: -x[1])[:8]
        except Exception:
            pass
        return report

    def ensure_daily_rollover(self, target_date: str = None) -> bool:
        """
        Ensures daily counters and Easy Apply limit state belong strictly to `today`.
        When a new calendar day begins, resets ONLY daily counters/flags & phase back to
        PHASE_1_EASY_APPLY while preserving all historical applications, outreach_log,
        manual_queue, qa_cache, and unknown_questions. Returns True if rolled over.
        """
        today = target_date or time.strftime("%Y-%m-%d")
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        try:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT active_date FROM daily_state WHERE id = 1"
                ).fetchone()
                if row is None:
                    # Initialize from any matching today flag if present
                    flag_row = conn.execute(
                        "SELECT flag_date, flag_value FROM daily_flags WHERE flag_key = 'easy_apply_daily_limit'"
                    ).fetchone()
                    hit_today = 1 if (flag_row and flag_row[0] == today and flag_row[1] == "1") else 0
                    phase = "PHASE_2_NORMAL" if hit_today else "PHASE_1_EASY_APPLY"
                    conn.execute(
                        """INSERT INTO daily_state
                        (id, active_date, easy_apply_limit_hit, easy_applied_today, external_applied_today, outreach_sent_today, current_phase, updated_at)
                        VALUES (1, ?, ?, 0, 0, ?, ?, ?)""",
                        (today, hit_today, self.get_today_outreach_count(today), phase, now),
                    )
                    if flag_row and flag_row[0] != today:
                        conn.execute("DELETE FROM daily_flags WHERE flag_key = 'easy_apply_daily_limit'")
                    return False

                if row[0] != today:
                    conn.execute(
                        """UPDATE daily_state SET
                            active_date = ?,
                            easy_apply_limit_hit = 0,
                            easy_applied_today = 0,
                            external_applied_today = 0,
                            outreach_sent_today = 0,
                            current_phase = 'PHASE_1_EASY_APPLY',
                            updated_at = ?
                        WHERE id = 1""",
                        (today, now),
                    )
                    conn.execute("DELETE FROM daily_flags WHERE flag_key = 'easy_apply_daily_limit'")
                    print(f"\n📅 [NEW DAY ROLLOVER] Date changed ({row[0]} -> {today}). Reset daily counters & restored PHASE_1_EASY_APPLY (all history preserved).")
                    return True
        except Exception:
            pass
        return False

    def get_daily_state(self, target_date: str = None) -> dict:
        today = target_date or time.strftime("%Y-%m-%d")
        self.ensure_daily_rollover(today)
        try:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT active_date, easy_apply_limit_hit, easy_applied_today, external_applied_today, outreach_sent_today, current_phase FROM daily_state WHERE id = 1"
                ).fetchone()
                if row:
                    return {
                        "active_date": row[0],
                        "easy_apply_limit_hit": bool(row[1]),
                        "easy_applied_today": int(row[2] or 0),
                        "external_applied_today": int(row[3] or 0),
                        "outreach_sent_today": int(row[4] or 0),
                        "current_phase": row[5] or "PHASE_1_EASY_APPLY",
                    }
        except Exception:
            pass
        return {
            "active_date": today,
            "easy_apply_limit_hit": False,
            "easy_applied_today": 0,
            "external_applied_today": 0,
            "outreach_sent_today": 0,
            "current_phase": "PHASE_1_EASY_APPLY",
        }

    def increment_daily_counter(self, field: str, target_date: str = None):
        allowed = {"easy_applied_today", "external_applied_today", "outreach_sent_today"}
        if field not in allowed:
            return
        today = target_date or time.strftime("%Y-%m-%d")
        self.ensure_daily_rollover(today)
        try:
            with self._connect() as conn:
                conn.execute(
                    f"UPDATE daily_state SET {field} = COALESCE({field}, 0) + 1, updated_at = ? WHERE id = 1 AND active_date = ?",
                    (time.strftime("%Y-%m-%d %H:%M:%S"), today),
                )
        except Exception:
            pass

    def mark_easy_apply_limit_today(self, target_date: str = None):
        """Records today's Easy Apply daily limit in SQLite (auto-resets on next calendar day)."""
        today = target_date or time.strftime("%Y-%m-%d")
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        self.ensure_daily_rollover(today)
        try:
            with self._connect() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO daily_flags (flag_key, flag_date, flag_value) VALUES (?, ?, ?)",
                    ("easy_apply_daily_limit", today, "1"),
                )
                conn.execute(
                    "UPDATE daily_state SET easy_apply_limit_hit = 1, current_phase = 'PHASE_2_NORMAL', updated_at = ? WHERE id = 1",
                    (now,),
                )
        except Exception:
            pass

    def is_easy_apply_limit_active_today(self, target_date: str = None) -> bool:
        """Returns True only if LinkedIn's Easy Apply daily limit was genuinely hit today."""
        today = target_date or time.strftime("%Y-%m-%d")
        self.ensure_daily_rollover(today)
        try:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT flag_date, flag_value FROM daily_flags WHERE flag_key = 'easy_apply_daily_limit'"
                ).fetchone()
                return bool(row and row[0] == today and row[1] == "1")
        except Exception:
            return False

    def clear_easy_apply_limit_today(self):
        """Clears today's Easy Apply daily limit flag so Easy Apply can be retried."""
        try:
            with self._connect() as conn:
                conn.execute("DELETE FROM daily_flags WHERE flag_key = 'easy_apply_daily_limit'")
                conn.execute(
                    "UPDATE daily_state SET easy_apply_limit_hit = 0, current_phase = 'PHASE_1_EASY_APPLY', updated_at = ? WHERE id = 1",
                    (time.strftime("%Y-%m-%d %H:%M:%S"),),
                )
        except Exception:
            pass

    def print_analytics_report(self):
        rep = self.get_analytics_report()
        print("\n" + "=" * 60)
        print("📊 APPLICATION INTELLIGENCE REPORT (jobs.db)")
        print("=" * 60)
        print(f"✅ Total Applied        : {rep['total_applied']} | Skipped: {rep['total_skipped']}")
        print(f"📋 Manual Queue Saved   : {rep['manual_queue_count']} (see data/manual_queue.md)")
        print(f"❓ Unknown Questions    : {rep['unknown_questions_count']} (see data/unknown_questions.json)")
        print(f"🧠 Avg Match Score      : {rep['avg_applied_score']}/100")
        print(f"💬 Today Outreach Count : {rep['today_outreach_count']}")
        print(f"📩 Responses / Interviews: {rep['responses']} / {rep['interviews']}")
        if rep["by_platform"]:
            print(f"🌐 Platform Breakdown   : {rep['by_platform']}")
        if rep["top_missing_skills"]:
            skills_txt = ", ".join(f"{k} ({v})" for k, v in rep["top_missing_skills"])
            print(f"🔍 Repeated JD Skills   : {skills_txt}")
        print("=" * 60 + "\n")
