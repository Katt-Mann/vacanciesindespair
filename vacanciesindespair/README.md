# Vacancy alerts to Telegram

Checks vacancy sites twice a day (09:07 and 18:07 Tbilisi time) and sends data-analytics
vacancies to a Telegram bot. The first run sends everything posted in the last 30 days;
after that only vacancies that were not sent before.

## Sites covered

| Site | Scope | How it is read |
|---|---|---|
| jobs.ge | Georgia | search results pages |
| hr.ge | Georgia | search results pages |
| hrspace.ge (HR Space, recruitment agency) | Georgia | public feed of its vacancy list |
| Jobicy | remote | public API |
| Remote OK | remote | public API |
| Remotive | remote | public API |
| Himalayas | remote | public API |
| We Work Remotely | remote | public RSS feed |
| Working Nomads | remote | public API |
| Jobspresso | remote | public RSS feed |
| NoDesk | remote | public RSS feed |
| RemJobs | remote, open to Georgia | role pages listed in `config.json`; only the newest roles on each page are public |
| Terac | remote paid gigs (interviews, surveys, AI-training projects) | public opportunities page |
| Landing.jobs | remote roles only | switched off: refuses requests from GitHub's servers |
| EU Remote Jobs | remote, Europe | switched off: site refuses automated requests |
| 83 company career pages (Ruby Labs, Camunda, Preply, GitLab, Canonical, Wolt, Supabase, Zapier, Mozilla and others) | remote roles only | public feeds of their hiring systems (Ashby, Greenhouse, Lever); list in `config.json` → `company_boards` |
| LinkedIn | any | LinkedIn's own job-alert emails (see below) |

Remote roles are kept only when the posting says it is open worldwide, to EMEA, to Europe, or to Georgia (the country).
Office-based and hybrid roles, and roles that need relocation, are dropped (`onsite_block`).
Roles that state no region are dropped; set `remote_allow_unstated` to `true` in `config.json` to keep the unstated ones.

Postings written in, or asking for, a language other than English or Georgian are dropped (`languages_blocked`).
The check reads the title everywhere and the description where the site provides one.

## Setup (once)

1. In this repository: **Settings → Secrets and variables → Actions → New repository secret**. Add:
   - `TELEGRAM_BOT_TOKEN`: the token from @BotFather
   - `TELEGRAM_CHAT_ID`: your chat ID
2. **Actions** tab → enable workflows if asked → **Vacancy alerts** → **Run workflow** to test.

## Changing what you receive

Everything is in `config.json`:

- `title_include`: a vacancy is kept when its title matches any of these patterns
- `title_exclude`: ...unless it matches any of these (junior, intern, credit analyst and so on)
- `remote_allow` / `remote_block`: which regions count for remote boards
- `jobs_ge_queries`, `hr_ge_queries`: search words sent to the Georgian sites
- `company_boards`: companies whose careers pages are checked; add or remove entries
- `sources`: set a site to `false` to switch it off
- `max_age_days`: how far back the first run looks

To get the 30-day list again, delete `data/seen.json` and run the workflow.

## LinkedIn

LinkedIn forbids automated reading of its site, so alerts come from its own emails:

1. On LinkedIn, search jobs (for example "data analyst", location Georgia; and "data analyst",
   location EMEA, Remote filter on). On each search switch **Set alert** on, frequency Daily, by email.
2. Open https://script.google.com with the Gmail account that receives those emails → **New project**.
3. Paste the contents of `linkedin/gmail_to_telegram.gs`.
4. **Project settings → Script properties**: add `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.
5. **Triggers → Add trigger**: function `forwardLinkedInAlerts`, time-driven, every hour.
   Approve the Gmail permission when asked.

## Application tracker

`linkedin/application_tracker.gs` sends one Telegram message every morning at 9:00: how many jobs
you applied to today, in the last 7 days and in the last 30 days, then how many were rejected, are
in progress, reached an interview or have no reply, with the list. It reads the Gmail account you
apply from (LinkedIn "application was sent" emails, company confirmations and rejections, and
emails you sent with your CV). It only reads; it never changes your email.

1. Open the same Apps Script project as the LinkedIn script (it reuses its Script properties).
2. **+ (Add a file) → Script**, name it `application_tracker`, paste in `linkedin/application_tracker.gs`, save.
3. **Project settings**: set the time zone to `(GMT+04:00) Tbilisi`.
4. Pick `sendApplicationSummary` in the function list and press **Run** once to test (approve the
   permissions when asked). The summary should arrive in Telegram.
5. Pick `setupDailyApplicationSummary` and press **Run** once. This creates the daily 9:00 trigger.

Statuses come from word lists at the top of the file. If news about an application reaches another
inbox, add the company to `STATUS_OVERRIDES` (for example `'EPAM': 'Interview'`).

## Run locally

```
TELEGRAM_BOT_TOKEN=... TELEGRAM_CHAT_ID=... python -m vacancy_bot.main
python -m vacancy_bot.main --dry-run   # prints matches, sends nothing
```

## Boolean search strings

Ready-to-copy search strings for LinkedIn Jobs and Google, and how they fit with the bot, are in [BOOLEAN_SEARCH.md](BOOLEAN_SEARCH.md).
