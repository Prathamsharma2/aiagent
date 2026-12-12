import requests
from bs4 import BeautifulSoup
import urllib.parse
import time
import re

class JobSearcher:
    def __init__(self, proxy_manager=None):
        self.proxy_manager = proxy_manager
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
        }

        # All job roles to target
        self.WEB_DEV_ROLES = [
            "Frontend Developer",
            "Backend Developer",
            "Full Stack Developer",
            "Software Developer",
            "React Developer",
            "Node.js Developer",
            "MERN Stack Developer",
        ]

        self.DATA_SCIENCE_ROLES = [
            "Data Scientist",
            "Data Analyst",
            "Python Developer",
            "Machine Learning Engineer",
            "Generative AI Engineer",
            "AI Engineer",
            "Data Science Engineer",
        ]

        # Home-region first (Kurukshetra, Haryana -> Chandigarh Tricity -> Gurugram/NCR -> Pan-India)
        self.PRIORITY_LINKEDIN_LOCATIONS = [
            "Haryana, India",
            "Chandigarh, India",
            "Gurugram, Haryana, India",
            "India",
        ]
        self.PRIORITY_NAUKRI_LOCATIONS = [
            "Haryana",
            "Chandigarh",
            "Gurgaon",
            "India",
        ]

    # ==========================================
    # 1. LINKEDIN EASY APPLY + EXTERNAL (100% Free)
    # ==========================================
    def _build_linkedin_jobs(self, role, location="India", count=25, time_filter="r604800", exp_filter="1,2", easy_apply_only=True):
        """
        Build LinkedIn job URLs for a given role.
        - f_AL=true: Easy Apply (when easy_apply_only=True)
        - f_E=1,2: Internship & Entry level (matches 6 months - 1 yr experience, filters out Senior roles)
        - f_TPR=r604800: Past 7 days (fresh listings for early applicant / Premium advantage)
        - geoId=102713980: India
        """
        query = urllib.parse.quote(role)
        loc = urllib.parse.quote(location)
        geo_id = "&geoId=102713980" if location.lower() == "india" else ""
        easy_param = "&f_AL=true" if easy_apply_only else ""

        base = (
            f"https://www.linkedin.com/jobs/search/"
            f"?keywords={query}&location={loc}{geo_id}{easy_param}"
        )
        if exp_filter:
            base += f"&f_E={urllib.parse.quote(exp_filter)}"
        if time_filter:
            base += f"&f_TPR={time_filter}"

        mode_label = "Easy Apply" if easy_apply_only else "Easy Apply + External ATS"
        jobs = []
        for page_offset in range(0, max(count, 25), 25):
            jobs.append({
                "platform": "linkedin",
                "title": role,
                "url": f"{base}&start={page_offset}",
                "desc": f"LinkedIn {mode_label} listing for {role} in {location}",
            })
        return jobs

    # ==========================================
    # 2. NAUKRI (100% Free for Applicants)
    # ==========================================
    def _build_naukri_jobs(self, role, location="India", experience=0):
        """
        Build Naukri search URLs filtered for fresh/0-1 yr experience.
        experience=0 ensures 0-1 yr experience filter is active.
        """
        slug = re.sub(r'[^a-zA-Z0-9\s-]', '', role.lower())
        slug = re.sub(r'\s+', '-', slug.strip())
        loc_slug = location.lower().replace(" ", "-")
        
        url = f"https://www.naukri.com/{slug}-jobs-in-{loc_slug}?experience={experience}"
        return [{
            "platform": "naukri",
            "title": role,
            "url": url,
            "desc": f"Naukri jobs for {role} in {location} (Exp: {experience} yrs)",
        }]

    # ==========================================
    # 3. WE WORK REMOTELY (100% Free for Remote Applicants)
    # ==========================================
    def _build_wwr_jobs(self, role=None):
        """
        Build We Work Remotely category and RSS search targets.
        """
        wwr_targets = [
            {
                "platform": "wwr",
                "title": "Full Stack Programming",
                "url": "https://weworkremotely.com/categories/remote-full-stack-programming-jobs",
                "rss": "https://weworkremotely.com/categories/remote-full-stack-programming-jobs.rss",
                "desc": "We Work Remotely - Full Stack Programming"
            },
            {
                "platform": "wwr",
                "title": "Back End Programming",
                "url": "https://weworkremotely.com/categories/remote-back-end-programming-jobs",
                "rss": "https://weworkremotely.com/categories/remote-back-end-programming-jobs.rss",
                "desc": "We Work Remotely - Back End Programming"
            },
            {
                "platform": "wwr",
                "title": "Front End Programming",
                "url": "https://weworkremotely.com/categories/remote-front-end-programming-jobs",
                "rss": "https://weworkremotely.com/categories/remote-front-end-programming-jobs.rss",
                "desc": "We Work Remotely - Front End Programming"
            },
            {
                "platform": "wwr",
                "title": "DevOps and Sysadmin",
                "url": "https://weworkremotely.com/categories/remote-devops-sysadmin-jobs",
                "rss": "https://weworkremotely.com/categories/remote-devops-sysadmin-jobs.rss",
                "desc": "We Work Remotely - DevOps and Cloud"
            }
        ]
        if role:
            encoded = urllib.parse.quote(role)
            wwr_targets.append({
                "platform": "wwr",
                "title": role,
                "url": f"https://weworkremotely.com/remote-jobs/search?term={encoded}",
                "desc": f"We Work Remotely Search: {role}"
            })
        return wwr_targets

    # ==========================================
    # 4. Y COMBINATOR WORK AT A STARTUP (100% Free)
    # ==========================================
    def _build_yc_jobs(self, role=None):
        """
        Build YC Work at a Startup target URLs.
        """
        query = f"&query={urllib.parse.quote(role)}" if role else ""
        return [{
            "platform": "yc",
            "title": role or "Software Engineer",
            "url": f"https://www.workatastartup.com/jobs/v2?role=eng{query}",
            "desc": f"YC Work at a Startup: {role or 'Engineering'}"
        }]

    # ==========================================
    # General Search API
    # ==========================================
    def search_jobs_for_roles(self, roles, location="India", count_per_role=25, platform="linkedin", easy_apply_only=True):
        """
        Search for jobs across specified platform.
        location can be a single string or an ordered list of locations (priority order).
        platform can be: 'linkedin', 'naukri', 'wwr', 'yc', or 'all'
        """
        all_jobs = []
        platform = platform.lower()
        loc_list = list(location) if isinstance(location, (list, tuple)) else [location]

        for loc in loc_list:
            loc_count = count_per_role if str(loc).lower() == "india" else min(count_per_role, 25)
            for r in roles:
                if platform in ["linkedin", "all"]:
                    all_jobs.extend(self._build_linkedin_jobs(r, loc, count=loc_count, easy_apply_only=easy_apply_only))
                if platform in ["naukri", "all"]:
                    all_jobs.extend(self._build_naukri_jobs(r, loc, experience=0))
            if platform in ["wwr", "all"] and loc == loc_list[0]:
                for r in roles:
                    all_jobs.extend(self._build_wwr_jobs(r))
            if platform in ["yc", "all"] and loc == loc_list[0]:
                for r in roles:
                    all_jobs.extend(self._build_yc_jobs(r))

        return all_jobs

    def get_all_jobs(self, location="India", jobs_per_role=25, platform="linkedin"):
        """
        Returns a combined list of jobs for ALL web dev and data science roles.
        """
        roles = self.WEB_DEV_ROLES + self.DATA_SCIENCE_ROLES
        return self.search_jobs_for_roles(roles, location=location, count_per_role=jobs_per_role, platform=platform)

    def search_jobs(self, role, location="India"):
        return self._build_linkedin_jobs(role, location, count=25)
