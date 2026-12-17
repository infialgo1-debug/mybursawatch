# My Bursa Watch — website + live signal engine

## Files
| File | What it does |
|---|---|
| `index.html`, `logo.png` | The website (login, 2-day trial, signals, TradingView widgets) |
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
