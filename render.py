#!/usr/bin/env python3
"""Kindle surf + wind frame, using the Dinghy Download's sources and rules.

Draws a 600 x 800 grayscale PNG for a Kindle (7th gen) screen:
  - Belmar breaking-wave height (Open-Meteo Marine + Komar & Gaughan, Belmar factor 0.6)
  - Wind: NAM Conus where valid, else ECMWF IFS (Belmar ocean + Raritan/Sandy Hook Bay)
  - Tides: NOAA 8531680 Sandy Hook high/low predictions
  - Live: NOS 8531680 wind (bay), NDBC 44065 New York Harbor buoy (waves, water temp)
  - Wing / downwind / surf calls from the Dinghy Download operating rules (model outlook only)

All sources are free, no key or login.

Usage:
  python render.py           # live data -> site/forecast.png
  python render.py --mock    # made-up data, to preview the layout
"""
import json, math, os, sys
import urllib.request
from datetime import datetime, timedelta
from PIL import Image, ImageDraw, ImageFont

TZ = "America/New_York"
W, H = int(os.environ.get("WIDTH", "600")), int(os.environ.get("HEIGHT", "800"))
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "site")

# Model points (from the Dinghy Download spots sheet)
BELMAR = (40.179, -74.014)      # ocean: surf, ocean wing, ocean downwind
BAY = (40.440, -74.100)         # Raritan / Sandy Hook Bay: bay wing + bay downwind
TIDE_STATION = "8531680"        # Sandy Hook
BUOY = "44065"                  # New York Harbor buoy

BELMAR_FACTOR = 0.6             # breaking-height calibration vs Surfline (Belmar)
MPH_TO_KT = 0.868976
BLACK, DARK, LIGHT, WHITE = 0, 90, 175, 255

# ---------------------------------------------------------------- fonts
def font(size, bold=False):
    names = (["DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "Arial Bold.ttf"] if bold
             else ["DejaVuSans.ttf", "LiberationSans-Regular.ttf", "Arial.ttf"])
    for n in names:
        for d in ["/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/truetype/liberation",
                  "/Library/Fonts", "C:/Windows/Fonts", ""]:
            try:
                return ImageFont.truetype(os.path.join(d, n) if d else n, size)
            except OSError:
                pass
    return ImageFont.load_default()

# ---------------------------------------------------------------- data
def get_text(url, tries=5):
    """Fetch a URL, retrying if the connection drops or the server asks us to slow down (429)."""
    import time, urllib.error
    last = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "kindle-surf-frame"})
            with urllib.request.urlopen(req, timeout=60) as r:
                text = r.read().decode()
            time.sleep(1)                      # be polite between requests
            return text
        except Exception as e:
            last = e
            busy = isinstance(e, urllib.error.HTTPError) and e.code == 429
            wait = (30 if busy else 5) * (attempt + 1)
            print(f"  retry {attempt + 1}/{tries} in {wait}s after error: {e}", flush=True)
            time.sleep(wait)
    raise last

def get_json(url):
    return json.loads(get_text(url))

def breaking_ft(parts):
    """Komar & Gaughan per component, Hb = 0.616 * H^0.8 * T^0.4 (m), summed, x Belmar factor."""
    total = 0.0
    for h, t in parts:
        if h and t and h > 0 and t > 0:
            total += 0.616 * h ** 0.8 * t ** 0.4
    return total * BELMAR_FACTOR * 3.28084

def wind_series(lat, lon, days=7):
    base = (f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
            "&hourly=wind_speed_10m,wind_direction_10m,wind_gusts_10m&wind_speed_unit=mph"
            "&timezone=America%2FNew_York")
    try:
        ec = get_json(base + f"&models=ecmwf_ifs&forecast_days={days}")["hourly"]
    except Exception as e:
        print("  ECMWF unavailable, using Open-Meteo default model:", e, flush=True)
        ec = get_json(base + f"&forecast_days={days}")["hourly"]
    try:
        nam = get_json(base + "&models=ncep_nam_conus&forecast_days=4")["hourly"]
        nam_by = {t: (w, d, g) for t, w, d, g in zip(nam["time"], nam["wind_speed_10m"],
                  nam["wind_direction_10m"], nam["wind_gusts_10m"]) if w is not None}
    except Exception:
        nam_by = {}
    out = {}
    for t, w, d, g in zip(ec["time"], ec["wind_speed_10m"], ec["wind_direction_10m"], ec["wind_gusts_10m"]):
        out[t] = nam_by.get(t, (w, d, g))
    return out

