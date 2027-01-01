"""KOVO(한국배구연맹) 공식 사이트 API(user-api.kovo.co.kr)에서 V-리그 경기 결과를 읽어 팀 기록을 집계한다.

- 경기 결과: GET /stat/game-schedule?gcode=001&seasonCode=023&gender=1(남)|2(여) — 세트 점수·세트별 점수
- 승점 규칙: 3-0·3-1 승 = 3점, 3-2 승 = 2점, 2-3 패 = 1점, 그 밖의 패 = 0점
공식 자료만 쓰고, 못 가져오면 None 을 돌려줘 호출한 쪽이 그 구역을 통째로 뺀다.
"""
import datetime
import re

import requests

API = "https://user-api.kovo.co.kr"
HDR = {"User-Agent": "Mozilla/5.0", "Origin": "https://kovo.co.kr", "Referer": "https://kovo.co.kr/"}
# 글에 쓰는 팀 이름(공백 뺀 일부) → 팀 코드 (1xxx 남자부, 2xxx 여자부)
KEYS = [("대한항공", "1001"), ("현대캐피탈", "1005"), ("KB손해보험", "1004"), ("삼성화재", "1002"), ("한국전력", "1006"),
        ("우리카드", "1009"), ("OK저축은행", "1008"), ("GS칼텍스", "2005"), ("한국도로공사", "2002"), ("흥국생명", "2004"),
        ("SOOP", "2008"), ("IBK기업은행", "2006"), ("현대건설", "2001"), ("정관장", "2003")]
SHORT = {"1001": "대한항공", "1005": "현대캐피탈", "1004": "KB손해보험", "1002": "삼성화재", "1006": "한국전력", "1009": "우리카드",
         "1008": "OK저축은행", "2005": "GS칼텍스", "2002": "한국도로공사", "2004": "흥국생명", "2008": "SOOP", "2006": "IBK기업은행",
         "2001": "현대건설", "2003": "정관장"}
_cache = {}


def norm(name):
    n = re.sub(r"\s+", "", str(name or ""))
    for key, code in KEYS:
        if key.lower() in n.lower():
            return code
    return None


def season_code(d):
    y = d.year if d.month >= 9 else d.year - 1
    return f"{23 + (y - 2026):03d}"


def _games(season, gender):
    key = (season, gender)
    if key in _cache:
        return _cache[key]
    items = []
    for _ in range(3):
        try:
            r = requests.get(f"{API}/stat/game-schedule", params={"gcode": "001", "seasonCode": season, "gender": gender, "page": 0, "size": 300},
                             headers=HDR, timeout=30)
            if r.status_code == 200:
                items = r.json()["payload"]["content"]
                break
        except Exception:
            pass
    out = []
    for x in items:
        try:
            if x.get("leagueCode") != "201":  # 정규시즌만
                continue
            hs, as_ = int(x["hspoint"]), int(x["aspoint"])
            if hs + as_ < 3:  # 아직 안 한 경기
                continue
            sets = [(int(x[f"hs{k}point"]), int(x[f"as{k}point"])) for k in range(1, 6) if int(x[f"hs{k}point"]) + int(x[f"as{k}point"]) > 0]
            out.append({"date": datetime.date.fromisoformat(x["gdate"]), "h": x["hcode"], "a": x["acode"], "hs": hs, "as": as_, "sets": sets})
        except Exception:
            continue
    out.sort(key=lambda g: g["date"])
    _cache[key] = out
    return out


def _table(games):
    st = {}
    for g in games:
        for code, home in ((g["h"], True), (g["a"], False)):
            sw, sl = (g["hs"], g["as"]) if home else (g["as"], g["hs"])
            pf = sum((s[0] if home else s[1]) for s in g["sets"])
            pa = sum((s[1] if home else s[0]) for s in g["sets"])
            t = st.setdefault(code, {"gp": 0, "w": 0, "l": 0, "pts": 0, "sw": 0, "sl": 0, "pf": 0, "pa": 0, "hw": 0, "hl": 0, "aw": 0, "al": 0, "res": []})
            win = sw > sl
            t["gp"] += 1
            t["w"] += win
            t["l"] += not win
            t["pts"] += (3 if sl <= 1 else 2) if win else (1 if sw == 2 else 0)
            t["sw"] += sw
            t["sl"] += sl
            t["pf"] += pf
            t["pa"] += pa
            t["hw" if home else "aw"] += win
            t["hl" if home else "al"] += not win
            opp = g["a"] if home else g["h"]
            t["res"].append({"date": f"{g['date'].month}.{g['date'].day}", "opp": SHORT.get(opp, opp), "pf": sw, "pa": sl,
                             "result": "승" if win else "패", "home": home, "setpf": pf, "setpa": pa, "_d": g["date"],
                             "sets": [s if home else s[::-1] for s in g["sets"]]})
    order = sorted(st, key=lambda c: (-st[c]["pts"], -st[c]["w"], -(st[c]["sw"] / max(st[c]["sl"], 1)), -(st[c]["pf"] / max(st[c]["pa"], 1))))
    for n, c in enumerate(order, 1):
        t = st[c]
        t["rank"] = n
        t["teams"] = len(order)
        sets = t["sw"] + t["sl"]
        t["set_pf"] = t["pf"] / sets
        t["set_pa"] = t["pa"] / sets
        last = t["res"][-5:]
        t["l5w"], t["l5l"] = sum(1 for r in last if r["result"] == "승"), sum(1 for r in last if r["result"] == "패")
        k = 0
        for r in reversed(t["res"]):
            if r["result"] == t["res"][-1]["result"]:
                k += 1
            else:
                break
        t["streak"] = k if t["res"][-1]["result"] == "승" else -k
    return st


def match_data(home_name, away_name, kickoff):
    """두 팀의 순위·세트/점수 득실·최근 5경기·맞대결(경기 전 기준). 못 가져오면 None."""
    hc, ac = norm(home_name), norm(away_name)
    if not hc or not ac or hc == ac or hc[0] != ac[0]:
        return None
    try:
        k = datetime.datetime.fromisoformat(str(kickoff)[:16].replace(" ", "T")).date()
    except Exception:
        k = datetime.date.today()
    gender = 1 if hc[0] == "1" else 2
    sc = season_code(k)
    games = [g for g in _games(sc, gender) if g["date"] < k]
    st = _table(games)
    if hc not in st or ac not in st:
        return None
    out = {"home": hc, "away": ac, "st": {hc: st[hc], ac: st[ac]}}
    for c in (hc, ac):
        out[c] = {"recent": st[c]["res"][-5:]}
    prev = [g for g in _games(f"{int(sc) - 1:03d}", gender) if {g["h"], g["a"]} == {hc, ac}]
    out["h2h"] = ([g for g in prev] + [g for g in games if {g["h"], g["a"]} == {hc, ac}])[-5:]
    for c in (hc, ac):
        for r in out[c]["recent"]:
            r.pop("_d", None)
    return out
