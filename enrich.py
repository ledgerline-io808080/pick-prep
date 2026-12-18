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
        return espn_form.recent_games(espn_form.team_id(name_en), kickoff)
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
    out = [f"{mark} 최근 맞대결 기록"]
    summ = (d.get("h2h") or {}).get("label") or ""
    out.append(f"최근 {len(rows[:5])}차례 맞대결 결과입니다." + (f" {summ}입니다." if summ else ""))
    out += _table(["날짜", "홈", "스코어", "원정"],
                  [[r["date"].replace("-", "/"), r["home"], r["score"].replace(" - ", "-"), r["away"]] for r in rows[:5]])
    return out


# ---------- 축구 ----------
def soccer_block(m, mk, folder, i, mark):
    import espn_form
    home, away = m["home"], m["away"]
    kickoff = mk.get("kickoff_kst")
    out = []
    ht, hl = espn_form.team_id(m.get("home_en") or "")
    at, al = espn_form.team_id(m.get("away_en") or "")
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
        out.append(f"{mark} 두 팀 전력 비교" + ("" if same else " (각 팀 소속 리그 기준)"))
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
                ["득실차", f"{_n(hs['pointDifferential']):+d}", f"{_n(as_['pointDifferential']):+d}"]]
        if hs.get("homeGamesPlayed") and as_.get("awayGamesPlayed"):
            rows.append(["홈·원정 성적",
                         f"홈 {_n(hs['homeGamesPlayed'])}경기 {_n(hs['homeWins'])}승 {_n(hs['homeTies'])}무 {_n(hs['homeLosses'])}패 ({_n(hs['homePointsFor'])}득점 {_n(hs['homePointsAgainst'])}실점)",
                         f"원정 {_n(as_['awayGamesPlayed'])}경기 {_n(as_['awayWins'])}승 {_n(as_['awayTies'])}무 {_n(as_['awayLosses'])}패 ({_n(as_['awayPointsFor'])}득점 {_n(as_['awayPointsAgainst'])}실점)"])
        out += _table(["구분", home, away], rows)
    # 최근 5경기
    hr = _recent_lines(_recent(folder, i, "home", m.get("home_en"), kickoff, "football"))
    ar = _recent_lines(_recent(folder, i, "away", m.get("away_en"), kickoff, "football"))
    if hr and ar:
        out.append(f"{mark} 최근 {min(hr['n'], ar['n'])}경기 흐름")
        out += _table(["구분", home, away], [["최근 전적", hr["rec"], ar["rec"]], ["득점", f"{hr['gf']}골", f"{ar['gf']}골"], ["실점", f"{hr['ga']}골", f"{ar['ga']}골"]])
        out.append(f"{home} 최근 경기: {hr['games']}.")
        out.append(f"{away} 최근 경기: {ar['games']}.")
    out += _h2h_block(folder, i, home, away, mark)
    # 관전 포인트 (위 숫자에서만 만든 문장)
    pts = []
    if hr:
        pts.append(f"{_j(home, '이', '가')} 최근 {hr['n']}경기 {hr['ga']}실점의 수비를 홈에서 안정시킬 수 있는지")
    if ar:
        pts.append(f"{_j(away, '이', '가')} 최근 {ar['n']}경기 {ar['gf']}득점의 공격을 원정에서도 이어 가는지")
    if hs.get("rank") and as_.get("rank") and hl == al:
        pts.append(f"{_n(hs['rank'])}위와 {_n(as_['rank'])}위, 승점 차 {abs(_n(hs['points']) - _n(as_['points']))}점이 이 경기 뒤 어떻게 달라지는지")
    if len(pts) >= 2:
        out.append(f"{mark} 관전 포인트")
        out += [f"{k}) {p}" for k, p in enumerate(pts, 1)]
    return out


# ---------- 농구 ----------
_nba_cache = {}


