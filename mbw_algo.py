#!/usr/bin/env python3
"""
My Bursa Watch — Signal Engine v1
=================================
Builds the live KLSE / Bursa Malaysia signals that the website shows.

How a signal is made
--------------------
1. DATA      Daily prices (5 years) for the FBM KLCI and every stock in UNIVERSE, from Yahoo Finance.
             During market hours the last daily bar is today's live (≈15 min delayed) bar.
2. FEATURES  Trend (EMA 20/50/200), momentum (RSI, MACD, Stochastic), strength (ADX),
             volatility (ATR, Bollinger %B), volume (volume vs 20-day average, OBV slope), recent returns.
3. RULES     A technical scorecard: each indicator votes bullish / bearish with a weight -> score -100..+100.
4. ML MODEL  Logistic regression + gradient boosting, trained on that symbol's own history to estimate
             the probability that price is higher after the horizon (KLCI: next session, stocks: 5 sessions).
             Accuracy is measured with walk-forward testing (train on the past, test on the unseen future).
5. BLEND     final score = rules + up to 40% ML (ML weight only if it beat the baseline in testing)  ->  BULLISH/BUY (>= +25), BEARISH/SELL (<= -25), else NEUTRAL/HOLD.
6. LEVELS    Support / resistance from pivot points and swing highs/lows; entry, target and stop-loss from ATR.
7. OUTPUT    signals.json, read by the website every 5 minutes.

Run:  python mbw_algo.py                 -> writes signals.json (needs internet access to Yahoo Finance)
      python mbw_algo.py --demo          -> test run on generated practice data, writes signals_demo.json
"""
import argparse, json, math, sys, time, warnings
from datetime import datetime, timedelta, timezone, date

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
MYT = timezone(timedelta(hours=8))

# ------------------------------------------------------------------ CONFIG
INDEX = {"yahoo": "^KLSE", "tv": "INDEX:KLSE", "name": "FBM KLCI"}

# yahoo code, Bursa short name (TradingView MYX code), name, sector, shariah-compliant?
# Shariah status comes from the Securities Commission list, which changes every May and November:
# update the True/False column after each review. Stocks whose price is below PENNY_MAX go to the penny list.
UNIVERSE = [
    ("5347.KL", "TENAGA",  "Tenaga Nasional",        "Utilities",   True),
    ("5183.KL", "PCHEM",   "Petronas Chemicals",     "Energy",      True),
    ("5225.KL", "IHH",     "IHH Healthcare",         "Healthcare",  True),
    ("6033.KL", "PETGAS",  "Petronas Gas",           "Utilities",   True),
    ("3816.KL", "MISC",    "MISC Bhd",               "Transport",   True),
    ("5398.KL", "GAMUDA",  "Gamuda",                 "Construction",True),
    ("1961.KL", "IOICORP", "IOI Corporation",        "Plantation",  True),
    ("2445.KL", "KLK",     "Kuala Lumpur Kepong",    "Plantation",  True),
    ("6012.KL", "MAXIS",   "Maxis",                  "Telco",       True),
    ("6888.KL", "AXIATA",  "Axiata Group",           "Telco",       True),
    ("5211.KL", "SUNWAY",  "Sunway Bhd",             "Property",    True),
    ("1155.KL", "MAYBANK", "Malayan Banking",        "Finance",     False),
    ("1295.KL", "PBBANK",  "Public Bank",            "Finance",     False),
    ("1023.KL", "CIMB",    "CIMB Group",             "Finance",     False),
    ("1066.KL", "RHBBANK", "RHB Bank",               "Finance",     False),
    ("5819.KL", "HLBANK",  "Hong Leong Bank",        "Finance",     False),
    ("1015.KL", "AMBANK",  "AMMB Holdings",          "Finance",     False),
    ("3182.KL", "GENTING", "Genting Bhd",            "Leisure",     False),
    ("4715.KL", "GENM",    "Genting Malaysia",       "Leisure",     False),
    ("3255.KL", "HEIM",    "Heineken Malaysia",      "Consumer",    False),
    ("2836.KL", "CARLSBG", "Carlsberg Brewery",      "Consumer",    False),
    # penny candidates (only those trading below PENNY_MAX are used as penny picks)
    ("5243.KL", "VELESTO", "Velesto Energy",         "Energy",      True),
    ("4456.KL", "DNEX",    "Dagang NeXchange",       "Technology",  True),
    ("0096.KL", "NEXGRAM", "Nexgram Holdings",       "Technology",  True),
    ("5210.KL", "ARMADA",  "Bumi Armada",            "Energy",      True),
    ("0138.KL", "MYEG",    "MY E.G. Services",       "Technology",  True),
]
PENNY_MAX = 1.00

