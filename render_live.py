#!/usr/bin/env python3
"""Live conditions board for a Kindle (600 x 800): measured wind, waves, tide right now.

Sources (all free, no key):
  NOAA NOS 8531680 Sandy Hook  - wind (6-min), water level, tide predictions, air temp
  USGS weather stations        - Keansburg, Perth Amboy, Belmar, Barnegat (Waretown)
  NDBC buoys 44065 / 44091     - waves, water temp, offshore wind
  Surf forecast summary        - Belmar model wind, Belmar breaking height, sunrise/sunset (no extra Open-Meteo calls)

Usage:  python render_live.py          (live)   ->  site/live.png
        python render_live.py --mock   (sample numbers, to preview the layout)
"""
import json, math, os, sys, urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from PIL import Image, ImageDraw, ImageFont

TZ = ZoneInfo("America/New_York")
W, H = 600, 800
BLACK, DARK, LIGHT, WHITE = 0, 90, 175, 255
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "site", "live.png")
KT_TO_MPH, MS_TO_MPH, M_TO_FT = 1.15078, 2.23694, 3.28084
NOS = "8531680"
USGS = {"keansburg": "402657074085101", "perth": "403014074154401",
        "belmar": "401108074013401", "barnegat": "394728074105501"}
BELMAR = (40.179, -74.014)

# ---------------------------------------------------------------- helpers
def font(size, bold=False):
    names = (["DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "Arial Bold.ttf"] if bold
             else ["DejaVuSans.ttf", "LiberationSans-Regular.ttf", "Arial.ttf"])
    for n in names:
        for d in ["/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/truetype/liberation", "/Library/Fonts", "C:/Windows/Fonts", ""]:
            try: return ImageFont.truetype(os.path.join(d, n) if d else n, size)
            except OSError: pass
    return ImageFont.load_default()

def get(url, tries=3):
    import time, urllib.error
    last = None
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "kindle-live-board"})
            with urllib.request.urlopen(req, timeout=45) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:
            last = e
            busy = isinstance(e, urllib.error.HTTPError) and e.code == 429
            wait = (20 if busy else 4) * (k + 1)
            print(f"  retry {k + 1} in {wait}s {url[:60]}...: {e}"); time.sleep(wait)
    raise last

def safe(fn, label):
    try: return fn()
    except Exception as e:
        print(f"{label} unavailable: {e}"); return None

def fit_text(d, text, f, maxw):
    if d.textlength(text, font=f) <= maxw: return text
    while text and d.textlength(text + "…", font=f) > maxw: text = text[:-1]
    return text.rstrip() + "…"

def ang_diff(a, b):
    x = abs(a - b) % 360
    return 360 - x if x > 180 else x

DIRS = ["N","NNE","NE","ENE","E","ESE","SE","SSE","S","SSW","SW","WSW","W","WNW","NW","NNW"]
def compass(d): return "–" if d is None else DIRS[int(round((d % 360) / 22.5)) % 16]

def ago(t, now):
    if t is None: return "no data"
    m = int((now - t).total_seconds() // 60)
    if m < 1: return "just now"
    if m < 60: return f"{m} min ago"
    return f"{m // 60}h {m % 60:02d}m ago"

def hm(t): return t.strftime("%I:%M %p").lstrip("0")

# ---------------------------------------------------------------- fetchers
TIDES = {"bay": ("8531592", "Keansburg"), "ocean": ("8532337", "Belmar")}

def nos(product, extra, station=NOS):
    j = json.loads(get("https://api.tidesandcurrents.noaa.gov/api/prod/datagetter?"
                       f"product={product}&station={station}&units=english&time_zone=lst_ldt&format=json"
                       f"&application=kindle_live_board&{extra}"))
    if "error" in j: raise RuntimeError(j["error"].get("message", "error"))
    return j

def nos_local(s): return datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=TZ)