def _nba_team(name_en):
    import espn_form
    if "teams" not in _nba_cache:
        t = _get(f"{ESPN}/basketball/nba/teams")["sports"][0]["leagues"][0]["teams"]
        _nba_cache["teams"] = [(espn_form._core(x["team"]["displayName"]), x["team"]["id"]) for x in t]
    want = espn_form._core(name_en or "")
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
    kickoff = mk.get("kickoff_kst")
    out = []
    hid, aid = _nba_team(m.get("home_en")), _nba_team(m.get("away_en"))
    nba = bool(hid and aid)
    if nba:
        hs, as_ = (_stats(_get(f"{ESPN}/basketball/nba/teams/{t}")) for t in (hid, aid))
        if hs.get("gamesPlayed") and as_.get("gamesPlayed"):
            out.append(f"{mark} 두 팀 전력 비교")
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
    hr = _recent_lines(_recent(folder, i, "home", m.get("home_en"), kickoff, "basketball"))
    ar = _recent_lines(_recent(folder, i, "away", m.get("away_en"), kickoff, "basketball"))
    if hr and ar:
        out.append(f"{mark} 최근 {min(hr['n'], ar['n'])}경기 흐름")
        out += _table(["구분", home, away], [["최근 전적", hr["rec"], ar["rec"]],
                                              ["평균 득점", f"{hr['gf'] / hr['n']:.1f}점", f"{ar['gf'] / ar['n']:.1f}점"],
                                              ["평균 실점", f"{hr['ga'] / hr['n']:.1f}점", f"{ar['ga'] / ar['n']:.1f}점"]])
        for nm, r in ((home, hr), (away, ar)):
            out.append(f"{nm} 최근 경기: {r['games']}.")
    out += _h2h_block(folder, i, home, away, mark)
    if nba:
        try:
            inj = _nba_injuries()
            hi, ai = _inj_text(inj.get(hid, [])), _inj_text(inj.get(aid, []))
            if hi or ai:
                out.append(f"{mark} 결장·부상 (ESPN 부상자 명단 기준, 경기 전 변동 가능)")
                for nm, lst in ((home, hi), (away, ai)):
                    out.append(f"· {nm}: " + (", ".join(lst) if lst else "명단에 오른 선수 없음"))
        except Exception:
            pass
    pts = []
    if hr and ar:
        pts.append(f"{_j(home, '이', '가')} 최근 {hr['n']}경기 평균 {hr['gf'] / hr['n']:.1f}득점의 공격 흐름을 이어 가는지")
        pts.append(f"{_j(away, '이', '가')} 최근 {ar['n']}경기 평균 {ar['ga'] / ar['n']:.1f}실점의 수비를 유지하는지")
    if len(pts) >= 2:
        out.append(f"{mark} 관전 포인트")
        out += [f"{k}) {p}" for k, p in enumerate(pts, 1)]
    return out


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


def apply(folder, post, board):
    """본문(post['body'])에 데이터 구역을 끼운 새 본문을 돌려준다. 실패하면 원래 본문."""
    body = post.get("body", "")
    style = board.get("style", "C")
    sport = board.get("sport", "football")
    if (sport, style) not in (("football", "C"), ("basketball", "A")):
        return body
    mark = "◆" if style == "C" else "■"
    blocks, heads = {}, {}
    for i, m in enumerate(post.get("matches", []), 1):
        try:
            mk = _load(os.path.join(folder, f"match_{i}.json"))
            lines = soccer_block(m, mk, folder, i, mark) if sport == "football" else basketball_block(m, mk, folder, i, mark)
            if len(lines) >= 4:
                blocks[i] = lines
                kt = _kick_txt(mk.get("kickoff_kst"))
                lg = (post.get("league_label") or mk.get("league_ko") or "").strip()
                if kt:
                    heads[i] = [f"{mark} 경기 기본 정보", f"{kt}(한국 시간) {lg + ' ' if lg else ''}{m['home']} vs {m['away']} 경기입니다."]
        except Exception as e:
            print(f"  [데이터 구역 건너뜀] 경기 {i}: {str(e)[:80]}")
    if not blocks:
        return body
    new = insert_blocks(body, blocks, heads)
    print(f"  데이터 구역 추가: 경기 {sorted(blocks)} (+{len(new) - len(body)}자)")
    return new


if __name__ == "__main__":  # 시험: python3 enrich.py 글/폴더 --sport football --style C
    import sys
    folder = sys.argv[1]
    sport = sys.argv[sys.argv.index("--sport") + 1] if "--sport" in sys.argv else "football"
    style = sys.argv[sys.argv.index("--style") + 1] if "--style" in sys.argv else "C"
    post = _load(os.path.join(folder, "post.json"))
    print(apply(folder, post, {"sport": sport, "style": style}))
