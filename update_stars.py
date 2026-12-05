#!/usr/bin/env python3
"""Uppdaterar data.json för husskärmen med kommande matcher, prospect-statistik
och Dallas/Texas-resultat direkt från ligornas öppna källor.

Körs av GitHub Actions (.github/workflows/stars.yml). Fältet "news" och
spelarnas "note" lämnas orörda (de kommer från Prospekt-radarn).
Om en källa inte svarar behålls föregående värden för just den spelaren/laget.
"""
import json, re, sys, traceback
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

UTC = timezone.utc
NOW = datetime.now(UTC)
STHLM = ZoneInfo("Europe/Stockholm")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"}
LOG = []

def log(msg):
    LOG.append(msg)
    print(msg, flush=True)

S = requests.Session()
S.headers.update(UA)

def get(url, **kw):
    last = None
    for _ in range(3):
        try:
            r = S.get(url, timeout=40, **kw)
            r.raise_for_status()
            return r
        except Exception as e:  # noqa
            last = e
    raise last

def get_json(url):
    txt = get(url).text.strip()
    if txt.startswith("(") and txt.endswith(")"):
        txt = txt[1:-1]
    return json.loads(txt)

def iso_z(dt):
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:00Z")

def i(x, default=0):
    try:
        return int(float(str(x).replace(",", ".").replace("−", "-")))
    except Exception:
        return default

def signed(n):
    return f"+{n}" if n > 0 else ("−" + str(-n) if n < 0 else "0")

AUTO = []          # automatiska matchrader (news) från den här körningen
NEWS_DAYS = 3      # hur långt bakåt matchrader skapas

def recent(datestr):
    return datestr >= (NOW - timedelta(days=NEWS_DAYS)).date().isoformat()

def add_news(nid, d, who, kind, title, game, summ):
    AUTO.append({"id": nid, "d": d, "who": who, "kind": kind, "title": title, "game": game,
                 "sum": summ, "auto": True})

def outcome(ms, os_, extra=""):
    v = "vann" if ms > os_ else "föll"
    return f"{v} {ms}–{os_}" + (f" {extra}" if extra else "")

def line_title(who, g, a, gwg=False):
    if g + a == 0:
        return f"{who} poänglös"
    t = f"{who} {g}+{a}"
    if gwg:
        t += ", matchvinnare"
    return t

# ---------------------------------------------------------------- KONFIG
HT = {  # HockeyTech (chl.ca, theahl.com)
    "whl": "41b145a848f4bd67",
    "ohl": "f1aa699db3d81487",
    "ahl": "50c2cd9b5e18e390",
}
HT_URL = "https://lscluster.hockeytech.com/feed/index.php"

# n = namnet exakt som i data.json
PROSPECTS = [
    {"n": "Cameron Schmidt", "who": "Schmidt", "src": "ht", "lg": "whl", "team_id": 227, "pid": 29235, "club": "Victoria Royals"},
    {"n": "Jakub Vaněček", "who": "Vaněček", "src": "ht", "lg": "whl", "team_id": 217, "pid": 29955, "club": "Tri-City Americans"},
    {"n": "Ryan Brown", "who": "Brown", "src": "ht", "lg": "ohl", "team_id": 14, "pid": 8920, "club": "London Knights"},
    {"n": "Brandon Gorzynski", "who": "Gorzynski", "src": "ht", "lg": "whl", "team_id": 209, "pid": 29502, "club": "Prince Albert Raiders"},
    {"n": "Mikhail Cherepanov", "who": "Cherepanov", "src": "ht", "lg": "whl", "team_id": 203, "pid": 30657, "club": "Kamloops Blazers"},
    {"n": "Jasper Kuhta", "who": "Kuhta", "src": "ncaa", "ics": "https://umassathletics.com/calendar.ashx/calendar.ics?sport_id=8", "chi": 125877, "club": "UMass"},
    {"n": "Dawson Sharkey", "who": "Sharkey", "src": "ncaa", "ics": "https://nuhuskies.com/calendar.ashx/calendar.ics?sport_id=7", "chi": 128431, "club": "Northeastern"},
    {"n": "William Samuelsson", "who": "Samuelsson", "src": "ncaa", "ics": "https://lssulakers.com/calendar.ashx/calendar.ics?sport_id=5", "chi": 125371, "club": "Lake Superior State"},
    {"n": "George Fegaras", "who": "Fegaras", "src": "ncaa", "ics": "https://cornellbigred.com/calendar.ashx/calendar.ics?sport_id=7", "chi": 58829, "club": "Cornell"},
    {"n": "Atte Joki", "who": "Joki", "src": "liiga", "lpid": 40114901, "team": "HIFK", "club": "HIFK"},
    {"n": "Måns Goos", "who": "Goos", "src": "swe", "series": 20962, "team": "BIK Karlskoga", "goalie": "Goos, Måns", "club": "BIK Karlskoga"},
    {"n": "Anton Emil Wilde Larsen", "who": "Wilde Larsen", "src": "swe", "series": 20964, "team": "Linköping HC", "goalie": "Wilde Larsen, Anton", "club": "Linköping HC J20", "oppsuffix": " J20"},
]
LIIGA_SEASON = 2027
NHL_SEASON = "20262027"
PROSPECT_DAYS = 7
STARS_DAYS = 14

# ---------------------------------------------------------------- HOCKEYTECH
_ht_season = {}

def ht(lg, **params):
    p = {"key": HT[lg], "client_code": lg, "fmt": "json"}
    p.update(params)
    q = "&".join(f"{k}={v}" for k, v in p.items())
    return get_json(f"{HT_URL}?{q}")

def ht_season(lg):
    if lg not in _ht_season:
        seasons = ht(lg, feed="modulekit", view="seasons")["SiteKit"]["Seasons"]
        today = NOW.date().isoformat()
        cand = [s for s in seasons if str(s.get("playoff")) == "0" and "regular" in s.get("season_name", "").lower()
                and s.get("start_date", "") <= today]
        cand.sort(key=lambda s: s.get("start_date", ""), reverse=True)
        _ht_season[lg] = int(cand[0]["season_id"])
    return _ht_season[lg]

_ht_sched = {}

def ht_schedule(lg, team_id):
    k = (lg, str(team_id))
    if k not in _ht_sched:
        sid = ht_season(lg)
        _ht_sched[k] = ht(lg, feed="modulekit", view="schedule", team_id=team_id, season_id=sid)["SiteKit"]["Schedule"]
    return _ht_sched[k]

def ht_side(g, team_id):
    home = str(g["home_team"]) == str(team_id)
    hg, vg = i(g.get("home_goal_count")), i(g.get("visiting_goal_count"))
    me = "home" if home else "visiting"
    op = "visiting" if home else "home"
    st = str(g.get("game_status", ""))
    extra = "efter straffar" if "SO" in st else ("efter förlängning" if "OT" in st else "")
    return {"ms": hg if home else vg, "os": vg if home else hg, "mycity": g.get(f"{me}_team_city") or g.get(f"{me}_team_name"),
            "oppcity": g.get(f"{op}_team_city") or g.get(f"{op}_team_name"),
            "game": f"{g.get('home_team_name')} {hg}–{vg} {g.get('visiting_team_name')}", "extra": extra}

_TZ_ABBR = {"P": "America/Los_Angeles", "M": "America/Denver", "C": "America/Chicago", "E": "America/New_York",
            "A": "America/Halifax"}

