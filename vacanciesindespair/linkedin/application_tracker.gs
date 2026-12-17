/**
 * Job applications -> daily Telegram summary.
 *
 * Runs inside the Gmail account you apply from (script.google.com), in the same project as
 * the LinkedIn alerts script, and reuses its TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.
 * Every morning it looks through the last 30 days of email, finds the applications you sent
 * and the replies you got, and sends one summary: applied today / last 7 days / last 30 days,
 * then rejected, in progress, interview and no reply, with the list.
 *
 * It only reads email. It never sends, labels or changes anything in Gmail.
 * Statuses come from fixed word lists below, so an unusual email can be misread: add words
 * to the lists, or put a company in STATUS_OVERRIDES.
 *
 * Setup: see README.md, section "Application tracker".
 */

const TRACK_DAYS = 30;

// Fix a status by hand: company name as shown in the summary -> 'Rejected', 'In progress',
// 'Interview' or 'No reply'. Use it for news that reached another inbox.
const STATUS_OVERRIDES = {
  // 'Company name': 'Interview',
};

// Senders that are never applications (alerts, newsletters, community digests).
const SKIP_SENDERS = /jobalerts-noreply@linkedin|groups-noreply@linkedin|messages-noreply@linkedin|glassdoor\.com|terac\.com|quora\.com|jobs2web\.com|weworkremotely\.com|levi\.com|github\.com|google\.com/i;
// Email-sending services used by many companies: the company comes from the name, not the domain.
const ATS_DOMAINS = /ashbyhq|workablemail|workable|pinpoint|teamtailor|myworkday|greenhouse|lever\.co|smartrecruiters|recruitee|bamboohr|personio|comeet|breezy|jobvite|icims|gmail|outlook|yahoo|mail\.ru|deliveryherogroup/i;

const RX_REJECTED = /unfortunately|not to proceed|not be proceeding|move forward with other|moving forward with other|move forward with candidates|other candidates|not been selected|not selected|unable to move forward|no longer (being )?consider|position (has been |was )?(closed|filled)|closed this position|სამწუხაროდ|ვერ გადახვედით|უარი/i;
const RX_INTERVIEW = /(invite|inviting) you (to|for) (an?|the|a first|a short|an online) ?(interview|call|meeting|conversation)(?! with our ai)|(would|'d) like to (schedule|arrange|set up) (an?|the|your) ?(interview|call)|interview invitation|invitation (to|for) (an? |the )?interview|your interview (is|has been) (scheduled|confirmed)|book a (time|slot)|გიწვევთ გასაუბრებ|გასაუბრებაზე გიწვევთ|მოგიწვიოთ გასაუბრებ|გასაუბრება (ჩაინიშნა|დაინიშნა|ჩანიშნულია|დანიშნულია)/i;
// "Selected candidates will be invited to an interview" in a confirmation email is not an interview.
const RX_INTERVIEW_CONDITIONAL = /\bif (you are |you're |your (application|profile|candidacy) is )?(selected|shortlisted|short-listed|successful|a (good |strong )?(match|fit))|should (you|your)[^.\n]{0,80}(match|fit|selected|shortlist)|(selected|shortlisted|short-listed|successful|suitable) candidates|only [^.\n]{0,40}candidates will be contacted|შერჩეულ კანდიდატ|მხოლოდ შერჩეულ|შერჩევის შემთხვევაში|შემთხვევაში დაგიკავშირდებით/i;
const RX_AI_SCREEN = /\bai[- ](screening|interview|interviewer|assessment)\b/i;
const RX_PROGRESS = /ai interview|ai screening|screening interview|assessment|test task|technical task|home ?assignment|take-home|questionnaire|next (stage|round)|shortlist|დავალება|შემდეგ ეტაპ/i;
const RX_APPLIED = /thank(s| you) for (applying|your application|submitting)|received your application|application (was |has been )?(received|submitted|sent)|your application (for|to)|applying (for|to|at)|duplicate application|we got it|რეზიუმე მიღებულია|განაცხად/i;
const RX_NOT_APPLICATION = /verify your email to complete|complete (the|your) application|job alert|jobs posted|is hiring|saved job|job.s expiring|talent community|recommended jobs/i;

const INCOMING_QUERY = '-in:sent -in:chats {"application" "applying" "applied" "candidacy" "unfortunately" "other candidates" "interview" "assessment" "position" "role" რეზიუმე განაცხადი სამწუხაროდ ვაკანსია}';
const SENT_QUERY = 'in:sent has:attachment {cv resume რეზიუმე vacancy ვაკანსია position "jobs.ge" "hr.ge"}';

/** Run once by hand: creates the daily 9 AM trigger (in the project's time zone). */
function setupDailyApplicationSummary() {
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === 'sendApplicationSummary') ScriptApp.deleteTrigger(t);
  });
  ScriptApp.newTrigger('sendApplicationSummary').timeBased().everyDays(1).atHour(9).nearMinute(0).create();
}