def _wind_rows(rows):
    out = []
    for r in rows:
        try: out.append((nos_local(r["t"]), float(r["s"]) * KT_TO_MPH, float(r["d"]), float(r["g"]) * KT_TO_MPH))
        except (ValueError, KeyError, TypeError): pass
    return out

def fetch_sandy_hook_wind(now):
    # current reading
    t, s, d, g = _wind_rows(nos("wind", "date=latest")["data"])[-1]
    out = {"t": t, "mph": s, "dir": d, "gust": g, "hist": []}
    # last 7 hours for the trend graph (separate request so the row still works if this fails)
    try:
        b = (now - timedelta(hours=7)).strftime("%Y%m%d %H:%M").replace(" ", "%20")
        e = now.strftime("%Y%m%d %H:%M").replace(" ", "%20")
        hist = _wind_rows(nos("wind", f"begin_date={b}&end_date={e}")["data"])
        out["hist"] = [(h[0], h[1]) for h in hist]
        print(f"Sandy Hook history: {len(hist)} readings")
    except Exception as ex:
        print("Sandy Hook history unavailable:", ex)
    return out

def fetch_water_level():
    rows = nos("water_level", "date=recent&datum=MLLW")["data"]
    vals = [(nos_local(r["t"]), float(r["v"])) for r in rows if r.get("v") not in (None, "")]
    t, v = vals[-1]
    before = [x for x in vals if x[0] <= t - timedelta(minutes=60)]
    trend = None if not before else v - before[-1][1]
    return {"t": t, "ft": v, "trend": trend}

def fetch_tide(station, now):
    """High/low predictions -> next two extremes, a smooth curve for today, and the predicted level now."""
    start = (now - timedelta(days=1)).strftime("%Y%m%d")
    hilo = nos("predictions", f"begin_date={start}&range=72&datum=MLLW&interval=hilo", station)["predictions"]
    ext = [(nos_local(p["t"]), p["type"], float(p["v"])) for p in hilo]
    def level(t):
        for (t0, _, v0), (t1, _, v1) in zip(ext[:-1], ext[1:]):
            if t0 <= t <= t1:
                f = (t - t0).total_seconds() / (t1 - t0).total_seconds()
                return v0 + (v1 - v0) * (1 - math.cos(math.pi * f)) / 2      # standard cosine tide curve
        return None
    day0 = now.replace(hour=0, minute=0)
    curve = [(day0 + timedelta(minutes=20 * i), level(day0 + timedelta(minutes=20 * i))) for i in range(73)]
    nxt = [e for e in ext if e[0] > now][:2]
    return {"next": nxt, "curve": [c for c in curve if c[1] is not None], "now_ft": level(now),
            "rising": bool(nxt) and nxt[0][1] == "H"}

def fetch_air():
    r = nos("air_temperature", "date=latest")["data"][-1]
    return {"t": nos_local(r["t"]), "f": float(r["v"])}

def fetch_usgs():
    j = json.loads(get("https://waterservices.usgs.gov/nwis/iv/?format=json&siteStatus=all"
                       f"&sites={','.join(USGS.values())}&parameterCd=00035,00036,61728"))
    by = {}
    for ts in j["value"]["timeSeries"]:
        site = ts["sourceInfo"]["siteCode"][0]["value"]
        code = ts["variable"]["variableCode"][0]["value"]
        vals = [v for v in ts["values"][0]["value"] if v["value"] not in ("", None) and float(v["value"]) > -9999]
        if not vals: continue
        v = vals[-1]
        t = datetime.fromisoformat(v["dateTime"]).astimezone(TZ)
        by.setdefault(site, {})[code] = (t, float(v["value"]))
    out = {}
    for name, sid in USGS.items():
        x = by.get(sid, {})
        if "00035" in x:
            out[name] = {"t": x["00035"][0], "mph": x["00035"][1],
                         "dir": x.get("00036", (None, None))[1], "gust": x.get("61728", (None, None))[1]}
    return out

