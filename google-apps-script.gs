/**
 * My Bursa Watch — client database (Google Sheet backend)
 * ------------------------------------------------------
 * Paste this whole file into your Google Sheet: Extensions → Apps Script → replace Code.gs → Save.
 * Then Deploy → New deployment → type "Web app" → Execute as: Me → Who has access: Anyone → Deploy.
 * Copy the Web app URL (ends with /exec) into SHEET_API in index.html and admin.html.
 *
 * What it does
 *  - register : website login form → adds the client to the "Clients" sheet (or updates last login).
 *               One free trial per email AND per phone number: if either was used before, the original
 *               trial start is returned, so the 2-day trial can't be restarted with a new email or
 *               a new phone. The same browser/device also keeps its first trial.
 *  - list     : admin panel → returns all clients, only with the correct ADMIN_KEY.
 */

// CHANGE THIS to your own long secret (letters + numbers). You type it on admin.html to open the panel.
const ADMIN_KEY = 'CHANGE-ME-to-a-long-secret-2026';

const SHEET_NAME = 'Clients';
const TRIAL_MS = 48 * 3600 * 1000;
const HEADERS = ['Registered (MYT)', 'Name', 'Email', 'Phone / WhatsApp', 'Trial start (MYT)',
                 'Trial ends (MYT)', 'Last login (MYT)', 'Logins', 'Status', 'Device'];

function sheet_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  ss.setSpreadsheetTimeZone('Asia/Kuala_Lumpur');
  let sh = ss.getSheetByName(SHEET_NAME);
  if (!sh) {
    sh = ss.insertSheet(SHEET_NAME);
    sh.appendRow(HEADERS);
    sh.setFrozenRows(1);
    sh.getRange(1, 1, 1, HEADERS.length).setFontWeight('bold').setBackground('#0a3bff').setFontColor('#ffffff');
    sh.getRange('A:A').setNumberFormat('yyyy-mm-dd hh:mm');
    sh.getRange('E:G').setNumberFormat('yyyy-mm-dd hh:mm');
  }
  return sh;
}

function json_(o) {
  return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON);
}

// stops a name like "=HYPERLINK(...)" from running as a formula in the sheet
function clean_(v, max) {
  let s = String(v == null ? '' : v).trim().slice(0, max || 120);
  if (/^[=+\-@]/.test(s)) s = "'" + s;
  return s;
}

function doGet() {
  return json_({ ok: true, service: 'My Bursa Watch client database' });
}

function doPost(e) {
  let body;
  try { body = JSON.parse(e.postData.contents); } catch (err) { return json_({ ok: false, error: 'bad request' }); }
  if (body.action === 'register') return register_(body);
  if (body.action === 'list') return list_(body);
  return json_({ ok: false, error: 'unknown action' });
}

// phone in international form: "+60123456789"
function normPhone_(v) {
  const d = String(v || '').replace(/[^0-9]/g, '');
  return d.length >= 8 && d.length <= 16 ? '+' + d : '';
}

/**
 * One free trial per email AND per phone number.
 * If the email or the phone was used before, the client keeps the ORIGINAL trial start
 * (so a new email with an old phone, or an old email with a new phone, gets no new trial).
 */
function register_(b) {
  const email = String(b.email || '').trim().toLowerCase();
  const phone = normPhone_(b.phone);
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) || email.length > 120) return json_({ ok: false, error: 'invalid email' });
  if (!phone) return json_({ ok: false, error: 'invalid phone' });
  const lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    const sh = sheet_();
    const now = new Date();
    const last = sh.getLastRow();
    const rows = last > 1 ? sh.getRange(2, 1, last - 1, HEADERS.length).getValues() : [];
    let emailRow = -1, phoneRow = -1, start = null;
    rows.forEach((r, i) => {
      const e = String(r[2]).toLowerCase(), p = normPhone_(r[3]);
      const hitE = e === email, hitP = p && p === phone;
      if (hitE && emailRow < 0) emailRow = i;
      if (hitP && phoneRow < 0) phoneRow = i;
      if ((hitE || hitP) && r[4] instanceof Date && (!start || r[4] < start)) start = r[4];
    });
    if (emailRow < 0 && phoneRow < 0) {
      // new email + new phone, but this browser/device already had a trial -> no new trial
      const dt = Number(b.deviceTrial);
      if (dt > 0 && dt < now.getTime()) {
        const ds = new Date(dt);
        sh.appendRow([now, clean_(b.name), email, "'" + phone, ds, new Date(dt + TRIAL_MS), now, 1,
                      (now - ds < TRIAL_MS ? 'Trial active' : 'Trial ended') + ' (Device used before)', clean_(b.device, 60)]);
        return json_({ ok: true, existing: false, reused: 'device', trialStart: dt });
      }
      sh.appendRow([now, clean_(b.name), email, "'" + phone, now, new Date(now.getTime() + TRIAL_MS), now, 1, 'Trial active', clean_(b.device, 60)]);
      return json_({ ok: true, existing: false, reused: null, trialStart: now.getTime() });
    }
    start = start || now;
    const status = now - start < TRIAL_MS ? 'Trial active' : 'Trial ended';
    // same person again (this email already registered with this phone) -> update that row
    if (emailRow >= 0 && emailRow === phoneRow) {
      const row = emailRow + 2;
      if (b.name) sh.getRange(row, 2).setValue(clean_(b.name));
      sh.getRange(row, 7).setValue(now);
      sh.getRange(row, 8).setValue((Number(rows[emailRow][7]) || 0) + 1);
      sh.getRange(row, 9).setValue(status);
      return json_({ ok: true, existing: true, reused: null, trialStart: start.getTime() });
    }
    // the email OR the phone was used before with other details -> record it, no new trial
    const reused = emailRow >= 0 && phoneRow >= 0 ? 'both' : emailRow >= 0 ? 'email' : 'phone';
    const note = reused === 'phone' ? 'Phone used before' : reused === 'email' ? 'Email used before' : 'Email + phone used before';
    sh.appendRow([now, clean_(b.name), email, "'" + phone, start, new Date(start.getTime() + TRIAL_MS), now, 1,
                  status + ' (' + note + ')', clean_(b.device, 60)]);
    return json_({ ok: true, existing: true, reused: reused, trialStart: start.getTime() });
  } finally {
    lock.releaseLock();
  }
}

function list_(b) {
  if (String(b.key || '') !== ADMIN_KEY || ADMIN_KEY.indexOf('CHANGE-ME') === 0) {
    Utilities.sleep(800);
    return json_({ ok: false, error: 'unauthorized' });
  }
  const sh = sheet_();
  const last = sh.getLastRow();
  const rows = last > 1 ? sh.getRange(2, 1, last - 1, HEADERS.length).getValues() : [];
  const t = d => (d instanceof Date ? d.getTime() : null);
  const clients = rows.filter(r => r[2]).map(r => ({
    registered: t(r[0]), name: String(r[1]).replace(/^'/, ''), email: String(r[2]), phone: String(r[3]).replace(/^'/, ''),
    trialStart: t(r[4]), trialEnd: t(r[5]), lastLogin: t(r[6]), logins: Number(r[7]) || 0, note: String(r[8] || ''), device: String(r[9] || '')
  }));
  return json_({ ok: true, sheetUrl: SpreadsheetApp.getActiveSpreadsheet().getUrl(), clients: clients });
}