# Bursa trading holidays (YYYY-MM-DD). Copy them from Bursa Malaysia's official holiday list each year.
HOLIDAYS = set([
    # "2026-12-25",
])

HORIZON_INDEX = 1    # predict next session for the KLCI
HORIZON_STOCK = 5    # predict the next 5 sessions for stocks
W_ML = 0.4          # max ML weight (only used if the model proves an edge); rules get the rest
BUY_AT = 25

# ------------------------------------------------------------------ DATE / SESSION
def session_info(now=None):
    now = now or datetime.now(MYT)
    m = now.hour * 60 + now.minute
    trading_day = now.weekday() < 5 and now.strftime("%Y-%m-%d") not in HOLIDAYS
    intraday = trading_day and 540 <= m < 1020
    d = now.date()
    if not trading_day or m >= 1020:
        d += timedelta(days=1)
        while d.weekday() >= 5 or d.isoformat() in HOLIDAYS:
            d += timedelta(days=1)
    if not trading_day: phase = "Market closed (weekend/holiday)"
    elif m < 540: phase = "Pre-open"
    elif m < 750: phase = "Morning session"
    elif m < 870: phase = "Lunch break"
    elif m < 1020: phase = "Afternoon session"
    else: phase = "Market closed"
    return {"now": now, "intraday": intraday, "forDate": d.isoformat(), "phase": phase}

# ------------------------------------------------------------------ DATA
def fetch(tickers):
    import yfinance as yf
    raw = yf.download(tickers, period="5y", interval="1d", group_by="ticker",
                      auto_adjust=True, progress=False, threads=True)
    out = {}
    for t in tickers:
        try:
            df = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
            df = df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
            if len(df) >= 260: out[t] = df
            else: print(f"  skip {t}: only {len(df)} bars", file=sys.stderr)
        except Exception as e:
            print(f"  skip {t}: {e}", file=sys.stderr)
    return out