def ht_game_time(g):
    # GameDateISO8601 har ibland fel offset (sommartid i november), så räkna
    # själv från lokal tid + tidszonsförkortningen i scheduled_time.
    try:
        dp, st = g["date_played"], g["schedule_time"]
        tzf = str(g.get("timezone", "")).replace("\\/", "/")
        m = re.search(r"\b([PMCEA])[SDC]T\b", str(g.get("scheduled_time", "")).upper())
        if any(k in tzf for k in ("Regina", "Saskatchewan", "Swift")):
            zone = "America/Regina"
        elif m:
            zone = _TZ_ABBR[m.group(1)]
        else:
            zone = tzf
        return datetime.fromisoformat(f"{dp}T{st}").replace(tzinfo=ZoneInfo(zone)).astimezone(UTC)
    except Exception:
        return datetime.fromisoformat(g["GameDateISO8601"]).astimezone(UTC)

def ht_opp(g, team_id):
    home = str(g["home_team"]) == str(team_id)
    side = "visiting" if home else "home"
    name = g.get(f"{side}_team_name") or ""
    city = g.get(f"{side}_team_city") or name
    return home, name, city

def ht_upcoming(lg, team_id, days):
    out = []
    for g in ht_schedule(lg, team_id):
        if str(g.get("final")) == "1":
            continue
        t = ht_game_time(g)
        if NOW - timedelta(hours=3) < t <= NOW + timedelta(days=days):
            home, name, city = ht_opp(g, team_id)
            out.append({"t": iso_z(t), "opp": name, "s": city, "home": home})
    return out

def ht_player(p):
    lg, pid = p["lg"], p["pid"]
    sid = ht_season(lg)
    d = ht(lg, feed="modulekit", view="player", category="seasonstats", player_id=pid)["SiteKit"]["Player"]
    row = [r for r in d.get("regular", []) if str(r.get("season_id")) == str(sid)]
    if not row:
        raise ValueError("ingen säsongsrad")
    # ibland finns både lagrader och en totalrad, eller dubbletter: välj totalrad, annars en rad per lag
    tot = [r for r in row if str(r.get("team_id", "")).strip() in ("", "0") or "total" in str(r.get("team_name", "")).lower()]
    if tot:
        row = tot[:1]
    else:
        row = list({str(r.get("team_id")): r for r in row}.values())
    s = {"gp": 0, "g": 0, "a": 0, "p": 0, "pm": 0, "pim": 0}
    for r in row:
        s["gp"] += i(r.get("games_played")); s["g"] += i(r.get("goals")); s["a"] += i(r.get("assists"))
        s["p"] += i(r.get("points")); s["pm"] += i(r.get("plus_minus")); s["pim"] += i(r.get("penalty_minutes"))
    gl = ht(lg, feed="modulekit", view="player", category="gamebygame", player_id=pid, season_id=sid)["SiteKit"]["Player"].get("games", [])
    try:
        ht_news(p, gl)
    except Exception as e:
        log(f"matchrader {p['n']}: {e}")
    today = NOW.astimezone(ZoneInfo("America/Los_Angeles")).date().isoformat()
    gl = [g for g in gl if g.get("date_played", "9") <= today]
    gl.sort(key=lambda g: (g.get("date_played", ""), str(g.get("id"))))
    last = gl[-5:]
    l5 = {"gp": len(last), "g": sum(i(g.get("goals")) for g in last), "a": sum(i(g.get("assists")) for g in last)}
    l5["p"] = l5["g"] + l5["a"]
    return s, l5

def ht_news(p, gl):
    sched = {str(g.get("id")): g for g in ht_schedule(p["lg"], p["team_id"])}
    logged = {str(g.get("id")) for g in gl}
    for x in gl:
        g = sched.get(str(x.get("id")))
        if not g or str(g.get("final")) != "1" or not recent(g["date_played"]):
            continue
        sd = ht_side(g, p["team_id"])
        ga, aa = i(x.get("goals")), i(x.get("assists"))
        gwg = i(x.get("game_winning_goals")) > 0
        pm = i(x.get("plus_minus", x.get("plusminus")))
        title = f"{line_title(p['who'], ga, aa, gwg)} när {sd['mycity']} {outcome(sd['ms'], sd['os'], sd['extra'])} mot {sd['oppcity']}"
        pim = i(x.get("penalty_minutes"))
        summ = f"{signed(pm)} i plus/minus, {i(x.get('shots'))} skott" + (f", {pim} utvisningsminuter" if pim else "") + "."
        add_news(f"{g['date_played']}-{p['who']}-{g['id']}", g["date_played"], p["n"], "hl" if ga + aa else "news", title, sd["game"], summ)
    # lagets färdiga matcher där spelaren saknas i matchloggen (minst 10 h efter start)
    for gid, g in sched.items():
        if str(g.get("final")) != "1" or gid in logged or not recent(g["date_played"]):
            continue
        if ht_game_time(g) > NOW - timedelta(hours=10):
            continue
        sd = ht_side(g, p["team_id"])
        add_news(f"{g['date_played']}-{p['who']}-{gid}", g["date_played"], p["n"], "out",
                 f"{p['who']} inte med när {sd['mycity']} {outcome(sd['ms'], sd['os'], sd['extra'])} mot {sd['oppcity']}",
                 sd["game"], "Fanns inte i matchprotokollet. Orsaken framgår inte av ligans data – se Prospekt-radarn.")

# ---------------------------------------------------------------- NCAA
def ics_events(url):
    txt = get(url).text.replace("\r\n", "\n")
    txt = re.sub(r"\n[ \t]", "", txt)  # avveckla vikta rader
    evs = []
    for block in txt.split("BEGIN:VEVENT")[1:]:
        ev = {}
        for line in block.split("\n"):
            if ":" in line:
                k, v = line.split(":", 1)
                ev[k.split(";")[0]] = v.replace("\\,", ",").replace("\\;", ";").replace("&amp;", "&")
        evs.append(ev)
    return evs

def clean_ncaa_opp(x):
    x = re.split(r" - |\s\|\s", x)[0]
    x = re.sub(r"^\(?#?\d+\)?\s+", "", x.strip())
    x = re.sub(r"\s*\(.*?\)\s*$", "", x)
    return x.strip()

def short_ncaa(x):
    s = re.sub(r"^(The )?University of ", "", x)
    s = re.sub(r"\s+(University|College)$", "", s)
    s = re.sub(r"\s+(Huskies|Skyhawks|Friars|Beavers|Golden Knights|Saints|Bears|Big Red)$", "", s)
    return s.strip()