def fetch():
    lat, lon = BELMAR
    m = get_json(
        f"https://marine-api.open-meteo.com/v1/marine?latitude={lat}&longitude={lon}"
        "&hourly=swell_wave_height,swell_wave_period,swell_wave_direction,"
        "secondary_swell_wave_height,secondary_swell_wave_period,wind_wave_height,wind_wave_period"
        "&timezone=America%2FNew_York&forecast_days=7")["hourly"]
    bw = wind_series(*BELMAR)
    rw = wind_series(*BAY)
    daily = get_json(
        f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
        "&daily=sunrise,sunset,weather_code,temperature_2m_max&temperature_unit=fahrenheit"
        "&timezone=America%2FNew_York&forecast_days=7")["daily"]

    hours = []
    for i, t in enumerate(m["time"]):
        b = bw.get(t, (None, None, None)); r = rw.get(t, (None, None, None))
        hours.append({
            "t": t,
            "bh": breaking_ft([(m["swell_wave_height"][i], m["swell_wave_period"][i]),
                               (m["secondary_swell_wave_height"][i], m["secondary_swell_wave_period"][i]),
                               (m["wind_wave_height"][i], m["wind_wave_period"][i])]),
            "per": m["swell_wave_period"][i], "sdir": m["swell_wave_direction"][i],
            "sh": m["swell_wave_height"][i] * 3.28084 if m["swell_wave_height"][i] is not None else None,
            "bw": b[0], "bd": b[1], "bg": b[2], "rw": r[0], "rd": r[1],
        })
    days = {}
    for k, d in enumerate(daily["time"]):
        days[d] = {"sunrise": int(daily["sunrise"][k][11:13]), "sunset": int(daily["sunset"][k][11:13]),
                   "sunset_at": daily["sunset"][k], "sunrise_at": daily["sunrise"][k],
                   "wx": daily["weather_code"][k], "tmax": daily["temperature_2m_max"][k]}

    tides = []
    try:
        today = datetime.now().strftime("%Y%m%d")
        p = get_json("https://api.tidesandcurrents.noaa.gov/api/prod/datagetter?product=predictions"
                     f"&station={TIDE_STATION}&datum=MLLW&interval=hilo&units=english&time_zone=lst_ldt"
                     f"&format=json&begin_date={today}&range=168&application=kindle_surf_frame")
        for row in p.get("predictions", []):
            tides.append((datetime.strptime(row["t"], "%Y-%m-%d %H:%M"), row["type"], float(row["v"])))
    except Exception:
        pass

    live = {}
    try:
        wnd = get_json("https://api.tidesandcurrents.noaa.gov/api/prod/datagetter?product=wind"
                       f"&station={TIDE_STATION}&date=latest&units=english&time_zone=lst_ldt"
                       "&format=json&application=kindle_surf_frame")["data"][0]
        obs = datetime.strptime(wnd["t"], "%Y-%m-%d %H:%M")
        live.update(bay_kt=float(wnd["s"]), bay_dir=float(wnd["d"]), bay_gust=float(wnd["g"]),
                    bay_age_min=(datetime.now() - obs).total_seconds() / 60)
    except Exception:
        pass
    try:
        # NDBC realtime text is metric: WVHT m, DPD s, WTMP degC. Missing = "MM".
        lines = get_text(f"https://www.ndbc.noaa.gov/data/realtime2/{BUOY}.txt").splitlines()
        hdr = lines[0].lstrip("#").split()
        rows = [r.split() for r in lines if r and not r.startswith("#")]
        for r in rows[:6]:
            rec = dict(zip(hdr, r))
            if "buoy_ft" not in live and rec.get("WVHT", "MM") != "MM":
                live["buoy_ft"] = float(rec["WVHT"]) * 3.28084
                live["buoy_per"] = float(rec["DPD"]) if rec.get("DPD", "MM") != "MM" else None
            if "water_f" not in live and rec.get("WTMP", "MM") != "MM":
                live["water_f"] = float(rec["WTMP"]) * 9 / 5 + 32
    except Exception:
        pass
    return {"hours": hours, "days": days, "tides": tides, "live": live}