def demo_data(tickers, seed=7):
    """Practice data (random walk with regimes) to test the pipeline offline. NOT real prices."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=1250)
    out = {}
    for i, t in enumerate(tickers):
        start = 1600 if t == INDEX["yahoo"] else float(rng.choice([0.3, 0.8, 4, 9, 20]))
        drift = np.repeat(rng.normal(0.0002, 0.001, 25), 50)[:len(idx)]
        r = drift + rng.normal(0, 0.012 if start > 1 else 0.025, len(idx))
        c = start * np.exp(np.cumsum(r))
        o = c * (1 + rng.normal(0, 0.003, len(idx)))
        h = np.maximum(o, c) * (1 + abs(rng.normal(0, 0.006, len(idx))))
        l = np.minimum(o, c) * (1 - abs(rng.normal(0, 0.006, len(idx))))
        v = rng.lognormal(14, 0.5, len(idx))
        out[t] = pd.DataFrame({"Open": o, "High": h, "Low": l, "Close": c, "Volume": v}, index=idx)
    return out

# ------------------------------------------------------------------ INDICATORS
def ema(s, n): return s.ewm(span=n, adjust=False).mean()

def indicators(df):
    d = df.copy()
    c, h, l, v = d.Close, d.High, d.Low, d.Volume
    d["ema20"], d["ema50"], d["ema200"] = ema(c, 20), ema(c, 50), ema(c, 200)
    delta = c.diff()
    up, dn = delta.clip(lower=0).ewm(alpha=1/14, adjust=False).mean(), (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
    d["rsi"] = 100 - 100 / (1 + up / dn.replace(0, np.nan))
    macd = ema(c, 12) - ema(c, 26); d["macd_hist"] = macd - ema(macd, 9)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    d["atr"] = tr.ewm(alpha=1/14, adjust=False).mean()
    pdm = (h.diff()).where((h.diff() > -l.diff()) & (h.diff() > 0), 0.0)
    mdm = (-l.diff()).where((-l.diff() > h.diff()) & (-l.diff() > 0), 0.0)
    pdi = 100 * pdm.ewm(alpha=1/14, adjust=False).mean() / d.atr
    mdi = 100 * mdm.ewm(alpha=1/14, adjust=False).mean() / d.atr
    d["adx"] = (100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)).ewm(alpha=1/14, adjust=False).mean()
    d["di_diff"] = pdi - mdi
    ll, hh = l.rolling(14).min(), h.rolling(14).max()
    d["stoch"] = 100 * (c - ll) / (hh - ll).replace(0, np.nan)
    mid, sd = c.rolling(20).mean(), c.rolling(20).std()
    d["bb_pct"] = (c - (mid - 2 * sd)) / (4 * sd).replace(0, np.nan)
    d["vol_ratio"] = v / v.rolling(20).mean()
    obv = (np.sign(c.diff()).fillna(0) * v).cumsum()
    d["obv_slope"] = (obv - obv.shift(10)) / (v.rolling(20).mean() * 10)
    d["ret1"], d["ret5"], d["ret20"] = c.pct_change(), c.pct_change(5), c.pct_change(20)
    # scale-free features for the ML model
    d["f_ema20"] = c / d.ema20 - 1; d["f_ema50"] = c / d.ema50 - 1; d["f_ema200"] = c / d.ema200 - 1
    d["f_macd"] = d.macd_hist / d.atr; d["f_atr"] = d.atr / c
    return d

FEATURES = ["f_ema20", "f_ema50", "f_ema200", "rsi", "f_macd", "adx", "di_diff", "stoch",
            "bb_pct", "vol_ratio", "obv_slope", "ret1", "ret5", "ret20", "f_atr"]

# ------------------------------------------------------------------ RULES SCORECARD
def rule_score(r, prev):
    """Each check returns (weight, vote in -1..+1, plain-English reason)."""
    checks = []
    def add(w, vote, text): checks.append((w, float(np.clip(vote, -1, 1)), text))
    c = r.Close
    add(2, 1 if c > r.ema50 else -1, f"Price is {'above' if c > r.ema50 else 'below'} the 50-day EMA ({r.ema50:,.2f})")
    add(1.5, 1 if r.ema20 > r.ema50 else -1, f"Short-term trend is {'up' if r.ema20 > r.ema50 else 'down'} (20-day EMA {'over' if r.ema20 > r.ema50 else 'under'} 50-day)")
    add(1.5, 1 if c > r.ema200 else -1, f"Long-term trend is {'bullish' if c > r.ema200 else 'bearish'} (price vs 200-day EMA {r.ema200:,.2f})")
    rising = r.macd_hist > prev.macd_hist
    add(1.5, (1 if r.macd_hist > 0 else -1) * (1 if rising == (r.macd_hist > 0) else 0.5),
        f"MACD momentum is {'positive' if r.macd_hist > 0 else 'negative'} and {'rising' if rising else 'fading'}")
    if r.rsi > 75: add(1, -0.5, f"RSI {r.rsi:.0f}: overbought, pullback risk")
    elif r.rsi < 25: add(1, 0.5, f"RSI {r.rsi:.0f}: oversold, rebound chance")
    else: add(1, (r.rsi - 50) / 15, f"RSI {r.rsi:.0f}: {'positive' if r.rsi > 55 else 'negative' if r.rsi < 45 else 'neutral'} momentum")
    trend_vote = 1 if r.di_diff > 0 else -1
    add(1 if r.adx > 20 else 0.4, trend_vote, f"ADX {r.adx:.0f}: {'strong' if r.adx > 25 else 'moderate' if r.adx > 20 else 'weak'} {'buying' if trend_vote > 0 else 'selling'} pressure")
    add(0.75, (r.stoch - 50) / 40 if 15 < r.stoch < 85 else (-0.5 if r.stoch >= 85 else 0.5), f"Stochastic {r.stoch:.0f}")
    if r.vol_ratio > 1.3: add(1, 1 if r.ret1 > 0 else -1, f"Volume {r.vol_ratio:.1f}× average {'confirms buying' if r.ret1 > 0 else 'confirms selling'}")
    add(0.75, np.tanh(r.obv_slope * 3), f"Money flow (OBV) is {'rising' if r.obv_slope > 0 else 'falling'}")
    if r.bb_pct > 1: add(0.5, -0.5, "Price stretched above the upper Bollinger Band")
    elif r.bb_pct < 0: add(0.5, 0.5, "Price stretched below the lower Bollinger Band")
    tw = sum(w for w, _, _ in checks)
    score = 100 * sum(w * v for w, v, _ in checks) / tw
    reasons = [t for w, v, t in sorted(checks, key=lambda x: -abs(x[0] * x[1]))]
    return float(score), reasons

# ------------------------------------------------------------------ ML MODEL
def ml_probability(d, horizon):
    """Probability price is higher after `horizon` sessions + walk-forward accuracy."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.preprocessing import StandardScaler
    from sklearn.pipeline import make_pipeline
    X = d[FEATURES].replace([np.inf, -np.inf], np.nan)
    y = (d.Close.shift(-horizon) > d.Close).astype(float)
    y[d.Close.shift(-horizon).isna()] = np.nan
    ok = X.notna().all(axis=1)
    Xt, yt = X[ok & y.notna()], y[ok & y.notna()]
    if len(Xt) < 300: return 0.5, None
    def models():
        return [make_pipeline(StandardScaler(), LogisticRegression(C=0.3, max_iter=500)),
                HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=150, l2_regularization=1.0)]
    # walk-forward test: 4 folds over the last ~2 years, each trained only on earlier data
    hits, base, n = 0, 0, 0
    folds = np.linspace(len(Xt) - 500, len(Xt), 5).astype(int)
    for a, b in zip(folds[:-1], folds[1:]):
        tr_end = a - horizon                     # gap so no future leaks into training
        ps = np.mean([m.fit(Xt.iloc[:tr_end], yt.iloc[:tr_end]).predict_proba(Xt.iloc[a:b])[:, 1] for m in models()], axis=0)
        hits += int(((ps > 0.5) == (yt.iloc[a:b] > 0.5)).sum()); n += b - a
        base += int(max(yt.iloc[a:b].mean(), 1 - yt.iloc[a:b].mean()) * (b - a))
    p = float(np.mean([m.fit(Xt, yt).predict_proba(X[ok].iloc[[-1]])[:, 1][0] for m in models()]))
    return p, {"accuracy": round(100 * hits / n, 1), "baseline": round(100 * base / n, 1), "tested": n}

