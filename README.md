# Kindle Surf Frame — Monmouth Waters

A Swellframe-style surf + wind screen for a Kindle (600 x 800), built on the
Dinghy Download's free sources and decision rules. GitHub draws a fresh picture
every 3 hours and posts it on a free web page; the Kindle just opens that page.

## What's on the screen

- **Now:** Belmar breaking-wave height, live Sandy Hook Bay wind (NOS 8531680; falls back
  to the model and says so if the sensor is dark), water temp + wave height from the
  New York Harbor buoy.
- **The Call:** today's single best play, in the Dinghy Download priority order —
  downwind GO > wing GO > surf. After sunset it switches to tomorrow's call.
- **Next 48 hours:** Belmar breaking-height bars (dark = daylight) with wind arrows in knots.
- **7 days:** Belmar surf in feet @ period and direction, best window · daily wind range in mph, windiest 3 hours, WING tag ·
  downwind GO / NUKING (Belmar ocean) or WATCH (Raritan, wind only) in mph · Sandy Hook high tides.

## Where the numbers come from (all free, no key)

| What | Source |
|---|---|
| Breaking surf height | Open-Meteo Marine at Belmar, Komar & Gaughan per swell component, × 0.6 Belmar calibration |
| Wind | NAM Conus where valid (~3 days), ECMWF IFS after that; Belmar ocean + Raritan/Sandy Hook Bay points |
| Tides | NOAA predictions, station 8531680 Sandy Hook |
| Live bay wind | NOS 8531680 |
| Buoy / water temp | NDBC 44065 New York Harbor |

## Rules used (from the Dinghy Download pack)

- **Wing:** sustained 14–45 mph (12–39 kt), any direction — pick the launch on the day.
  Needs 2+ hours in daylight to show the WING tag.
- **Downwind, Belmar ocean:** 15–39 mph AND beach waves ≥ 2 ft, 2+ hours, not from WSW through NW (SW is allowed).
  NUKING = 25+ mph for 4+ hours with 3+ ft.
- **Downwind, Belmar southerly WATCH:** S / SSE / SSW at 8+ mph for 3+ daylight hours (ride north).
- **Downwind, Raritan:** 18+ mph on a W / NW / N / E leg shows as WATCH only — the bay chop
  isn't in the model, so it never shows GO on the model alone.
- **Surf / prone:** average daylight breaking height as 0–1, 1–2, 2, 2–3, 3, 3–4 ft…, in bold, with the swell underneath (e.g. 1.5 ft @ 6s ESE) and the best window.

This is a model outlook for a glance at the wall. It is not the live Dinghy Download call
and doesn't replace checking live conditions before you launch.

## Setup (about 10 minutes, free)

1. Make a free account at github.com.
2. Click **+** (top right) → **New repository**. Name it `surf`, choose **Public**, click **Create repository**.
3. On the new repo page, click **uploading an existing file**. Drag in `render.py`, `index.html`
   and `README.md`, then click **Commit changes**.
4. Click **Add file → Create new file**. In the name box type `.github/workflows/update.yml`
   (typing the slashes makes the folders). Paste in the contents of `update.yml`, then **Commit changes**.
5. Go to **Settings → Pages**. Under **Source**, pick **GitHub Actions**.
6. Go to the **Actions** tab → **Update surf forecast** → **Run workflow**. Wait about a minute for the green check.
7. Your page is now at `https://YOUR-USERNAME.github.io/surf/`.

## On the Kindle

Menu → **Experimental Browser** → type the address above → Menu → **Bookmark this page**.
The page reloads itself every 30 minutes; the forecast behind it updates every 3 hours.

## Notes

- GitHub pauses scheduled runs if the repo has no activity for 60 days; it emails you first,
  and one click turns it back on.
- If a source is down, that part of the screen shows "–" instead of guessing.
