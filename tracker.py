import hashlib
import json
import os
import re
from datetime import datetime
import requests

# ==============================================================================
# 1. ENTREPRISES CIBLES (ATS PUBLICS VÉRIFIÉS)
# ==============================================================================

# Ashby : api.ashbyhq.com/posting-api/job-board/{token}?includeCompensation=true
ASHBY_TARGETS = [
    {"name": "Alan", "token": "alan"},
    {"name": "Qonto", "token": "qonto"},
    {"name": "Pennylane", "token": "pennylane"},
    {"name": "Doctolib", "token": "doctolib"},
    {"name": "Mistral AI", "token": "mistral.ai"},
    {"name": "Notion", "token": "notion"},
    {"name": "OpenAI", "token": "openai"},
]

# Greenhouse : boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true
GREENHOUSE_TARGETS = [
    {"name": "Datadog", "token": "datadog"},
    {"name": "Stripe", "token": "stripe"},
    {"name": "Figma", "token": "figma"},
    {"name": "Databricks", "token": "databricks"},
    {"name": "Cloudflare", "token": "cloudflare"},
    {"name": "Anthropic", "token": "anthropic"},
    {"name": "Mirakl", "token": "miraklfr"},
    {"name": "Miro", "token": "realtimeboardglobal"},
]

# Lever : api.lever.co/v0/postings/{token}?mode=json (laisser vide ou ajouter des tokens Lever vérifiés)
LEVER_TARGETS = [
    {"name": "Spotify", "token": "spotify"},
]

# SmartRecruiters : api.smartrecruiters.com/v1/companies/{token}/postings?limit=100
SMARTRECRUITERS_TARGETS = [
    # Ajouter ici des tokens SmartRecruiters vérifiés si besoin
]

# Flux communautaires SimplifyJobs (majoritairement SWE/Data/PM, mais inclut parfois Business/Sales)
COMMUNITY_SALES_TARGETS = [
    "salesforce", "oracle", "cisco", "bloomberg", "aws", "amazon",
    "microsoft", "google", "sap", "servicenow", "adobe", "workday"
]

COMMUNITY_FEEDS = [
    {
        "source_key": "comm_stage_2027",
        "category": "stage",
        "url": "https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/dev/.github/scripts/listings.json"
    },
    {
        "source_key": "comm_newgrad",
        "category": "graduate",
        "url": "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json"
    }
]

# Mots-clés métiers Sales / GTM / BizDev
SALES_KEYWORDS = [
    "sdr", "bdr", "sales development", "business development", "business developer",
    "bizdev", "inside sales", "account executive", "commercial", "sales intern",
    "sales representative", "sales graduate", "sales academy", "sales ops",
    "sales operations", "account manager", "account strategist", "growth sales",
    "sales trainee", "solution sales", "new business", "gtm", "go-to-market",
    "revenue", "bizops", "partnership", "partnerships"
]

SALES_DEPT_KEYWORDS = [
    "sales", "business development", "revenue", "gtm", "go-to-market", "commercial", "growth"
]

INTERN_PATTERNS = [
    "intern", "internship", "stage", "stagiaire", "pfe",
    "end-of-studies", "end of studies", "end-of-study", "end of study",
    "fin d'études", "fin d'etudes", "6-month", "6 mois", "working student",
    "off-cycle", "co-op", "césure", "cesure", "placement", "trainee", "student"
]

ALT_PATTERNS = [
    "alternan", "apprenti", "apprentissage", "apprenticeship", "work-study", "contrat pro"
]

GRAD_PATTERNS = [
    "graduate", "new grad", "early career", "rotational",
    "academy", "class of", "success graduate", "csap"
]

# Regex avec bornes de mots pour NE PAS exclure "Business Developer"
EXCLUDE_REGEX = re.compile(
    r"\b("
    r"software engineer|software developer|web developer|mobile developer|"
    r"backend|frontend|fullstack|full-stack|devops|qa engineer|"
    r"infrastructure engineer|machine learning|deep learning|hardware|"
    r"firmware|site reliability|security engineer|data engineer|data scientist|"
    r"research scientist|solutions architect|product designer"
    r")\b",
    re.IGNORECASE
)

JOBS_FILE = "jobs.json"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; CareerSalesBot/2.0)"}


# ==============================================================================
# 2. FILTRAGE ET CATÉGORISATION
# ==============================================================================

def stable_id(prefix: str, raw: str) -> str:
    digest = hashlib.md5(raw.encode("utf-8")).hexdigest()[:12]
    return f"{prefix}_{digest}"


