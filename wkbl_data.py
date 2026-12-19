"""WKBL(여자프로농구) 공식 사이트(wkbl.or.kr)에서 순위·경기 결과를 읽는다.

- 순위표: POST /game/ajax/ajax_team_rank.asp (season_gu, gun=1) → 팀별 전적·승률·승차·홈·원정·LAST5·연속
- 경기 결과: GET /game/sch/schedule1.asp?season_gu=047&ym=YYYYMM → 달력의 '팀A vs 팀B [점수 vs 점수]'
공식 자료만 쓰고, 못 가져오면 None 을 돌려줘 호출한 쪽이 그 구역을 통째로 뺀다.
"""
import datetime
import re

import requests

BASE = "https://www.wkbl.or.kr/game"
UA = {"User-Agent": "Mozilla/5.0"}
TEAMS = ["삼성생명", "신한은행", "우리은행", "하나은행", "BNK 썸", "KB스타즈"]
_cache = {}


def norm(name):
    """우리 글의 팀 이름 → WKBL 공식 팀 이름(짧은 표기). 못 찾으면 None (KBL '서울 삼성' 같은 남자팀은 걸러짐)"""
    s = re.sub(r"\s+", "", str(name or "")).lower()
    for key, full in (("bnk", "BNK 썸"), ("kb", "KB스타즈"), ("삼성생명", "삼성생명"), ("신한은행", "신한은행"),
                      ("우리은행", "우리은행"), ("하나은행", "하나은행"), ("하나원큐", "하나은행")):
        if s.startswith(key):
            return full
    return None


def _season_gu(d):
    """날짜 → season_gu (2026-2027 시즌 = 047, 매년 1씩 줄어듦). 시즌은 10월에 시작."""
    y = d.year if d.month >= 9 else d.year - 1
    return f"{47 - (2026 - y):03d}"


def _get(url, **kw):
    method = kw.pop("method", "GET")
    for _ in range(3):
        try:
            r = requests.request(method, url, headers=UA, timeout=25, **kw)
            txt = r.content.decode("utf-8", "replace")
            if r.status_code == 200 and txt:
                return txt
        except Exception:
            pass
    return ""


def standings(season_gu):
    key = ("rank", season_gu)
    if key in _cache:
        return _cache[key]
    h = _get(f"{BASE}/ajax/ajax_team_rank.asp", method="POST", data={"season_gu": season_gu, "gun": "1"})
    out = {}
    for row in re.findall(r"<tr.*?</tr>", h, flags=re.S):
        cells = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip() for c in re.findall(r"<td.*?</td>", row, flags=re.S)]
        if len(cells) < 11:
            continue
        t = norm(cells[1])
        m = re.match(r"(\d+)승 (\d+)패", cells[3])
        if not t or not m:
            continue
        out[t] = {"rank": int(cells[0]), "gp": int(cells[2]), "w": int(m.group(1)), "l": int(m.group(2)),
                  "pct": float(cells[4]), "gb": cells[5], "home": cells[6], "away": cells[7],
                  "last5": cells[9], "streak": cells[10]}
    _cache[key] = out
    return out


def _month_games(season_gu, ym):
    key = ("sch", season_gu, ym)
    if key in _cache:
        return _cache[key]
    h = _get(f"{BASE}/sch/schedule1.asp?season_gu={season_gu}&ym={ym}")
    games = []
    y, mo = int(ym[:4]), int(ym[4:])
    for td in re.findall(r"<td>\s*<div class=\"info_day\">.*?</td>", h, flags=re.S):
        d = re.search(r"date_day\">(\d+)<", td)
        if not d:
            continue
        for g in re.findall(r"<div class=\"info_game\">.*?</div>", td, flags=re.S):
            names = re.findall(r"data-kr=\"([^\"]+)\"", g)
            sc = re.findall(r"<em>(\d+)</em>", g)
            if len(names) >= 2 and norm(names[0]) and norm(names[1]):
                games.append({"date": datetime.date(y, mo, int(d.group(1))), "home": norm(names[0]), "away": norm(names[1]),
                              "hs": int(sc[0]) if len(sc) >= 2 else None, "as": int(sc[1]) if len(sc) >= 2 else None})
    _cache[key] = games
    return games


def season_games(season_gu, upto):
    """시즌 시작(10월)부터 upto 달까지 달력 경기 목록"""
    y = int(season_gu) - 47 + 2026
    ms = [(y, m) for m in (10, 11, 12)] + [(y + 1, m) for m in (1, 2, 3, 4)]
    out = []
    for yy, mm in ms:
        if datetime.date(yy, mm, 1) > upto:
            break
        out += _month_games(season_gu, f"{yy}{mm:02d}")
    return out


def _rec(team, games, before):
    rec = []
    for g in games:
        if g["hs"] is None or g["date"] >= before or team not in (g["home"], g["away"]):
            continue
        home = g["home"] == team
        pf, pa = (g["hs"], g["as"]) if home else (g["as"], g["hs"])
        rec.append({"date": f"{g['date'].month}.{g['date'].day}", "opp": g["away"] if home else g["home"],
                    "pf": pf, "pa": pa, "result": "승" if pf > pa else "패", "home": home, "_d": g["date"]})
    return rec


def match_data(home_name, away_name, kickoff):
    """두 팀의 순위·평균·최근 5경기·맞대결. 못 가져오면 None."""
    h, a = norm(home_name), norm(away_name)
    if not h or not a or h == a:
        return None
    try:
        k = datetime.datetime.fromisoformat(str(kickoff)[:16].replace(" ", "T")).date()
    except Exception:
        k = datetime.date.today()
    sg = _season_gu(k)
    st = standings(sg)
    if h not in st or a not in st:
        return None
    games = season_games(sg, k)
    out = {"st": {h: st[h], a: st[a]}, "home": h, "away": a}
    for t in (h, a):
        r = _rec(t, games, k)
        if not r:
            return None
        out[t] = {"all": r, "recent": r[-5:],
                  "avg_pf": sum(x["pf"] for x in r) / len(r), "avg_pa": sum(x["pa"] for x in r) / len(r)}
    # 맞대결: 이번 시즌 + 지난 시즌
    h2h = [g for g in games if g["hs"] is not None and g["date"] < k and {g["home"], g["away"]} == {h, a}]
    prev = f"{int(sg) - 1:03d}"
    try:
        h2h = [g for g in season_games(prev, datetime.date(int(prev) - 47 + 2026 + 1, 4, 30)) if g["hs"] is not None and {g["home"], g["away"]} == {h, a}] + h2h
    except Exception:
        pass
    out["h2h"] = h2h[-5:]
    for t in (h, a):
        for x in out[t]["recent"]:
            x.pop("_d", None)
    return out