def fetch_buoy(bid):
    lines = get(f"https://www.ndbc.noaa.gov/data/realtime2/{bid}.txt").splitlines()
    hdr = lines[0].lstrip("#").split()
    rows = [dict(zip(hdr, l.split())) for l in lines[2:8] if l.strip()]
    def first(col):
        for r in rows:
            if r.get(col, "MM") != "MM":
                t = datetime(int(r["YY"]), int(r["MM"]), int(r["DD"]), int(r["hh"]), int(r["mm"]), tzinfo=timezone.utc).astimezone(TZ)
                return t, float(r[col])
        return None, None
    out = {}
    t, v = first("WVHT")
    if v is not None:
        out.update(t_wave=t, wave_ft=v * M_TO_FT, period=first("DPD")[1], wave_dir=first("MWD")[1])
    t, v = first("WSPD")
    if v is not None:
        out.update(t_wind=t, mph=v * MS_TO_MPH, dir=first("WDIR")[1], gust=(first("GST")[1] or 0) * MS_TO_MPH)
    t, v = first("WTMP")
    if v is not None: out.update(water_f=v * 9 / 5 + 32)
    return out

def fetch_belmar_model(now):
    """Belmar model wind, breaking height and sunset, read from the surf forecast's summary
    (no extra Open-Meteo request, so busy-server errors can't blank these out)."""
    with open(os.path.join(HERE, "site", "summary.json")) as f:
        sm = json.load(f)
    hourly = sm.get("belmar_hourly") or {}
    key = now.strftime("%Y-%m-%dT%H:00")
    if key not in hourly:
        raise RuntimeError(f"no surf-forecast hour for {key} (forecast too old?)")
    bh, mph, d, g = hourly[key]
    def at(table, day):
        v = (sm.get(table) or {}).get(day.strftime("%Y-%m-%d"))
        return datetime.fromisoformat(v).replace(tzinfo=TZ) if v else None
    tomorrow = now + timedelta(days=1)
    return {"mph": mph, "dir": d, "gust": g, "breaking_ft": bh,
            "sunset": at("sunsets", now), "sunrise": at("sunrises", now), "sunrise_tomorrow": at("sunrises", tomorrow)}

def fetch_call():
    with open(os.path.join(HERE, "site", "summary.json")) as f: return json.load(f)

def fetch_all(now):
    return {"sh_wind": safe(lambda: fetch_sandy_hook_wind(now), "Sandy Hook wind"),
            "level": safe(fetch_water_level, "water level"),
            "tide_bay": safe(lambda: fetch_tide(TIDES["bay"][0], now), "Keansburg tide"),
            "tide_ocean": safe(lambda: fetch_tide(TIDES["ocean"][0], now), "Belmar tide"),
            "air": safe(fetch_air, "air temp"),
            "usgs": safe(fetch_usgs, "USGS") or {},
            "b44065": safe(lambda: fetch_buoy("44065"), "buoy 44065") or {},
            "b44091": safe(lambda: fetch_buoy("44091"), "buoy 44091") or {},
            "model": safe(lambda: fetch_belmar_model(now), "Belmar model (from surf forecast)"),
            "call": safe(fetch_call, "surf call")}