def ncaa_upcoming(url, days):
    out, seen = [], set()
    for ev in ics_events(url):
        uid = ev.get("UID")
        if uid in seen:
            continue
        seen.add(uid)
        ds = ev.get("DTSTART", "")
        if not re.match(r"^\d{8}T\d{6}Z$", ds):
            continue  # saknar klockslag – hoppa hellre över än att gissa
        t = datetime.strptime(ds, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        if not (NOW - timedelta(hours=3) < t <= NOW + timedelta(days=days)):
            continue
        summ = re.sub(r"^\[[WLT]\]\s*", "", ev.get("SUMMARY", "")).replace("  ", " ")
        m = re.search(r"\s(vs\.?|at)\s+(.*)$", summ)
        if not m:
            continue
        opp = clean_ncaa_opp(m.group(2))
        out.append({"t": iso_z(t), "opp": opp, "s": short_ncaa(opp), "home": m.group(1).startswith("vs")})
    return out

def table_rows(soup):
    for tr in soup.find_all("tr"):
        if tr.find("table"):
            continue  # yttre layoutrad med en nästlad tabell
        cells = [re.sub(r"\s+", " ", c.get_text(" ", strip=True).replace("\xa0", " ")
                        .replace("‑", "-").replace("−", "-").replace("–", "-")).strip()
                 for c in tr.find_all(["td", "th"])]
        yield tr, cells

NCAA_LOG = {}

def ncaa_news(p):
    for ymd, ga, aa, cells in NCAA_LOG.get(p["chi"], []):
        d = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:]}"
        if not recent(d):
            continue
        opp_raw = cells[1] if len(cells) > 1 else ""
        away = opp_raw.lower().startswith("at ")
        opp = re.sub(r"^(at|vs\.?)\s+", "", opp_raw, flags=re.I).strip()
        res = next((c for c in cells if re.match(r"^[WLT]\s*\d+-\d+", c)), "")
        m = re.match(r"^([WLT])\s*(\d+)-(\d+)\s*(.*)$", res)
        pm = cells[-1] if re.match(r"^-?\d+$", cells[-1]) else "0"
        shots = cells[-2] if re.match(r"^\d+$", cells[-2]) else "0"
        if m:
            ms, os_ = int(m.group(2)), int(m.group(3))
            extra = "efter förlängning" if "OT" in m.group(4).upper() else ""
            res_txt = f"spelade {ms}–{os_}" if m.group(1) == "T" else outcome(ms, os_, extra)
            game = f"{opp} {os_}–{ms} {p['club']}" if away else f"{p['club']} {ms}–{os_} {opp}"
        else:
            res_txt, game = "spelade", f"{p['club']} – {opp}"
        title = f"{line_title(p['who'], ga, aa)} när {p['club']} {res_txt} mot {opp}"
        add_news(f"{d}-{p['who']}-{re.sub(r'[^A-Za-z]', '', opp)[:12]}", d, p["n"], "hl" if ga + aa else "news", title, game,
                 f"{signed(i(pm))} i plus/minus, {i(shots)} skott.")

def ncaa_player(chi_id):
    html = get(f"https://collegehockeyinc.com/players/career/{chi_id}").text
    soup = BeautifulSoup(html, "html.parser")
    season = None
    games = {}
    for tr, cells in table_rows(soup):
        if not cells:
            continue
        if season is None and re.match(r"^\s*2026.27\b", cells[0]) and len(cells) >= 11:
            nums = cells[-10:]
            if all(re.match(r"^-?\d+$", c or "x") for c in nums):
                season = {"gp": i(nums[0]), "g": i(nums[1]), "a": i(nums[2]), "p": i(nums[3]),
                          "pim": i(nums[7]), "pm": i(nums[9])}
        a = tr.find("a", href=re.compile(r"/box/final/(\d{8})/"))
        if a and len(cells) >= 7:
            m = re.search(r"/box/final/(\d{8})/([^/]+)/([^/]+)", a["href"])
            g, as_, pts = cells[-6], cells[-5], cells[-4]
            if re.match(r"^\d+$", g) and re.match(r"^\d+$", as_):
                games[m.group(0)] = (m.group(1), i(g), i(as_), cells)
    if season is None:
        raise ValueError("hittade ingen 2026-27-rad")
    allg = sorted(games.values(), key=lambda x: x[0])
    gl = allg[-5:]
    l5 = {"gp": len(gl), "g": sum(x[1] for x in gl), "a": sum(x[2] for x in gl)}
    NCAA_LOG[chi_id] = allg
    l5["p"] = l5["g"] + l5["a"]
    return season, l5

# ---------------------------------------------------------------- LIIGA
_liiga_games = None

def liiga_games():
    global _liiga_games
    if _liiga_games is None:
        _liiga_games = get_json(f"https://liiga.fi/api/v2/games?tournament=runkosarja&season={LIIGA_SEASON}")
    return _liiga_games

def liiga_team_games(team):
    return [g for g in liiga_games() if team in (g["homeTeam"].get("teamName"), g["awayTeam"].get("teamName"))]

def liiga_upcoming(team, days):
    out = []
    for g in liiga_team_games(team):
        if g.get("ended"):
            continue
        t = datetime.fromisoformat(g["start"].replace("Z", "+00:00"))
        if NOW - timedelta(hours=3) < t <= NOW + timedelta(days=days):
            home = g["homeTeam"]["teamName"] == team
            opp = (g["awayTeam"] if home else g["homeTeam"])["teamName"]
            out.append({"t": iso_z(t), "opp": opp, "s": opp, "home": home})
    return out

def liiga_player(p):
    info = get_json(f"https://liiga.fi/api/v2/players/info/{p['lpid']}")
    rows = [r for r in info.get("historical", {}).get("regular", [])
            if r.get("season") == LIIGA_SEASON and str(r.get("tournament", "")).upper() == "RUNKOSARJA"]
    if not rows:
        raise ValueError("ingen säsongsrad")
    s = {"gp": sum(i(r.get("games")) for r in rows), "g": sum(i(r.get("goals")) for r in rows),
         "a": sum(i(r.get("assists")) for r in rows), "p": sum(i(r.get("points")) for r in rows),
         "pm": sum(i(r.get("plusMinus")) for r in rows), "pim": sum(i(r.get("penaltyMinutes")) for r in rows),
         "toi": sum(i(r.get("timeOnIce")) for r in rows), "played": sum(i(r.get("playedGames")) for r in rows)}
    l5 = None
    try:
        ended = sorted([g for g in liiga_team_games(p["team"]) if g.get("ended")], key=lambda g: g["start"])[-5:]
        l5 = {"gp": 0, "g": 0, "a": 0}
        for g in ended:
            st = get_json(f"https://liiga.fi/api/v2/games/stats/{LIIGA_SEASON}/{g['id']}")
            found = False
            gg = aa = pm = toi = 0
            for side in ("homeTeam", "awayTeam"):
                for per in st.get(side, []) or []:
                    for ps in per.get("periodPlayerStats", []) or []:
                        if ps.get("playerId") == p["lpid"]:
                            found = True
                            q = ps.get("period", {})
                            gg += i(q.get("goals")); aa += i(q.get("assists"))
                            pm += i(q.get("plusminus")); toi += i(q.get("timeofice"))
            if found:
                l5["gp"] += 1; l5["g"] += gg; l5["a"] += aa
            try:
                liiga_news(p, g, found, gg, aa, pm, toi)
            except Exception as e:
                log(f"Liiga matchrad: {e}")
        l5["p"] = l5["g"] + l5["a"]
    except Exception as e:
        log(f"Liiga l5: {e}")
    return s, l5