def matches_any(text: str, keywords: list) -> bool:
    t = (text or "").lower()
    return any(k in t for k in keywords)


def is_sales_job(title: str, department: str = "", team: str = "", emp_type: str = "") -> bool:
    if EXCLUDE_REGEX.search(title or ""):
        return False

    # 1. Match explicite dans l'intitulé du poste
    if matches_any(title, SALES_KEYWORDS):
        return True

    # 2. Match via département Sales/GTM si c'est un poste étudiant/stage/graduate
    # (ex: "Student / Intern" rattaché à l'équipe "Sales")
    dept_text = f"{department} {team}"
    contract_hint = f"{title} {emp_type}"
    if matches_any(dept_text, SALES_DEPT_KEYWORDS) and (
        matches_any(contract_hint, INTERN_PATTERNS)
        or matches_any(contract_hint, ALT_PATTERNS)
        or matches_any(contract_hint, GRAD_PATTERNS)
    ):
        return True

    return False


def detect_contract(title: str, emp_type: str = "", default_cat: str = "cdi") -> str:
    """Priorité corrigée : alternance -> stage -> graduate -> défaut (cdi)."""
    combined = f"{title} {emp_type}".lower()

    if any(k in combined for k in ALT_PATTERNS):
        return "alternance"
    if any(k in combined for k in INTERN_PATTERNS):
        return "stage"
    if any(k in combined for k in GRAD_PATTERNS):
        return "graduate"
    return default_cat


def extract_sales_tags(title: str, category: str) -> list:
    tags = []
    t = (title or "").lower()
    if "sdr" in t or "sales development" in t:
        tags.append("SDR")
    if "bdr" in t or "business development" in t or "business developer" in t:
        tags.append("BDR")
    if "inbound" in t:
        tags.append("Inbound")
    if "outbound" in t:
        tags.append("Outbound")
    if "account executive" in t or re.search(r"\bae\b", t):
        tags.append("Account Executive")
    if "new business" in t:
        tags.append("New Business")
    if "gtm" in t or "sales ops" in t or "bizops" in t:
        tags.append("GTM / BizOps")
    if category == "stage":
        tags.append("Stage / Intern")
    elif category == "graduate":
        tags.append("Graduate Track")
    elif category == "alternance":
        tags.append("Alternance")
    return tags if tags else ["Tech Sales", "B2B SaaS"]


# ==============================================================================
# 3. CONNECTEURS ATS
# ==============================================================================

def fetch_ashby(company: str, token: str):
    jobs = []
    source_key = f"ashby_{token}"
    url = f"https://api.ashbyhq.com/posting-api/job-board/{token}?includeCompensation=true"
    try:
        res = requests.get(url, headers=HEADERS, timeout=15)
        if res.status_code != 200:
            print(f"[!] Ashby {company} ({token}) HTTP {res.status_code}")
            return jobs, False

        for item in res.json().get("jobs", []):
            if item.get("isListed") is False:
                continue

            title = (item.get("title") or "").strip()
            emp_type = (item.get("employmentType") or "").strip()
            dept = (item.get("department") or "").strip()
            team = (item.get("team") or "").strip()

            loc = (item.get("location") or "").strip()
            if not loc:
                sec = item.get("secondaryLocations") or []
                if sec and isinstance(sec, list):
                    loc = (sec[0].get("location") or "").strip()
            if not loc:
                loc = "Remote" if item.get("workplaceType") == "Remote" else "Non précisé"

            comp = item.get("compensation") or {}
            salary = (
                comp.get("compensationTierSummary")
                or comp.get("scrapeableCompensationSalarySummary")
                or ""
            )

            job_url = item.get("jobUrl") or item.get("applyUrl") or ""
            raw_id = str(item.get("id") or job_url or title)

            jobs.append({
                "id": f"{source_key}_{stable_id('id', raw_id)}",
                "source_key": source_key,
                "title": title,
                "company": company,
                "location": loc,
                "department": dept,
                "team": team,
                "emp_type": emp_type,
                "salary": salary,
                "url": job_url,
            })
        return jobs, True
    except Exception as e:
        print(f"[!] Erreur Ashby ({company}): {e}")
        return jobs, False