def mock():
    start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    hours = []
    for i in range(168):
        t = start + timedelta(hours=i)
        hours.append({"t": t.strftime("%Y-%m-%dT%H:%M"),
                      "bh": max(0.3, 2.0 + 1.6 * math.sin(i / 28.0) + 0.3 * math.sin(i / 5.0)),
                      "per": 8 + 3 * math.sin(i / 40.0), "sdir": 120, "sh": 1.2 + 1.0 * abs(math.sin(i / 30.0)),
                      "bw": 9 + 11 * abs(math.sin(i / 16.0)), "bd": (200 + i * 3) % 360, "bg": 15 + 12 * abs(math.sin(i / 16.0)),
                      "rw": 10 + 13 * abs(math.sin(i / 15.0)), "rd": (290 + i * 2) % 360})
    days = {(start + timedelta(days=d)).strftime("%Y-%m-%d"):
            {"sunrise": 7, "sunset": 16, "sunset_at": (start + timedelta(days=d)).strftime("%Y-%m-%d") + "T16:31",
             "sunrise_at": (start + timedelta(days=d)).strftime("%Y-%m-%d") + "T07:05",
             "wx": [1, 3, 61, 2, 0, 3, 80][d], "tmax": [44, 47, 41, 39, 45, 50, 46][d]}
            for d in range(7)}
    tides = []
    t0 = start + timedelta(hours=6, minutes=40)
    k = 0
    while t0 < start + timedelta(days=7):
        tides.append((t0, "H" if k % 2 == 0 else "L", 4.6 if k % 2 == 0 else 0.3))
        t0 += timedelta(hours=6, minutes=13); k += 1
    live = {"bay_kt": 13.0, "bay_dir": 300.0, "bay_gust": 18.0, "bay_age_min": 8,
            "buoy_ft": 3.9, "buoy_per": 8.0, "water_f": 48.2}
    return {"hours": hours, "days": days, "tides": tides, "live": live}

# ---------------------------------------------------------------- rules
DIRS = ["N","NNE","NE","ENE","E","ESE","SE","SSE","S","SSW","SW","WSW","W","WNW","NW","NNW"]
def compass(d): return "–" if d is None else DIRS[int(round((d % 360) / 22.5)) % 16]
def in_arc(d, lo, hi):
    d %= 360
    return lo <= d < hi if lo < hi else (d >= lo or d < hi)

def wing_ok(kt, d):
    # Wing: speed only (12-39 kt sustained). Direction is handled by picking a launch on the day.
    return kt is not None and 12 <= kt < 40

wing_ok_belmar = wing_ok_bay = wing_ok

def dw_belmar(mph, d, bh):
    # Belmar ocean downwind: sustained >= 15 mph, < 40, beach waves >= 2 ft.
    # WSW through NW are never a Belmar GO (those go to Raritan); SW and everything else can be.
    if None in (mph, d, bh): return False
    return 15 <= mph < 40 and bh >= 2 and not in_arc(d, 236.25, 326.25)

def dw_bay_leg(mph, d):
    # Raritan legs: W, NW, E, N at >= 18 mph (chop not in the model -> watch only).
    if mph is None or d is None or not (18 <= mph < 40): return None
    for name, lo, hi in (("W", 247.5, 292.5), ("NW", 292.5, 337.5), ("N", 337.5, 22.5), ("E", 67.5, 112.5)):
        if in_arc(d, lo, hi): return name
    return None

def surf_label(ft):
    """Plain foot ranges: 0-1, 1-2, 2, 2-3, 3, 3-4, ... (rounded to the nearest half foot)."""
    if ft is None: return "–"
    if ft < 1: return "0–1 ft"
    r = round(ft * 2) / 2
    if r <= 1.5: return "1–2 ft"
    if r == int(r): return f"{int(r)} ft"
    return f"{int(r)}–{int(r) + 1} ft"

def longest_run(flags):
    best, cur, start = (0, 0), 0, 0
    for i, f in enumerate(flags + [False]):
        if f:
            if cur == 0: start = i
            cur += 1
        else:
            if cur > best[1] - best[0]: best = (start, start + cur)
            cur = 0
    return best  # (start index, end index exclusive)

