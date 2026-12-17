/**
 * My Bursa Watch — client database (Google Sheet backend)
 * ------------------------------------------------------
 * Paste this whole file into your Google Sheet: Extensions → Apps Script → replace Code.gs → Save.
 * Then Deploy → New deployment → type "Web app" → Execute as: Me → Who has access: Anyone → Deploy.
 * Copy the Web app URL (ends with /exec) into SHEET_API in index.html and admin.html.
 *
 * What it does
 *  - register : website login form → adds the client to the "Clients" sheet (or updates last login).
 *               Returns the client's original trial start, so the 2-day trial can't be reset
 *               by clearing the browser or using another device.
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

function register_(b) {
  const email = String(b.email || '').trim().toLowerCase();
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) || email.length > 120) return json_({ ok: false, error: 'invalid email' });
  const lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    const sh = sheet_();
    const now = new Date();
    const last = sh.getLastRow();
    if (last > 1) {
      const emails = sh.getRange(2, 3, last - 1, 1).getValues();
      for (let i = 0; i < emails.length; i++) {
        if (String(emails[i][0]).toLowerCase() === email) {
          const row = i + 2;
          const r = sh.getRange(row, 1, 1, HEADERS.length).getValues()[0];
          const start = r[4] instanceof Date ? r[4] : now;
          if (b.name) sh.getRange(row, 2).setValue(clean_(b.name));
          if (b.phone) sh.getRange(row, 4).setValue(clean_(b.phone, 40));
          sh.getRange(row, 7).setValue(now);
          sh.getRange(row, 8).setValue((Number(r[7]) || 0) + 1);
          sh.getRange(row, 9).setValue(now - start < TRIAL_MS ? 'Trial active' : 'Trial ended');
          return json_({ ok: true, existing: true, trialStart: start.getTime() });
        }
      }
    }
    const end = new Date(now.getTime() + TRIAL_MS);
    sh.appendRow([now, clean_(b.name), email, clean_(b.phone, 40), now, end, now, 1, 'Trial active', clean_(b.device, 60)]);
    return json_({ ok: true, existing: false, trialStart: now.getTime() });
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
    trialStart: t(r[4]), trialEnd: t(r[5]), lastLogin: t(r[6]), logins: Number(r[7]) || 0, device: String(r[9] || '')
  }));
  return json_({ ok: true, sheetUrl: SpreadsheetApp.getActiveSpreadsheet().getUrl(), clients: clients });
}