function sendApplicationSummary() {
  const props = PropertiesService.getScriptProperties();
  const token = props.getProperty('TELEGRAM_BOT_TOKEN');
  const chatId = props.getProperty('TELEGRAM_CHAT_ID');
  if (!token || !chatId) throw new Error('Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in Script properties');

  const me = Session.getActiveUser().getEmail().toLowerCase();
  const events = [];
  const newer = ' newer_than:' + (TRACK_DAYS + 1) + 'd';

  searchAll(INCOMING_QUERY + newer).forEach(function (thread) {
    thread.getMessages().forEach(function (msg) {
      if (msg.getFrom().toLowerCase().indexOf(me) !== -1) return;
      const ev = classifyIncoming(msg.getFrom(), msg.getSubject(), msg.getPlainBody().slice(0, 4000), msg.getDate());
      if (ev) events.push(ev);
    });
  });
  searchAll(SENT_QUERY + newer).forEach(function (thread) {
    const first = thread.getMessages()[0];
    if (first.getFrom().toLowerCase().indexOf(me) === -1) return;
    const ev = classifySent(first.getTo(), first.getSubject(), first.getDate());
    if (ev) events.push(ev);
  });

  const tz = Session.getScriptTimeZone();
  const text = buildSummary(mergeEvents(events), new Date(), tz, function (d, f) {
    return Utilities.formatDate(d, tz, f);
  });
  sendTelegram(token, chatId, text);
}

function searchAll(query) {
  let all = [], start = 0, page;
  do {
    page = GmailApp.search(query, start, 100);
    all = all.concat(page);
    start += page.length;
  } while (page.length === 100 && start < 500);
  return all;
}

function sendTelegram(token, chatId, text) {
  chunks(text, 3900).forEach(function (part) {
    const res = UrlFetchApp.fetch('https://api.telegram.org/bot' + token + '/sendMessage', {
      method: 'post', muteHttpExceptions: true,
      payload: { chat_id: chatId, text: part, disable_web_page_preview: 'true' },
    });
    if (res.getResponseCode() !== 200) throw new Error('Telegram refused the message: HTTP ' + res.getResponseCode());
  });
}

// ---------- Pure logic below: no Gmail calls, so it can be tested on its own. ----------

/** One incoming email -> {company, role, kind, date} or null. */
function classifyIncoming(from, subject, body, date) {
  if (/^\s*(fwd?|fw):/i.test(subject)) {
    // An email forwarded from another inbox: read the original sender and subject from inside it.
    const f = /^From:\s*(.+)$/m.exec(body);
    if (!f) return null;
    const sj = /^Subject:\s*(.+)$/m.exec(body);
    from = f[1].trim();
    subject = sj ? sj[1].trim() : subject.replace(/^\s*(fwd?|fw):\s*/i, '');
  }
  if (SKIP_SENDERS.test(from)) return null;
  const text = subject + '\n' + body;
  const li = /your application was sent to (.+)$/i.exec(subject);
  let kind = null;
  if (li) kind = 'applied';
  else if (RX_NOT_APPLICATION.test(subject)) return null;
  else if (RX_REJECTED.test(text)) kind = 'rejected';
  else if (RX_AI_SCREEN.test(text)) kind = 'progress';  // an AI screening is a step, not an interview
  else if (RX_INTERVIEW.test(text) && !RX_INTERVIEW_CONDITIONAL.test(text)) kind = 'interview';
  else if (RX_PROGRESS.test(text)) kind = 'progress';
  else if (RX_APPLIED.test(text)) kind = 'applied';
  if (!kind) return null;
  const company = li ? li[1].trim() : companyFrom(from, subject);
  if (!company) return null;
  return { company: company, role: li ? '' : roleFrom(subject, body), kind: kind, date: date };
}