def mock(now):
    def m(x): return now - timedelta(minutes=x)
    hist = [(now - timedelta(minutes=6 * (60 - i)), 7 + 0.15 * i + 2 * math.sin(i / 9)) for i in range(61)]
    curve = [(now.replace(hour=0, minute=0) + timedelta(minutes=30 * i), 2.3 + 2.2 * math.sin(2 * math.pi * (i / 2 - 1.35) / 12.42)) for i in range(49)]
    return {"sh_wind": {"t": m(6), "mph": 14.3, "dir": 315, "gust": 19.1, "hist": hist},
            "level": {"t": m(6), "ft": 2.8, "trend": 0.4},
            "tide_bay": {"next": [(now.replace(hour=17, minute=48), "H", 4.1), (now.replace(hour=23, minute=51), "L", 0.2)], "curve": curve, "now_ft": 3.1, "rising": True},
            "tide_ocean": {"next": [(now.replace(hour=17, minute=19), "H", 4.0), (now.replace(hour=23, minute=12), "L", 0.2)],
                           "curve": [(t + timedelta(minutes=-30), v) for t, v in curve], "now_ft": 3.4, "rising": True},
            "air": {"t": m(6), "f": 44.1},
            "usgs": {"keansburg": {"t": m(10), "mph": 12.2, "dir": 300, "gust": 17.4},
                     "perth": {"t": m(10), "mph": 11.2, "dir": 290, "gust": 20.3},
                     "belmar": {"t": m(4), "mph": 12.0, "dir": 292, "gust": 18.1},
                     "barnegat": {"t": m(15), "mph": 9.1, "dir": 280, "gust": 14.0}},
            "b44065": {"t_wave": m(38), "wave_ft": 3.9, "period": 8, "wave_dir": 110, "t_wind": m(38), "mph": 18.0, "dir": 320, "gust": 23.0, "water_f": 48.2},
            "b44091": {"t_wave": m(48), "wave_ft": 3.2, "period": 9, "wave_dir": 135, "water_f": 50.1},
            "model": {"mph": 15.2, "dir": 295, "gust": 21.0, "breaking_ft": 2.4, "sunset": now.replace(hour=16, minute=31),
                      "sunrise": now.replace(hour=7, minute=5), "sunrise_tomorrow": (now + timedelta(days=1)).replace(hour=7, minute=6)},
            "call": {"call": "Wing Sandy Hook Bay", "call_detail": "15–19 mph NW · 1–4p", "call_day": "today"}}

# ---------------------------------------------------------------- drawing
def arrow(d, cx, cy, frm, size=9, fill=BLACK):
    to = math.radians((frm + 180) % 360)
    pt = lambda r, a: (cx + r * math.sin(a), cy - r * math.cos(a))
    d.polygon([pt(size, to), pt(size * 0.8, to + 2.5), pt(size * 0.3, to + math.pi), pt(size * 0.8, to - 2.5)], fill=fill)