def hl(h): return f"{(h % 12) or 12}{'a' if h % 24 < 12 else 'p'}"

def span(a, b):
    """Compact hour range: 2–5p, 10a–1p."""
    sa, sb = hl(a), hl(b)
    return f"{sa[:-1]}–{sb}" if sa[-1] == sb[-1] else f"{sa}–{sb}"

def evaluate(data):
    by_day = {}
    for h in data["hours"]:
        by_day.setdefault(h["t"][:10], []).append(h)
    out = []
    for date in sorted(by_day)[:7]:
        info = data["days"].get(date, {"sunrise": 7, "sunset": 17})
        day = [h for h in by_day[date] if info["sunrise"] <= int(h["t"][11:13]) <= info["sunset"]]
        if not day: continue
        hrs = [int(h["t"][11:13]) for h in day]
        bhs = [h["bh"] for h in day]
        mx, mn = max(bhs), min(bhs)
        # best surf window: near the day's max with light or offshore-ish wind
        good = [h["bh"] >= max(0.8 * mx, 0.5) and h["bw"] is not None and
                (h["bw"] < 10 or in_arc(h["bd"], 200, 340)) for h in day]
        s0, s1 = longest_run(good)
        avg = sum(bhs) / len(bhs)
        surf = {"lo": mn, "hi": mx, "avg": avg, "label": surf_label(avg), "per": day[len(day) // 2]["per"],
                "sh": day[len(day) // 2].get("sh"),
                "sdir": day[len(day) // 2]["sdir"],
                "win": (hrs[s0], hrs[s1 - 1] + 1) if s1 - s0 >= 2 else None}

        # wind forecast for the day (Belmar), best = windiest 3-hour stretch in daylight
        bwv = [h["bw"] for h in day if h["bw"] is not None]
        wind = None
        if bwv:
            n = min(3, len(day))
            sums = [sum((day[j]["bw"] or 0) for j in range(i, i + n)) for i in range(len(day) - n + 1)]
            i0 = max(range(len(sums)), key=lambda i: sums[i])
            bay = [h["rw"] for h in day if h["rw"] is not None]
            wind = {"lo": min(bwv), "hi": max(bwv), "gust": max([h["bg"] or 0 for h in day]),
                    "dir": day[i0 + n // 2]["bd"], "best": (hrs[i0], hrs[i0 + n - 1] + 1),
                    "best_mph": sums[i0] / n, "bay_hi": max(bay) if bay else None}

        # wing: pick the spot with the longer GO run
        wing = None
        for spot, key_w, key_d, ok in (("Bay", "rw", "rd", wing_ok_bay), ("Belmar", "bw", "bd", wing_ok_belmar)):
            flags = [ok((h[key_w] or 0) * MPH_TO_KT, h[key_d]) for h in day]
            a, b = longest_run(flags)
            if b - a >= 2:
                mphs = [day[i][key_w] for i in range(a, b)]
                cand = {"spot": spot, "lo": min(mphs), "hi": max(mphs), "dir": day[(a + b) // 2][key_d],
                        "win": (hrs[a], hrs[b - 1] + 1), "len": b - a}
                if wing is None or cand["len"] > wing["len"] or (cand["len"] == wing["len"] and cand["hi"] > wing["hi"]):
                    wing = cand

        # downwind: Belmar ocean GO (wind + beach-wave gates), else Raritan wind-only watch
        dw = None
        flags = [dw_belmar(h["bw"], h["bd"], h["bh"]) for h in day]
        a, b = longest_run(flags)
        if b - a >= 2:
            mph = [day[i]["bw"] for i in range(a, b)]
            nuke = longest_run([day[i]["bw"] >= 25 and day[i]["bh"] >= 3 for i in range(a, b)])
            d0 = day[(a + b) // 2]["bd"]
            ride = "ride N" if in_arc(d0, 135, 225) else "ride S" if in_arc(d0, 315, 45) else ""
            dw = {"label": "NUKING" if nuke[1] - nuke[0] >= 4 else "GO", "spot": "Belmar",
                  "txt": f"{round(min(mph))}–{round(max(mph))} {compass(d0)}", "ride": ride,
                  "win": (hrs[a], hrs[b - 1] + 1)}
        else:
            # Belmar southerly WATCH: S / SSE / SSW at 8+ mph for 3+ hours (ride north from 20th Ave)
            south = [h["bw"] is not None and h["bd"] is not None and h["bw"] >= 8 and h["bw"] < 40
                     and in_arc(h["bd"], 146.25, 213.75) for h in day]
            a, b = longest_run(south)
            if b - a >= 3:
                mph = [day[i]["bw"] for i in range(a, b)]
                dw = {"label": "WATCH", "spot": "Belmar", "txt": (f"{round(min(mph))}–{round(max(mph))} S" if round(min(mph)) != round(max(mph)) else f"{round(max(mph))} S"),
                      "ride": "ride N", "win": (hrs[a], hrs[b - 1] + 1)}
        if dw is None:
            legs = [dw_bay_leg(h["rw"], h["rd"]) for h in day]
            a, b = longest_run([l is not None for l in legs])
            if b - a >= 2:
                mph = [day[i]["rw"] for i in range(a, b)]
                dw = {"label": "WATCH", "spot": "Raritan", "txt": f"{round(max(mph))} {legs[(a + b) // 2]}",
                      "ride": "check chop", "win": (hrs[a], hrs[b - 1] + 1)}

        highs = [t for t in data["tides"] if t[0].strftime("%Y-%m-%d") == date and t[1] == "H"]
        out.append({"date": date, "surf": surf, "wing": wing, "dw": dw, "highs": highs, "info": info, "wind": wind})
    return out

def swell_line(s):
    """e.g. 1.5 ft @ 9s ESE · 7a–5p"""
    parts = []
    if s.get("sh") is not None and s.get("per"):
        parts.append(f"{s['sh']:.1f} ft @ {round(s['per'])}s {compass(s['sdir'])}")
    if s.get("win") and s["avg"] >= 1:
        parts.append(span(*s["win"]))
    return " · ".join(parts)

def the_call(today):
    """Priority: downwind GO/NUKING > wing GO > surf quality > nothing."""
    if today is None: return ("No data", "")
    dw, wing, surf = today["dw"], today["wing"], today["surf"]
    if dw and dw["label"] in ("GO", "NUKING"):
        return (f"{'NUKING — ' if dw['label'] == 'NUKING' else ''}Downwind {dw['spot']} {dw['ride']}",
                f"{dw['txt']} mph · {hl(dw['win'][0])}–{hl(dw['win'][1])}")
    if wing:
        return (f"Wing {'Sandy Hook Bay' if wing['spot'] == 'Bay' else 'Belmar'}",
                f"{round(wing['lo'])}–{round(wing['hi'])} mph {compass(wing['dir'])} · {hl(wing['win'][0])}–{hl(wing['win'][1])}")
    if surf["avg"] >= 1:
        return (f"Surf / prone Belmar {surf['label']}", "Swell " + swell_line(surf))
    return ("Nothing firing today", "Under a foot — watch the week below")

# ---------------------------------------------------------------- drawing
def fit(d, text, f, maxw):
    while text and d.textlength(text, font=f) > maxw:
        text = text[:-2] + "…" if len(text) > 2 else ""
    return text

def arrow(d, cx, cy, frm, size=7, fill=BLACK):
    to = math.radians((frm + 180) % 360)
    pt = lambda r, a: (cx + r * math.sin(a), cy - r * math.cos(a))
    d.polygon([pt(size, to), pt(size * 0.8, to + 2.5), pt(size * 0.3, to + math.pi), pt(size * 0.8, to - 2.5)], fill=fill)

WX = {0:"Clear",1:"Clear",2:"Ptly cloudy",3:"Cloudy",45:"Fog",48:"Fog",51:"Drizzle",53:"Drizzle",55:"Drizzle",
      61:"Rain",63:"Rain",65:"Hvy rain",66:"Frz rain",67:"Frz rain",71:"Snow",73:"Snow",75:"Hvy snow",77:"Snow",
      80:"Showers",81:"Showers",82:"Hvy showers",85:"Snow shwrs",86:"Snow shwrs",95:"Storms",96:"Storms",99:"Storms"}

def render(data, now):
    img = Image.new("L", (W, H), WHITE)
    d = ImageDraw.Draw(img)
    P = 16
    days = evaluate(data)
    hours = data["hours"]
    live = data["live"]

    # header
    d.rectangle([0, 0, W, 56], fill=BLACK)
    d.text((P, 9), "Monmouth Waters", font=font(28, True), fill=WHITE)
    d.text((W - P, 10), now.strftime("%a %b ") + str(now.day) + " · " + now.strftime("%I:%M %p").lstrip("0"),
           font=font(14), fill=WHITE, anchor="ra")
    d.text((W - P, 31), "Belmar · Sandy Hook Bay", font=font(12), fill=LIGHT, anchor="ra")

    # now blocks
    nowkey = now.strftime("%Y-%m-%dT%H")
    cur = next((h for h in hours if h["t"][:13] >= nowkey), hours[0] if hours else None)
    y = 64
    col = (W - 2 * P) // 3
    if live.get("bay_kt") is not None and live.get("bay_age_min", 999) <= 120:
        bay = (f"{round(live['bay_kt'] * 1.15078)} mph",
               f"{compass(live['bay_dir'])} g{round(live['bay_gust'] * 1.15078)} · live")
    elif cur and cur["rw"] is not None:
        bay = (f"{round(cur['rw'])} mph", f"{compass(cur['rd'])} · model (sensor dark)")
    else:
        bay = ("–", "")
    blocks = [
        ("BELMAR SURF", f"{cur['bh']:.1f} ft" if cur else "–",
         f"{round(cur['per'])}s {compass(cur['sdir'])} · breaking" if cur and cur["per"] else ""),
        ("BAY WIND", bay[0], bay[1]),
        ("WATER", f"{round(live['water_f'])}°" if live.get("water_f") is not None else "–",
         f"Buoy {live['buoy_ft']:.1f} ft" + (f" @ {round(live['buoy_per'])}s" if live.get("buoy_per") else "")
         if live.get("buoy_ft") is not None else ""),
    ]
    for i, (lab, big, sub) in enumerate(blocks):
        x = P + i * col
        if i: d.line([x - 8, y + 2, x - 8, y + 66], fill=LIGHT, width=2)
        d.text((x, y), lab, font=font(11, True), fill=DARK)
        d.text((x, y + 14), big, font=font(30, True), fill=BLACK)
        d.text((x, y + 52), fit(d, sub, font(12), col - 14), font=font(12), fill=BLACK)
    y += 76

    # the call
    late = bool(days) and now.hour > days[0]["info"].get("sunset", 17) and len(days) > 1
    c1, c2 = the_call(days[1] if late else (days[0] if days else None))
    d.rectangle([P, y, W - P, y + 50], outline=BLACK, width=3)
    d.rectangle([P, y, P + 62, y + 50], fill=BLACK)
    d.text((P + 31, y + 13), "TMRW" if late else "THE", font=font(11, True), fill=WHITE, anchor="ma")
    d.text((P + 31, y + 27), "CALL", font=font(11, True), fill=WHITE, anchor="ma")
    d.text((P + 74, y + 5), fit(d, c1, font(19, True), W - 2 * P - 84), font=font(19, True), fill=BLACK)
    d.text((P + 74, y + 29), fit(d, c2, font(14), W - 2 * P - 84), font=font(14), fill=BLACK)
    y += 60

    # 48-hour chart
    d.text((P, y), "NEXT 48 HRS · BELMAR", font=font(11, True), fill=DARK)
    d.text((W - P, y), "bars = breaking ft · dark = daylight · wind mph", font=font(10), fill=DARK, anchor="ra")
    start = next((i for i, h in enumerate(hours) if h["t"][:13] >= nowkey), 0)
    seg = hours[start:start + 48]
    top = max(4.0, math.ceil(max([h["bh"] for h in seg] + [0]) * 1.15))
    cx0, cx1, cy0, cy1 = P + 22, W - P, y + 20, y + 138
    bw = (cx1 - cx0) / max(1, len(seg))
    step = 1 if top <= 6 else 2 if top <= 12 else 4
    for ft in range(0, int(top) + 1, step):
        gy = cy1 - ft / top * (cy1 - cy0)
        d.line([cx0, gy, cx1, gy], fill=LIGHT)
        d.text((cx0 - 5, gy), str(ft), font=font(10), fill=DARK, anchor="rm")
    for j, h in enumerate(seg):
        hr = int(h["t"][11:13]); info = data["days"].get(h["t"][:10], {"sunrise": 7, "sunset": 17})
        bx = cx0 + j * bw
        bh = h["bh"] / top * (cy1 - cy0)
        d.rectangle([bx + 1, cy1 - bh, bx + bw - 1, cy1], fill=BLACK if info["sunrise"] <= hr <= info["sunset"] else LIGHT)
        if hr == 0 and j:
            d.line([bx, cy0 - 4, bx, cy1 + 2], fill=BLACK, width=2)
            d.text((bx + 4, cy0 - 3), datetime.strptime(h["t"][:10], "%Y-%m-%d").strftime("%a"), font=font(11, True), fill=BLACK)
    d.line([cx0, cy1, cx1, cy1], fill=BLACK, width=2)
    wy = cy1 + 15
    for j, h in enumerate(seg):
        if j % 3 or h["bw"] is None: continue
        bx = cx0 + j * bw + bw / 2
        arrow(d, bx, wy, h["bd"])
        d.text((bx, wy + 9), str(round(h["bw"])), font=font(10), fill=BLACK, anchor="ma")
        if j % 6 == 0:
            d.text((bx, wy + 21), hl(int(h["t"][11:13])), font=font(9), fill=DARK, anchor="ma")
    y = wy + 36
    d.line([P, y, W - P, y], fill=BLACK, width=3)

    # 7-day table
    y += 6
    cols = {"day": P, "surf": P + 84, "wing": P + 238, "dw": P + 378, "tide": P + 488}
    for k, lab in (("day", "7 DAYS"), ("surf", "SURF / PRONE"), ("wing", "WING · WIND mph"), ("dw", "DOWNWIND · mph"), ("tide", "HIGH TIDE")):
        d.text((cols[k], y), lab, font=font(10, True), fill=DARK)
    y += 16
    rh = max(40, min(56, (H - 20 - y) // max(1, len(days))))
    for n, r in enumerate(days):
        ry = y + n * rh
        dt = datetime.strptime(r["date"], "%Y-%m-%d")
        name = "Today" if n == 0 else dt.strftime("%a")
        hot = (r["dw"] and r["dw"]["label"] in ("GO", "NUKING")) or r["wing"] or r["surf"]["avg"] >= 3
        if hot:
            d.rectangle([P - 4, ry + 2, cols["surf"] - 8, ry + rh - 6], fill=BLACK)
        fc = WHITE if hot else BLACK
        d.text((cols["day"], ry + 4), name, font=font(17, True), fill=fc)
        info = r["info"]
        if info.get("tmax") is not None:
            d.text((cols["day"], ry + 25), fit(d, f"{round(info['tmax'])}° {WX.get(info.get('wx'), '')}", font(10), 64),
                   font=font(10), fill=WHITE if hot else DARK)
        # surf
        s = r["surf"]
        d.text((cols["surf"], ry + 3), s["label"], font=font(19, True), fill=BLACK)
        d.text((cols["surf"], ry + 26), fit(d, swell_line(s), font(11), cols["wing"] - cols["surf"] - 6),
               font=font(11), fill=DARK)
        # wing
        wd = r["wind"]
        if wd:
            arrow(d, cols["wing"] + 7, ry + 14, wd["dir"])
            line1 = f"{round(wd['lo'])}–{round(wd['hi'])}"
            d.text((cols["wing"] + 18, ry + 3), line1, font=font(17, True), fill=BLACK)
            sub = f"{span(*wd['best'])} · g{round(wd['gust'])}"
            if wd["bay_hi"] is not None:
                sub += f" · bay {round(wd['bay_hi'])}"
            d.text((cols["wing"], ry + 26), fit(d, sub, font(11), cols["dw"] - cols["wing"] - 8), font=font(11), fill=DARK)
        else:
            d.text((cols["wing"], ry + 8), "–", font=font(16), fill=LIGHT)
        # downwind
        dw = r["dw"]
        if dw:
            lab = dw["label"]
            tw = d.textlength(lab, font=font(11, True))
            if lab == "WATCH":
                d.rectangle([cols["dw"], ry + 5, cols["dw"] + tw + 8, ry + 20], outline=BLACK, width=2)
                d.text((cols["dw"] + 4, ry + 6), lab, font=font(11, True), fill=BLACK)
            else:
                d.rectangle([cols["dw"], ry + 5, cols["dw"] + tw + 8, ry + 20], fill=BLACK)
                d.text((cols["dw"] + 4, ry + 6), lab, font=font(11, True), fill=WHITE)
            d.text((cols["dw"] + tw + 13, ry + 5), fit(d, dw["txt"], font(11, True), cols["tide"] - cols["dw"] - tw - 18), font=font(11, True), fill=BLACK)
            d.text((cols["dw"], ry + 26), fit(d, f"{dw['spot']} {hl(dw['win'][0])}–{hl(dw['win'][1])}", font(11), 112),
                   font=font(11), fill=DARK)
        else:
            d.text((cols["dw"], ry + 8), "—", font=font(16), fill=LIGHT)
        # tides
        hs = r["highs"]
        for k2, t in enumerate(hs[:2]):
            d.text((cols["tide"], ry + 4 + k2 * 18), t[0].strftime("%I:%M%p").lstrip("0").lower()[:-1],
                   font=font(13, True), fill=BLACK)
        if not hs:
            d.text((cols["tide"], ry + 8), "–", font=font(13), fill=LIGHT)
        if n < len(days) - 1:
            d.line([P, ry + rh - 2, W - P, ry + rh - 2], fill=LIGHT)

    d.text((W // 2, H - 6), "Model outlook (Open-Meteo, NOAA, NDBC) · wind mph, Belmar · check live before launching",
           font=font(9), fill=DARK, anchor="ms")
    return img

def recent_enough(max_age_min=165):
    """True if the last published forecast is newer than max_age_min (restored by the workflow)."""
    if os.environ.get("FORCE", "").lower() == "true":
        return False
    try:
        with open(os.path.join(OUT_DIR, "summary.json")) as f:
            upd = datetime.fromisoformat(json.load(f)["updated"])
        from zoneinfo import ZoneInfo
        now = datetime.now(ZoneInfo(TZ)).replace(tzinfo=None)
        age = (now - upd).total_seconds() / 60
        print(f"published forecast is {age:.0f} min old")
        return 0 <= age < max_age_min and os.path.exists(os.path.join(OUT_DIR, "forecast.png"))
    except Exception:
        return False

def main():
    if "--mock" not in sys.argv and recent_enough():
        print("forecast is recent - keeping it (only the live board updates this run)")
        return
    data = mock() if "--mock" in sys.argv else fetch()
    now = datetime.now()
    try:
        from zoneinfo import ZoneInfo
        now = datetime.now(ZoneInfo(TZ)).replace(tzinfo=None)
    except Exception:
        pass
    img = render(data, now)
    os.makedirs(OUT_DIR, exist_ok=True)
    img.save(os.path.join(OUT_DIR, "forecast.png"), optimize=True)
    img.rotate(90, expand=True).save(os.path.join(OUT_DIR, "forecast-landscape.png"), optimize=True)
    print("wrote", os.path.join(OUT_DIR, "forecast.png"))
    # short summary for other screens (the calendar header uses it)
    try:
        days = evaluate(data)
        if days:
            s = days[0]["surf"]
            with open(os.path.join(OUT_DIR, "summary.json"), "w") as f:
                late = now.hour > days[0]["info"].get("sunset", 17) and len(days) > 1
                c1, c2 = the_call(days[1] if late else days[0])
                # hourly Belmar numbers + sunsets, so the live board never has to ask Open-Meteo itself
                hourly = {h["t"]: [round(h["bh"], 2), h["bw"], h["bd"], h["bg"]] for h in data["hours"]
                          if h["t"] >= (now - timedelta(hours=2)).strftime("%Y-%m-%dT%H")}
                sunsets = {k: v.get("sunset_at") for k, v in data["days"].items() if v.get("sunset_at")}
                sunrises = {k: v.get("sunrise_at") for k, v in data["days"].items() if v.get("sunrise_at")}
                json.dump({"surf": s["label"], "surf_line": swell_line(s), "call": c1, "call_detail": c2,
                           "call_day": "tomorrow" if late else "today", "updated": now.isoformat(),
                           "belmar_hourly": hourly, "sunsets": sunsets, "sunrises": sunrises}, f)
    except Exception as e:
        print("summary skipped:", e)

if __name__ == "__main__":
    main()