# ------------------------------------------------------------------ LEVELS
def levels(d):
    last = d.iloc[-2] if len(d) > 1 else d.iloc[-1]   # pivots from the last completed bar
    p = (last.High + last.Low + last.Close) / 3
    r1, s1 = 2 * p - last.Low, 2 * p - last.High
    r2, s2 = p + (last.High - last.Low), p - (last.High - last.Low)
    c = d.Close.iloc[-1]
    swings_hi = sorted([x for x in d.High.iloc[-60:].nlargest(8) if x > c])
    swings_lo = sorted([x for x in d.Low.iloc[-60:].nsmallest(8) if x < c], reverse=True)
    atr = d.atr.iloc[-1]
    def spaced(xs, gap):
        out = []
        for x in xs:
            if all(abs(x - o) >= gap for o in out): out.append(round(float(x), 4))
        return out
    res = spaced(sorted(x for x in [r1, r2] + swings_hi if c + 0.15 * atr < x < c + 3 * atr), 0.4 * atr)[:2]
    sup = spaced(sorted((x for x in [s1, s2] + swings_lo if c - 3 * atr < x < c - 0.15 * atr), reverse=True), 0.4 * atr)[:2]
    while len(res) < 2: res.append(round(float((res[-1] if res else c) + atr), 4))
    while len(sup) < 2: sup.append(round(float((sup[-1] if sup else c) - atr), 4))
    return sup, res

# ------------------------------------------------------------------ ANALYSE ONE SYMBOL
def analyse(df, horizon):
    d = indicators(df).dropna(subset=["ema200", "rsi", "adx", "atr"])
    r, prev = d.iloc[-1], d.iloc[-2]
    rs, reasons = rule_score(r, prev)
    p, acc = ml_probability(d, horizon)
    ml_score = (p - 0.5) * 200
    # the model only gets a vote if it beat the "always guess the usual direction" baseline in walk-forward tests
    edge = 0.0 if not acc else float(np.clip((acc["accuracy"] - acc["baseline"]) / 4, 0, 1))
    w_ml = W_ML * edge
    final = (1 - w_ml) * rs + w_ml * ml_score
    prob_up = w_ml * p + (1 - w_ml) * (0.5 + rs / 250)
    if acc: acc["mlWeight"] = round(w_ml, 2)
    return d, {"close": float(r.Close), "prevClose": float(prev.Close), "atr": float(r.atr), "rsi": float(r.rsi),
               "rule": rs, "ml": p, "final": float(np.clip(final, -100, 100)), "probUp": float(np.clip(prob_up, 0.02, 0.98)),
               "reasons": reasons, "acc": acc}

