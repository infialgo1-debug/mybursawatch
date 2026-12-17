# My Bursa Watch — website + live signal engine

## Files
| File | What it does |
|---|---|
| `index.html`, `logo.png` | The website (login, 2-day trial, signals, TradingView widgets) |
| `admin.html` | Admin panel: every registered client, live from the Google Sheet |
| `google-apps-script.gs` | Google Sheet backend that saves registrations |
| `mbw_algo.py` | The signal engine: makes `signals.json` |
| `requirements.txt` | Python libraries the engine needs |
| `.github/workflows/signals.yml` | Runs the engine automatically on GitHub |

## How the signal is made
1. Downloads 5 years of daily prices for the FBM KLCI and ~26 Bursa stocks (Yahoo Finance; live bar is ~15 min delayed).
2. Calculates EMA 20/50/200, RSI, MACD, ADX, Stochastic, ATR, Bollinger %B, volume and OBV.
3. **Technical scorecard**: each indicator votes bullish/bearish → score −100…+100.
4. **Machine-learning model** (logistic regression + gradient boosting) estimates the chance of a higher close
   (KLCI: next session, stocks: next 5 sessions). It is tested walk-forward, and it only gets a vote
   (up to 40%) when it has beaten the baseline in that test.
5. Score ≥ +25 → BULLISH / BUY, ≤ −25 → BEARISH / SELL, otherwise NEUTRAL / HOLD.
6. Support/resistance from pivot points and swing levels; entry, target (2.5×ATR) and stop-loss (1.5×ATR).
7. Top 3 per group: Shariah, non-Shariah, and penny (price below RM1.00).

## Go live free with GitHub (about 15 minutes)
1. Create a GitHub account → **New repository** (public) → upload **all** these files, keeping the `.github/workflows` folder.
2. Repository **Settings → Pages** → Source: *Deploy from a branch* → branch `main`, folder `/ (root)`. Your site is at `https://<username>.github.io/<repo>/`. (You can connect your own domain there too.)
3. **Settings → Actions → General → Workflow permissions** → *Read and write permissions* → Save.
4. **Actions** tab → *MBW signals* → **Run workflow** once. After ~2 minutes `signals.json` appears and the website shows the live signal.
5. From then on it runs by itself: 08:45 MYT pre-open, every 30 min during market hours, 17:15 MYT next-day prediction, Sunday 20:00 MYT for Monday.

Any server or VPS works too: `pip install -r requirements.txt`, then run `python mbw_algo.py` from cron in the website folder.

## Keep up to date
- `UNIVERSE` in `mbw_algo.py`: add or remove stocks (Yahoo code like `1155.KL` + Bursa short name).
- Shariah True/False: update after each Securities Commission review (May and November).
- `HOLIDAYS`: add Bursa's trading holidays for the year.
- `CONTACT` at the top of the script in `index.html`: your subscription WhatsApp number.

## Test without internet
`python mbw_algo.py --demo` runs the whole engine on generated practice prices and writes `signals_demo.json`
(the website ignores demo files).

## Important
No model can predict the market with certainty. The engine reports its own tested hit rate on the site so members can
see how reliable it has been. Selling investment signals in Malaysia may require a Securities Commission licence.

## Client database: Google Sheet + admin panel (one-time, ~5 minutes)
1. Open https://sheets.new and name the sheet **My Bursa Watch Clients**.
2. **Extensions → Apps Script**. Delete everything in `Code.gs`, paste all of `google-apps-script.gs`.
3. On the line `const ADMIN_KEY = '...'` put your own long secret (e.g. `MBW-Raza-8843-kl`). **Save** (disk icon).
4. **Deploy → New deployment** → gear icon → **Web app** → Execute as **Me** → Who has access **Anyone** → **Deploy**.
   Google asks for permission: choose your account → *Advanced* → *Go to project (unsafe)* → *Allow* (it is your own script).
5. Copy the **Web app URL** (ends with `/exec`).
6. Paste it into `const SHEET_API = "";` in **both** `index.html` and `admin.html` (between the quotes) and upload them.
   (Or send the URL to Claude and it will do this for you.)

Now every login is saved to the **Clients** tab. One free trial per email AND per phone number (with country code):
an old phone with a new email, an old email with a new phone, or the same browser with new details gets no new trial,
and the row is marked "used before" (clearing the browser can't reset it), and `admin.html` on your site shows all clients — unlock it with your ADMIN_KEY.
If you later change the script, use **Deploy → Manage deployments → Edit → New version** so the URL stays the same.