def liiga_news(p, g, found, ga, aa, pm, toi):
    t = datetime.fromisoformat(g["start"].replace("Z", "+00:00")).astimezone(ZoneInfo("Europe/Helsinki"))
    d = t.date().isoformat()
    if not recent(d):
        return
    home = g["homeTeam"]["teamName"] == p["team"]
    me, op = (g["homeTeam"], g["awayTeam"]) if home else (g["awayTeam"], g["homeTeam"])
    ft = str(g.get("finishedType", "")).upper()
    extra = "efter straffar" if ("SHOT" in ft or "PENALTY" in ft) else ("efter förlängning" if "OVERTIME" in ft else "")
    res = outcome(i(me.get("goals")), i(op.get("goals")), extra)
    game = f"{g['homeTeam']['teamName']} {i(g['homeTeam'].get('goals'))}–{i(g['awayTeam'].get('goals'))} {g['awayTeam']['teamName']}"
    nid = f"{d}-{p['who']}-{g['id']}"
    if not found:
        add_news(nid, d, p["n"], "out", f"{p['who']} inte med när {p['team']} {res} mot {op['teamName']}", game,
                 "Fanns inte i matchens spelarstatistik. Orsaken framgår inte – se Prospekt-radarn.")
        return
    mm, ss = divmod(toi, 60)
    add_news(nid, d, p["n"], "hl" if ga + aa else "news",
             f"{line_title(p['who'], ga, aa)} när {p['team']} {res} mot {op['teamName']}", game,
             f"{mm}:{ss:02d} istid, {signed(pm)} i plus/minus.")

# ---------------------------------------------------------------- SWEHOCKEY
def swe_short(x):
    x = re.sub(r"\b(IK|IF|HC|HK|BK|AIF|IS|HF|SK|HC|BIK|Hockey|Lakers|IBK)\b", "", x)
    return re.sub(r"\s+", " ", x).strip() or x

SWE_PLAYED = {}

def swe_news(p, entry, s):
    raw = {"gpi": s["gp"], "svs": s.get("svs", 0), "ga": s.get("ga", 0), "w": s["w"], "l": s["l"]}
    prev = (entry or {}).get("raw")
    if entry is not None:
        entry["raw"] = raw
    if not prev or raw["gpi"] <= prev.get("gpi", raw["gpi"]):
        return
    played = [g for g in SWE_PLAYED.get((p["series"], p["team"]), []) if g["t"] < NOW]
    if not played:
        return
    g = max(played, key=lambda g: g["t"])
    d = g["t"].date().isoformat()
    if not recent(d):
        return
    home = p["team"] in g["h"]
    ms, os_ = (g["hs"], g["as"]) if home else (g["as"], g["hs"])
    opp = g["a"] if home else g["h"]
    dsv, dga = raw["svs"] - prev.get("svs", 0), raw["ga"] - prev.get("ga", 0)
    one = raw["gpi"] - prev["gpi"] == 1
    won = raw["w"] > prev.get("w", 0)
    summ = (f"{dsv} räddningar, {dga} insläppta mål." if one and dsv >= 0 and dga >= 0 else
            f"Har stått {raw['gpi'] - prev['gpi']} matcher sedan förra uppdateringen.")
    clubshort = swe_short(p["club"].replace(" J20", "")) or p["club"]
    title = f"{p['who']} stod när {clubshort} {outcome(ms, os_, 'efter förlängning' if g['ot'] else '')} mot {swe_short(opp)}"
    good = one and dsv + dga > 0 and dsv / (dsv + dga) >= 0.92
    add_news(f"{d}-{p['who']}-{re.sub(r'[^A-Za-z]', '', opp)[:10]}", d, p["n"], "hl" if (won or good) else "news", title,
             f"{g['h']} {g['hs']}–{g['as']} {g['a']}", summ)

def swe_upcoming(series, team, days, suffix=""):
    html = get(f"https://stats.swehockey.se/ScheduleAndResults/Schedule/{series}").text
    soup = BeautifulSoup(html, "html.parser")
    out, cur_date = [], None
    SWE_PLAYED[(series, team)] = played = []
    for tr, cells in table_rows(soup):
        joined = " | ".join(cells)
        m = re.search(r"(\d{4}-\d{2}-\d{2})", joined)
        if m:
            cur_date = m.group(1)
        if team not in joined or not cur_date:
            continue
        game = next((c for c in cells if " - " in c and team in c), None)
        tm = re.search(r"\b(\d{1,2}:\d{2})\b", joined)
        if not game or not tm:
            continue
        h, a = [x.strip() for x in game.split(" - ", 1)]
        t = datetime.fromisoformat(f"{cur_date}T{tm.group(1).zfill(5)}").replace(tzinfo=STHLM)
        res = next((c for c in cells if re.match(r"^\d+ - \d+$", c)), None)
        if res:
            hs, as_ = [int(x) for x in res.split(" - ")]
            per = next((c for c in cells if c.startswith("(")), "")
            played.append({"t": t, "h": h, "a": a, "hs": hs, "as": as_, "ot": per.count(",") >= 3})
            continue  # redan spelad
        if NOW - timedelta(hours=3) < t <= NOW + timedelta(days=days):
            home = team in h
            opp = a if home else h
            out.append({"t": iso_z(t), "opp": opp + suffix, "s": swe_short(opp), "home": home})
    return out

def swe_goalie(series, name):
    html = get(f"https://stats.swehockey.se/Players/Statistics/LeadingGoaliesSVS/{series}").text
    soup = BeautifulSoup(html, "html.parser")
    header = None
    for tr, cells in table_rows(soup):
        if "GPI" in cells and "GAA" in cells:
            header = cells
            continue
        if header and any(name in c for c in cells):
            off = len(cells) - len(header)
            col = lambda k: cells[header.index(k) + off]
            svp = float(col("SVS%").replace(",", ".")) / 100
            return {"gp": i(col("GPI")), "w": i(col("W")), "l": i(col("L")),
                    "gaa": round(float(col("GAA").replace(",", ".")), 2), "sv": round(svp, 3), "so": i(col("SO")),
                    "svs": i(col("SVS")) if "SVS" in header else 0, "ga": i(col("GA")) if "GA" in header else 0}
    raise ValueError(f"{name} saknas i målvaktsstatistiken")

# ---------------------------------------------------------------- NHL / DALLAS
def nhl_games():
    return get_json(f"https://api-web.nhle.com/v1/club-schedule-season/DAL/{NHL_SEASON}")["games"]

def nhl_team_name(t):
    return f"{t.get('placeName', {}).get('default', '')} {t.get('commonName', {}).get('default', '')}".strip()

def nhl_upcoming(games, days):
    out = []
    for g in games:
        if g.get("gameType") != 2 or g.get("gameState") in ("OFF", "FINAL"):
            continue
        t = datetime.fromisoformat(g["startTimeUTC"].replace("Z", "+00:00"))
        if NOW - timedelta(hours=3) < t <= NOW + timedelta(days=days):
            home = g["homeTeam"]["abbrev"] == "DAL"
            o = g["awayTeam"] if home else g["homeTeam"]
            out.append({"team": "dallas", "t": iso_z(t), "opp": nhl_team_name(o),
                        "s": o.get("placeName", {}).get("default", ""), "home": home})
    return out

def fmt_scorers(lst):
    order, cnt, tags = [], {}, {}
    for name, tag in lst:
        if name not in cnt:
            order.append(name); cnt[name] = 0; tags[name] = []
        cnt[name] += 1
        if tag:
            tags[name].append(tag)
    res = []
    for n in order:
        s = n + (f" {cnt[n]}" if cnt[n] > 1 else "")
        if tags[n]:
            s += " (" + ", ".join(dict.fromkeys(tags[n])) + ")"
        res.append(s)
    return res