def r2(x, nd=2): return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), nd)

def market_block(df, S):
    d, a = analyse(df, HORIZON_INDEX)
    sig = "BULLISH" if a["final"] >= BUY_AT else "BEARISH" if a["final"] <= -BUY_AT else "NEUTRAL"
    c, atr = a["close"], a["atr"]
    move = (a["probUp"] - 0.5) * 2 * 0.6 * atr             # expected drift for the session
    base = c if not S["intraday"] else a["prevClose"]
    sup, res = levels(d)
    conf = int(round(min(95, abs(a["final"]) * 0.7 + (abs(a["probUp"] - 0.5) * 100))))
    chg = c - a["prevClose"]
    word = {"BULLISH": "positive", "BEARISH": "negative", "NEUTRAL": "mixed"}[sig]
    acc = a["acc"] or {}
    return {
        "sessionDate": S["forDate"],
        "asOf": d.index[-1].strftime("%d %b %Y") + (" (live, ~15 min delayed)" if S["intraday"] else " close"),
        "klci": {"level": r2(c), "change": r2(chg), "changePct": r2(100 * chg / a["prevClose"])},
        "signal": sig, "score": int(round(a["final"])), "confidence": conf,
        "probabilityUp": int(round(100 * a["probUp"])),
        "predictedRange": {"low": r2(base + move - 0.8 * atr), "high": r2(base + move + 0.8 * atr)},
        "predictedClose": r2(base + move),
        "summary": (f"The My Bursa Watch signal engine reads the FBM KLCI as {sig.lower()} for the session on {S['forDate']}. "
                    f"The technical scorecard is {a['rule']:+.0f}/100 and the machine-learning model gives a "
                    f"{100*a['ml']:.0f}% chance of a higher close"
                    + (" (model weight reduced because it has not beaten the baseline recently). " if not (a['acc'] or {}).get('mlWeight') else ". ")
                    + f"Overall momentum is {word}, "
                    f"with the index at {c:,.2f} and typical daily movement of about {atr:,.1f} points."),
        "drivers": a["reasons"][:5],
        "support": [r2(x) for x in sup], "resistance": [r2(x) for x in res],
        "outlook": (f"Expect trading between {base+move-0.8*atr:,.0f} and {base+move+0.8*atr:,.0f}. "
                    f"A break above {res[0]:,.0f} would strengthen the bullish case; a fall below {sup[0]:,.0f} would turn the view more cautious."),
        "risk": ("RSI is in an extreme zone, so a sharp reversal is possible." if a["rsi"] > 72 or a["rsi"] < 28 else
                 "Signals are weaker when the model and the scorecard disagree; watch foreign fund flows and overnight US markets."),
        "engine": "MBW Signal Engine v1 (technical scorecard + ML)",
        "ind": {"rsi": r2(d.rsi.iloc[-1], 1), "adx": r2(d.adx.iloc[-1], 1), "macd": "Positive" if d.macd_hist.iloc[-1] > 0 else "Negative",
                "trend50": "Above" if c > d.ema50.iloc[-1] else "Below", "trend200": "Above" if c > d.ema200.iloc[-1] else "Below",
                "stoch": r2(d.stoch.iloc[-1], 1), "rule": int(round(a["rule"])), "ml": int(round(100 * a["ml"]))},
        "history": [[ix.strftime("%Y-%m-%d"), r2(x.Open), r2(x.High), r2(x.Low), r2(x.Close), int(x.Volume or 0)] for ix, x in d.iloc[-130:].iterrows()],
        "model": {"walkForwardAccuracy": acc.get("accuracy"), "baseline": acc.get("baseline"), "testedSessions": acc.get("tested"), "mlWeight": acc.get("mlWeight", 0)},
        "sources": [{"title": "Yahoo Finance — FBM KLCI (^KLSE) price history", "url": "https://finance.yahoo.com/quote/%5EKLSE/"}],
    }

