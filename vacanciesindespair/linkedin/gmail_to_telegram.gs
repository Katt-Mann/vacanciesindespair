/**
 * LinkedIn job alerts -> Telegram.
 *
 * LinkedIn does not allow automated reading of its site, so this uses LinkedIn's own
 * job-alert emails instead. It runs inside your Google account (script.google.com),
 * reads only emails from LinkedIn's job-alert address, and forwards each vacancy once.
 *
 * Setup: see README.md, section "LinkedIn".
 */
const QUERY = 'from:(jobalerts-noreply@linkedin.com OR jobs-noreply@linkedin.com) newer_than:3d';
const DONE_LABEL = 'vacancy-bot-sent';

function forwardLinkedInAlerts() {
  const props = PropertiesService.getScriptProperties();
  const token = props.getProperty('TELEGRAM_BOT_TOKEN');
  const chatId = props.getProperty('TELEGRAM_CHAT_ID');
  if (!token || !chatId) throw new Error('Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in Script properties');

  const label = GmailApp.getUserLabelByName(DONE_LABEL) || GmailApp.createLabel(DONE_LABEL);
  const sent = JSON.parse(props.getProperty('SENT_IDS') || '{}');
  const threads = GmailApp.search(QUERY + ' -label:' + DONE_LABEL, 0, 30);

  threads.forEach(function (thread) {
    thread.getMessages().forEach(function (msg) {
      extractJobs(msg).forEach(function (job) {
        if (sent[job.id]) return;
        const text = '🆕 <b>' + esc(job.title) + '</b>\n' +
          (job.details ? '🏢 ' + esc(job.details) + '\n' : '') +
          '🔗 <a href="https://www.linkedin.com/jobs/view/' + job.id + '/">LinkedIn</a>';
        UrlFetchApp.fetch('https://api.telegram.org/bot' + token + '/sendMessage', {
          method: 'post',
          payload: { chat_id: chatId, text: text, parse_mode: 'HTML', disable_web_page_preview: 'true' },
        });
        sent[job.id] = Date.now();
        Utilities.sleep(1100);
      });
    });
    thread.addLabel(label);
  });

  // keep only the last 60 days of ids
  const limit = Date.now() - 60 * 24 * 3600 * 1000;
  Object.keys(sent).forEach(function (id) { if (sent[id] < limit) delete sent[id]; });
  props.setProperty('SENT_IDS', JSON.stringify(sent));
}

/** Finds every job link in the email and the text that goes with it. */
function extractJobs(msg) {
  const jobs = {};
  const html = msg.getBody();
  const re = /<a[^>]+href="([^"]*linkedin\.com\/(?:comm\/)?jobs\/view\/(\d+)[^"]*)"[^>]*>([\s\S]*?)<\/a>/gi;
  let m;
  while ((m = re.exec(html)) !== null) {
    const id = m[2];
    const text = m[3].replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&nbsp;/g, ' ')
      .replace(/&#39;/g, "'").replace(/\s+/g, ' ').trim();
    if (!jobs[id]) jobs[id] = { id: id, title: '', details: '' };
    if (!text || /^(view job|apply|see all)/i.test(text)) continue;
    if (!jobs[id].title) jobs[id].title = text;          // first linked text is the job title
    else if (!jobs[id].details && text !== jobs[id].title) jobs[id].details = text; // then company and location
  }
  return Object.keys(jobs).map(function (id) {
    if (!jobs[id].title) jobs[id].title = msg.getSubject();
    return jobs[id];
  });
}

function esc(s) {
  return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}
