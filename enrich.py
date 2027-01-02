#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
enrich.py

픽스터 분석 글에 '공식 자료로 확인된 데이터 구역'을 덧붙인다 (2026-12-18 제프: 글이 짧아 구글 색인에 약함 →
전력 비교·최근 5경기·상대 전적·결장 선수로 전문가 글처럼 채움).

규칙
- 원문 분석 글(rewrite.py 결과)은 건드리지 않고, 결론 앞에 구역만 끼워 넣는다.
- 숫자는 전부 공식 자료(ESPN·네이버 스포츠·API-Football)에서 가져온 것만. 못 가져온 항목은 그 구역을 통째로 뺀다(지어내지 않음).
- 어떤 오류가 나도 글은 그대로 올라간다(apply 는 실패하면 원래 본문을 돌려줌).
- 스타일 C(축구, ◆ 소제목)와 A(농구, ■ 소제목)만. 야구(E)·배구(D)는 건드리지 않음.

사용: run_prepare.py 가 post.json 을 쓰기 직전에 enrich.apply(folder, post, board) 를 부른다.
"""
import json
import os
import re

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
UA = {"User-Agent": "Mozilla/5.0"}
ESPN = "https://site.api.espn.com/apis/site/v2/sports"

LEAGUE_KO = {"eng.1": "프리미어리그", "esp.1": "라리가", "ger.1": "분데스리가", "ita.1": "세리에A", "fra.1": "리그앙",
             "ned.1": "에레디비시", "por.1": "프리메이라리가", "kor.1": "K리그1", "usa.1": "MLS", "eng.2": "잉글랜드 챔피언십"}
STATUS_KO = {"out": "결장", "day-to-day": "출전 불투명", "questionable": "출전 불투명", "doubtful": "출전 어려움"}
BODY_KO = {"ankle": "발목", "knee": "무릎", "calf": "종아리", "hamstring": "햄스트링", "shoulder": "어깨", "leg": "다리",
           "foot": "발", "back": "허리", "hip": "엉덩이", "thigh": "허벅지", "wrist": "손목", "hand": "손", "illness": "질병",
           "elbow": "팔꿈치", "finger": "손가락", "toe": "발가락", "quad": "허벅지", "achilles": "아킬레스건", "neck": "목",
           "heel": "발뒤꿈치", "groin": "사타구니", "rib": "갈비뼈", "concussion": "뇌진탕", "eye": "눈", "head": "머리"}


def _get(url, **params):
    r = requests.get(url, params=params or None, timeout=20, headers=UA)
    r.raise_for_status()
    return r.json()


_NAME_FIX = {"estac troyes": "Troyes", "acf fiorentina": "Fiorentina", "athletic bilbao": "Athletic Club", "nacional": "C D Nacional",  # 2027-01-03 날씨·전력 누락
             "inter milan": "Internazionale", "ac milan": "AC Milan", "bayern munchen": "Bayern Munich",
             "ogc nice": "Nice", "olympique lyonnais": "Lyon", "olympique de marseille": "Marseille",
             "stade brestois 29": "Brest", "cd nacional": "C.D. Nacional"}
_TAGS = {"us", "ss", "ac", "as", "fc", "sc", "ssc", "rc", "cf", "ud", "cd", "fk", "sv", "sbv", "ca", "rcd", "rcde", "gd", "sl", "cs", "vfb", "vfl", "tsg", "calcio", "1"}


_ROSTER = {}


def _norm_team(s):
    import unicodedata
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = s.replace("munchen", "munich").replace("koln", "cologne").replace("hamburger", "hamburg")
    s = re.sub(r"[^a-z ]+", " ", s)
    return " ".join(w for w in s.split() if w not in _TAGS)


def _roster_tid(name_en):
    """ESPN 국내 리그 팀 목록에서 이름이 거의 같은 팀을 찾는다 (Bayer 04 Leverkusen=Bayer Leverkusen, FC Köln=FC Cologne, Hamburger SV=Hamburg SV —
    검색이 못 찾거나 엉뚱한 리그의 다른 팀을 돌려주던 문제, 2026-12-19). 못 찾으면 None."""
    import difflib
    if not _ROSTER:
        for slug in LEAGUE_KO:
            try:
                d = _get(f"{ESPN}/soccer/{slug}/teams")
                for t in d["sports"][0]["leagues"][0]["teams"]:
                    tm = t["team"]
                    _ROSTER.setdefault(slug, []).append((str(tm["id"]), _norm_team(tm.get("displayName") or tm.get("name"))))
            except Exception:
                continue
    want = _norm_team(name_en)
    if not want:
        return None
    best, got = 0.0, None
    for slug, teams in _ROSTER.items():
        for tid, nm in teams:
            sc = 1.0 if nm == want else difflib.SequenceMatcher(None, want, nm).ratio()
            if sc > best:
                best, got = sc, (tid, slug)
    if best >= 0.86:
        return got
    # 'Estoril Praia' = 'Estoril' 처럼 한쪽이 다른 쪽 앞부분이고 후보가 딱 하나일 때만 인정 (2026-12-22: 포르투갈 글 데이터 구역 누락)
    hits = [(tid, slug) for slug, teams in _ROSTER.items() for tid, nm in teams
            if min(len(nm), len(want)) >= 5 and (nm.startswith(want + " ") or want.startswith(nm + " "))]
    return hits[0] if len(set(hits)) == 1 else None


def _tid(name_en):
    """영어 팀명 → ESPN (팀 번호, 소속 국내 리그). 'US Lecce'·'SS Lazio'처럼 꼬리표가 붙어 못 찾거나,
    바이에른처럼 친선경기 목록이 먼저 걸리면 국내 리그 순위를 못 가져오던 문제 보완 (2026-12-19)."""
    import espn_form
    nm = (name_en or "").strip()
    nm = _NAME_FIX.get(nm.lower(), nm)
    try:
        r = _roster_tid(nm)
    except Exception:
        r = None
    if r:
        return r
    tid, lg = espn_form.team_id(nm)
    if not tid and nm:
        alt = _NAME_FIX.get(nm.lower())
        if not alt:
            words = [w for w in re.sub(r"[^A-Za-z0-9 ]+", " ", nm).split() if w.lower() not in _TAGS]
            alt = " ".join(words) if words and " ".join(words) != nm else None
        if alt:
            tid, lg = espn_form.team_id(alt)
    if tid and lg not in LEAGUE_KO:
        for slug in LEAGUE_KO:
            try:
                _get(f"{ESPN}/soccer/{slug}/teams/{tid}")
                return tid, slug
            except Exception:
                continue
    return tid, lg


_ALIAS = {}


def _with_en(m):
    """네이버가 응답 없을 때는 영어 팀명(home_en·away_en)이 비어 있었음 → team_alias.json 에서 채움 (2026-12-19: 바이에른·마이애미 글에 데이터 구역이 안 붙은 원인)"""
    if m.get("home_en") and m.get("away_en"):
        return m
    if not _ALIAS:
        try:
            a = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "team_alias.json"), encoding="utf-8"))
            _ALIAS.update({re.sub(r"\s+", "", k): v for k, v in a.items() if isinstance(v, str)})
        except Exception:
            _ALIAS["_"] = ""
    m = dict(m)
    for ko, en in (("home", "home_en"), ("away", "away_en")):
        if not m.get(en):
            k = re.sub(r"\s+", "", m.get(ko, ""))
            m[en] = _ALIAS.get(k) or _ALIAS.get(k.replace("뭔", "뮌")) or _ALIAS.get(re.sub(r"^(FC|AC|AS|SC|CF|SS|US)", "", k, flags=re.I), "")
    return m


def _load(path):
    return json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}


def _stats(team_json):
    """ESPN 팀 기록 → {이름: 값}"""
    items = (team_json.get("team", {}).get("record") or {}).get("items") or []
    return {s["name"]: s["value"] for s in (items[0].get("stats") or [])} if items else {}


def _table(head, rows):
    """표: '|' 로 시작하는 줄 묶음(첫 줄이 머리글). new_site_mirror 가 <table> 로 바꿈."""
    if not rows:
        return []
    return ["| " + " | ".join(head) + " |"] + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]


def _kick_txt(k):
    import datetime
    try:
        dt = datetime.datetime.fromisoformat(str(k)[:16].replace(" ", "T"))
        return f"{dt.month}월 {dt.day}일({'월화수목금토일'[dt.weekday()]}) {dt:%H:%M}"
    except Exception:
        return ""


_std_cache = {}


def _std(lg):
    """축구 리그 순위표 [(순위, 팀번호, 승점)] — ESPN"""
    if lg not in _std_cache:
        d = _get(f"https://site.api.espn.com/apis/v2/sports/soccer/{lg}/standings")
        rows = []
        for e in d["children"][0]["standings"]["entries"]:
            st = {x["name"]: x.get("value") for x in e.get("stats", [])}
            if st.get("rank") and st.get("points") is not None:
                rows.append((int(st["rank"]), str(e["team"]["id"]), int(st["points"])))
        rows.sort()
        _std_cache[lg] = rows
    return _std_cache[lg]


def _gap_text(name, tid, rows):
    idx = next((k for k, r in enumerate(rows) if r[1] == str(tid)), None)
    if idx is None or len(rows) < 3:
        return ""
    rk, _, pts = rows[idx]
    parts = []
    if idx > 0:
        parts.append(f"선두와 승점 {rows[0][2] - pts}점")
        parts.append(f"바로 위 {rows[idx - 1][0]}위와 {rows[idx - 1][2] - pts}점")
    if idx < len(rows) - 1:
        parts.append(f"바로 아래 {rows[idx + 1][0]}위와 {pts - rows[idx + 1][2]}점")
    if not parts:
        return ""
    return f"{_j(name, '은', '는')} {rk}위로 " + ", ".join(parts) + " 차이입니다." if idx > 0 else \
        f"{_j(name, '은', '는')} 선두로 " + ", ".join(parts) + " 차이입니다."


def _rest(rec, kickoff):
    """(직전 경기 후 휴식 일수, 최근 경기를 치른 기간 일수, 직전 경기 날짜) — 경기 목록 날짜 기준"""
    import datetime
    try:
        k = datetime.datetime.fromisoformat(str(kickoff)[:16].replace(" ", "T")).date()
        ds = []
        for g in rec:
            mm, dd = (int(x) for x in g["date"].split("."))
            ds.append(datetime.date(k.year if mm <= k.month else k.year - 1, mm, dd))
        gap = (k - ds[-1]).days
        if gap < 0 or gap > 30:
            return None
        return gap, (ds[-1] - ds[0]).days + 1, ds[-1]
    except Exception:
        return None


def _rest_block(home, away, hrec, arec, kickoff, mark):
    hr_, ar_ = _rest(hrec, kickoff), _rest(arec, kickoff)
    if not hr_ or not ar_:
        return [], None
    out = []
    out += _table(["구분", home, away], [["직전 경기", f"{hr_[2].month}/{hr_[2].day}", f"{ar_[2].month}/{ar_[2].day}"],
                                          ["직전 경기 후 휴식", f"{hr_[0]}일", f"{ar_[0]}일"],
                                          [f"최근 {min(len(hrec), len(arec))}경기 소화 기간", f"{hr_[1]}일", f"{ar_[1]}일"]])
    if hr_[0] != ar_[0]:
        more, less = (home, away) if hr_[0] > ar_[0] else (away, home)
        out.append(f"휴식 일수는 {_j(more, '이', '가')} {abs(hr_[0] - ar_[0])}일 더 깁니다. 직전 경기에서 {_j(less, '은', '는')} 상대보다 회복 시간이 짧습니다.")
    else:
        out.append("두 팀의 직전 경기 후 휴식 일수는 같습니다.")
    return out, (hr_[0], ar_[0])


def _j(word, with_final, without_final):
    """받침 있으면 with_final(은·이), 없거나 한글이 아니면 without_final(는·가)"""
    c = (word or " ")[-1]
    if "가" <= c <= "힣" and (ord(c) - 0xAC00) % 28:
        return word + with_final
    return word + without_final


def _n(v):
    return int(round(v)) if v is not None else None


def _recent_lines(rec):
    """최근 경기 목록 → (한 줄 요약, 줄 목록 문자열)"""
    if not rec:
        return None
    w = sum(1 for g in rec if g["result"] == "승")
    d = sum(1 for g in rec if g["result"] == "무")
    l = sum(1 for g in rec if g["result"] == "패")
    gf = sum(g["pf"] for g in rec)
    ga = sum(g["pa"] for g in rec)
    rec_txt = f"{w}승 {d}무 {l}패" if d else f"{w}승 {l}패"
    games = ", ".join(f"{g['date'].replace('.', '/')} {g['opp']} {g['pf']}-{g['pa']} {g['result']}({'홈' if g['home'] else '원정'})" for g in rec)
    return {"n": len(rec), "rec": rec_txt, "gf": gf, "ga": ga, "games": games, "w": w, "l": l}


def _nba_recent(tid, before_iso, n=5):
    """NBA 팀 최근 끝난 경기 (ESPN). 네이버 흐름 파일이 없을 때만."""
    import datetime
    kst = datetime.timezone(datetime.timedelta(hours=9))
    before = datetime.datetime.fromisoformat(before_iso)
    if before.tzinfo is None:  # 시각에 시간대가 없으면 한국 시간으로 봄
        before = before.replace(tzinfo=kst)
    rows = []
    for e in _get(f"{ESPN}/basketball/nba/teams/{tid}/schedule").get("events", []):
        c = e["competitions"][0]
        if not c["status"]["type"]["completed"]:
            continue
        ko = datetime.datetime.fromisoformat(e["date"].replace("Z", "+00:00"))
        if ko >= before:
            continue
        me = [x for x in c["competitors"] if str(x["team"]["id"]) == str(tid)]
        op = [x for x in c["competitors"] if str(x["team"]["id"]) != str(tid)]
        if not me or not op:
            continue

        def sc(x):
            v = x.get("score")
            return int(float(v.get("displayValue") if isinstance(v, dict) else v))
        a, b = sc(me[0]), sc(op[0])
        rows.append((ko, {"date": ko.astimezone(kst).strftime("%m.%d"), "pf": a, "pa": b, "result": "승" if a > b else "패",
                          "opp": op[0]["team"].get("shortDisplayName") or op[0]["team"].get("displayName", ""),
                          "home": me[0].get("homeAway") == "home"}))
    rows.sort(key=lambda r: r[0])
    return [r for _, r in rows[-n:]] if rows and (before - rows[-1][0]).days <= 14 else []


def _recent(folder, i, side, name_en, kickoff, sport):
    """네이버 흐름 파일(flow_i.json·kbl_i.json) 우선, 없으면 축구는 ESPN 경기 결과."""
    for fn in (f"flow_{i}.json", f"kbl_{i}.json"):
        d = _load(os.path.join(folder, fn))
        rec = (d.get(side) or {}).get("recent")
        if rec:
            return rec
    if sport == "football" and name_en and kickoff:
        import espn_form
        return espn_form.recent_games(_tid(name_en), kickoff)
    if sport == "basketball" and kickoff:
        tid = _nba_team(name_en)
        if tid:
            return _nba_recent(tid, kickoff)
    return []


def _h2h_block(folder, i, home, away, mark):
    d = _load(os.path.join(folder, f"stats_{i}.json"))
    rows = d.get("h2h_matches") or []
    if not rows:
        return []
    out = ["§vars|h2h"]
    summ = (d.get("h2h") or {}).get("label") or ""
    out.append(f"최근 {len(rows[:5])}차례 맞대결 결과입니다." + (f" {summ}입니다." if summ else ""))
    out += _table(["날짜", "홈", "스코어", "원정"],
                  [[r["date"].replace("-", "/"), r["home"], r["score"].replace(" - ", "-"), r["away"]] for r in rows[:5]])
    return out


# ---------- 축구 ----------
def soccer_block(m, mk, folder, i, mark):
    import espn_form
    home, away = m["home"], m["away"]
    kickoff = mk.get("kickoff_kst") or mk.get("cutoff_kst")  # 지난 글 채우기: 경기 시각 모르면 글 쓴 시각 기준
    asof = mk.get("asof")  # 지난 글 채우기: 시즌 기록을 가져온 날짜(오늘 기준 표기)
    out = []
    ht, hl = _tid(m.get("home_en") or "")
    at, al = _tid(m.get("away_en") or "")
    recs = {}
    for key, tid, lg in (("h", ht, hl), ("a", at, al)):
        try:
            recs[key] = _stats(_get(f"{ESPN}/soccer/{lg}/teams/{tid}")) if tid and lg else {}
        except Exception:
            recs[key] = {}
    hs, as_ = recs["h"], recs["a"]
    # 전력 비교 (두 팀의 리그 기록이 있을 때만)
    if hs.get("rank") and as_.get("rank") and hs.get("gamesPlayed") and as_.get("gamesPlayed"):
        same = hl == al
        lg_ko = LEAGUE_KO.get(hl, "소속 리그")
        notes = ([] if same else ["각 팀 소속 리그 기준"]) + ([f"{asof} 기준 시즌 기록"] if asof else [])
        out.append("§power" + ("|" + " · ".join(notes) if notes else ""))
        if same:
            out.append(f"{lg_ko} 순위는 {home} {_n(hs['rank'])}위(승점 {_n(hs['points'])}점), {away} {_n(as_['rank'])}위(승점 {_n(as_['points'])}점)로 "
                       f"승점 차는 {abs(_n(hs['points']) - _n(as_['points']))}점입니다.")
        else:
            out.append(f"{_j(home, '은', '는')} {LEAGUE_KO.get(hl, '소속 리그')} {_n(hs['rank'])}위(승점 {_n(hs['points'])}점), "
                       f"{_j(away, '은', '는')} {LEAGUE_KO.get(al, '소속 리그')} {_n(as_['rank'])}위(승점 {_n(as_['points'])}점)입니다.")
        def _rec(x):
            return f"{_n(x['gamesPlayed'])}경기 {_n(x['wins'])}승 {_n(x['ties'])}무 {_n(x['losses'])}패"
        rows = [["순위" if same else "소속 리그 순위", f"{_n(hs['rank'])}위", f"{_n(as_['rank'])}위"],
                ["승점", f"{_n(hs['points'])}점", f"{_n(as_['points'])}점"],
                ["전적", _rec(hs), _rec(as_)],
                ["득점·실점", f"{_n(hs['pointsFor'])}·{_n(hs['pointsAgainst'])}", f"{_n(as_['pointsFor'])}·{_n(as_['pointsAgainst'])}"],
                ["득실차", f"{_n(hs['pointDifferential']):+d}", f"{_n(as_['pointDifferential']):+d}"],
                ["경기당 승점", f"{hs['points'] / hs['gamesPlayed']:.2f}점", f"{as_['points'] / as_['gamesPlayed']:.2f}점"],
                ["경기당 득점", f"{hs['pointsFor'] / hs['gamesPlayed']:.2f}골", f"{as_['pointsFor'] / as_['gamesPlayed']:.2f}골"],
                ["경기당 실점", f"{hs['pointsAgainst'] / hs['gamesPlayed']:.2f}골", f"{as_['pointsAgainst'] / as_['gamesPlayed']:.2f}골"]]
        if hs.get("homeGamesPlayed") and as_.get("awayGamesPlayed"):
            rows.append(["홈·원정 성적",
                         f"홈 {_n(hs['homeGamesPlayed'])}경기 {_n(hs['homeWins'])}승 {_n(hs['homeTies'])}무 {_n(hs['homeLosses'])}패 ({_n(hs['homePointsFor'])}득점 {_n(hs['homePointsAgainst'])}실점)",
                         f"원정 {_n(as_['awayGamesPlayed'])}경기 {_n(as_['awayWins'])}승 {_n(as_['awayTies'])}무 {_n(as_['awayLosses'])}패 ({_n(as_['awayPointsFor'])}득점 {_n(as_['awayPointsAgainst'])}실점)"])
        out += _table(["구분", home, away], rows)
        if hs.get("homeGamesPlayed") and as_.get("awayGamesPlayed"):
            hg, ag = hs["homeGamesPlayed"], as_["awayGamesPlayed"]
            out.append(f"{_j(home, '은', '는')} 홈 {_n(hg)}경기에서 경기당 {hs['homePointsFor'] / hg:.2f}득점 {hs['homePointsAgainst'] / hg:.2f}실점, "
                       f"{_j(away, '은', '는')} 원정 {_n(ag)}경기에서 경기당 {as_['awayPointsFor'] / ag:.2f}득점 {as_['awayPointsAgainst'] / ag:.2f}실점을 기록했습니다.")
        gH, gA = hs["gamesPlayed"], as_["gamesPlayed"]
        out.append(f"공격과 수비를 맞대 보면 {home}의 경기당 {hs['pointsFor'] / gH:.2f}득점은 {away}의 경기당 {as_['pointsAgainst'] / gA:.2f}실점과, "
                   f"{away}의 경기당 {as_['pointsFor'] / gA:.2f}득점은 {home}의 경기당 {hs['pointsAgainst'] / gH:.2f}실점과 맞서는 구도입니다.")
        out.append(f"경기당 승점은 {home} {hs['points'] / gH:.2f}점, {away} {as_['points'] / gA:.2f}점으로 {abs(hs['points'] / gH - as_['points'] / gA):.2f}점 차이이고, "
                   f"시즌 무승부는 {home} {_n(hs['ties'])}번, {away} {_n(as_['ties'])}번입니다.")
        if same:
            try:
                srows = _std(hl)
                gh, ga = _gap_text(home, ht, srows), _gap_text(away, at, srows)
                if gh and ga:
                    out.append("§overview")
                    out += [gh, ga]
                    if asof:
                        out.append(f"순위와 승점은 {asof} 기준입니다.")
            except Exception:
                pass
    # 최근 5경기
    hrec = _recent(folder, i, "home", m.get("home_en"), kickoff, "football")
    arec = _recent(folder, i, "away", m.get("away_en"), kickoff, "football")
    hr, ar = _recent_lines(hrec), _recent_lines(arec)
    rest_days = None
    if hr and ar:
        out.append(f"§form|{min(hr['n'], ar['n'])}")
        trow = [["최근 전적", hr["rec"], ar["rec"]], ["득점", f"{hr['gf']}골", f"{ar['gf']}골"], ["실점", f"{hr['ga']}골", f"{ar['ga']}골"]]
        if hs.get("gamesPlayed") and as_.get("gamesPlayed"):
            trow.append(["경기당 득점 (시즌 → 최근)", f"{hs['pointsFor'] / hs['gamesPlayed']:.2f} → {hr['gf'] / hr['n']:.2f}골",
                         f"{as_['pointsFor'] / as_['gamesPlayed']:.2f} → {ar['gf'] / ar['n']:.2f}골"])
            trow.append(["경기당 실점 (시즌 → 최근)", f"{hs['pointsAgainst'] / hs['gamesPlayed']:.2f} → {hr['ga'] / hr['n']:.2f}골",
                         f"{as_['pointsAgainst'] / as_['gamesPlayed']:.2f} → {ar['ga'] / ar['n']:.2f}골"])
        out += _table(["구분", home, away], trow)
        out.append(f"{home} 최근 경기: {hr['games']}.")
        out.append(f"{away} 최근 경기: {ar['games']}.")
        rb, rest_days = _rest_block(home, away, hrec, arec, kickoff, mark) if mk.get("kickoff_kst") else ([], None)
        out += rb
    out += _h2h_block(folder, i, home, away, mark)
    out += _extra(lambda p: p.soccer_players(home, away, ht, hl, at, al))
    if hl == al == "eng.1" and not mk.get("backfill"):
        out += _extra(lambda p: p.epl_absent(home, away, m.get("home_en"), m.get("away_en")))
    if not mk.get("backfill"):
        out += _extra(lambda p: p.venue_weather("football", home, kickoff, [x for x in (hl, "uefa.champions", "uefa.europa", "uefa.europa.conf") if x], (ht, at)))
    # 관전 포인트 (위 숫자에서만 만든 문장)
    pts = []
    if hr:
        pts.append(f"{_j(home, '이', '가')} 최근 {hr['n']}경기 {hr['ga']}실점의 수비를 홈에서 안정시킬 수 있는지")
    if ar:
        pts.append(f"{_j(away, '이', '가')} 최근 {ar['n']}경기 {ar['gf']}득점의 공격을 원정에서도 이어 가는지")
    if hs.get("rank") and as_.get("rank") and hl == al:
        pts.append(f"{_n(hs['rank'])}위와 {_n(as_['rank'])}위, 승점 차 {abs(_n(hs['points']) - _n(as_['points']))}점이 이 경기 뒤 어떻게 달라지는지")
    if hs.get("homeGamesPlayed") and as_.get("awayGamesPlayed"):
        pts.append(f"{home}의 홈 경기당 {hs['homePointsAgainst'] / hs['homeGamesPlayed']:.2f}실점과 {away}의 원정 경기당 "
                   f"{as_['awayPointsFor'] / as_['awayGamesPlayed']:.2f}득점 가운데 어느 쪽이 먼저 흔들리는지")
    if rest_days and abs(rest_days[0] - rest_days[1]) >= 2:
        pts.append(f"직전 경기 후 휴식 일수가 {home} {rest_days[0]}일, {away} {rest_days[1]}일로 갈리는 만큼 체력 부담이 어느 쪽에 더 걸리는지")
    if len(pts) >= 2:
        out.append("§pts")
        out += [f"{k}) {p}" for k, p in enumerate(pts, 1)]
    return out


def _extra(fn):
    """선수·결장·날씨 구역 (player_info.py). 실패해도 나머지 구역은 그대로."""
    try:
        import player_info
        return fn(player_info)
    except Exception as e:
        print(f"  [추가 정보 건너뜀] {str(e)[:80]}")
        return []


# ---------- 농구 ----------
_nba_cache = {}


def _nba_team(name_en):
    import espn_form
    if "teams" not in _nba_cache:
        t = _get(f"{ESPN}/basketball/nba/teams")["sports"][0]["leagues"][0]["teams"]
        _nba_cache["teams"] = [(espn_form._core(x["team"]["displayName"]), x["team"]["id"]) for x in t]
    nm = name_en or ""
    # ESPN은 'LA Clippers', 별칭 파일은 'Los Angeles Clippers' 라서 둘 다 시도 (2026-12-19: 마이애미 vs 클리퍼스 글에 데이터 구역이 안 붙음)
    for cand in (nm, re.sub(r"(?i)^los angeles\b", "LA", nm), re.sub(r"(?i)^LA\b", "Los Angeles", nm)):
        want = espn_form._core(cand)
        for core, tid in _nba_cache["teams"]:
            if core and core == want:
                return tid
    return None


def _nba_injuries():
    if "inj" not in _nba_cache:
        _nba_cache["inj"] = {t["id"]: t["injuries"] for t in _get(f"{ESPN}/basketball/nba/injuries")["injuries"]}
    return _nba_cache["inj"]


def _inj_text(items):
    out = []
    for x in items:
        st = STATUS_KO.get((x.get("status") or "").lower())
        if not st:
            continue
        typ = ((x.get("details") or {}).get("type") or x.get("type", {}).get("description") or "").lower()
        part = next((v for k, v in BODY_KO.items() if k in typ), "")
        out.append(f"{x['athlete']['displayName']}({part + ' ' if part else ''}{st})")
    return out


def basketball_block(m, mk, folder, i, mark):
    home, away = m["home"], m["away"]
    kickoff = mk.get("kickoff_kst") or mk.get("cutoff_kst")  # 지난 글 채우기: 경기 시각 모르면 글 쓴 시각 기준
    asof = mk.get("asof")  # 지난 글 채우기: 시즌 기록을 가져온 날짜(오늘 기준 표기)
    out = []
    hid, aid = _nba_team(m.get("home_en")), _nba_team(m.get("away_en"))
    nba = bool(hid and aid)
    if nba:
        hs, as_ = (_stats(_get(f"{ESPN}/basketball/nba/teams/{t}")) for t in (hid, aid))
        if hs.get("gamesPlayed") and as_.get("gamesPlayed"):
            out.append("§power" + (f"|{asof} 기준 시즌 기록" if asof else ""))
            def _stk(x):
                st = x.get("streak") or 0
                return f"{abs(_n(st))}연승 중" if st >= 2 else (f"{abs(_n(st))}연패 중" if st <= -2 else "-")
            rows = [["전적", f"{_n(hs['wins'])}승 {_n(hs['losses'])}패", f"{_n(as_['wins'])}승 {_n(as_['losses'])}패"],
                    ["승률", f"{hs['winPercent']:.3f}", f"{as_['winPercent']:.3f}"],
                    ["평균 득점", f"{hs['avgPointsFor']:.1f}점", f"{as_['avgPointsFor']:.1f}점"],
                    ["평균 실점", f"{hs['avgPointsAgainst']:.1f}점", f"{as_['avgPointsAgainst']:.1f}점"],
                    ["득실 마진", f"{hs['avgPointsFor'] - hs['avgPointsAgainst']:+.1f}", f"{as_['avgPointsFor'] - as_['avgPointsAgainst']:+.1f}"],
                    ["연속 기록", _stk(hs), _stk(as_)]]
            out += _table(["구분", home, away], rows)
            out.append(f"공격과 수비를 맞대 보면 {home}의 평균 {hs['avgPointsFor']:.1f}득점은 {away}의 평균 {as_['avgPointsAgainst']:.1f}실점과, "
                       f"{away}의 평균 {as_['avgPointsFor']:.1f}득점은 {home}의 평균 {hs['avgPointsAgainst']:.1f}실점과 맞서는 구도입니다.")
            mh, ma = hs['avgPointsFor'] - hs['avgPointsAgainst'], as_['avgPointsFor'] - as_['avgPointsAgainst']
            out.append(f"득실 마진은 {home} {mh:+.1f}점, {away} {ma:+.1f}점으로 {abs(mh - ma):.1f}점 차이입니다.")
    hrec = _recent(folder, i, "home", m.get("home_en"), kickoff, "basketball")
    arec = _recent(folder, i, "away", m.get("away_en"), kickoff, "basketball")
    wk = None
    if not nba and kickoff:
        try:  # WKBL(여자프로농구): 공식 사이트 순위·경기 결과
            import wkbl_data
            wk = wkbl_data.match_data(home, away, kickoff)
        except Exception as e:
            print(f"  [WKBL 자료 건너뜀] {str(e)[:60]}")
    if wk:
        wh, wa = wk["home"], wk["away"]
        sh, sa = wk["st"][wh], wk["st"][wa]
        def _wstk(x):
            mm = re.match(r"([WL])(\d+)", str(x).strip())
            return (f"{mm.group(2)}연승" if mm.group(1) == "W" else f"{mm.group(2)}연패") if mm else "-"
        def _l5(x):
            mm = re.match(r"(\d+)-(\d+)", str(x))
            return f"{mm.group(1)}승 {mm.group(2)}패" if mm else str(x)
        ph, pa_ = wk[wh], wk[wa]
        out.append("§power" + (f"|{asof} 기준 시즌 기록" if asof else ""))
        rows = [["순위", f"{sh['rank']}위", f"{sa['rank']}위"],
                ["전적", f"{sh['w']}승 {sh['l']}패", f"{sa['w']}승 {sa['l']}패"],
                ["승률", f"{sh['pct']:.1f}%", f"{sa['pct']:.1f}%"],
                ["홈 성적", sh["home"].replace("-", "승 ") + "패", sa["home"].replace("-", "승 ") + "패"],
                ["원정 성적", sh["away"].replace("-", "승 ") + "패", sa["away"].replace("-", "승 ") + "패"],
                ["최근 5경기", _l5(sh["last5"]), _l5(sa["last5"])],
                ["연속 기록", _wstk(sh["streak"]), _wstk(sa["streak"])],
                ["평균 득점", f"{ph['avg_pf']:.1f}점", f"{pa_['avg_pf']:.1f}점"],
                ["평균 실점", f"{ph['avg_pa']:.1f}점", f"{pa_['avg_pa']:.1f}점"],
                ["득실 마진", f"{ph['avg_pf'] - ph['avg_pa']:+.1f}", f"{pa_['avg_pf'] - pa_['avg_pa']:+.1f}"]]
        out += _table(["구분", home, away], rows)
        out.append(f"여자프로농구 순위는 {home} {sh['rank']}위({sh['w']}승 {sh['l']}패), {away} {sa['rank']}위({sa['w']}승 {sa['l']}패)입니다.")
        out.append(f"공격과 수비를 맞대 보면 {home}의 평균 {ph['avg_pf']:.1f}득점은 {away}의 평균 {pa_['avg_pa']:.1f}실점과, "
                   f"{away}의 평균 {pa_['avg_pf']:.1f}득점은 {home}의 평균 {ph['avg_pa']:.1f}실점과 맞서는 구도입니다.")
        mh, ma = ph['avg_pf'] - ph['avg_pa'], pa_['avg_pf'] - pa_['avg_pa']
        out.append(f"득실 마진은 {home} {mh:+.1f}점, {away} {ma:+.1f}점으로 {abs(mh - ma):.1f}점 차이입니다.")
        if not hrec:
            hrec = ph["recent"]
        if not arec:
            arec = pa_["recent"]
    kd = {} if (nba or wk) else _load(os.path.join(folder, f"kbl_{i}.json"))
    ks = kd.get("season") or {}
    if ks.get("home") and ks.get("away"):  # KBL: 공식 경기 결과를 집계한 시즌 기록
        a1, a2 = ks["home"], ks["away"]
        def _kst(x):
            k = x.get("streak") or 0
            return f"{abs(k)}연승" if k > 0 else (f"{abs(k)}연패" if k < 0 else "-")
        _as = kd.get("asof") or asof
        out.append("§power" + (f"|{_as} 기준 시즌 기록" if _as else ""))
        rows = [["순위", f"{a1['rank']}위", f"{a2['rank']}위"],
                ["전적", f"{a1['w']}승 {a1['l']}패", f"{a2['w']}승 {a2['l']}패"],
                ["승률", f"{a1['w'] / a1['gp'] * 100:.1f}%", f"{a2['w'] / a2['gp'] * 100:.1f}%"],
                ["홈 성적", f"{a1['hw']}승 {a1['hl']}패", f"{a2['hw']}승 {a2['hl']}패"],
                ["원정 성적", f"{a1['aw']}승 {a1['al']}패", f"{a2['aw']}승 {a2['al']}패"],
                ["최근 5경기", f"{a1['l5w']}승 {a1['l5l']}패", f"{a2['l5w']}승 {a2['l5l']}패"],
                ["연속 기록", _kst(a1), _kst(a2)],
                ["평균 득점", f"{a1['avg_pf']:.1f}점", f"{a2['avg_pf']:.1f}점"],
                ["평균 실점", f"{a1['avg_pa']:.1f}점", f"{a2['avg_pa']:.1f}점"],
                ["득실 마진", f"{a1['avg_pf'] - a1['avg_pa']:+.1f}", f"{a2['avg_pf'] - a2['avg_pa']:+.1f}"]]
        out += _table(["구분", home, away], rows)
        out.append(f"KBL 정규시즌 승률 순위는 {home} {a1['rank']}위({a1['w']}승 {a1['l']}패), {away} {a2['rank']}위({a2['w']}승 {a2['l']}패)입니다. 공식 경기 결과를 집계한 순위입니다.")
        out.append(f"공격과 수비를 맞대 보면 {home}의 평균 {a1['avg_pf']:.1f}득점은 {away}의 평균 {a2['avg_pa']:.1f}실점과, "
                   f"{away}의 평균 {a2['avg_pf']:.1f}득점은 {home}의 평균 {a1['avg_pa']:.1f}실점과 맞서는 구도입니다.")
        m1, m2 = a1['avg_pf'] - a1['avg_pa'], a2['avg_pf'] - a2['avg_pa']
        out.append(f"득실 마진은 {home} {m1:+.1f}점, {away} {m2:+.1f}점으로 {abs(m1 - m2):.1f}점 차이입니다.")
    hr, ar = _recent_lines(hrec), _recent_lines(arec)
    rest_days = None
    if hr and ar:
        out.append(f"§form|{min(hr['n'], ar['n'])}")
        brow = [["최근 전적", hr["rec"], ar["rec"]],
                ["평균 득점", f"{hr['gf'] / hr['n']:.1f}점", f"{ar['gf'] / ar['n']:.1f}점"],
                ["평균 실점", f"{hr['ga'] / hr['n']:.1f}점", f"{ar['ga'] / ar['n']:.1f}점"]]
        if nba and hs.get("gamesPlayed") and as_.get("gamesPlayed"):
            brow.append(["평균 득점 (시즌 → 최근)", f"{hs['avgPointsFor']:.1f} → {hr['gf'] / hr['n']:.1f}점", f"{as_['avgPointsFor']:.1f} → {ar['gf'] / ar['n']:.1f}점"])
            brow.append(["평균 실점 (시즌 → 최근)", f"{hs['avgPointsAgainst']:.1f} → {hr['ga'] / hr['n']:.1f}점", f"{as_['avgPointsAgainst']:.1f} → {ar['ga'] / ar['n']:.1f}점"])
        out += _table(["구분", home, away], brow)
        for nm, r in ((home, hr), (away, ar)):
            out.append(f"{nm} 최근 경기: {r['games']}.")
        rb, rest_days = _rest_block(home, away, hrec, arec, kickoff, mark) if mk.get("kickoff_kst") else ([], None)
        out += rb
    hb = _h2h_block(folder, i, home, away, mark)
    if not hb and kd.get("h2h_games"):
        hh = kd["h2h_games"][::-1]
        wins = sum(1 for g in hh if (g["home"].split(" ")[-1] == home.split(" ")[-1] and g["hs"] > g["as"]) or (g["away"].split(" ")[-1] == home.split(" ")[-1] and g["as"] > g["hs"]))
        hb = ["§vars|h2h", f"이번 시즌 {len(hh)}차례 맞대결 결과입니다. {home} {wins}승 {len(hh) - wins}패입니다."]
        hb += _table(["날짜", "홈", "스코어", "원정"], [[g["date"].replace("-", "/"), g["home"], f"{g['hs']}-{g['as']}", g["away"]] for g in hh])
    if not hb and wk and wk["h2h"]:
        hh = wk["h2h"][::-1]
        wins = sum(1 for g in hh if (g["home"] == wk["home"] and g["hs"] > g["as"]) or (g["away"] == wk["home"] and g["as"] > g["hs"]))
        hb = ["§vars|h2h", f"최근 {len(hh)}차례 맞대결 결과입니다. {home} {wins}승 {len(hh) - wins}패입니다."]
        hb += _table(["날짜", "홈", "스코어", "원정"], [[g["date"].strftime("%Y/%m/%d"), g["home"], f"{g['hs']}-{g['as']}", g["away"]] for g in hh])
    out += hb
    if nba and not mk.get("backfill"):
        try:
            inj = _nba_injuries()
            hi, ai = _inj_text(inj.get(hid, [])), _inj_text(inj.get(aid, []))
            if hi or ai:
                out.append("§vars|inj")
                out.append("ESPN 부상자 명단 기준이며 경기 전 변동될 수 있습니다.")
                for nm, lst in ((home, hi), (away, ai)):
                    out.append(f"· {nm}: " + (", ".join(lst) if lst else "명단에 오른 선수 없음"))
        except Exception:
            pass
    if not mk.get("backfill"):
        if nba:
            out += _extra(lambda p: p.nba_players(home, away, hid, aid, kickoff))
            out += _extra(lambda p: p.venue_weather("basketball", home, kickoff, ["nba"], (hid, aid)))
        else:
            out += _extra(lambda p: p.venue_weather("basketball", home, kickoff))
    pts = []
    if hr and ar:
        pts.append(f"{_j(home, '이', '가')} 최근 {hr['n']}경기 평균 {hr['gf'] / hr['n']:.1f}득점의 공격 흐름을 이어 가는지")
        pts.append(f"{_j(away, '이', '가')} 최근 {ar['n']}경기 평균 {ar['ga'] / ar['n']:.1f}실점의 수비를 유지하는지")
    if rest_days and abs(rest_days[0] - rest_days[1]) >= 1:
        pts.append(f"직전 경기 후 휴식 일수가 {home} {rest_days[0]}일, {away} {rest_days[1]}일로 다른 만큼 체력 부담이 어느 쪽에 더 걸리는지")
    if len(pts) >= 2:
        out.append("§pts")
        out += [f"{k}) {p}" for k, p in enumerate(pts, 1)]
    return out



# ---------- 배구 (KOVO 공식 V-리그 기록, 2026-12-19) ----------
def volleyball_block(m, mk, folder, i, mark):
    import kovo_data
    home, away = m["home"], m["away"]
    kickoff = mk.get("kickoff_kst") or mk.get("cutoff_kst")
    asof = mk.get("asof")
    d = kovo_data.match_data(home, away, kickoff) if kickoff else None
    if not d:
        return []
    hc, ac = d["home"], d["away"]
    a1, a2 = d["st"][hc], d["st"][ac]
    out = ["§power" + (f"|{asof} 기준 시즌 기록" if asof else "")]
    def _st(x):
        k = x["streak"]
        return f"{abs(k)}연승" if k > 0 else f"{abs(k)}연패"
    rows = [["순위", f"{a1['rank']}위", f"{a2['rank']}위"],
            ["승점", f"{a1['pts']}점", f"{a2['pts']}점"],
            ["전적", f"{a1['w']}승 {a1['l']}패", f"{a2['w']}승 {a2['l']}패"],
            ["세트 득실", f"{a1['sw']}-{a1['sl']} (득실률 {a1['sw'] / max(a1['sl'], 1):.2f})", f"{a2['sw']}-{a2['sl']} (득실률 {a2['sw'] / max(a2['sl'], 1):.2f})"],
            ["홈 성적", f"{a1['hw']}승 {a1['hl']}패", f"{a2['hw']}승 {a2['hl']}패"],
            ["원정 성적", f"{a1['aw']}승 {a1['al']}패", f"{a2['aw']}승 {a2['al']}패"],
            ["최근 5경기", f"{a1['l5w']}승 {a1['l5l']}패", f"{a2['l5w']}승 {a2['l5l']}패"],
            ["연속 기록", _st(a1), _st(a2)],
            ["세트당 평균 득점", f"{a1['set_pf']:.1f}점", f"{a2['set_pf']:.1f}점"],
            ["세트당 평균 실점", f"{a1['set_pa']:.1f}점", f"{a2['set_pa']:.1f}점"]]
    out += _table(["구분", home, away], rows)
    out.append(f"V-리그 승점 순위는 {home} {a1['rank']}위(승점 {a1['pts']}점), {away} {a2['rank']}위(승점 {a2['pts']}점)로 "
               f"승점 차는 {abs(a1['pts'] - a2['pts'])}점입니다.")
    out.append(f"공격과 수비를 맞대 보면 {home}의 세트당 평균 {a1['set_pf']:.1f}득점은 {away}의 세트당 평균 {a2['set_pa']:.1f}실점과, "
               f"{away}의 세트당 평균 {a2['set_pf']:.1f}득점은 {home}의 세트당 평균 {a1['set_pa']:.1f}실점과 맞서는 구도입니다.")
    hrec, arec = d[hc]["recent"], d[ac]["recent"]
    if hrec and arec:
        out.append(f"§form|{min(len(hrec), len(arec))}")
        def _avg(rec):
            n = len(rec)
            sets = sum(r["pf"] + r["pa"] for r in rec)
            return {"rec": f"{sum(1 for r in rec if r['result'] == '승')}승 {sum(1 for r in rec if r['result'] == '패')}패",
                    "sw": sum(r["pf"] for r in rec) / n, "sl": sum(r["pa"] for r in rec) / n,
                    "ppf": sum(r["setpf"] for r in rec) / sets, "ppa": sum(r["setpa"] for r in rec) / sets, "n": n}
        h_, a_ = _avg(hrec), _avg(arec)
        out += _table(["구분", home, away],
                      [["최근 전적", h_["rec"], a_["rec"]],
                       ["경기당 평균 세트 득실", f"{h_['sw']:.1f}-{h_['sl']:.1f}", f"{a_['sw']:.1f}-{a_['sl']:.1f}"],
                       ["세트당 평균 득점", f"{h_['ppf']:.1f}점", f"{a_['ppf']:.1f}점"],
                       ["세트당 평균 실점", f"{h_['ppa']:.1f}점", f"{a_['ppa']:.1f}점"]])
        for nm, rec in ((home, hrec), (away, arec)):
            out.append(f"{nm} 최근 경기: " + ", ".join(f"{r['date'].replace('.', '/')} {r['opp']} {r['pf']}-{r['pa']} {r['result']}({'홈' if r['home'] else '원정'})" for r in rec) + ".")
        rb, rest_days = _rest_block(home, away, hrec, arec, kickoff, mark) if mk.get("kickoff_kst") else ([], None)
        out += rb
    else:
        rest_days = None
        h_ = a_ = None
    if d["h2h"]:
        hh = d["h2h"][::-1]
        wins = sum(1 for g in hh if (g["h"] == hc and g["hs"] > g["as"]) or (g["a"] == hc and g["as"] > g["hs"]))
        out += ["§vars|h2h", f"최근 {len(hh)}차례 맞대결 결과입니다. {home} {wins}승 {len(hh) - wins}패입니다."]
        out += _table(["날짜", "홈", "세트 스코어", "원정"],
                      [[g["date"].strftime("%Y/%m/%d"), kovo_data.SHORT[g["h"]], f"{g['hs']}-{g['as']}", kovo_data.SHORT[g["a"]]] for g in hh])
    if not mk.get("backfill"):
        out += _extra(lambda p: p.venue_weather("volleyball", home, kickoff))
    pts = []
    if h_ and a_:
        pts.append(f"{_j(home, '이', '가')} 최근 {h_['n']}경기 세트당 평균 {h_['ppf']:.1f}득점의 공격 흐름을 이어 가는지")
        pts.append(f"{_j(away, '이', '가')} 최근 {a_['n']}경기 세트당 평균 {a_['ppa']:.1f}실점의 수비를 유지하는지")
    if abs(a1["rank"] - a2["rank"]) >= 1:
        pts.append(f"{a1['rank']}위와 {a2['rank']}위, 승점 차 {abs(a1['pts'] - a2['pts'])}점이 이 경기 뒤 어떻게 달라지는지")
    if rest_days and abs(rest_days[0] - rest_days[1]) >= 1:
        pts.append(f"직전 경기 후 휴식 일수가 {home} {rest_days[0]}일, {away} {rest_days[1]}일로 다른 만큼 체력 부담이 어느 쪽에 더 걸리는지")
    if len(pts) >= 2:
        out.append("§pts")
        out += [f"{k}) {p}" for k, p in enumerate(pts, 1)]
    return out


# ---------- 소제목 정리 (2026-12-18 제프: 매번 같은 8개 대신 경기 성격에 맞게 4~6개로 변주) ----------
TITLES = {"overview": ["경기 개요", "경기 일정과 대진", "이 경기 한눈에 보기"],
          "power": ["전력 비교", "기록으로 보는 두 팀", "두 팀 전력 분석"],
          "form": ["최근 {n}경기 흐름과 일정", "최근 {n}경기와 휴식 일수", "컨디션 체크: 최근 {n}경기·일정"],
          "pts": ["관전 포인트", "승부를 가를 변수", "핵심 승부처"],
          "players": ["주요 선수 기록", "눈여겨볼 선수", "키 플레이어 점검"],
          "absent": ["결장·부상 선수", "부상자와 결장 소식", "빠지는 선수 점검"],
          "venue": ["경기장과 날씨", "경기 장소와 날씨 예보", "현장 조건: 경기장·날씨"]}
TITLES_VARS = {"both": ["맞대결 기록과 결장 변수", "상대 전적과 부상 변수"], "h2h": ["최근 맞대결 기록", "상대 전적 돌아보기"],
               "inj": ["결장·부상 변수", "부상자 명단 점검"]}
TITLES_END = ["결론", "종합 전망", "경기 정리"]


def _seed(m):
    import zlib
    return zlib.crc32(f"{m['home']}|{m['away']}".encode("utf-8"))


def assemble(lines, seed, single, ngames):
    """'§이름|값' 표시가 붙은 줄 묶음을 정해진 순서로 소제목(##=h2, ###=h3)과 함께 이어 붙인다. 소제목은 경기마다 말을 돌려 씀."""
    groups, order, notes = {}, ["overview", "power", "form", "vars", "players", "absent", "venue", "pts"], {}
    cur = None
    for ln in lines:
        if ln.startswith("§"):
            name, _, val = ln[1:].partition("|")
            cur = name
            groups.setdefault(name, [])
            if val and name == "vars":
                notes.setdefault("vars", set()).add(val)
            elif val and name == "form":
                notes["n"] = val
            elif val:
                groups[name].append(val + "입니다." if not val.endswith("다.") else val)
            continue
        groups.setdefault(cur or "overview", []).append(ln)
    out = []
    for k, name in enumerate(order):
        body = groups.get(name)
        if not body:
            continue
        if name == "vars":
            has = notes.get("vars", set())
            key = "both" if {"h2h", "inj"} <= has else ("h2h" if "h2h" in has else "inj")
            title = TITLES_VARS[key][(seed >> 3) % len(TITLES_VARS[key])]
        else:
            opts = TITLES[name]
            title = opts[(seed >> (k + 1)) % len(opts)].replace("{n}", str(notes.get("n", 5)))
        if single:
            lvl = "##"
        else:  # 조합 글: 경기 개요(와 2경기까지는 관전 포인트)만 h2, 나머지는 h3
            lvl = "##" if name == "overview" or (name == "pts" and ngames <= 2) else "###"
        out.append(f"{lvl} {title}")
        out += body
    return out


_TOKEN_FIX = [(r"\bHOME\s*팀", "홈팀"), (r"\bAWAY\s*팀", "원정팀"), (r"\s*[·•]\s*(?:HOME|AWAY)\b[,:]?", ""),
              (r"(?<![A-Za-z])(?:HOME|AWAY)\s*[:：]\s*", "")]


def clean(body):
    """원문에서 따라온 'HOME / AWAY' 같은 영어 꼬리표를 없앰. 그래도 남은 빈칸 변수({x}, None, nan)는 경고만."""
    new = body
    for pat, rep in _TOKEN_FIX:
        new = re.sub(pat, rep, new)
    left = re.findall(r"\b(?:HOME|AWAY)\b|\{[A-Za-z_]+\}|\bNone\b|\bnan\b|\bundefined\b", new)
    if left:
        print(f"  [미치환 변수 경고] {sorted(set(left))}")
    return new


# ---------- 본문에 끼우기 ----------
def insert_blocks(body, blocks, heads):
    """blocks: {경기번호: [줄…]} — 조합 글은 '@@경기N' 구역 끝, 단일 글은 '결론' 소제목 앞.
    heads: {경기번호: [줄…]} — 경기 기본 정보, 조합 글은 '@@경기N' 바로 뒤, 단일 글은 본문 맨 앞."""
    if re.search(r"(?m)^@@경기\d+\s*$", body):
        parts = re.split(r"(?m)^(@@(?:경기\d+|결론))\s*$", body)
        res = [parts[0]]
        for tag, text in zip(parts[1::2], parts[2::2]):
            res.append(tag)
            n = re.match(r"@@경기(\d+)", tag)
            k = int(n.group(1)) if n else None
            extra = blocks.get(k) if n else None
            head = ("\n" + "\n".join(heads[k]) + "\n") if n and heads.get(k) else ""
            res.append(head + text.rstrip("\n") + ("\n" + "\n".join(extra) + "\n\n" if extra else "\n\n"))
        return "".join(res).rstrip("\n")
    extra = blocks.get(1)
    mm = list(re.finditer(r"(?m)^[◆■] 결론\s*$", body))
    if not extra or not mm:
        return body
    pos = mm[-1].start()
    out = body[:pos] + "\n".join(extra) + "\n\n" + body[pos:]
    return ("\n".join(heads[1]) + "\n" + out) if heads.get(1) else out


def insert_blocks_d(body, blocks, heads, ms):
    """배구(스타일 D): 데이터 구역을 각 경기의 '▶ 픽:' 줄 바로 앞에 넣는다(승부 분석 문단 → 데이터 구역 → 픽 줄)."""
    def lines_for(k):
        ls = list(heads.get(k, [])) + list(blocks.get(k, []))
        if len(ms) > 1:
            pre = f"{ms[k - 1]['home']} vs {ms[k - 1]['away']} "
            ls = [re.sub(r"^(#+ )", lambda m_: m_.group(1) + pre, x) for x in ls]
        return ls

    def put(text, k):
        ls = lines_for(k)
        if not ls:
            return text
        idx = [m_.start() for m_ in re.finditer(r"(?m)^\s*▶ 픽:", text)]
        add = "\n".join(ls) + "\n\n"
        if idx:
            pos = idx[0] if len(ms) > 1 else idx[-1]
            return text[:pos] + add + text[pos:]
        return text.rstrip("\n") + "\n\n" + add.rstrip("\n") + "\n"

    if re.search(r"(?m)^@@경기\d+\s*$", body):
        parts = re.split(r"(?m)^(@@(?:경기\d+|결론))\s*$", body)
        res = [parts[0]]
        for tag, text in zip(parts[1::2], parts[2::2]):
            n = re.match(r"@@경기(\d+)", tag)
            res.append(tag)
            res.append(put(text, int(n.group(1))) if n else text)
        return "".join(res).rstrip("\n")
    return put(body, 1)


def build_sections(folder, post, board):
    """경기마다 (경기 개요 줄, 나머지 데이터 구역 줄)을 만든다 → {경기번호: (heads, blocks)}"""
    style = board.get("style", "C")
    sport = board.get("sport", "football")
    mark = "◆" if style == "C" else ("▣" if style == "D" else "■")
    out = {}
    ms = post.get("matches", [])
    for i, m in enumerate(ms, 1):
        try:
            m = _with_en(m)
            mk = _load(os.path.join(folder, f"match_{i}.json"))
            lines = (soccer_block(m, mk, folder, i, mark) if sport == "football" else volleyball_block(m, mk, folder, i, mark) if sport == "volleyball"
                     else basketball_block(m, mk, folder, i, mark))
            if len([x for x in lines if not x.startswith("§")]) >= 4:
                kt = _kick_txt(mk.get("kickoff_kst"))
                lg = (post.get("league_label") or mk.get("league_ko") or "").strip()
                info = ["§overview"]
                if kt:
                    info.append(f"{kt}(한국 시간) {lg + ' ' if lg else ''}{m['home']} vs {m['away']} 경기입니다.")
                full = assemble(info + lines, _seed(m) + i * 7, len(ms) == 1, len(ms))
                # 첫 구역(경기 개요)은 본문 앞, 나머지는 결론 앞(조합은 경기 구역 끝)
                cut = next((k for k, x in enumerate(full[1:], 1) if x.startswith("#") and "개요" not in x and "일정과 대진" not in x and "한눈에" not in x), len(full))
                out[i] = (full[:cut], full[cut:])
        except Exception as e:
            print(f"  [데이터 구역 건너뜀] 경기 {i}: {str(e)[:80]}")
    return out


def _fit(folder, m, sport, body, heads, blocks):
    try:
        import fit
        m = _with_en(m)
        mk = _load(os.path.join(folder, "match_1.json"))
        ko = mk.get("kickoff_kst") or mk.get("cutoff_kst")
        foot = sport == "football"
        extras = []
        if sport != "volleyball":
            extras.append(lambda: fit.recent_detail(m["home"], m["away"], _recent(folder, 1, "home", m.get("home_en"), ko, sport),
                                                    _recent(folder, 1, "away", m.get("away_en"), ko, sport), foot))
        if sport == "volleyball" and ko:
            import kovo_data
            kd = lambda: kovo_data.match_data(m["home"], m["away"], ko)
            extras.append(lambda: fit.volley_detail(m["home"], m["away"], kd()))
            extras.append(lambda: fit.volley_h2h_sets(kd()))
        if foot:
            extras.append(lambda: fit.squad_table(m["home"], m["away"], *_tid(m.get("home_en") or ""), *_tid(m.get("away_en") or "")))
        try:  # 황소TV 라인업·결장 페이지 자료 (2026-12-23 제프)
            import lineups_feed as LF
            hit = None if mk.get("backfill") else LF.find(m["home"], m["away"], ko)
            if hit:
                add = LF.lineup(m["home"], m["away"], hit, LF.out_names(blocks))
                if add:
                    pos = next((k for k in range(len(blocks) - 1, -1, -1) if blocks[k].startswith("#")), len(blocks))
                    blocks = blocks[:pos] + add + blocks[pos:]
                if not any(x.startswith(("| 순위 |", "| 소속 리그 순위 |", "| 전적 |")) for x in blocks):
                    extras.insert(0, lambda: LF.records(m["home"], m["away"], hit, foot))
        except Exception as e:
            print(f"  [라인업 자료 건너뜀] {str(e)[:60]}")
        return fit.fit(body, heads, blocks, extras)
    except Exception as e:
        print(f"  [글자수 맞추기 건너뜀] {str(e)[:80]}")
        return heads, blocks


def apply(folder, post, board):
    """본문(post['body'])에 데이터 구역을 끼운 새 본문을 돌려준다. 실패하면 원래 본문."""
    body = clean(post.get("body", ""))
    style = board.get("style", "C")
    sport = board.get("sport", "football")
    if (sport, style) not in (("football", "C"), ("basketball", "A"), ("volleyball", "D")):
        return body
    mark = "◆" if style == "C" else ("▣" if style == "D" else "■")
    ms = post.get("matches", [])
    secs = build_sections(folder, post, board)
    blocks = {i: v[1] for i, v in secs.items()}
    heads = {i: v[0] for i, v in secs.items()}
    if len(ms) == 1:  # 글자수 1500~2000자 맞추기 (2026-12-23 제프)
        heads[1], blocks[1] = _fit(folder, ms[0], sport, body, heads.get(1, []), blocks.get(1, []))
        if not blocks[1]:
            del blocks[1]
    if not blocks:
        return body
    new = insert_blocks_d(body, blocks, heads, ms) if sport == "volleyball" else insert_blocks(body, blocks, heads)
    if len(ms) == 1 and sport != "volleyball":  # 결론 소제목도 경기마다 말을 돌려 씀
        t = TITLES_END[(_seed(ms[0]) >> 5) % len(TITLES_END)]
        idx = [m_.start() for m_ in re.finditer(r"(?m)^[◆■] 결론\s*$", new)]
        if idx and t != "결론":
            new = new[:idx[-1]] + f"{mark} {t}" + new[idx[-1] + len(f'{mark} 결론'):]
    print(f"  데이터 구역 추가: 경기 {sorted(blocks)} (+{len(new) - len(body)}자)")
    return new
