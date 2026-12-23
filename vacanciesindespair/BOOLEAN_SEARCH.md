# Boolean search strings (data analytics)

The same job is called different things at different companies. Boolean search finds all of the
names in one go:

| Operator | Meaning |
|---|---|
| `OR` | any of these titles |
| `AND` | all of these must appear |
| `NOT` | leave these out (on Google use a minus sign: `-junior`) |
| `" "` | exact phrase |
| `( )` | group words together |

## How this fits with the bot

- **The bot already works this way.** `title_include` in `config.json` is the OR list of titles and
  `title_exclude` is the NOT list. Add a title there and every site the bot reads is searched for it.
- **LinkedIn:** paste a string below into LinkedIn Jobs, set the filters, and switch on **Set alert**
  (daily, by email). The Gmail script forwards those alert emails to Telegram, so the results arrive
  in the same chat as everything else.
- **Google:** these are for checking by hand. Google cannot be searched on a schedule from the bot.

## LinkedIn Jobs

Paste into the search box. Run each one twice: once with location **Georgia**, once with location
**EMEA** (or **European Union**) and the **Remote** filter on. Date posted: **Past week**.

**1. Core titles**

```
("Data Analyst" OR "BI Analyst" OR "Business Intelligence Analyst" OR "Reporting Analyst" OR "Analytics Specialist" OR "Insights Analyst") NOT (Intern OR Junior OR "Data Entry")
```

**2. Commercial and e-commerce titles**

```
("E-commerce Analyst" OR "Ecommerce Analyst" OR "Growth Analyst" OR "Product Analyst" OR "Marketing Analyst" OR "CRM Analyst" OR "Commercial Analyst" OR "Pricing Analyst" OR "Revenue Analyst" OR "Sales Analyst") NOT (Intern OR Junior)
```

**3. By skills, whatever the title**

```
(Analyst OR Analytics OR "Business Intelligence") AND ("Power BI" OR SQL OR Tableau) AND (ecommerce OR "e-commerce" OR retail OR growth OR CRM) NOT (Intern OR Junior OR Engineer)
```

## Google

These search company career pages directly on the hiring platforms. After searching, click
**Tools → Any time → Past week** so closed roles drop out.

**1. Remote roles on the main platforms**

```
(site:jobs.lever.co OR site:job-boards.greenhouse.io OR site:jobs.ashbyhq.com) ("Data Analyst" OR "BI Analyst" OR "Business Intelligence Analyst" OR "Analytics Engineer") ("remote worldwide" OR "work from anywhere" OR "remote EMEA" OR "remote Europe")
```

**2. Commercial titles on more platforms**

```
(site:apply.workable.com OR site:jobs.smartrecruiters.com OR site:jobs.eu.lever.co OR site:job-boards.eu.greenhouse.io) ("Product Analyst" OR "Growth Analyst" OR "E-commerce Analyst" OR "Marketing Analyst" OR "CRM Analyst") remote (EMEA OR Europe OR worldwide)
```

**3. Roles in Georgia**

```
(site:jobs.lever.co OR site:job-boards.greenhouse.io OR site:jobs.ashbyhq.com OR site:apply.workable.com OR site:jobs.smartrecruiters.com) ("Data Analyst" OR "BI Analyst" OR "Analytics" OR "Business Intelligence") (Tbilisi OR "Georgia") -Atlanta -"United States"
```

## Adjusting the results

- **Too few results:** remove the last group (the remote or skills part), or add more titles with `OR`.
  On LinkedIn, widen the date to Past month.
- **Too many irrelevant results:** add to the `NOT` group, for example `NOT (Intern OR Junior OR Security OR Credit)`.
- **Remote roles:** check the eligibility line. "Remote, Europe" sometimes means residents of EU
  countries only.
- **A company keeps turning up in the Google results:** tell the bot about it. If its career page is
  on Lever, Greenhouse or Ashby it can be added to `company_boards` in `config.json`.