def render(D, now):
    img = Image.new("L", (W, H), WHITE); d = ImageDraw.Draw(img); P = 18

    d.rectangle([0, 0, W, 58], fill=BLACK)
    d.text((P, 9), "Live Conditions", font=font(29, True), fill=WHITE)
    d.text((W - P, 9), hm(now), font=font(20, True), fill=WHITE, anchor="ra")
    d.text((W - P, 35), now.strftime("%a %b ") + str(now.day), font=font(13), fill=LIGHT, anchor="ra")

    # ---- wind rows
    y = 66
    d.text((P, y), "WIND · RIGHT NOW", font=font(12, True), fill=DARK)
    d.text((W - P, y), "mph", font=font(11), fill=DARK, anchor="ra"); y += 18
    u, b65, model = D["usgs"], D["b44065"], D["model"]
    rows = [("Sandy Hook", "NOAA station", D["sh_wind"]),
            ("Keansburg", "USGS", u.get("keansburg")),
            ("Perth Amboy", "USGS · west bay", u.get("perth")),
            ("Belmar", "USGS · 1 km inland", u.get("belmar")),
            ("Barnegat", "USGS Waretown", u.get("barnegat")),
            ("NY Harbor buoy", "15 mi offshore", {"t": b65.get("t_wind"), "mph": b65.get("mph"), "dir": b65.get("dir"), "gust": b65.get("gust")} if b65.get("mph") is not None else None)]
    for name, src, r in rows:
        stale = r is None or r.get("t") is None or (now - r["t"]) > timedelta(hours=2)
        if name == "Belmar" and stale and model:       # fall back to the model, clearly labeled
            r = {"t": None, "mph": model["mph"], "dir": model["dir"], "gust": model["gust"]}; src = "model · gauge dark"
        d.text((P, y), name, font=font(17, True), fill=BLACK)
        d.text((P, y + 20), src, font=font(10), fill=DARK)
        if r and r.get("mph") is not None:
            col = DARK if (stale and name != "Belmar") or r.get("t") is None else BLACK
            if r.get("dir") is not None: arrow(d, P + 200, y + 12, r["dir"])
            d.text((P + 215, y - 3), str(round(r["mph"])), font=font(27, True), fill=col)
            sub = f"{compass(r.get('dir'))}" + (f"  g{round(r['gust'])}" if r.get("gust") is not None else "")
            ref = D["sh_wind"]
            if (name == "Keansburg" and r.get("dir") is not None and ref and ref.get("dir") is not None
                    and ang_diff(r["dir"], ref["dir"]) > 100):
                sub = f"{compass(r.get('dir'))} dir?" + (f" g{round(r['gust'])}" if r.get("gust") is not None else "")
            d.text((P + 258, y + 4), sub, font=font(15), fill=col)
            right = ago(r.get("t"), now) if r.get("t") else "model"
            if name == "Belmar" and model and r.get("t"):
                d.text((W - P, y - 1), f"model {round(model['mph'])}", font=font(12), fill=LIGHT, anchor="ra")
                d.text((W - P, y + 15), right, font=font(11), fill=DARK, anchor="ra")
            else:
                d.text((W - P, y + 5), right, font=font(11), fill=DARK if not stale else LIGHT, anchor="ra")
        else:
            d.text((P + 215, y + 2), "no data", font=font(15), fill=LIGHT)
        y += 39
        d.line([P, y - 6, W - P, y - 6], fill=LIGHT)

    # ---- Sandy Hook 6-hour trend
    y += 2
    d.text((P, y), "SANDY HOOK WIND · LAST 6 HOURS", font=font(11, True), fill=DARK)
    hist = [h for h in (D["sh_wind"] or {}).get("hist", []) if h[0] >= now - timedelta(hours=6)]
    print(f"wind graph: {len(hist)} readings in the last 6 hours")
    if len(hist) > 5:
        recent = [v for t, v in hist if t >= now - timedelta(minutes=30)]
        older = [v for t, v in hist if now - timedelta(hours=2) <= t <= now - timedelta(minutes=90)]
        delta = (sum(recent) / len(recent) - sum(older) / len(older)) if recent and older else 0
        lab = "building ↑" if delta > 2 else "dropping ↓" if delta < -2 else "steady"
        d.text((W - P, y), lab, font=font(12, True), fill=BLACK, anchor="ra")
        x0, x1, y0, y1 = P + 22, W - P, y + 17, y + 72
        top = max(20, max(v for _, v in hist) * 1.15)
        for v in range(10, int(top) + 1, 10):
            gy = y1 - v / top * (y1 - y0)
            d.line([x0, gy, x1, gy], fill=LIGHT); d.text((x0 - 4, gy), str(v), font=font(10), fill=DARK, anchor="rm")
        t0 = now - timedelta(hours=6)
        pts = [(x0 + (x1 - x0) * (t - t0).total_seconds() / 21600, y1 - v / top * (y1 - y0)) for t, v in hist]
        d.line(pts, fill=BLACK, width=3); d.line([x0, y1, x1, y1], fill=BLACK, width=2)
        for frac, txt in ((0, hm(t0)), (0.5, hm(t0 + timedelta(hours=3))), (1, "now")):
            d.text((x0 + (x1 - x0) * frac, y1 + 3), txt, font=font(9), fill=DARK, anchor="ma")
        y = y1 + 18
    else:
        d.text((P, y + 20), "no recent readings", font=font(13), fill=LIGHT); y += 44
    d.line([P, y, W - P, y], fill=BLACK, width=3); y += 8

    # ---- waves
    d.text((P, y), "WAVES · RIGHT NOW", font=font(12, True), fill=DARK); y += 19
    b91 = D["b44091"]
    waves = []
    for name, b in (("NY Harbor buoy", b65), ("Barnegat buoy", b91)):
        if b.get("wave_ft") is not None:
            waves.append((name, f"{b['wave_ft']:.1f} ft @ {round(b['period'])}s {compass(b.get('wave_dir'))}" if b.get("period") else f"{b['wave_ft']:.1f} ft",
                          ago(b.get("t_wave"), now)))
        else:
            waves.append((name, "no data", ""))
    waves.append(("Belmar beach", f"{model['breaking_ft']:.1f} ft breaking" if model else "no data", "model now"))
    for n, v, a in waves:
        d.text((P, y), n, font=font(15, True), fill=BLACK)
        d.text((P + 175, y - 2), v, font=font(18, True), fill=BLACK if v != "no data" else LIGHT)
        d.text((W - P, y + 3), a, font=font(11), fill=DARK, anchor="ra"); y += 27
    d.line([P, y, W - P, y], fill=BLACK, width=3); y += 8

    # ---- tide: bay (Keansburg) and ocean (Belmar), side by side
    lv = D["level"]
    cw2 = (W - 2 * P) / 2
    for i, (key, title) in enumerate((("tide_bay", "BAY TIDE · KEANSBURG"), ("tide_ocean", "OCEAN TIDE · BELMAR"))):
        x = P + i * cw2; td = D.get(key)
        if i: d.line([x - 8, y, x - 8, y + 116], fill=LIGHT)
        d.text((x, y), title, font=font(11, True), fill=DARK)
        if not td:
            d.text((x, y + 22), "no data", font=font(15), fill=LIGHT); continue
        d.text((x, y + 16), "Rising ↑" if td["rising"] else "Falling ↓", font=font(20, True), fill=BLACK)
        if td.get("now_ft") is not None:
            d.text((x + cw2 - 14, y + 22), f"~{td['now_ft']:.1f} ft", font=font(13), fill=DARK, anchor="ra")
        for k, (when, t, v) in enumerate(td["next"][:2]):
            d.text((x, y + 44 + k * 16), f"{'High' if t == 'H' else 'Low'} {hm(when)}  {v:.1f} ft", font=font(13, k == 0), fill=BLACK)
        cv = td["curve"]
        if len(cv) > 3:
            tx0, tx1, ty0, ty1 = x, x + cw2 - 16, y + 82, y + 112
            lo, hi = min(v for _, v in cv), max(v for _, v in cv)
            day0 = now.replace(hour=0, minute=0)
            pts = [(tx0 + (tx1 - tx0) * (t - day0).total_seconds() / 86400, ty1 - (v - lo) / max(hi - lo, 0.1) * (ty1 - ty0)) for t, v in cv]
            d.line(pts, fill=BLACK, width=2)
            nx = tx0 + (tx1 - tx0) * (now - day0).total_seconds() / 86400
            if td.get("now_ft") is not None and tx0 <= nx <= tx1:
                ny = ty1 - (td["now_ft"] - lo) / max(hi - lo, 0.1) * (ty1 - ty0)
                d.ellipse([nx - 5, ny - 5, nx + 5, ny + 5], fill=BLACK)
    y += 120
    if lv:
        tr = "" if lv["trend"] is None else (" rising" if lv["trend"] > 0.05 else " falling" if lv["trend"] < -0.05 else " slack")
        d.text((P, y - 2), f"Measured at the Sandy Hook gauge: {lv['ft']:.1f} ft{tr} ({ago(lv['t'], now)})", font=font(11), fill=DARK)
        y += 14
    d.line([P, y, W - P, y], fill=BLACK, width=3); y += 8

    # ---- bottom stats
    water = b65.get("water_f") or b91.get("water_f")
    air = (D["air"] or {}).get("f")
    call = D["call"] or {}
    def dur(m): return f"{m} min" if m < 60 else f"{m // 60}h {m % 60:02d}m"
    sun_lab, sun_t, left = "SUNSET", None, ""
    if model:
        rise, sset, rise_tmw = model.get("sunrise"), model.get("sunset"), model.get("sunrise_tomorrow")
        if rise and now < rise:                       # before dawn: today's sunrise
            sun_lab, sun_t, left = "SUNRISE", rise, f"in {dur(int((rise - now).total_seconds() // 60))}"
        elif sset and now < sset:                     # daylight: sunset and light left
            sun_lab, sun_t, left = "SUNSET", sset, f"{dur(int((sset - now).total_seconds() // 60))} of light"
        elif rise_tmw:                                # after dark: tomorrow's sunrise
            sun_lab, sun_t, left = "SUNRISE", rise_tmw, f"tomorrow · in {dur(int((rise_tmw - now).total_seconds() // 60))}"
        elif sset:
            sun_lab, sun_t, left = "SUNSET", sset, "after sunset"
    def split_call(c):
        c = (c or "").strip()
        if not c: return "–", ""
        for key, big in (("Surf / prone", "Surf"), ("NUKING", "NUKING"), ("Downwind", "Downwind"), ("Wing", "Wing"), ("Surf", "Surf")):
            if c.startswith(key) or (key == "NUKING" and "NUKING" in c):
                rest = c.replace("NUKING — ", "").replace(key, "", 1).strip(" —-/")
                return big, rest
        return c.split(" ")[0], " ".join(c.split(" ")[1:])
    cbig, csub = split_call(call.get("call"))
    stats = [("WATER", f"{round(water)}°" if water else "–", "NY Harbor buoy"),
             ("AIR", f"{round(air)}°" if air else "–", "Sandy Hook"),
             (sun_lab, hm(sun_t).replace(" PM", "p").replace(" AM", "a") if sun_t else "–", left),
             ("NEXT SESSION" if call.get("call_day") != "tomorrow" else "TOMORROW",
              cbig, csub)]
    cw = (W - 2 * P) / 4
    for i, (lab, big, sub) in enumerate(stats):
        x = P + i * cw
        if i: d.line([x - 6, y, x - 6, y + 62], fill=LIGHT)
        d.text((x, y), lab, font=font(10, True), fill=DARK)
        f24 = font(24 if d.textlength(big, font=font(24, True)) < cw - 12 else 18, True)
        d.text((x, y + 14), big, font=f24, fill=BLACK)
        d.text((x, y + 46), fit_text(d, sub, font(10), cw - 12), font=font(10), fill=DARK)

    d.text((W // 2, H - 6), f"NOAA · USGS · NDBC live readings · Belmar breaking = model · updated {hm(now)}",
           font=font(9), fill=DARK, anchor="ms")
    return img

ARROWS = ["↑", "↗", "→", "↘", "↓", "↙", "←", "↖"]
def flow_arrow(frm):
    """Arrow pointing where the wind/swell is going (same as the arrows on the board)."""
    if frm is None: return ""
    return ARROWS[int(round(((frm + 180) % 360) / 45.0)) % 8]

def short_hm(t): return hm(t).replace(":00", "").replace(" AM", "a").replace(" PM", "p")

WATCH_MAX = 16   # characters per line; fits one line on the watch with room to spare

def squeeze(line, max_len=WATCH_MAX):
    """Make sure a line fits: drop optional spaces first, then trim with an ellipsis."""
    if len(line) <= max_len: return line
    for a, b in ((" g", "g"), (" ↑", "↑"), (" ↓", "↓"), (" →", "→"), (" ←", "←"), (" ↗", "↗"), (" ↘", "↘"), (" ↙", "↙"), (" ↖", "↖")):
        line = line.replace(a, b)
        if len(line) <= max_len: return line
    return line[:max_len - 1] + "…"

def build_text(D, now):
    """Compact text for the Apple Watch Shortcut (live.json). Every line is at most WATCH_MAX characters."""
    L = [f"Live {short_hm(now)}"]
    u, b65, b91, model = D["usgs"], D["b44065"], D["b44091"], D["model"]
    rows = [("Hook", D["sh_wind"]), ("Kbrg", u.get("keansburg")), ("PAmb", u.get("perth")),
            ("Blmr", u.get("belmar")), ("Brng", u.get("barnegat")),
            ("Buoy", {"t": b65.get("t_wind"), "mph": b65.get("mph"), "dir": b65.get("dir"), "gust": b65.get("gust")}
             if b65.get("mph") is not None else None)]
    ref = D["sh_wind"]
    for name, r in rows:
        live = r and r.get("mph") is not None and r.get("t") is not None and (now - r["t"]) <= timedelta(hours=2)
        if not live:
            if name == "Blmr" and model:
                L.append(squeeze(f"Blmr ~{round(model['mph'])} {compass(model['dir'])}{flow_arrow(model['dir'])} g{round(model['gust'])}"))
            else:
                L.append(f"{name} no data")
            continue
        flag = "?" if (name == "Kbrg" and r.get("dir") is not None and ref and ref.get("dir") is not None
                       and ang_diff(r["dir"], ref["dir"]) > 100) else ""
        g = f" g{round(r['gust'])}" if r.get("gust") is not None else ""
        L.append(squeeze(f"{name} {round(r['mph'])} {compass(r.get('dir'))}{flow_arrow(r.get('dir'))}{flag}{g}"))
        if name == "Blmr" and model:
            L.append(f"  model {round(model['mph'])}")
    L.append("Waves")
    for name, b in (("NY", b65), ("BB", b91)):      # BB = Barnegat buoy (2 letters so the direction fits)
        if b.get("wave_ft") is not None:
            per = f" {round(b['period'])}s" if b.get("period") else ""
            dr = f" {compass(b.get('wave_dir'))}{flow_arrow(b.get('wave_dir'))}" if b.get("wave_dir") is not None else ""
            ft = f"{b['wave_ft']:.0f}" if b["wave_ft"] >= 10 else f"{b['wave_ft']:.1f}"
            line = f"{name} {ft}'{per}{dr}"
            if len(line) > WATCH_MAX: line = f"{name} {ft}'{per.strip()}{dr}"   # drop a space before cutting anything
            L.append(squeeze(line))
        else:
            L.append(f"{name} no data")
    if model: L.append(squeeze(f"Blmr {model['breaking_ft']:.1f}' brk"))
    lv = D.get("level")
    if lv and lv.get("ft") is not None:
        tr = lv.get("trend")
        arrow = "" if tr is None else ("↑" if tr > 0.05 else "↓" if tr < -0.05 else "→")
        L.append(squeeze(f"Tide {lv['ft']:.1f}' {arrow}".strip()))
    else:
        L.append("Tide no data")
    water = b65.get("water_f") or b91.get("water_f"); air = (D["air"] or {}).get("f")
    if water or air:
        L.append(squeeze(" ".join(x for x in ((f"H2O {round(water)}°" if water else ""), (f"Air {round(air)}°" if air else "")) if x)))
    c = (D["call"] or {}).get("call")
    if c:
        for a2, b2 in (("Nothing firing today", "quiet"), ("NUKING — ", "NUKE "), ("Surf / prone", "Surf"), ("Sandy Hook Bay", "SH Bay"), ("Downwind", "DW"),
                       ("Belmar", "Blmr"), (" ft", "'"), ("ride N", "→N"), ("ride S", "→S")):
            c = c.replace(a2, b2)
        L.append("Tomorrow:" if (D["call"] or {}).get("call_day") == "tomorrow" else "Next session:")
        L.append(squeeze(" ".join(c.split())))
    return L

def main():
    now = datetime.now(TZ).replace(second=0, microsecond=0)
    D = mock(now) if "--mock" in sys.argv else fetch_all(now)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    render(D, now).save(OUT, optimize=True)
    print("wrote", OUT)
    try:
        lines = build_text(D, now)
        with open(os.path.join(os.path.dirname(OUT), "live.json"), "w") as f:
            json.dump({"updated": now.isoformat(), "text": "\n".join(lines), "lines": lines}, f, ensure_ascii=False)
        print("wrote live.json")
    except Exception as e:
        print("live.json skipped:", e)

if __name__ == "__main__":
    main()
