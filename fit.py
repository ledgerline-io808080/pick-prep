#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
글자수 1500~2000자 맞추기 (2026-12-23 제프). enrich.apply 가 부른다.
- 짧으면: 최근 경기 기록에서 계산한 세부 표, 출전 많은 선수 표를 더 넣는다 (없는 내용은 만들지 않음).
- 길면: 덜 중요한 데이터 줄부터 뺀다 (다시 쓴 분석 문단은 건드리지 않음).
"""
import re

LOW, HIGH = 1550, 1860  # 게시되면 경기 시각 줄·링크가 100~140자 더 붙음


def size(text):
    n = 0
    for ln in (text.split("\n") if isinstance(text, str) else text):
        s = ln.strip()
        if not s or s.startswith(("@@", "|---")):
            continue
        if s.startswith("|"):
            s = "".join(c.strip() for c in s.strip("|").split("|"))
        n += len(re.sub(r"^(#+\s*|[◆■▣]\s*)", "", s).replace("**", ""))
    return n


# ---------- 짧을 때 ----------
def recent_detail(home, away, hrec, arec, football):
    if not hrec or not arec:
        return []

    def rec(games):
        w = sum(g["result"] == "승" for g in games)
        d = sum(g["result"] == "무" for g in games)
        l = len(games) - w - d
        return (f"{w}승 {d}무 {l}패" if d else f"{w}승 {l}패") if games else "-"

    def col(r):
        n = len(r)
        unit = "골" if football else "점"
        wins = [g for g in r if g["result"] == "승"]
        big = max(wins, key=lambda g: g["pf"] - g["pa"], default=None)
        rows = [f"{(sum(g['pf'] - g['pa'] for g in r)) / n:+.1f}{unit}",
                rec([g for g in r if g["home"]]), rec([g for g in r if not g["home"]]),
                f"{r[-1]['opp']} {r[-1]['pf']}-{r[-1]['pa']} {r[-1]['result']}",
                f"{big['opp']} {big['pf']}-{big['pa']}" if big else "-"]
        if football:
            rows += [f"{sum(g['pa'] == 0 for g in r)}경기", f"{sum(g['pf'] > 0 for g in r)}경기"]
        return rows

    names = ["경기당 평균 득실차", "홈 경기 성적", "원정 경기 성적", "직전 경기 결과", "가장 크게 이긴 경기"]
    if football:
        names += ["무실점 경기", "득점한 경기"]
    h, a = col(hrec), col(arec)
    out = [f"### 최근 {min(len(hrec), len(arec))}경기 세부 기록", f"| 구분 | {home} | {away} |"]
    out += [f"| {k} | {x} | {y} |" for k, x, y in zip(names, h, a)]
    return out


def squad_table(home, away, ht, hl, at, al):
    import player_info as P
    rows = []
    for nm, tid, lg in ((home, ht, hl), (away, at, al)):
        if not (tid and lg):
            continue
        try:
            top = sorted(P._squad(lg, tid), key=lambda p: (-p["app"], p["pos"]))[:5]
        except Exception:
            continue
        rows += [f"| {nm} | {p['name']} | {p['pos']} | {p['app']}경기 | {p['y']}회 |" for p in top]
    return ["### 출전 기록이 많은 선수", "| 팀 | 선수 | 포지션 | 출전 | 경고 |"] + rows if rows else []


def volley_detail(home, away, d):
    """배구 글이 짧을 때: 이번 시즌 경기 결과(KOVO)에서 계산한 세트 세부 기록 (2027-01-02 제프: 웬만하면 1500자 이상)."""
    if not d:
        return []

    def col(res):
        def rec(games):
            w = sum(g["result"] == "승" for g in games)
            return f"{w}승 {len(games) - w}패" if games else "-"
        sets = [s for g in res for s in g["sets"]]
        last = res[-1]
        return [rec([g for g in res if g["sets"][0][0] > g["sets"][0][1]]),
                rec([g for g in res if g["sets"][0][0] < g["sets"][0][1]]),
                f"{sum(g['pf'] == 3 and g['pa'] == 0 for g in res)}경기", f"{sum(g['pf'] == 0 for g in res)}경기",
                rec([g for g in res if g["pf"] + g["pa"] == 5]),
                f"{sum(a > b for a, b in sets)}승 {sum(a < b for a, b in sets)}패",
                f"{last['date'].replace('.', '/')} {last['opp']} {last['pf']}-{last['pa']} {last['result']}"]

    names = ["1세트를 따낸 경기", "1세트를 내준 경기", "3-0 승리", "0-3 패배", "풀세트 경기 전적", "세트 단위 전적", "직전 경기 결과"]
    h, a = col(d["st"][d["home"]]["res"]), col(d["st"][d["away"]]["res"])
    return ["### 세트로 본 시즌 세부 기록", f"| 구분 | {home} | {away} |"] + [f"| {k} | {x} | {y} |" for k, x, y in zip(names, h, a)]


def volley_h2h_sets(d):
    """직전 맞대결의 세트별 점수."""
    if not d or not d["h2h"]:
        return []
    import kovo_data
    g = d["h2h"][-1]
    sets = ", ".join(f"{k}세트 {a}-{b}" for k, (a, b) in enumerate(g["sets"], 1))
    return ["### 직전 맞대결 세트별 점수",
            f"{g['date']:%Y/%m/%d} {kovo_data.SHORT[g['h']]}(홈) {g['hs']}-{g['as']} {kovo_data.SHORT[g['a']]}: {sets}."]


# ---------- 길 때 ----------
def _rows_per_team(lines, keep):
    """선수 표에서 팀마다 keep 줄만 남김"""
    out, seen, on = [], {}, False
    for ln in lines:
        if ln.startswith("| 팀 |"):
            on, seen = True, {}
        elif not ln.startswith("|"):
            on = False
        elif on:
            team = ln.split("|")[1].strip()
            seen[team] = seen.get(team, 0) + 1
            if seen[team] > keep:
                continue
        out.append(ln)
    return out


def _starts(*p):
    return lambda ls: [x for x in ls if not x.startswith(p)]


def _cards(ls):
    return [x for x in ls if not x.startswith("카드가 많이") and not re.match(r"· .*\(경고 \d+회", x)]


def _h2h(ls):
    out, n, on = [], 0, False
    for x in ls:
        if x.startswith("| 날짜 |"):
            on, n = True, 0
        elif not x.startswith("|"):
            on = False
        elif on:
            n += 1
            if n > 3:
                continue
        out.append(x)
    return out


_PARTICLE = {"van", "de", "von", "da", "di", "del", "der", "den", "el", "al", "le", "la", "dos", "st.", "mac"}


def _surname(name):
    p = name.split()
    if len(p) < 2 or re.search("[가-힣]", name):
        return name
    k = len(p) - 1
    while k > 1 and p[k - 1].lower() in _PARTICLE:
        k -= 1
    return " ".join(p[k:])


def _short_lineup(ls):
    """선발 명단은 성만 적고 안내 문장을 줄인다 (같은 팀에 같은 성이 있으면 전체 이름)."""
    out, on = [], False
    for x in ls:
        if x.startswith("#"):
            on = "선발 라인업" in x
        elif on and x.startswith("출전 기록 등을"):
            x = "예상 명단이며 실제와 다를 수 있습니다."
        elif on and x.startswith("· ") and ": " in x:
            head, names = x.split(": ", 1)
            names = names.split(", ")
            last = [_surname(n) for n in names]
            x = head + ": " + ", ".join(n if last.count(s) > 1 else s for n, s in zip(names, last))
        out.append(x)
    return out


def _injuries(keep):
    def cut(x):
        m = re.match(r"(· [^:]+: )(.*?)(?: 외 (\d+)명)?$", x)
        items = re.findall(r"[^,(]+\([^)]*\)", m.group(2)) if m else []
        if len(items) <= keep:
            return x
        return m.group(1) + ", ".join(i.strip() for i in items[:keep]) + f" 외 {len(items) - keep + int(m.group(3) or 0)}명"
    return lambda ls: [cut(x) for x in ls]


def _short_lists(ls):
    def cut(x):
        m = re.match(r"(· [^:]+: )(.*)$", x)
        if not m:
            return x
        items = re.findall(r"[^,(]+\([^)]*\)", m.group(2))
        return m.group(1) + ", ".join(i.strip() for i in items[:4]) + f" 외 {len(items) - 4}명" if len(items) > 4 else x
    return [cut(x) for x in ls]


def _drop_table(first, intro=()):
    """머리글 뒤 첫 줄이 first 로 시작하는 표를 통째로 뺌 (선발 명단을 남기려고, 2026-12-30)."""
    def cut(ls):
        out, i = [], 0
        while i < len(ls):
            if ls[i].startswith("|") and (ls[i].startswith(first) or (i + 1 < len(ls) and ls[i + 1].startswith(first))):
                i += 1
                while i < len(ls) and ls[i].startswith("|") and not ls[i].startswith("| 구분 |"):
                    i += 1
                continue
            if not (intro and any(w in ls[i] for w in intro) and not ls[i].startswith(("|", "#"))):
                out.append(ls[i])
            i += 1
        return out
    return cut


TRIMS = [_starts("공격과 수비를 맞대"), _starts("경기당 승점은", "득실 마진은"), _short_lineup, _cards, _starts("4) ", "5) "),
         _starts("실내 경기라"), lambda ls: _rows_per_team(ls, 3), _short_lists, lambda ls: _rows_per_team(ls, 2),
         lambda ls: [x for x in ls if not ("선두와 승점" in x or "선두로 " in x)], _h2h,
         lambda ls: [x for x in ls if " 최근 경기: " not in x], _starts("| 경기당 득점 (시즌", "| 경기당 실점 (시즌", "| 평균 득점 (시즌", "| 평균 실점 (시즌"),
         lambda ls: [x for x in ls if not (" 경기에서 경기당 " in x or x.startswith("휴식 일수는"))],
         _starts("| 경기당 승점 |", "| 경기당 득점 |", "| 경기당 실점 |", "| 최근 5경기 소화", "| 최근 3경기 소화"), lambda ls: _rows_per_team(ls, 1),
         _injuries(3), _starts("3) "), lambda ls: [x for x in ls if x.startswith("|") or "순위는 " not in x], _injuries(2),
         _starts("이번 시즌 리그 공격 포인트", "팀별 시즌 부문", "두 팀의 직전 경기 후 휴식"), _injuries(1), _starts("2) "),
         # 선발 명단을 빼기 전에 휴식일 표 → 상대 전적 표 → 주요 선수 표 → 최근 흐름 표 순으로 먼저 뺌 (2026-12-30 제프)
         _drop_table("| 직전 경기 |", ("휴식 일수",)), _drop_table("| 날짜 |", ("차례 맞대결",)),
         _drop_table("| 팀 | 선수 |", ("공격 포인트", "ESPN 기록")), _drop_table("| 최근 전적 |"),
         lambda ls: [x for x in ls if not (x.startswith(("## 선발 라인업", "## 예상 선발", "경기 전 발표된", "출전 기록 등을", "예상 명단이며")) or re.match(r"· [^:]+: [^(]*(, [^(]*){4,}$", x))]]


def tidy(lines):
    """내용 없이 남은 표 머리글·소제목 제거"""
    out = []
    for i, ln in enumerate(lines):
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if re.match(r"\| (팀|날짜|구분) \|", ln) and not nxt.startswith("|"):
            continue
        out.append(ln)
    res = []
    for i, ln in enumerate(out):
        if ln.startswith("#") and (i + 1 >= len(out) or out[i + 1].startswith("#")):
            continue
        res.append(ln)
    return res


def fit(body, heads, blocks, extras):
    """단일 경기 글. (heads 줄, blocks 줄)을 돌려줌. extras = 짧을 때 더할 묶음 목록(앞에서부터)."""
    total = lambda: size(body) + size(heads) + size(blocks)
    for make in extras:
        if total() >= LOW:
            break
        try:
            add = make()
        except Exception as e:
            print(f"  [추가 표 건너뜀] {str(e)[:60]}")
            continue
        if add:  # 마지막 관전 포인트 소제목 앞에
            pos = next((k for k in range(len(blocks) - 1, -1, -1) if blocks[k].startswith("#")), len(blocks))
            blocks = blocks[:pos] + add + blocks[pos:]
    for trim in TRIMS:
        if total() <= HIGH:
            break
        heads, blocks = tidy(trim(heads)), tidy(trim(blocks))
    n = total()
    if not LOW - 50 <= n <= HIGH + 50:
        print(f"  [글자수 {'부족' if n < LOW else '초과'}] 본문 {n}자 (목표 1500~2000)")
    return heads, blocks