def nhl_result_doc(g):
    gid = g["id"]
    land = get_json(f"https://api-web.nhle.com/v1/gamecenter/{gid}/landing")
    box = get_json(f"https://api-web.nhle.com/v1/gamecenter/{gid}/boxscore")
    home = g["homeTeam"]["abbrev"] == "DAL"
    me, op = (g["homeTeam"], g["awayTeam"]) if home else (g["awayTeam"], g["homeTeam"])
    ms, os_ = i(me.get("score")), i(op.get("score"))
    lpt = (g.get("gameOutcome") or {}).get("lastPeriodType") or land.get("periodDescriptor", {}).get("periodType", "REG")
    res = ("W" if ms > os_ else "L") if lpt == "REG" else (("OT" if lpt == "OT" else "SO") + ("W" if ms > os_ else "L"))
    sc, osc = [], []
    for per in land.get("summary", {}).get("scoring", []):
        ptype = per.get("periodDescriptor", {}).get("periodType")
        for gl in per.get("goals", []):
            name = f"{gl.get('firstName', {}).get('default', '')} {gl.get('lastName', {}).get('default', '')}".strip()
            tag = {"pp": "PP", "sh": "SH"}.get(gl.get("strength"))
            if ptype == "OT":
                tag = "OT"
            if ptype == "SO":
                continue
            if gl.get("goalModifier") == "empty-net":
                tag = "EN"
            (sc if gl.get("teamAbbrev", {}).get("default") == "DAL" else osc).append((name, tag))
    note = ""
    try:
        side = "homeTeam" if home else "awayTeam"
        gs = [x for x in box["playerByGameStats"][side]["goalies"] if x.get("shotsAgainst")]
        note = ", ".join(f"{x['name']['default']} {i(x.get('saves'))} räddningar" for x in gs)
    except Exception:
        pass
    date = g.get("gameDate")
    oppname = nhl_team_name(op)
    return {"team": "dallas", "d": date, "title": f"Dallas Stars {ms}–{os_} {oppname}", "res": res,
            "sc": fmt_scorers(sc), "note": note}

def ahl_result_doc(g, team_id):
    lg = "ahl"
    gs = ht(lg, feed="gc", tab="gamesummary", game_id=g["id"])["GC"]["Gamesummary"]
    home = str(g["home_team"]) == str(team_id)
    hg, vg = i(g.get("home_goal_count")), i(g.get("visiting_goal_count"))
    ms, os_ = (hg, vg) if home else (vg, hg)
    st = str(g.get("game_status", ""))
    res = "W" if ms > os_ else "L"
    if "SO" in st:
        res = "SO" + res
    elif "OT" in st:
        res = "OT" + res
    sc = []
    for gl in gs.get("goals", []) or []:
        if str(gl.get("team_id")) != str(team_id):
            continue
        p = gl.get("goal_scorer") or {}
        name = f"{p.get('first_name', '')} {p.get('last_name', '')}".strip()
        tag = "PP" if str(gl.get("power_play")) == "1" else ("SH" if str(gl.get("short_handed")) == "1" else None)
        if str(gl.get("empty_net")) == "1":
            tag = "EN"
        sc.append((name, tag))
    _, oppname, _ = ht_opp(g, team_id)
    return {"team": "texas", "d": g["date_played"], "title": f"Texas Stars {ms}–{os_} {oppname}", "res": res,
            "sc": fmt_scorers(sc), "note": ""}

# ---------------------------------------------------------------- DAGENS STÖRSTA NYHETER (SVT)
# En nyhet per händelse: rubriker som delar två eller fler "tunga" ord räknas som samma sak.
SVT_META = re.compile(r"^(senaste nytt|just nu|live|direkt|minut för minut|tipsa)\b|så sänder svt|se hela|sändningstider", re.I)
SVT_STOP = set("och att det som för med till på av den har inte ett en om är vid efter så nu här kan blir ska vill från sina sitt sin över under efter mellan också hela inför detta efter säger enligt måndagen tisdagen onsdagen torsdagen fredagen lördagen söndagen samtidigt därför eftersom mycket flera några många andra första innan redan kommer kunde skulle måste ville blev fått gjort sedan just".split())
def topic_words(title):
    return {w for w in re.findall(r"[a-zåäöéü]{4,}", title.lower()) if w not in SVT_STOP}

def svt_top(n=5):
    html = get("https://www.svt.se/").text
    soup = BeautifulSoup(html, "html.parser")
    seen, links = set(), []
    for a in soup.find_all("a", href=True):
        h = a["href"].split("?")[0].split("#")[0]
        if h.startswith("https://www.svt.se"):
            h = h[len("https://www.svt.se"):]
        m = re.match(r"^/nyheter/([a-z-]+)/[a-z0-9-]{8,}$", h)
        if not m or m.group(1) in ("lokalt", "om", "amnesord", "svtforum", "granskning-om", "video"):
            continue
        if h in seen:
            continue
        seen.add(h)
        links.append((h, m.group(1)))
        if len(links) >= n + 25:
            break
    out, taken, per_sec = [], [], {}
    for h, sec in links:
        if len(out) >= n:
            break
        if per_sec.get(sec, 0) >= 2:       # högst två per avdelning (inrikes, utrikes, …) så det blir variation
            continue
        try:
            art = BeautifulSoup(get("https://www.svt.se" + h).text, "html.parser")
            def meta(prop):
                m = art.find("meta", attrs={"property": prop}) or art.find("meta", attrs={"name": prop})
                return (m.get("content") or "").strip() if m else ""
            title = re.sub(r"\s*\|\s*SVT Nyheter\s*$", "", meta("og:title"))
            if not title or (meta("og:type") and meta("og:type") != "article"):
                continue
            if SVT_META.search(title):          # sändningstider, "senaste nytt"-sidor m.m.
                continue
            w = topic_words(title)
            if any(len(w & prev) >= 2 for prev in taken):   # samma händelse som en redan vald nyhet
                continue
            taken.append(w)
            per_sec[sec] = per_sec.get(sec, 0) + 1
            out.append({"t": title, "sum": meta("og:description"), "url": "https://www.svt.se" + h, "src": "SVT Nyheter"})
        except Exception as e:
            log(f"SVT-artikel {h}: {e}")
    return out

def omni_top(n=4):
    """Toppnyheter från Omni (ingen RSS – läser förstasidan och artiklarnas og-taggar)."""
    html = get("https://omni.se/").text
    soup = BeautifulSoup(html, "html.parser")
    seen, links = set(), []
    for a in soup.find_all("a", href=True):
        h = a["href"].split("?")[0].split("#")[0]
        if h.startswith("https://omni.se"):
            h = h[len("https://omni.se"):]
        if not re.match(r"^/[a-z0-9-]{8,}/a/[A-Za-z0-9]{4,}$", h) or h in seen:
            continue
        seen.add(h)
        links.append(h)
        if len(links) >= n + 10:
            break
    log(f"Omni: {len(links)} artikellänkar på förstasidan")
    out = []
    for h in links:
        if len(out) >= n:
            break
        try:
            art = BeautifulSoup(get("https://omni.se" + h).text, "html.parser")
            def meta(prop):
                m = art.find("meta", attrs={"property": prop}) or art.find("meta", attrs={"name": prop})
                return (m.get("content") or "").strip() if m else ""
            title = re.sub(r"\s*[|–-]\s*Omni\s*$", "", meta("og:title"))
            if not title or SVT_META.search(title):
                continue
            out.append({"t": title, "sum": meta("og:description"), "url": "https://omni.se" + h, "src": "Omni"})
        except Exception as e:
            log(f"Omni-artikel {h}: {e}")
    return out

