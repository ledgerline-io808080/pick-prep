#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
황소TV 라인업·결장 페이지 자료 (2026-12-23 제프: 1500자 안 되는 경기는 여기 보고 채우기).
https://bulltv24.com/lineups/ 가 쓰는 /api/lineups/bull-feed.json — 예상·확정 선발, 부상, 순위·전적·최근 5경기.
경기를 확실히 못 찾으면 아무것도 넣지 않는다.
"""
import datetime
import difflib
import re

import requests

URL = "https://bulltv24.com/api/lineups/bull-feed.json"
KST = datetime.timezone(datetime.timedelta(hours=9))
_cache = {}


def _feed():
    if "m" not in _cache:
        r = requests.get(URL, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        _cache["m"] = r.json().get("matches", [])
    return _cache["m"]


def _n(s):
    return re.sub(r"\s+|(?<![A-Za-z])A?FC(?![A-Za-z])", "", s or "")


def _sim(a, b):
    a, b = _n(a), _n(b)
    if a and b and (a in b or b in a):
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def find(home, away, kickoff):
    """(경기, 홈 팀 자료, 원정 팀 자료). 시작 시각 3시간 안 + 두 팀 이름이 모두 비슷해야 함."""
    try:
        t = datetime.datetime.fromisoformat(kickoff)
    except (TypeError, ValueError):
        return None
    t = t if t.tzinfo else t.replace(tzinfo=KST)
    best = None
    for m in _feed():
        gap = abs(m.get("kickoff", 0) / 1000 - t.timestamp())
        if gap > 3 * 3600 or len(m.get("teams", [])) != 2:
            continue
        x, y = m["teams"]
        for h, a in ((x, y), (y, x)):
            s1, s2 = _sim(home, h["name"]), _sim(away, a["name"])
            ok = min(s1, s2) >= 0.6 or (gap <= 600 and max(s1, s2) == 1.0 and min(s1, s2) >= 0.4)
            if ok and (best is None or s1 + s2 > best[0]):
                best = (s1 + s2, m, h, a)
    return best[1:] if best else None


def norm_name(n):
    import unicodedata
    return re.sub(r"[^a-z가-힣]", "", unicodedata.normalize("NFKD", n or "").encode("utf-8").decode().lower().translate({0x300 + k: None for k in range(112)}))


def out_names(lines):
    """결장·부상 구역 줄에서 '못 뛰는' 선수 이름. 출전 불투명·출전 가능성 표시는 남겨 둔다."""
    out = set()
    for ln in lines:
        for name, why in re.findall(r"([^,:(·]+)\(([^)]*)\)", ln):
            if ("결장" in why and "결장 가능" not in why) or ("부상" in why and "출전 가능성" not in why):
                out.add(norm_name(name))
    return out


def lineup(home, away, hit, out=()):
    m, h, a = hit
    lines, fixed = [], True
    for nm, t in ((home, h), (away, a)):
        ps = [p.get("originalName") or p.get("name") for p in t.get("players") or []]
        ps = [p for p in ps if p and norm_name(p) not in out]  # 결장 명단에 있는 선수는 선발에서 뺌
        if t.get("status") not in ("confirmed", "predicted") or len(ps) < 3:
            continue
        fixed = fixed and t["status"] == "confirmed"
        lines.append(f"· {nm}: " + ", ".join(ps))
    if not lines:
        return []
    head = "경기 전 발표된 확정 명단입니다." if fixed else "출전 기록 등을 바탕으로 한 예상 명단이며 실제 선발과 다를 수 있습니다."
    return [f"## {'선발 라인업' if fixed else '예상 선발 라인업'}", head] + lines


def records(home, away, hit, soccer):
    m, h, a = hit
    rec, form = m.get("records") or {}, m.get("recentForm") or {}
    if h.get("side") == "away":  # 우리 글의 홈이 자료의 원정인 경우
        rec = {"home": rec.get("away"), "away": rec.get("home")}
        form = {"home": form.get("away"), "away": form.get("home")}
    rh, ra = rec.get("home") or {}, rec.get("away") or {}

    def wdl(s):
        p = str(s or "").split("-")
        if soccer and len(p) == 3:
            return f"{p[0]}승 {p[1]}무 {p[2]}패"
        return f"{p[0]}승 {p[1]}패" if len(p) == 2 else "-"

    def last(f):
        if not f:
            return "-"
        w, d, l = f.count("W"), f.count("D"), f.count("L")
        return f"{w}승 {d}무 {l}패" if d else f"{w}승 {l}패"

    if not (rh.get("record") and ra.get("record")):
        return []
    return ["## 순위와 시즌 전적", f"| 구분 | {home} | {away} |",
            f"| 순위 | {rh.get('rank') or '-'} | {ra.get('rank') or '-'} |",
            f"| 시즌 전적 | {wdl(rh.get('record'))} | {wdl(ra.get('record'))} |",
            f"| 홈·원정 전적 | 홈 {wdl(rh.get('sideRecord'))} | 원정 {wdl(ra.get('sideRecord'))} |",
            f"| 최근 5경기 | {last(form.get('home'))} | {last(form.get('away'))} |"]
