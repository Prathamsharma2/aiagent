import os
import sys
import time
import json
import xml.etree.ElementTree as ET
import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

from free_guard import FreeGuard
from storage import clean_chrome_profile_state, get_portal_session_dir

class WWRApplier:
    """
    We Work Remotely (WWR) Job Extractor and Applier (100% Free).
    Parses active remote listings across Back-End, Front-End, Full-Stack, and DevOps.
    """

    RSS_FEEDS = [
        ("Full-Stack", "https://weworkremotely.com/categories/remote-full-stack-programming-jobs.rss"),
        ("Back-End", "https://weworkremotely.com/categories/remote-back-end-programming-jobs.rss"),
        ("Front-End", "https://weworkremotely.com/categories/remote-front-end-programming-jobs.rss"),
        ("DevOps", "https://weworkremotely.com/categories/remote-devops-sysadmin-jobs.rss"),
    ]

    def __init__(self, headless=False):
        self.headless = headless
        self.playwright = None
        self.browser = None
        self.page = None
        self.script_dir = os.path.dirname(os.path.abspath(__file__))
        self.session_dir = get_portal_session_dir("wwr", os.path.join(self.script_dir, "data"))
        self.applied_file = os.path.join(self.script_dir, "data", "applied_wwr_jobs.json")
        self.applied_ids = self._load_applied_ids()

    def _load_applied_ids(self):
        if os.path.exists(self.applied_file):
            try:
                with open(self.applied_file, "r") as f:
                    return set(json.load(f))
            except Exception:
                return set()
        return set()

    def _save_applied_id(self, job_id):
        self.applied_ids.add(job_id)
        try:
            with open(self.applied_file, "w") as f:
                json.dump(list(self.applied_ids), f, indent=2)
        except Exception as e:
            print(f"⚠️ Error saving WWR applied job id: {e}")

    def fetch_recent_jobs(self, limit_per_category=10):
        """
        Fetch latest remote jobs from WWR RSS feeds without any paid API keys.
        """
        all_jobs = []
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }

        print("📡 Fetching fresh remote jobs from We Work Remotely...")
        for category, feed_url in self.RSS_FEEDS:
            try:
                r = requests.get(feed_url, headers=headers, timeout=10)
                if r.status_code != 200:
                    continue
                root = ET.fromstring(r.content)
                channel = root.find("channel")
                items = channel.findall("item") if channel is not None else []
                
                for item in items[:limit_per_category]:
                    title = item.find("title").text if item.find("title") is not None else ""
                    link = item.find("link").text if item.find("link") is not None else ""
                    pub_date = item.find("pubDate").text if item.find("pubDate") is not None else ""
                    desc = item.find("description").text if item.find("description") is not None else ""

                    if link:
                        all_jobs.append({
                            "category": category,
                            "title": title,
                            "url": link,
                            "date": pub_date,
                            "desc": desc
                        })
            except Exception as e:
                print(f"⚠️ Error fetching {category} RSS: {e}")

        print(f"✅ Found {len(all_jobs)} active remote jobs on We Work Remotely.")
        return all_jobs

    def start_session(self):
        if self.browser is not None:
            return
        clean_chrome_profile_state(self.session_dir)
        self.playwright = sync_playwright().start()
        self.browser = self.playwright.chromium.launch_persistent_context(
            user_data_dir=self.session_dir,
            headless=self.headless,
            channel="chrome",
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"]
        )
        self.page = self.browser.new_page()

    def stop_session(self):
        if self.browser:
            try:
                self.browser.close()
            except Exception:
                pass
            self.browser = None
        if self.playwright:
            try:
                self.playwright.stop()
            except Exception:
                pass
            self.playwright = None

    def process_wwr_jobs(self, user_data, max_apply=10):
        """
        Process and open WWR jobs in browser session.
        """
        jobs = self.fetch_recent_jobs(limit_per_category=5)
        if not jobs:
            print("No jobs found on WWR.")
            return 0

        self.start_session()
        applied_count = 0

        for j in jobs:
            if applied_count >= max_apply:
                break

            job_url = j["url"]
            job_title = j["title"]

            if job_url in self.applied_ids:
                continue

            print(f"\n🌍 [WWR] Opening job: {job_title}")
            try:
                self.page.goto(job_url, timeout=20000, wait_until="domcontentloaded")
                self.page.wait_for_timeout(2000)

                # Free check
                is_paid, reason = FreeGuard.check_page_for_paid(self.page)
                if is_paid:
                    print(f"⚠️ [FREE GUARD ACTIVE]: {reason} -> SKIPPING this job!")
                    continue

                apply_btn = (
                    self.page.query_selector("#job-cta-alt") or
                    self.page.query_selector("a#apply_for_job") or
                    self.page.query_selector("a.apply-btn")
                )

                if apply_btn:
                    btn_text = apply_btn.inner_text().strip()
                    btn_href = apply_btn.get_attribute("href") or ""
                    
                    if "register" in btn_href or "locked" in (apply_btn.get_attribute("class") or ""):
                        print("ℹ️ WWR requires a free account login in Chrome to unlock 'Apply now'. Skipping WWR for now.")
                        break
                    else:
                        print(f"🔗 Direct WWR Application Link: {btn_href}")
                        self._save_applied_id(job_url)
                        applied_count += 1
                else:
                    print("ℹ️ No Apply button found on this WWR listing.")

            except Exception as e:
                print(f"⚠️ Error reviewing WWR job: {e}")

        return applied_count