def mix_top(svt, omni, n=5):
    """Varvar SVT och Omni och tar bort nyheter om samma händelse."""
    out, taken = [], []
    for i in range(max(len(svt), len(omni))):
        for src in (svt, omni):
            if i < len(src) and len(out) < n:
                # ordstammar (6 tecken) ur rubrik+ingress: "regeringen"/"regeringsfrågan" räknas som samma ord
                w = {x[:6] for x in topic_words(src[i]["t"] + " " + src[i].get("sum", ""))}
                if any(len(w & prev) >= 2 for prev in taken):   # samma händelse som en redan vald nyhet
                    continue
                taken.append(w)
                out.append(src[i])
    return out

# ---------------------------------------------------------------- TETT PÅ
# Norska spelare utanför Dallas-organisationen som Pär följer. Bara säsongsstatistik
# och senaste matchraden (ingen matchkalender). NHL via api-web.nhle.com, AHL via
# HockeyTech, SHL via stats.swehockey.se.
import unicodedata

TETT = [
    {"n": "Michael Brandsegg-Nygård", "who": "Brandsegg-Nygård", "org": "Detroit", "nhl": 8484837, "ahl": "Grand Rapids"},
    {"n": "Stian Solberg", "who": "Solberg", "org": "Anaheim", "nhl": 8484859, "ahl": "San Diego"},
    {"n": "Noah Steen", "who": "Steen", "org": "Tampa Bay", "nhl": 8485091, "ahl": "Syracuse"},
    {"n": "Petter Vesterheim", "who": "Vesterheim", "org": "Malmö", "shl": "Malmö"},
]

def fold(x):
    x = unicodedata.normalize("NFKD", str(x)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]", "", x)

def nhl_player_id(t):
    try:
        r = get_json("https://search.d3.nhle.com/api/v1/search/player?culture=en-us&limit=20&q="
                     + requests.utils.quote(t["n"].split()[-1]))
        for x in r:
            if fold(x.get("name", "")) == fold(t["n"]) or fold(t["n"]) in fold(x.get("name", "")):
                return int(x["playerId"])
        log(f"Tett på: hittade inte {t['n']} i NHL-sökningen ({[x.get('name') for x in r][:5]})")
    except Exception as e:
        log(f"Tett på: NHL-sökning {t['n']}: {e}")
    return t.get("nhl")

NHL_AHL = {}

def tett_nhl(t, pid):
    land = get_json(f"https://api-web.nhle.com/v1/player/{pid}/landing")
    name = f"{land.get('firstName', {}).get('default', '')} {land.get('lastName', {}).get('default', '')}"
    if fold(t["n"].split()[-1]) not in fold(name):
        raise ValueError(f"fel spelare för id {pid}: {name}")
    rows = []
    for r in land.get("seasonTotals", []):
        if str(r.get("season")) == NHL_SEASON and r.get("gameTypeId") == 2 and r.get("leagueAbbrev") == "NHL":
            rows.append({"lg": "NHL", "team": (r.get("teamName") or {}).get("default", ""), "gp": i(r.get("gamesPlayed")),
                         "g": i(r.get("goals")), "a": i(r.get("assists")), "p": i(r.get("points")), "pm": i(r.get("plusMinus"))})
    NHL_AHL[t["n"]] = [{"lg": "AHL", "team": (r.get("teamName") or {}).get("default", ""), "gp": i(r.get("gamesPlayed")),
                        "g": i(r.get("goals")), "a": i(r.get("assists")), "p": i(r.get("points")), "pm": i(r.get("plusMinus"))}
                       for r in land.get("seasonTotals", [])
                       if str(r.get("season")) == NHL_SEASON and r.get("gameTypeId") == 2 and r.get("leagueAbbrev") == "AHL"]
    last = None
    if rows and rows[0]["gp"]:
        gl = get_json(f"https://api-web.nhle.com/v1/player/{pid}/game-log/{NHL_SEASON}/2").get("gameLog", [])
        if gl:
            x = max(gl, key=lambda g: g.get("gameDate", ""))
            opp = x.get("opponentAbbrev", "")
            vs = "mot " + opp
            try:
                b = get_json(f"https://api-web.nhle.com/v1/gamecenter/{x['gameId']}/boxscore")
                me, op = (b["homeTeam"], b["awayTeam"]) if x.get("homeRoadFlag") == "H" else (b["awayTeam"], b["homeTeam"])
                ms, os_ = i(me.get("score")), i(op.get("score"))
                extra = {"OT": " efter förl.", "SO": " efter straffar"}.get((b.get("gameOutcome") or {}).get("lastPeriodType"), "")
                vs = f"{'vinst' if ms > os_ else 'förlust'} {ms}–{os_}{extra} mot {(op.get('placeName') or {}).get('default') or opp}"
            except Exception as e:
                log(f"Tett på NHL-resultat {x.get('gameId')}: {e}")
            last = {"d": x.get("gameDate"), "lg": "NHL", "g": i(x.get("goals")), "a": i(x.get("assists")),
                    "pm": i(x.get("plusMinus")), "vs": vs}
    return rows, last

_ahl_teams = None

def ahl_team_id(city):
    global _ahl_teams
    if _ahl_teams is None:
        sid = ht_season("ahl")
        d = ht("ahl", feed="modulekit", view="teamsbyseason", season_id=sid)["SiteKit"]
        _ahl_teams = d.get("Teamsbyseason") or d.get("TeamsBySeason") or []
    for tm in _ahl_teams:
        if fold(city) in fold(tm.get("name", "")) or fold(city) in fold(tm.get("city", "")):
            return int(tm["id"])
    raise ValueError(f"AHL-lag {city} hittades inte")

def ahl_pid(team_id, name):
    sid = ht_season("ahl")
    d = ht("ahl", feed="modulekit", view="roster", team_id=team_id, season_id=sid)["SiteKit"]
    roster = []
    def flat(x):
        if isinstance(x, dict):
            if "player_id" in x or "last_name" in x:
                roster.append(x)
            else:
                for v in x.values():
                    flat(v)
        elif isinstance(x, list):
            for v in x:
                flat(v)
    flat(d.get("Roster") or [])
    last = fold(name.split()[-1])
    for r in roster:
        full = fold(f"{r.get('first_name', '')}{r.get('last_name', '')}") or fold(r.get("name", ""))
        if last and last in full:
            return int(r.get("player_id") or r.get("id"))
    return None

def tett_ahl(t):
    tid = ahl_team_id(t["ahl"])
    pid = ahl_pid(tid, t["n"])
    if not pid:
        return None, None
    sid = ht_season("ahl")
    d = ht("ahl", feed="modulekit", view="player", category="seasonstats", player_id=pid)["SiteKit"]["Player"]
    row = [r for r in d.get("regular", []) if str(r.get("season_id")) == str(sid)]
    tot = [r for r in row if str(r.get("team_id", "")).strip() in ("", "0") or "total" in str(r.get("team_name", "")).lower()]
    row = tot[:1] if tot else list({str(r.get("team_id")): r for r in row}.values())
    if not row:
        return [], None
    s = {"lg": "AHL", "team": row[0].get("team_name") or t["ahl"], "gp": 0, "g": 0, "a": 0, "p": 0, "pm": 0}
    for r in row:
        s["gp"] += i(r.get("games_played")); s["g"] += i(r.get("goals")); s["a"] += i(r.get("assists"))
        s["p"] += i(r.get("points")); s["pm"] += i(r.get("plus_minus"))
    last = None
    gl = ht("ahl", feed="modulekit", view="player", category="gamebygame", player_id=pid, season_id=sid)["SiteKit"]["Player"].get("games", [])
    today = NOW.astimezone(ZoneInfo("America/Los_Angeles")).date().isoformat()
    gl = [g for g in gl if g.get("date_played", "9") <= today]
    if gl:
        x = max(gl, key=lambda g: (g.get("date_played", ""), str(g.get("id"))))
        sched = {str(g.get("id")): g for g in ht_schedule("ahl", tid)}
        g = sched.get(str(x.get("id")))
        if g:
            sd = ht_side(g, tid)
            vs = f"{'vinst' if sd['ms'] > sd['os'] else 'förlust'} {sd['ms']}–{sd['os']} mot {sd['oppcity']}"
        else:
            vs = ""
        last = {"d": x.get("date_played"), "lg": "AHL", "g": i(x.get("goals")), "a": i(x.get("assists")),
                "pm": i(x.get("plus_minus", x.get("plusminus"))), "vs": vs}
    return [s], last