/** One email you sent with a CV attached -> application, or null. */
function classifySent(to, subject, date) {
  const addr = (/<([^>]+)>/.exec(to) || [null, to])[1].split(',')[0].trim();
  const domain = (addr.split('@')[1] || '').toLowerCase();
  let company = ATS_DOMAINS.test(domain) ? addr.split('@')[0] : sld(domain);
  if (!company) return null;
  return { company: titleCase(company), role: subject.replace(/^(re|fwd?):\s*/i, '').trim(), kind: 'applied', date: date };
}

function companyFrom(from, subject) {
  const patterns = [
    /\bposition at ([^!|.,:\n]+?)(?:\s*[!|.,:]|$)/i,
    /\bat ([A-Z][\w&.'\- ]{1,40}?)\s*$/,
    /(?:applying|application|applied) (?:to|at) (?:the )?([^!|.,:\n]+?)(?:\s*[!|.,:]|$)/i,
  ];
  for (let i = 0; i < patterns.length; i++) {
    const m = patterns[i].exec(subject);
    if (m && !/^(our|your|this|the)\b/i.test(m[1])) return m[1].trim();
  }
  const domain = ((/@([^>\s]+)/.exec(from) || [null, ''])[1]).toLowerCase();
  if (domain && !ATS_DOMAINS.test(domain)) return titleCase(sld(domain));
  const name = (/^\s*"?([^"<]+?)"?\s*</.exec(from) || [null, ''])[1];
  const clean = name.split(' - ').pop()
    .replace(/hiring team|careers?|recruit(ment|ing)?( team)?|talent( acquisition)?|no.?reply|workday|\bhr\b|\bjobs\b|team/ig, '').trim();
  if (clean && !/^(workable|linkedin|notifications?)$/i.test(clean)) return clean;
  return null;
}

function roleFrom(subject, body) {
  const text = subject + '\n' + body;
  const found = [];
  const add = function (rx) {
    let m;
    while ((m = rx.exec(text)) !== null) found.push(m[1]);
  };
  add(/\b(?:for|as) (?:the )?([^.!\n]{3,80}?) (?:position|role|job|vacancy|opportunity)\b/gi);
  add(/\bposition of ([^.!\n]{3,60}?)(?=\s+we\b|[.!\n]|$)/gi);
  add(/application (?:for|to) (?:the )?([^.!\n]{3,70}?)(?= at |$|\n)/gi);
  add(/ვაკანსიაზე ([^.\n]{3,70})/g);
  add(/პოზიციაზე ([^.\n]{3,70})/g);
  const roles = found
    .map(function (r) { return r.replace(/^.*\b(?:for|as)\s+(?:the\s+)?/i, '').replace(/^(the|a|an) /i, '').replace(/\s+(shortly|soon)$/i, '').trim(); })
    .filter(function (r) { return r.length >= 3 && !/^(the|a|an)$/i.test(r) && !/\b(your|our|interest|time|apply|applying|this|that)\b/i.test(r); })
    .sort(function (a, b) { return a.length - b.length; });
  return roles[0] || '';
}

function sld(domain) {
  const parts = domain.split('.').filter(function (p) { return !/^(com|ge|co|org|net|io|app|uk|careers?|mail|m|jobs|notifications?)$/i.test(p); });
  return parts.length ? parts[parts.length - 1] : '';
}

function titleCase(s) { return s ? s.charAt(0).toUpperCase() + s.slice(1) : s; }

function key(company) { return company.toLowerCase().replace(/[^a-z0-9\u10d0-\u10ff]/g, ''); }

/** Groups events by company (names that start the same count as one). */
function mergeEvents(events) {
  events.sort(function (a, b) { return a.date - b.date; });
  const apps = [];
  events.forEach(function (ev) {
    const k = key(ev.company);
    if (k.length < 2) return;
    let app = apps.find(function (a) { return a.key.indexOf(k) === 0 || k.indexOf(a.key) === 0; });
    if (!app) {
      app = { key: k, company: ev.company, role: '', applied: null, status: 'No reply', last: ev.date };
      apps.push(app);
    }
    if (!app.role && ev.role) app.role = ev.role;
    if (ev.kind === 'applied' && !app.applied) app.applied = ev.date;
    if (ev.kind === 'rejected') app.status = 'Rejected';
    if (ev.kind === 'interview') app.status = 'Interview';
    if (ev.kind === 'progress' && app.status !== 'Interview' && app.status !== 'Rejected') app.status = 'In progress';
    app.last = ev.date;
  });
  apps.forEach(function (a) {
    if (!a.applied) a.applied = a.last;      // only a reply was found: count from the reply
    Object.keys(STATUS_OVERRIDES).forEach(function (name) {
      if (key(name) === a.key || a.key.indexOf(key(name)) === 0) a.status = STATUS_OVERRIDES[name];
    });
  });
  return apps;
}

function buildSummary(apps, now, tz, fmt) {
  const day = function (d) { return fmt(d, 'yyyy-MM-dd'); };
  const today = day(now);
  const ago = function (n) { return day(new Date(now.getTime() - n * 86400000)); };
  const recent = apps.filter(function (a) { return day(a.applied) > ago(TRACK_DAYS); });
  const count = function (f) { return recent.filter(f).length; };
  const by = function (s) { return recent.filter(function (a) { return a.status === s; }); };
  const line = function (a, useLast) {
    return '• ' + a.company + (a.role ? ', ' + a.role : '') + ' (' + fmt(useLast ? a.last : a.applied, 'MMM d') + ')';
  };
  const fresh = recent.filter(function (a) { return day(a.last) >= ago(1) && day(a.last) < today || day(a.last) === today; });

  const out = ['📊 Job applications: ' + fmt(now, 'MMM d'), '',
    'Applied today: ' + count(function (a) { return day(a.applied) === today; }),
    'Last 7 days: ' + count(function (a) { return day(a.applied) > ago(7); }),
    'Last 30 days: ' + recent.length, '',
    '❌ Rejected: ' + by('Rejected').length,
    '⏳ In progress: ' + by('In progress').length];
  if (by('Interview').length) out.push('🎯 Interview: ' + by('Interview').length);
  out.push('🔇 No reply: ' + by('No reply').length);

  const section = function (title, list, useLast) {
    if (!list.length) return;
    list = list.slice().sort(function (a, b) { return (useLast ? b.last - a.last : b.applied - a.applied); });
    out.push('', title);
    list.forEach(function (a) { out.push(line(a, useLast)); });
  };
  section('🆕 New since yesterday', fresh, true);
  section('🎯 Interview', by('Interview'), true);
  section('⏳ In progress', by('In progress'), true);
  section('❌ Rejected', by('Rejected'), true);
  section('🔇 No reply yet', by('No reply'), false);
  return out.join('\n');
}

function chunks(text, size) {
  const out = [];
  let cur = '';
  text.split('\n').forEach(function (l) {
    if ((cur + '\n' + l).length > size) { out.push(cur); cur = l; } else cur = cur ? cur + '\n' + l : l;
  });
  if (cur) out.push(cur);
  return out;
}

if (typeof module !== 'undefined') module.exports = { classifyIncoming, classifySent, mergeEvents, buildSummary };
