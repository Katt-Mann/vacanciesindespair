"""One function per vacancy site. Each returns a list of Job dicts:

    {source, id, title, company, location, url, posted (date or None), deadline (str or ""), scope}

scope is "georgia" for Georgian boards and "remote" for remote boards (which then
pass through the remote location filter).
"""
import html
import json
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/120 Safari/537.36 vacancy-alert-bot (personal use)")


def fetch(url, timeout=40):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def strip_tags(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def job(source, id_, title, company, location, url, posted, deadline="", scope="remote", desc=""):
    return {"desc": strip_tags(desc)[:6000] if desc else "", "source": source, "id": str(id_), "title": strip_tags(title), "company": strip_tags(company),
            "location": strip_tags(location), "url": url, "posted": posted, "deadline": deadline, "scope": scope}


def _iso_date(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return date.fromisoformat(str(s)[:10])
        except ValueError:
            return None


def _epoch_date(v):
    try:
        return datetime.fromtimestamp(int(v), tz=timezone.utc).date()
    except (TypeError, ValueError):
        return None


# ----------------------------------------------------------------------------- jobs.ge
_MONTHS = {
    "იანვარი": 1, "თებერვალი": 2, "მარტი": 3, "აპრილი": 4, "მაისი": 5, "ივნისი": 6,
    "ივლისი": 7, "აგვისტო": 8, "სექტემბერი": 9, "ოქტომბერი": 10, "ნოემბერი": 11, "დეკემბერი": 12,
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}


def _jobsge_date(text, today):
    """'09 დეკემბერი' -> date. The site omits the year; a published date is never in the future."""
    m = re.match(r"(\d{1,2})\s+(\S+)", text.strip())
    if not m or m.group(2).lower() not in _MONTHS:
        return None
    d = date(today.year, _MONTHS[m.group(2).lower()], int(m.group(1)))
    if d > today:
        d = date(today.year - 1, d.month, d.day)
    return d


_ROW = re.compile(r'<tr>\s*<td><button type="button" id="(\d+)".*?</tr>', re.S)


def _jobsge_rows(page):
    out = []
    for m in _ROW.finditer(page):
        row = m.group(0)
        t = re.search(r'<a href="/\w+/\?view=jobs&(?:amp;)?id=\d+"[^>]*>(.*?)</a>', row, re.S)
        tds = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if not t or len(tds) < 6:
            continue
        out.append((m.group(1), strip_tags(t.group(1)), strip_tags(tds[3]), strip_tags(tds[4]), strip_tags(tds[5])))
    return out


def jobs_ge(cfg, today):
    found = {}
    for q in cfg["jobs_ge_queries"]:
        for lang in ("ge", "en"):
            seen_first = None
            for page in range(1, 6):
                url = "https://jobs.ge/%s/?page=%d&q=%s&cid=0&lid=0&jid=1" % (lang, page, urllib.parse.quote(q))
                rows = _jobsge_rows(fetch(url))
                if not rows or rows[0][0] == seen_first:
                    break  # the site repeats page 1 when there is no next page
                seen_first = seen_first or rows[0][0]
                for id_, title, company, pub, deadline in rows:
                    j = found.setdefault(id_, {"titles": [], "company": company, "pub": pub, "deadline": deadline})
                    if title not in j["titles"]:
                        j["titles"].append(title)
                if len(rows) < 300:
                    break
    out = []
    for id_, j in found.items():
        out.append(job("jobs.ge", id_, " / ".join(j["titles"]), j["company"], "Georgia",
                       "https://jobs.ge/en/?view=jobs&id=%s" % id_, _jobsge_date(j["pub"], today),
                       j["deadline"], scope="georgia"))
    return out


# ----------------------------------------------------------------------------- hr.ge
def hr_ge(cfg, today):
    found = {}
    for q in cfg["hr_ge_queries"]:
        page = fetch("https://www.hr.ge/search-posting?q=" + urllib.parse.quote(q))
        m = re.search(r'<script id="ng-state" type="application/json">(.*?)</script>', page, re.S)
        if not m:
            raise RuntimeError("hr.ge page layout changed (no embedded data)")
        for block in json.loads(m.group(1)).values():
            try:
                items = block["b"]["data"]["announcements"]["items"]
            except (KeyError, TypeError):
                continue
            for it in items:
                id_ = it["announcementId"]
                loc = ", ".join(it.get("locations") or []) or "Georgia"
                if it.get("isWorkFromHome"):
                    loc += " (remote)"
                found[id_] = job("hr.ge", id_, it.get("title", ""), it.get("customerName") or "",
                                 loc, "https://www.hr.ge/announcement/%s" % id_,
                                 _iso_date(it.get("publishDate")), (it.get("deadlineDate") or "")[:10],
                                 scope="georgia")
    return list(found.values())


# ----------------------------------------------------------------------------- hrspace.ge
def hr_space(cfg, today):
    """HR Space is a recruitment agency in Georgia; its site lists the roles it is filling
    (the employer is usually not named). Read through the site's public WordPress feed."""
    out = []
    for page in range(1, 6):
        data = json.loads(fetch("https://hrspace.ge/wp-json/wp/v2/vacancy?per_page=100&page=%d&_embed=wp:term" % page))
        for v in data:
            terms = {}
            for group in (v.get("_embedded") or {}).get("wp:term") or []:
                for t in group:
                    terms.setdefault(t.get("taxonomy"), []).append(t.get("name", ""))
            loc = ", ".join(terms.get("location", [])) or "Georgia"
            if terms.get("work-type"):
                loc += " (%s)" % ", ".join(terms["work-type"])
            out.append(job("HR Space", v["id"], (v.get("title") or {}).get("rendered", ""), "HR Space (recruiter)",
                           loc, v.get("link", ""), _iso_date(v.get("date")), scope="georgia"))
        if len(data) < 100:
            break
    return out


# ----------------------------------------------------------------------------- remote boards
def jobicy(cfg, today):
    out = []
    for industry in ("data-science", "business"):
        data = json.loads(fetch("https://jobicy.com/api/v2/remote-jobs?count=100&industry=" + industry))
        for j in data.get("jobs", []):
            out.append(job("Jobicy", j["id"], j.get("jobTitle", ""), j.get("companyName", ""),
                           j.get("jobGeo", ""), j["url"], _iso_date(j.get("pubDate")),
                           desc=(j.get("jobExcerpt") or "") + " " + (j.get("jobDescription") or "")))
    return out


def remote_ok(cfg, today):
    data = json.loads(fetch("https://remoteok.com/api"))
    out = []
    for j in data:
        if "position" not in j:
            continue  # first element is the legal notice
        out.append(job("Remote OK", j["id"], j["position"], j.get("company", ""),
                       j.get("location", ""), j.get("url", ""), _iso_date(j.get("date")), desc=j.get("description") or ""))
    return out


def remotive(cfg, today):
    out = []
    for cat in ("data", "marketing", "finance-legal", "business"):
        try:
            data = json.loads(fetch("https://remotive.com/api/remote-jobs?category=" + cat))
        except Exception:
            continue
        for j in data.get("jobs", []):
            out.append(job("Remotive", j["id"], j.get("title", ""), j.get("company_name", ""),
                           j.get("candidate_required_location", ""), j["url"],
                           _iso_date(j.get("publication_date")), desc=j.get("description") or ""))
    return out


def himalayas(cfg, today):
    out = []
    for q in cfg["himalayas_queries"]:
        for page in (1, 2):
            url = "https://himalayas.app/jobs/api/search?sort=recent&q=%s&page=%d" % (urllib.parse.quote(q), page)
            time.sleep(4)  # the API rate-limits bursts
            jobs = json.loads(fetch(url)).get("jobs", [])
            if not jobs:
                break
            for j in jobs:
                countries = j.get("locationRestrictions") or []
                if not countries:
                    loc = "Worldwide"
                elif "Georgia" in countries:  # a list of countries, so this is Georgia the country
                    loc = "Georgia" + (" (+%d other countries)" % (len(countries) - 1) if len(countries) > 1 else "")
                else:
                    loc = ", ".join(countries)
                link = j.get("applicationLink") or j.get("guid")
                out.append(job("Himalayas", j.get("guid") or link, j.get("title", ""), j.get("companyName", ""),
                               loc, link, _epoch_date(j.get("pubDate")),
                               desc=(j.get("excerpt") or "") + " " + (j.get("description") or "")))
    return out


def we_work_remotely(cfg, today):
    root = ET.fromstring(fetch("https://weworkremotely.com/remote-jobs.rss"))
    out = []
    for it in root.iter("item"):
        title = it.findtext("title") or ""
        company, _, role = title.partition(": ")
        link = it.findtext("link") or it.findtext("guid") or ""
        try:
            posted = parsedate_to_datetime(it.findtext("pubDate")).date()
        except (TypeError, ValueError):
            posted = None
        out.append(job("We Work Remotely", link, role or title, company if role else "",
                       it.findtext("region") or "", link, posted))
    return out


def working_nomads(cfg, today):
    data = json.loads(fetch("https://www.workingnomads.com/api/exposed_jobs/"))
    return [job("Working Nomads", j["url"], j.get("title", ""), j.get("company_name", ""),
                j.get("location", ""), j["url"], _iso_date(j.get("pub_date")), desc=j.get("description") or "") for j in data]


def _wp_job_feed(source, url):
    """Boards built on WP Job Manager publish the same RSS job feed."""
    text = fetch(url)
    out = []
    for block in re.findall(r"<item>(.*?)</item>", text, re.S):
        def tag(name):
            m = re.search(r"<%s[^>]*>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</%s>" % (name, name), block, re.S)
            return m.group(1).strip() if m else ""
        link = tag("link")
        company = tag("job_listing:company") or tag("dc:creator").split("<br>")[0]
        try:
            posted = parsedate_to_datetime(tag("pubDate")).date()
        except (TypeError, ValueError):
            posted = None
        out.append(job(source, link, tag("title"), company, tag("job_listing:location"), link, posted))
    return out


def jobspresso(cfg, today):
    return _wp_job_feed("Jobspresso", "https://jobspresso.co/?feed=job_feed")


def eu_remote_jobs(cfg, today):
    out = {}
    for url in ("https://euremotejobs.com/?feed=job_feed",
                "https://euremotejobs.com/?feed=job_feed&search_keywords=analyst",
                "https://euremotejobs.com/?feed=job_feed&search_keywords=analytics"):
        for j in _wp_job_feed("EU Remote Jobs", url):
            if not j["location"]:
                j["location"] = "Europe"  # the whole board is remote roles for Europe
            out[j["id"]] = j
    return list(out.values())


def landing_jobs(cfg, today):
    out = []
    for offset in range(0, 500, 50):
        data = json.loads(fetch("https://landing.jobs/api/v1/jobs?limit=50&offset=%d" % offset))
        for j in data:
            if not j.get("remote"):
                continue  # office-based role, mostly Portugal
            countries = ", ".join(sorted({l.get("country_code", "") for l in j.get("locations") or [] if l.get("country_code")}))
            company = ""
            m = re.search(r"landing\.jobs/at/([^/]+)/", j.get("url", ""))
            if m:
                company = m.group(1).replace("-", " ").title()
            loc = "Remote" if not countries else "Remote, Europe (company in %s)" % countries
            out.append(job("Landing.jobs", j["id"], j.get("title", ""), company, loc, j.get("url", ""),
                           _iso_date(j.get("published_at"))))
        if len(data) < 50:
            break
    return out


def nodesk(cfg, today):
    root = ET.fromstring(fetch("https://nodesk.co/remote-jobs/index.xml"))
    out = []
    for it in root.iter("item"):
        title = it.findtext("title") or ""
        role, _, company = title.rpartition(" at ")
        link = it.findtext("link") or ""
        try:
            posted = parsedate_to_datetime(it.findtext("pubDate")).date()
        except (TypeError, ValueError):
            posted = None
        out.append(job("NoDesk", link, role or title, company if role else "", "", link, posted))
    return out


def remjobs(cfg, today):
    """RemJobs pages of remote roles open to people in Georgia. Only the newest roles on each
    page are public; the rest need a paid account, so this reads what is shown."""
    found = {}
    for slug in cfg.get("remjobs_pages", []):
        page = fetch("https://www.remjobs.works/jobs/remote/georgia/" + slug)
        t = re.search(r"<title>(.*?)</title>", page, re.S)
        if not t or re.match(r"\s*[\d,]+ remote jobs in Georgia", t.group(1)):
            continue  # the site has no page for this role and shows its full list instead
        for card in re.split(r'<li class="group relative', page)[1:]:
            a = re.search(r'<h3[^>]*>\s*<a[^>]*href="(/job/[^"]+)"[^>]*>(.*?)</a>', card, re.S)
            if not a:
                continue
            # the site tags every role "Worldwide"; skip the ones whose title names another region
            if any(re.search(p, strip_tags(a.group(2)), re.I) for p in cfg.get("remjobs_title_block", [])):
                continue
            company = re.search(r'<span class="font-medium text-foreground">(.*?)</span>', card, re.S)
            loc = re.search(r'<span class="min-w-0 truncate">(.*?)<span aria-hidden', card, re.S)
            when = re.search(r'<time dateTime="([^"]+)"', card)
            id_ = a.group(1).rsplit("-", 1)[-1]
            found[id_] = job("RemJobs", id_, a.group(2), company.group(1) if company else "",
                             loc.group(1) if loc else "Remote", "https://www.remjobs.works" + a.group(1),
                             _iso_date(when.group(1)) if when else None)
        time.sleep(1)
    return list(found.values())


def company_boards(cfg, today):
    """Careers pages of selected remote-friendly companies, read through the public
    feeds of the hiring systems they use (Ashby, Greenhouse, Lever)."""
    out, failed = [], []
    for b in cfg.get("company_boards", []):
        name, kind, slug = b["name"], b["kind"], b["slug"]
        try:
            if kind == "ashby":
                data = json.loads(fetch("https://api.ashbyhq.com/posting-api/job-board/" + slug))
                for j in data.get("jobs", []):
                    locs = [j.get("location") or ""] + [x.get("location", "") for x in j.get("secondaryLocations") or []]
                    loc = ", ".join(x for x in locs if x)
                    if not j.get("isRemote"):
                        continue  # office-based role
                    out.append(job(name, j["id"], j.get("title", ""), name, loc, j.get("jobUrl", ""),
                                   _iso_date(j.get("publishedAt")), desc=j.get("descriptionPlain") or ""))
            elif kind == "greenhouse":
                data = json.loads(fetch("https://boards-api.greenhouse.io/v1/boards/%s/jobs" % slug))
                for j in data.get("jobs", []):
                    out.append(job(name, j["id"], j.get("title", ""), name, (j.get("location") or {}).get("name", ""),
                                   j.get("absolute_url", ""), _iso_date(j.get("first_published") or j.get("updated_at"))))
            elif kind == "lever":
                data = json.loads(fetch("https://api.lever.co/v0/postings/%s?mode=json" % slug))
                for j in data:
                    loc = (j.get("categories") or {}).get("location", "")
                    if j.get("workplaceType") != "remote":
                        continue  # office-based role
                    out.append(job(name, j["id"], j.get("text", ""), name, loc, j.get("hostedUrl", ""),
                                   _epoch_date(int(j.get("createdAt", 0)) // 1000),
                                   desc=j.get("descriptionPlain") or ""))
        except Exception:
            failed.append(name)
    if failed and len(failed) > len(cfg.get("company_boards", [])) // 2:
        raise RuntimeError("could not read: " + ", ".join(failed))
    return out


def terac(cfg, today):
    """Terac's public list of open paid opportunities (expert interviews, surveys, AI-training
    projects). These are short paid gigs, not jobs. The gig description is appended to the title
    so the usual title filters can match on either."""
    page = fetch("https://terac.com/opportunities")
    out = []
    for m in re.finditer(r'<a [^>]*href="(/opportunities/[A-Za-z0-9_\-]{8,})"[^>]*>(.*?)</a>', page, re.S):
        link, card = m.group(1), m.group(2)
        t = re.search(r'<div class="[^"]*font-semibold[^"]*">(.*?)</div>', card, re.S)
        d = re.search(r'<div class="[^"]*line-clamp[^"]*">(.*?)</div>', card, re.S)
        pay = re.search(r"<strong[^>]*>(.*?)</strong>\s*<span[^>]*>(.*?)</span>", card, re.S)
        if not t:
            continue
        j = job("Terac", link.rsplit("/", 1)[1], t.group(1), "Terac (paid gig)",
                "Remote" + (" · " + strip_tags(pay.group(1) + pay.group(2)) if pay else ""),
                "https://terac.com" + link, None, scope="georgia")
        j["match_text"] = j["title"] + " " + (strip_tags(d.group(1)) if d else "")
        out.append(j)
    if not out:
        raise RuntimeError("Terac page layout changed (no opportunities found)")
    return out


ALL = {
    "jobs.ge": jobs_ge,
    "hr.ge": hr_ge,
    "HR Space": hr_space,
    "Jobicy": jobicy,
    "Remote OK": remote_ok,
    "Remotive": remotive,
    "Himalayas": himalayas,
    "We Work Remotely": we_work_remotely,
    "Working Nomads": working_nomads,
    "Jobspresso": jobspresso,
    "NoDesk": nodesk,
    "RemJobs": remjobs,
    "Company career pages": company_boards,
    "Terac": terac,
    "Landing.jobs": landing_jobs,
    "EU Remote Jobs": eu_remote_jobs,
}