_shl_series = None

def shl_series():
    global _shl_series
    if _shl_series:
        return _shl_series
    for sid in (20961, 20963, 20960, 20965, 20959, 20958, 20966):
        try:
            html = get(f"https://stats.swehockey.se/ScheduleAndResults/Schedule/{sid}").text
        except Exception:
            continue
        title = BeautifulSoup(html, "html.parser").title
        tt = title.get_text(" ", strip=True) if title else ""
        if re.search(r"\bSHL\b", tt) and "Malmö" in html and "J20" not in tt and "Dam" not in tt:
            _shl_series = sid
            log(f"Tett på: SHL-serie {sid} ({tt[:60]})")
            return sid
    raise ValueError("hittade inte SHL-serien på stats.swehockey.se")

def shl_games(sid, team):
    """Lagets spelade matcher: [(datum, game_id, hemma, borta, hs, as)]."""
    html = get(f"https://stats.swehockey.se/ScheduleAndResults/Schedule/{sid}").text
    soup = BeautifulSoup(html, "html.parser")
    out, cur = [], None
    for tr, cells in table_rows(soup):
        joined = " | ".join(cells)
        m = re.search(r"(\d{4}-\d{2}-\d{2})", joined)
        if m:
            cur = m.group(1)
        if team not in joined or not cur:
            continue
        a = tr.find("a", href=re.compile(r"/Game/Events/\d+"))
        res = next((c for c in cells if re.match(r"^\d+ - \d+$", c)), None)
        game = next((c for c in cells if " - " in c and team in c), None)
        if not a or not res or not game:
            continue
        gid = re.search(r"/Game/Events/(\d+)", a["href"]).group(1)
        h, aw = [x.strip() for x in game.split(" - ", 1)]
        hs, as_ = [int(x) for x in res.split(" - ")]
        out.append((cur, gid, h, aw, hs, as_))
    return out

def shl_player_game(gid, last_name):
    """(spelade, mål, assist) för spelaren i en match, ur matchens händelser och laguppställning."""
    ev = get(f"https://stats.swehockey.se/Game/Events/{gid}").text
    lu = get(f"https://stats.swehockey.se/Game/LineUps/{gid}").text
    played = last_name in BeautifulSoup(lu, "html.parser").get_text(" ")
    g = a = 0
    for tr, cells in table_rows(BeautifulSoup(ev, "html.parser")):
        txt = " | ".join(cells)
        # bara riktiga mål (inte straffläggning): "2-1 (EQ)", "(PP1)", "(SH)", "(PS)" …
        if last_name not in txt or not re.search(r"\b\d+-\d+ \((EQ|PP|SH|PS|EN|GWG)", txt):
            continue
        # målrad: "… | 2 - 1 | PP1 | 13. Vesterheim, Petter | 22. X, Y 45. Z, W | …"
        names = re.findall(r"\d+\.\s*([^,|]+),", txt)
        if names and last_name in names[0]:
            g += 1; played = True
        elif any(last_name in n for n in names[1:3]):
            a += 1; played = True
    return played, g, a

def tett_shl(t, prev):
    sid = shl_series()
    last_name = t["n"].split()[-1]
    cache = dict((prev or {}).get("c2") or {})
    games = shl_games(sid, t["shl"])
    new = 0
    for d, gid, h, aw, hs, as_ in games:
        if gid in cache:
            continue
        try:
            pl, g, a = shl_player_game(gid, last_name)
            cache[gid] = [d, 1 if pl else 0, g, a]
            new += 1
        except Exception as e:
            log(f"SHL-match {gid}: {e}")
    s = {"lg": "SHL", "team": t["shl"], "gp": 0, "g": 0, "a": 0, "p": 0, "pm": None}
    for v in cache.values():
        s["gp"] += v[1]; s["g"] += v[2]; s["a"] += v[3]
    s["p"] = s["g"] + s["a"]
    last = None
    mine = [x for x in games if cache.get(x[1], [0, 0])[1]]
    if mine:
        d, gid, h, aw, hs, as_ = max(mine, key=lambda x: x[0])
        home = t["shl"] in h
        ms, os_ = (hs, as_) if home else (as_, hs)
        c = cache[gid]
        last = {"d": d, "lg": "SHL", "g": c[2], "a": c[3], "pm": None,
                "vs": f"{'vinst' if ms > os_ else 'förlust'} {ms}–{os_} mot {swe_short(aw if home else h)}"}
    log(f"Tett på SHL: {len(games)} Malmö-matcher, {new} nya hämtade")
    return [s], last, cache

def tett_all(data):
    old = {x["n"]: x for x in data.get("tett", [])}
    out = []
    for t in TETT:
        prev = old.get(t["n"])
        rows, lasts, ok, shl_cache = [], [], True, None
        try:
            if t.get("nhl"):
                try:
                    r, l = tett_nhl(t, nhl_player_id(t))
                    rows += r; lasts += [l] if l else []
                except Exception as e:
                    log(f"FEL Tett på NHL {t['n']}: {e}"); ok = False
            if t.get("ahl"):
                try:
                    r, l = tett_ahl(t)
                    if r is None:  # inte i AHL-truppen nu: ta AHL-raden från NHL:s spelarsida
                        r = NHL_AHL.get(t["n"], [])
                    rows += r; lasts += [l] if l else []
                except Exception as e:
                    log(f"FEL Tett på AHL {t['n']}: {e}"); ok = False
            if t.get("shl"):
                try:
                    r, l, shl_cache = tett_shl(t, prev)
                    rows += r; lasts += [l] if l else []
                except Exception as e:
                    log(f"FEL Tett på SHL {t['n']}: {e}"); ok = False
        except Exception as e:
            log(f"FEL Tett på {t['n']}: {e}"); ok = False
        if not ok and prev:
            # behåll föregående värden för ligor som inte svarade
            have = {r["lg"] for r in rows}
            rows += [r for r in prev.get("rows", []) if r["lg"] not in have]
            if not lasts and prev.get("last"):
                lasts.append(prev["last"])
        rows = [r for r in rows if r["gp"] > 0] or rows[:1]
        last = max(lasts, key=lambda l: l.get("d") or "") if lasts else None
        e = {"n": t["n"], "who": t["who"], "org": t["org"], "rows": rows, "last": last}
        if shl_cache is not None or (prev or {}).get("c2"):
            e["c2"] = shl_cache if shl_cache is not None else prev["c2"]
        out.append(e)
        log(f"OK Tett på {t['n']}: {[(r['lg'], r['gp'], r['g'], r['a']) for r in rows]} senast {last}")
    data["tett"] = out

