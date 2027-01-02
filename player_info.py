#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
player_info.py  (2026-12-23 제프: 선수 정보·부상·경기 지역 날씨 등 최대한 많은 정보)

enrich.py 가 부른다. 돌려주는 줄은 '§이름' 표시가 붙은 묶음:
  §players  팀별 주요 선수 기록 (해외 축구: ESPN 선수 기록 / NBA: 경기 전 팀 리더)
  §absent   결장·부상 (프리미어리그: 공식 판타지(FPL) 자료)
  §venue    경기장과 날씨 (MET Norway 예보, 실내 경기는 오가는 길 참고)
자료를 못 찾으면 그 묶음만 빠진다. 없는 내용은 만들지 않는다.
"""
import datetime
import json
import os
import re

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ESPN = "https://site.api.espn.com/apis/site/v2/sports"
UA = {"User-Agent": "sports-preview/1.0"}
KST = datetime.timezone(datetime.timedelta(hours=9))
_cache = {}


def _get(url, **params):
    key = url + json.dumps(params, sort_keys=True)
    if key not in _cache:
        r = requests.get(url, params=params or None, timeout=20,
                         headers={"User-Agent": "Mozilla/5.0"} if "espn.com" in url or "premierleague" in url else UA)
        r.raise_for_status()
        _cache[key] = r.json()
    return _cache[key]


def _when(kickoff):
    try:
        t = datetime.datetime.fromisoformat(kickoff)
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=KST)


def _event(sport, slugs, tids, kickoff):
    """두 팀의 ESPN 경기(시작 전)를 찾는다 → (slug, event_id). 없으면 None."""
    t = _when(kickoff)
    if not t:
        return None
    u = t.astimezone(datetime.timezone.utc)
    want = {str(x) for x in tids}
    for slug in slugs:
        for back in (0, 1, -1):  # 날짜 범위 조회는 ESPN 이 오류를 돌려줘서 하루씩
            try:
                events = _get(f"{ESPN}/{sport}/{slug}/scoreboard", dates=f"{u - datetime.timedelta(days=back):%Y%m%d}").get("events", [])
            except Exception:
                continue
            for e in events:
                comp = e["competitions"][0]
                if {str(c["team"]["id"]) for c in comp["competitors"]} == want:
                    return slug, e["id"]
    return None


# ---------- 해외 축구 ----------
POS_KO = {"G": "골키퍼", "D": "수비", "M": "미드필더", "F": "공격"}


def _squad(slug, tid):
    out = []
    for p in _get(f"{ESPN}/soccer/{slug}/teams/{tid}/roster").get("athletes", []):
        st = {s["name"]: s.get("value") or 0 for c in (((p.get("statistics") or {}).get("splits") or {}).get("categories") or [])
              for s in c.get("stats", [])}
        if st.get("appearances"):
            out.append({"name": p.get("displayName", ""), "pos": POS_KO.get((p.get("position") or {}).get("abbreviation"), "-"),
                        "app": int(st.get("appearances", 0)), "g": int(st.get("totalGoals", 0)), "a": int(st.get("goalAssists", 0)),
                        "sot": int(st.get("shotsOnTarget", 0)), "y": int(st.get("yellowCards", 0)), "r": int(st.get("redCards", 0))})
    return out


def soccer_players(home, away, ht, hl, at, al):
    rows, cards = [], []
    for nm, tid, lg in ((home, ht, hl), (away, at, al)):
        if not (tid and lg):
            continue
        try:
            sq = _squad(lg, tid)
        except Exception:
            continue
        top = sorted((p for p in sq if p["g"] + p["a"] > 0), key=lambda p: (-(p["g"] + p["a"]), -p["g"], p["app"]))[:4]
        rows += [[nm, p["name"], p["pos"], f"{p['app']}경기", f"{p['g']}골", f"{p['a']}도움", f"{p['sot']}개"] for p in top]
        risk = sorted((p for p in sq if p["y"] >= 4 or p["r"]), key=lambda p: (-p["r"], -p["y"]))[:4]
        if risk:
            cards.append(f"· {nm}: " + ", ".join(f"{p['name']}(경고 {p['y']}회" + (f", 퇴장 {p['r']}회" if p["r"] else "") + ")" for p in risk))
    if not rows:
        return []
    out = ["§players", "이번 시즌 리그 공격 포인트가 많은 선수들입니다(ESPN 기록).",
           "| 팀 | 선수 | 포지션 | 출전 | 득점 | 도움 | 유효슈팅 |"]
    out += ["| " + " | ".join(r) + " |" for r in rows]
    if cards:
        out.append("카드가 많이 쌓인 선수도 확인해 두면 좋습니다.")
        out += cards
    return out


# ---------- 프리미어리그 결장·부상 (FPL) ----------
INJ_KO = {"thigh": "허벅지", "hamstring": "햄스트링", "knee": "무릎", "ankle": "발목", "groin": "사타구니", "calf": "종아리",
          "foot": "발", "back": "허리", "shoulder": "어깨", "hip": "엉덩이", "head": "머리", "hand": "손", "leg": "다리",
          "muscle": "근육", "achilles": "아킬레스건", "knock": "타박", "illness": "질병", "wrist": "손목", "arm": "팔"}
MONTH = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _inj_ko(news, status):
    low = news.lower()
    part = next((v for k, v in INJ_KO.items() if re.search(rf"\b{k}", low)), "")
    if status == "s":
        txt = "징계 결장"
    elif "international duty" in low:
        txt = "대표팀 차출"
    else:
        txt = (part + " " if part else "") + ("부상" if "injury" in low or part else "결장 가능")
    m = re.search(r"(\d+)% chance", low)
    if m:
        txt += f", 출전 가능성 {m.group(1)}%"
    m = re.search(r"(?:expected back|suspended until)\s+(\d{1,2})\s+([a-z]{3})", low)
    if m and m.group(2) in MONTH:
        txt += f", {MONTH[m.group(2)]}월 {int(m.group(1))}일 {'징계 해제' if status == 's' else '복귀 예상'}"
    elif "unknown return" in low:
        txt += ", 복귀 시점 미정"
    return txt


def _simple(s):
    import unicodedata
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z ]+", " ", s)
    drop = {"fc", "afc", "and", "hove", "albion", "united", "city", "town", "wanderers", "hotspur"}
    return s.strip(), [w for w in s.split() if w not in drop]


FPL_NAME = {"manchester united": "Man Utd", "manchester city": "Man City", "tottenham hotspur": "Spurs",
            "nottingham forest": "Nott'm Forest", "wolverhampton wanderers": "Wolves"}


def epl_absent(home, away, home_en, away_en):
    try:
        data = _get("https://fantasy.premierleague.com/api/bootstrap-static/")
    except Exception:
        return []
    lines = []
    for nm, en in ((home, home_en), (away, away_en)):
        full, words = _simple(en)
        team = None
        for t in data["teams"]:
            if FPL_NAME.get(full) == t["name"] or _simple(t["name"])[0] == full or (words and _simple(t["name"])[1] == words):
                team = t["id"]
                break
        if not team:
            return []  # 팀을 확실히 못 찾으면 아예 쓰지 않음
        ps = [p for p in data["elements"] if p["team"] == team and p.get("status") in ("i", "d", "s") and p.get("news")]
        ps.sort(key=lambda p: -float(p.get("selected_by_percent") or 0))
        items = [f"{p['first_name']} {p['second_name']}({_inj_ko(p['news'], p['status'])})" for p in ps[:8]]
        lines.append(f"· {nm}: " + (", ".join(items) if items else "등록된 결장자 없음"))
    return ["§absent", "프리미어리그 공식 판타지 자료 기준이며 경기 전 바뀔 수 있습니다."] + lines


# ---------- NBA 주요 선수 ----------
CAT_KO = {"points": ("득점", "점"), "pointsPerGame": ("득점", "점"), "assists": ("어시스트", "개"), "assistsPerGame": ("어시스트", "개"),
          "rebounds": ("리바운드", "개"), "reboundsPerGame": ("리바운드", "개")}


def nba_players(home, away, hid, aid, kickoff):
    ev = _event("basketball", ["nba"], (hid, aid), kickoff)
    if not ev:
        return []
    s = _get(f"{ESPN}/basketball/nba/summary", event=ev[1])
    state = s["header"]["competitions"][0]["status"]["type"].get("state")
    if state != "pre":  # 시작한 경기의 리더는 그 경기 기록이라 쓰지 않음
        return []
    rows = []
    for nm, tid in ((home, hid), (away, aid)):
        for t in s.get("leaders", []):
            if str(t["team"]["id"]) != str(tid):
                continue
            for c in t.get("leaders", []):
                if c.get("name") in CAT_KO and c.get("leaders"):
                    ko, unit = CAT_KO[c["name"]]
                    top = c["leaders"][0]
                    rows.append([nm, ko, top["athlete"]["displayName"], f"{top.get('displayValue')}{unit}"])
    if not rows:
        return []
    return ["§players", "팀별 시즌 부문 1위 선수입니다(ESPN 기록).", "| 팀 | 부문 | 선수 | 시즌 평균 |"] + \
           ["| " + " | ".join(r) + " |" for r in rows]


# ---------- 경기장·날씨 ----------
# 국내 팀 연고지 (팀 이름에 들어간 말, 위도, 경도, 도시)
KR_CITY = [
    ("소노", 37.66, 126.83, "고양"), ("가스공사", 35.87, 128.60, "대구"), ("KCC", 35.18, 129.08, "부산"), ("LG", 35.23, 128.68, "창원"),
    ("삼성썬더스", 37.52, 127.07, "서울"), ("서울삼성", 37.52, 127.07, "서울"), ("SK나이츠", 37.52, 127.07, "서울"), ("서울SK", 37.52, 127.07, "서울"),
    ("KT소닉붐", 37.29, 127.01, "수원"), ("수원KT", 37.29, 127.01, "수원"), ("정관장", 37.39, 126.95, "안양"), ("DB", 37.34, 127.92, "원주"),
    ("현대모비스", 35.54, 129.31, "울산"),
    ("KB스타즈", 36.63, 127.49, "청주"), ("BNK", 35.18, 129.08, "부산"), ("하나은행", 37.40, 127.25, "부천"), ("우리은행", 36.99, 127.93, "충주"),
    ("신한은행", 37.46, 126.71, "인천"), ("삼성생명", 37.24, 127.18, "용인"),
    ("대한항공", 37.46, 126.71, "인천"), ("현대캐피탈", 36.82, 127.11, "천안"), ("우리카드", 37.51, 127.07, "서울"), ("OK", 35.18, 129.08, "부산"),
    ("KB손해보험", 36.99, 127.93, "의정부"), ("삼성화재", 36.35, 127.38, "대전"), ("한국전력", 37.29, 127.01, "수원"),
    ("흥국생명", 37.46, 126.71, "인천"), ("현대건설", 37.29, 127.01, "수원"), ("정관장레드", 36.35, 127.38, "대전"),
    ("GS칼텍스", 37.52, 127.07, "서울"), ("IBK", 37.41, 126.69, "화성"), ("페퍼", 35.16, 126.85, "광주"), ("도로공사", 36.14, 128.11, "김천"),
]
SKY = [("thunder", "천둥·번개를 동반한 비"), ("sleet", "진눈깨비"), ("snow", "눈"), ("rain", "비"), ("fog", "안개"),
       ("partlycloudy", "구름 조금"), ("cloudy", "흐림"), ("fair", "대체로 맑음"), ("clearsky", "맑음")]


def _geo(city, country):
    r = _get("https://nominatim.openstreetmap.org/search", q=f"{city}, {country}", format="json", limit=1)
    return (float(r[0]["lat"]), float(r[0]["lon"])) if r else None


def _weather(lat, lon, kickoff):
    """경기 시작 시각의 예보 → 문장. 예보 범위를 벗어나면 None."""
    t = _when(kickoff)
    if not t:
        return None
    u = t.astimezone(datetime.timezone.utc)
    d = _get("https://api.met.no/weatherapi/locationforecast/2.0/compact", lat=f"{lat:.2f}", lon=f"{lon:.2f}")
    best = None
    for x in d["properties"]["timeseries"]:
        at = datetime.datetime.fromisoformat(x["time"].replace("Z", "+00:00"))
        gap = abs((at - u).total_seconds())
        if best is None or gap < best[0]:
            best = (gap, x["data"])
    if not best or best[0] > 4 * 3600:
        return None
    now = best[1]["instant"]["details"]
    nxt = best[1].get("next_1_hours") or best[1].get("next_6_hours") or {}
    code = (nxt.get("summary") or {}).get("symbol_code", "")
    sky = next((v for k, v in SKY if k in code), "")
    rain = (nxt.get("details") or {}).get("precipitation_amount")
    hours = "1시간" if "next_1_hours" in best[1] else "6시간"
    txt = f"경기 시간 무렵 예보는 {sky + ', ' if sky else ''}기온 {now['air_temperature']:.0f}도, 풍속 초속 {now['wind_speed']:.1f}m, 습도 {now['relative_humidity']:.0f}%"
    if rain is not None:
        txt += f", {hours} 강수량 {rain:.1f}mm"
    return txt + "입니다(MET Norway 예보, 변동 가능)."


def venue_weather(sport, home, kickoff, slugs=None, tids=None):
    """해외: ESPN 경기 정보의 경기장·도시 / 국내: 홈팀 연고지."""
    name = city = country = ""
    pos = None
    indoor = sport != "football"
    try:
        if slugs and tids and all(tids):
            es = "soccer" if sport == "football" else "basketball"
            ev = _event(es, slugs, tids, kickoff)
            if ev:
                v = (_get(f"{ESPN}/{es}/{ev[0]}/summary", event=ev[1]).get("gameInfo") or {}).get("venue") or {}
                name = v.get("fullName", "")
                ad = v.get("address") or {}
                city, country = ad.get("city", ""), ad.get("country") or ad.get("state", "")
                city = {"Stade de l'Aube": "Troyes"}.get(name, city)  # ESPN 이 도시를 Paris 로 잘못 줌 (2027-01-03)
                if city:
                    pos = _geo(city, country)
        if not pos and not slugs:
            key = re.sub(r"\s+", "", home)
            hit = next((c for c in KR_CITY if c[0] in key), None)
            if hit:
                pos, city = (hit[1], hit[2]), hit[3]
    except Exception as e:
        print(f"  [경기장 정보 건너뜀] {str(e)[:60]}")
    if not (name or city):
        return []
    out = ["§venue"]
    if name:
        out.append(f"경기 장소는 {city + '의 ' if city else ''}{name}입니다.")
    else:
        out.append(f"홈팀 연고지는 {city}입니다.")
    try:
        w = _weather(pos[0], pos[1], kickoff) if pos else None
    except Exception as e:
        print(f"  [날씨 건너뜀] {str(e)[:60]}")
        w = None
    if w:
        out.append(w)
        if indoor:
            out.append("실내 경기라 날씨가 경기력에 주는 영향은 작고, 현장 관람 때 참고하면 됩니다.")
    return out if len(out) > 1 else []