def stock_block(code_y, code, name, sector, shariah, df):
    d, a = analyse(df, HORIZON_STOCK)
    sig = "BUY" if a["final"] >= BUY_AT else "SELL" if a["final"] <= -BUY_AT else "HOLD"
    c, atr = a["close"], a["atr"]
    nd = 3 if c < 5 else 2
    if sig == "SELL":
        entry, stop, target = c, c + 1.5 * atr, c - 2.5 * atr
    else:
        entry, stop, target = c, c - 1.5 * atr, c + 2.5 * atr
    acc = a["acc"] or {}
    r, pv = d.iloc[-1], d.iloc[-2]
    hist = [[ix.strftime("%Y-%m-%d"), r2(x.Open, 4), r2(x.High, 4), r2(x.Low, 4), r2(x.Close, 4), int(x.Volume or 0)]
            for ix, x in d.iloc[-130:].iterrows()]
    reason = (f"{a['reasons'][0]}; {a['reasons'][1][0].lower() + a['reasons'][1][1:]}. Engine score {a['final']:+.0f}/100, "
              f"{100*a['probUp']:.0f}% chance of trading higher over 5 sessions"
              + (f" (model hit rate {acc['accuracy']}% in walk-forward tests)." if acc else "."))
    return {"code": code, "name": name, "sector": sector, "shariah": shariah, "price": r2(c, nd),
            "signal": sig, "score": int(round(a["final"])), "probabilityUp": int(round(100 * a["probUp"])),
            "entry": r2(entry, nd), "target": r2(target, nd), "stopLoss": r2(stop, nd), "reason": reason,
            "model": {"walkForwardAccuracy": acc.get("accuracy"), "baseline": acc.get("baseline")},
            "changePct": r2(100 * (c - a["prevClose"]) / a["prevClose"]),
            "ind": {"rsi": r2(r.rsi, 1), "adx": r2(r.adx, 1), "macd": "Positive" if r.macd_hist > 0 else "Negative",
                    "trend50": "Above" if c > r.ema50 else "Below", "trend200": "Above" if c > r.ema200 else "Below",
                    "volRatio": r2(r.vol_ratio, 2)},
            "history": hist}

# ------------------------------------------------------------------ MAIN
def run(demo=False, out_path=None):
    S = session_info()
    tickers = [INDEX["yahoo"]] + [u[0] for u in UNIVERSE]
    t0 = time.time()
    data = demo_data(tickers) if demo else fetch(tickers)
    if INDEX["yahoo"] not in data:
        sys.exit("No KLCI data: check the internet connection to Yahoo Finance.")
    market = market_block(data[INDEX["yahoo"]], S)
    stocks = []
    for y, code, name, sector, sh in UNIVERSE:
        if y in data:
            try: stocks.append(stock_block(y, code, name, sector, sh, data[y]))
            except Exception as e: print(f"  skip {code}: {e}", file=sys.stderr)
    rank = lambda xs: sorted(xs, key=lambda s: -s["score"])[:3]
    penny = [s for s in stocks if s["price"] is not None and s["price"] < PENNY_MAX]
    rest = [s for s in stocks if s not in penny]
    picks = {"shariah": rank([s for s in rest if s["shariah"]]),
             "nonShariah": rank([s for s in rest if not s["shariah"]]),
             "penny": rank(penny),
             "sources": market["sources"]}
    # sectors to watch = strongest average engine score
    sec = pd.DataFrame(stocks).groupby("sector")["score"].mean().sort_values(ascending=False) if stocks else pd.Series(dtype=float)
    market["sectorsToWatch"] = list(sec.index[:4])
    out = {"source": "algo", "demo": demo, "date": S["now"].strftime("%Y-%m-%d"), "forDate": S["forDate"],
           "intraday": S["intraday"], "phase": S["phase"], "generatedAt": int(time.time() * 1000),
           "market": market, "picks": picks, "universe": len(stocks)}
    path = out_path or ("signals_demo.json" if demo else "signals.json")
    with open(path, "w") as f: json.dump(out, f, separators=(",", ":"), default=lambda o: o.item() if hasattr(o, "item") else str(o))
    print(f"{path}: KLCI {market['signal']} ({market['score']:+d}), P(up) {market['probabilityUp']}%, "
          f"model {market['model']['walkForwardAccuracy']}% vs baseline {market['model']['baseline']}%, "
          f"{len(stocks)} stocks in {time.time()-t0:.0f}s")
    return out

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true", help="use generated practice data (no internet)")
    ap.add_argument("--out", help="output path")
    a = ap.parse_args()
    run(a.demo, a.out)