def fetch_greenhouse(company: str, token: str):
    jobs = []
    source_key = f"gh_{token}"
    url = f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"
    try:
        res = requests.get(url, headers=HEADERS, timeout=15)
        if res.status_code != 200:
            print(f"[!] Greenhouse {company} ({token}) HTTP {res.status_code}")
            return jobs, False

        for item in res.json().get("jobs", []):
            title = (item.get("title") or "").strip()
            depts = item.get("departments") or []
            dept_names = " ".join((d.get("name") or "") for d in depts if isinstance(d, dict))

            # Vérifie les métadonnées custom pour repérer le type de contrat éventuel
            meta = item.get("metadata") or []
            meta_str = " ".join(
                str(m.get("value") or "")
                for m in meta
                if isinstance(m, dict) and any(k in (m.get("name") or "").lower() for k in ["type", "employment", "contract"])
            )

            jobs.append({
                "id": f"{source_key}_{item.get('id')}",
                "source_key": source_key,
                "title": title,
                "company": company,
                "location": ((item.get("location") or {}).get("name") or "Non précisé").strip(),
                "department": dept_names,
                "team": "",
                "emp_type": meta_str,
                "salary": "",
                "url": item.get("absolute_url") or "",
            })
        return jobs, True
    except Exception as e:
        print(f"[!] Erreur Greenhouse ({company}): {e}")
        return jobs, False


def fetch_lever(company: str, token: str):
    jobs = []
    source_key = f"lev_{token}"
    url = f"https://api.lever.co/v0/postings/{token}?mode=json"
    try:
        res = requests.get(url, headers=HEADERS, timeout=15)
        if res.status_code != 200:
            print(f"[!] Lever {company} ({token}) HTTP {res.status_code}")
            return jobs, False

        for item in res.json():
            cat = item.get("categories") or {}
            jobs.append({
                "id": f"{source_key}_{item.get('id')}",
                "source_key": source_key,
                "title": (item.get("text") or "").strip(),
                "company": company,
                "location": (cat.get("location") or "Non précisé").strip(),
                "department": (cat.get("department") or "").strip(),
                "team": (cat.get("team") or "").strip(),
                "emp_type": (cat.get("commitment") or "").strip(),
                "salary": "",
                "url": item.get("hostedUrl") or item.get("applyUrl") or "",
            })
        return jobs, True
    except Exception as e:
        print(f"[!] Erreur Lever ({company}): {e}")
        return jobs, False


def fetch_smartrecruiters(company: str, token: str):
    jobs = []
    source_key = f"sr_{token}"
    url = f"https://api.smartrecruiters.com/v1/companies/{token}/postings?limit=100"
    try:
        res = requests.get(url, headers=HEADERS, timeout=15)
        if res.status_code != 200:
            print(f"[!] SmartRecruiters {company} ({token}) HTTP {res.status_code}")
            return jobs, False

        for item in res.json().get("content", []):
            loc = item.get("location") or {}
            loc_str = f"{loc.get('city', '')}, {loc.get('country', '')}".strip(", ")
            emp = item.get("typeOfEmployment") or {}
            emp_label = emp.get("label", "") if isinstance(emp, dict) else str(emp)
            dept = item.get("department") or {}
            dept_label = dept.get("label", "") if isinstance(dept, dict) else str(dept)
            jobs.append({
                "id": f"{source_key}_{item.get('id')}",
                "source_key": source_key,
                "title": (item.get("name") or "").strip(),
                "company": company,
                "location": loc_str or "Non précisé",
                "department": dept_label,
                "team": "",
                "emp_type": emp_label,
                "salary": "",
                "url": f"https://jobs.smartrecruiters.com/{token}/{item.get('id')}",
            })
        return jobs, True
    except Exception as e:
        print(f"[!] Erreur SmartRecruiters ({company}): {e}")
        return jobs, False


def fetch_community_sales():
    all_jobs = []
    ok_sources = set()

    for feed in COMMUNITY_FEEDS:
        source_key = feed["source_key"]
        try:
            res = requests.get(feed["url"], headers=HEADERS, timeout=20)
            if res.status_code != 200:
                print(f"[!] Flux communautaire {source_key} HTTP {res.status_code}")
                continue
            ok_sources.add(source_key)
            for item in res.json():
                if not item.get("active", True):
                    continue
                comp = (item.get("company_name") or "").strip()
                title = (item.get("title") or "").strip()
                if any(target in comp.lower() for target in COMMUNITY_SALES_TARGETS) and is_sales_job(title):
                    locs = item.get("locations") or []
                    loc_str = ", ".join(locs[:2]) if isinstance(locs, list) else str(locs)
                    job_url = item.get("url") or ""
                    all_jobs.append({
                        "id": stable_id(source_key, f"{comp}|{title}|{job_url}"),
                        "source_key": source_key,
                        "title": title,
                        "company": comp,
                        "location": loc_str or "International",
                        "department": "",
                        "team": "",
                        "emp_type": feed["category"],
                        "salary": "",
                        "url": job_url,
                        "default_cat": feed["category"],
                    })
        except Exception as e:
            print(f"[!] Erreur flux communautaire ({source_key}): {e}")

    return all_jobs, ok_sources