# ---------------------------------------------------------------- TEXTRADER
def stats_line_skater(s):
    return f"{s['gp']} GP · {s['g']} M · {s['a']} A · {s['p']} P · {signed(s['pm'])}"

def stats_line_goalie(s):
    sv = f"{s['sv']:.3f}".lstrip("0")
    return f"{s['gp']} GP · {s['w']}-{s['l']} · {s['gaa']:.2f} GAA · {sv}"

# ---------------------------------------------------------------- HUVUD
def main():
    data = json.load(open("data.json", encoding="utf-8"))
    before = json.dumps({k: v for k, v in data.items() if k != "updated"}, ensure_ascii=False, sort_keys=True)
    pros = {p["n"]: p for p in data.get("prospects", [])}
    old_next = data.get("next", [])
    nxt = []
    ok_who = set()

    for p in PROSPECTS:
        entry = pros.get(p["n"])
        try:
            if p["src"] == "ht":
                s, l5 = ht_player(p)
                up = ht_upcoming(p["lg"], p["team_id"], PROSPECT_DAYS)
            elif p["src"] == "ncaa":
                s, l5 = ncaa_player(p["chi"])
                up = ncaa_upcoming(p["ics"], PROSPECT_DAYS)
                try:
                    ncaa_news(p)
                except Exception as e:
                    log(f"matchrader {p['n']}: {e}")
            elif p["src"] == "liiga":
                s, l5 = liiga_player(p)
                up = liiga_upcoming(p["team"], PROSPECT_DAYS)
            elif p["src"] == "swe":
                s, l5 = swe_goalie(p["series"], p["goalie"]), None
                up = swe_upcoming(p["series"], p["team"], PROSPECT_DAYS, p.get("oppsuffix", ""))
                try:
                    swe_news(p, entry, s)
                except Exception as e:
                    log(f"matchrader {p['n']}: {e}")
            if entry is not None:
                if "w" in s:
                    entry["s"] = stats_line_goalie(s)
                else:
                    line = stats_line_skater(s)
                    if p["src"] == "liiga" and s.get("played"):
                        mm, ss = divmod(s["toi"] // s["played"], 60)
                        line += f" · {mm}:{ss:02d} istid/match"
                    entry["s"] = line
                    if l5 and l5["gp"]:
                        entry["l5"] = f"{l5['g']}+{l5['a']}={l5['p']}"
                        entry["l5p"] = l5["p"]
            for u in up:
                nxt.append({"team": "prospect", "who": p["who"], "club": p["club"], **u})
            ok_who.add(p["who"])
            log(f"OK {p['n']}: {entry['s'] if entry else s} | {len(up)} kommande")
        except Exception as e:
            log(f"FEL {p['n']}: {e}")
            traceback.print_exc()

    # Dallas
    games_new = []
    try:
        ng = nhl_games()
        nxt += nhl_upcoming(ng, STARS_DAYS)
        ok_who.add("dallas")
        done = sorted([g for g in ng if g.get("gameType") == 2 and g.get("gameState") in ("OFF", "FINAL")],
                      key=lambda g: g["startTimeUTC"])[-3:]
        for g in done:
            try:
                games_new.append(nhl_result_doc(g))
            except Exception as e:
                log(f"FEL Dallas-match {g.get('id')}: {e}")
        log(f"OK Dallas: {len(done)} färdiga, kommande hämtade")
    except Exception as e:
        log(f"FEL Dallas: {e}")
    # Texas
    try:
        sch = ht_schedule("ahl", 380)
        for g in sch:
            if str(g.get("final")) == "1":
                continue
            t = ht_game_time(g)
            if NOW - timedelta(hours=3) < t <= NOW + timedelta(days=STARS_DAYS):
                home, name, city = ht_opp(g, 380)
                nxt.append({"team": "texas", "t": iso_z(t), "opp": name, "s": city, "home": home})
        ok_who.add("texas")
        done = sorted([g for g in sch if str(g.get("final")) == "1"], key=lambda g: g["GameDateISO8601"])[-3:]
        for g in done:
            try:
                games_new.append(ahl_result_doc(g, 380))
            except Exception as e:
                log(f"FEL Texas-match {g.get('id')}: {e}")
        log(f"OK Texas: {len(done)} färdiga")
    except Exception as e:
        log(f"FEL Texas: {e}")

    # matchrader: nya automatiska ersätter samma id, radarns och äldre automatiska behålls 4 dygn
    cutoff = (NOW - timedelta(days=4)).date().isoformat()
    new_ids = {n["id"] for n in AUTO}
    auto_keys = {(n["who"], n["d"]) for n in AUTO}
    # radarns gamla rad för samma spelare och matchdag ersätts av den automatiska (statistiknotiser behålls)
    news = [n for n in data.get("news", []) if n.get("d", "") >= cutoff and n.get("id") not in new_ids
            and (n.get("auto") or n.get("kind") == "stat" or (n.get("who"), n.get("d")) not in auto_keys)]
    news += AUTO
    korder = {"out": 0, "hl": 1, "stat": 2, "news": 3}
    news.sort(key=lambda n: (n.get("d", ""), -korder.get(n.get("kind"), 3)), reverse=True)
    data["news"] = news[:40]
    log(f"Matchrader: {len(AUTO)} nya/uppdaterade, {len(data['news'])} totalt")

    # dagens största nyheter
    try:
        svt = svt_top(8)
        try:
            omni = omni_top(8)
        except Exception as e:
            log(f"FEL Omni: {e}")
            omni = []
        top = mix_top(svt, omni)
        if len(top) >= 3:
            data["top"] = top
            data["topUpdated"] = NOW.astimezone(STHLM).isoformat(timespec="minutes")
        log(f"Nyheter: {len(svt)} från SVT, {len(omni)} från Omni, {len(top)} visas")
    except Exception as e:
        log(f"FEL nyheter: {e}")

    try:
        tett_all(data)
    except Exception as e:
        log(f"FEL Tett på: {e}")

    # behåll tidigare poster för källor som inte svarade
    for x in old_next:
        key = x.get("who") if x.get("team") == "prospect" else x.get("team")
        if key not in ok_who:
            t = datetime.fromisoformat(x["t"].replace("Z", "+00:00"))
            if t > NOW - timedelta(hours=3):
                nxt.append(x)
    nxt.sort(key=lambda x: x["t"])
    data["next"] = nxt

    # games: lägg till nya resultat, behåll befintliga (radarns noteringar går före)
    games = data.get("games", [])
    have = {(g["team"], g["d"]) for g in games}
    for g in games_new:
        if (g["team"], g["d"]) not in have:
            games.append(g)
    games.sort(key=lambda g: g["d"], reverse=True)
    data["games"] = games[:4]

    if not data.get("prospects"):
        sys.exit("prospects tom – skriver inte")
    after = json.dumps({k: v for k, v in data.items() if k != "updated"}, ensure_ascii=False, sort_keys=True)
    if after == before:
        print("Inget nytt – data.json lämnas orörd")
        return
    data["updated"] = NOW.astimezone(STHLM).isoformat(timespec="seconds")
    txt = json.dumps(data, ensure_ascii=False, indent=1)
    json.loads(txt)
    open("data.json", "w", encoding="utf-8").write(txt + "\n")
    errors = [l for l in LOG if l.startswith("FEL")]
    print(f"\nKlart: {len(nxt)} kommande matcher, {len(errors)} fel")

if __name__ == "__main__":
    main()