# ==============================================================================
# 4. SYNCHRONISATION & SAUVEGARDE
# ==============================================================================

def main():
    now_str = datetime.now().strftime("%d/%m/%Y")
    print(f"[{datetime.now().strftime('%H:%M:%S')}] Lancement du scan TECH SALES (Stages, Alternances, Graduates, CDI)...")

    old_jobs = {}
    if os.path.exists(JOBS_FILE):
        try:
            with open(JOBS_FILE, "r", encoding="utf-8") as f:
                for j in json.load(f):
                    old_jobs[j["id"]] = j
        except Exception as e:
            print(f"[!] Erreur de lecture de {JOBS_FILE}: {e}")

    successful_sources = set()
    raw_candidates = []

    for comp in ASHBY_TARGETS:
        jobs, ok = fetch_ashby(comp["name"], comp["token"])
        if ok:
            successful_sources.add(f"ashby_{comp['token']}")
        raw_candidates.extend(jobs)

    for comp in GREENHOUSE_TARGETS:
        jobs, ok = fetch_greenhouse(comp["name"], comp["token"])
        if ok:
            successful_sources.add(f"gh_{comp['token']}")
        raw_candidates.extend(jobs)

    for comp in LEVER_TARGETS:
        jobs, ok = fetch_lever(comp["name"], comp["token"])
        if ok:
            successful_sources.add(f"lev_{comp['token']}")
        raw_candidates.extend(jobs)

    for comp in SMARTRECRUITERS_TARGETS:
        jobs, ok = fetch_smartrecruiters(comp["name"], comp["token"])
        if ok:
            successful_sources.add(f"sr_{comp['token']}")
        raw_candidates.extend(jobs)

    comm_jobs, comm_ok = fetch_community_sales()
    successful_sources.update(comm_ok)
    raw_candidates.extend(comm_jobs)

    current_seen_ids = set()
    updated_jobs = []
    stats_by_company = {}

    for job in raw_candidates:
        if not is_sales_job(job["title"], job.get("department", ""), job.get("team", ""), job.get("emp_type", "")):
            continue

        job_id = job["id"]
        if job_id in current_seen_ids:
            continue
        current_seen_ids.add(job_id)

        category = detect_contract(job["title"], job.get("emp_type", ""), job.get("default_cat", "cdi"))
        first_seen = old_jobs[job_id]["first_seen"] if job_id in old_jobs else now_str

        entry = {
            "id": job_id,
            "source_key": job["source_key"],
            "title": job["title"],
            "company": job["company"],
            "category": category,
            "status": "open",
            "location": job["location"],
            "url": job["url"],
            "tags": extract_sales_tags(job["title"], category),
            "first_seen": first_seen,
        }
        if job.get("salary"):
            entry["salary"] = job["salary"]

        updated_jobs.append(entry)
        stats_by_company[job["company"]] = stats_by_company.get(job["company"], 0) + 1

    # Ne clôturer que les offres dont la source a bien répondu HTTP 200
    for old_id, old_job in old_jobs.items():
        if old_id in current_seen_ids:
            continue
        src = old_job.get("source_key")
        if src and src in successful_sources:
            old_job["status"] = "closed"
        elif not src:
            # Ancienne entrée héritée de l'ancien tracker.py -> archivée proprement
            old_job["status"] = "closed"
        updated_jobs.append(old_job)

    # Tri pratique : ouvertes d'abord, puis stages en premier
    cat_order = {"stage": 0, "graduate": 1, "alternance": 2, "cdi": 3}
    updated_jobs.sort(key=lambda j: (0 if j["status"] == "open" else 1, cat_order.get(j["category"], 9), j["company"]))

    with open(JOBS_FILE, "w", encoding="utf-8") as f:
        json.dump(updated_jobs, f, indent=2, ensure_ascii=False)

    open_jobs = [j for j in updated_jobs if j["status"] == "open"]
    print(f"[✓] Sources OK: {len(successful_sources)} | Offres ouvertes: {len(open_jobs)} | Total: {len(updated_jobs)}")
    for c in ["stage", "graduate", "alternance", "cdi"]:
        print(f"    - {c}: {sum(1 for j in open_jobs if j['category'] == c)} ouverte(s)")
    print(f"    - Détail par entreprise: {stats_by_company}")


if __name__ == "__main__":
    main()
