# -*- coding: utf-8 -*-
"""배포 차단 게이트 — 원천 탭 ↔ weeks.json ↔ index.html 전 필드 재계산 대조.

    python3 verify.py <YYMMDD> [--baseline 직전배포본.html]

하나라도 ERROR 가 나오면 exit 1 → 업로드 금지.
"체크리스트에 적힌 것만" 보지 않고, 원천에 존재하는 모든 값을 다시 계산해 대조한다.
"""
import sys, os, json, csv, re, collections, hashlib
import parse_lib as P

HERE = os.path.dirname(os.path.abspath(__file__))
def _p(n): return os.path.join(HERE, n)

ERRORS, WARNS, OKS = [], [], []
def err(tag, msg):  ERRORS.append(f"[{tag}] {msg}")
def warn(tag, msg): WARNS.append(f"[{tag}] {msg}")
def ok(tag, msg):   OKS.append(f"[{tag}] {msg}")

# report[6:12] 순서 = 십일조, 감사, 주일, 특별, 선교, 지목
HG_SLOT = {"십일조": 0, "감사헌금": 1, "주일헌금": 2, "구제/선교": 4, "기타": 5}
MUST_HAVE = ["헌금 참여 명단", "renderOfferList", "setupMotion", "safeUpdate",
             "minmax(0,1.25fr)", "apple-touch-icon", "주 연속", "noindex", "새친구"]


def embed(path):
    """index.html 의 const D= 임베드 JSON 과 템플릿 본문(임베드 제외)을 돌려준다."""
    s = open(path, encoding="utf-8").read()
    i = s.find("const D=")
    if i < 0: raise SystemExit(f"{path}: const D= 를 찾을 수 없음")
    raw = s[i + 8: s.find("\n", i)].rstrip().rstrip(";")
    return json.loads(raw), s.replace(raw, ""), s


def names_of(cell):
    """헌금 명단 셀 → (이름집합, 무명여부). compute.py _oparse 와 같은 규칙."""
    t = (cell or "").strip()
    if ":" in t: t = t.split(":", 1)[1].strip()
    if re.fullmatch(r"\d+\s*명", t): return set(), True
    return {P.norm_name(p) for p in t.split(",") if p.strip()}, False


def attend_rows(path, iso):
    """해당 날짜의 (반, 출석명단 이름리스트) 목록. 동일 (날짜,반) 중복행은 마지막 값."""
    out = {}
    for r in csv.DictReader(open(path, encoding="utf-8")):
        if r["날짜"] == iso:
            out[r["반"].strip()] = P.split_names(r.get("출석명단", ""))
    return list(out.items())


def load_hg(path):
    rows = collections.defaultdict(list)
    for r in csv.DictReader(open(path, encoding="utf-8")):
        _lst = r.get("명단", "")
        rows[P.iso2key(r["날짜"])].append(
            (P.norm_item(r["항목"], _lst), int((r["금액"] or "0").replace(",", "")), _lst))
    return rows


def main(week, baseline=None):
    raw = P.load_raw(_p("raw_attend.csv"))
    hg = load_hg(_p("heonggeum.csv"))
    W = json.load(open(_p("weeks.json"), encoding="utf-8"))
    D, tmpl, full = embed(_p("index.html"))
    iso = f"20{week[:2]}-{week[2:4]}-{week[4:6]}"

    # ── 0. 연도 · 보관본 ───────────────────────────────────────────────
    if D.get("year") != W.get("year", 2026) or not week.startswith(f"{W.get('year', 2026) % 100:02d}"):
        err("연도", f"대상 {week} · weeks {W.get('year')} · 화면 {D.get('year')} 불일치")
    for y, sha in W.get("archiveSha", {}).items():
        f = _p(f"{y}/index.html")
        got = hashlib.sha256(open(f, "rb").read()).hexdigest() if os.path.exists(f) else "없음"
        (ok if got == sha else err)("보관본", f"{y}년 " + ("변경 없음" if got == sha else f"해시 불일치 {got[:12]} ≠ {sha[:12]}"))
    unk = sorted(set(raw.get(week, {})) - P.KNOWN_BAN)
    if unk: err("원천", f"모르는 반 이름 {unk} — 집계 누락")

    if week not in raw:                err("원천", f"{week} 주차가 원천 탭에 없음"); return
    if week not in W["report"]:        err("weeks", f"{week} 주차가 weeks.json 에 없음"); return
    rep = W["report"][week]

    if week != max(W["report"]):
        print(f"⚠️  {week} 는 최신 주차가 아닙니다. verify.py 는 '이번에 추가한 주차' 전용입니다.\n"
              f"    과거 주차는 당시 집계 규칙으로 확정·동결된 값이라 현재 로직으로 재계산하면 어긋날 수 있습니다.\n"
              f"    (예: 8/16 은 영어반을 재적에 포함하던 시점의 값 47 — 현재 로직 재계산은 44)\n")

    # ── A. 출결: 원천 재계산 ↔ weeks.json ────────────────────────────────
    mj, mc, nfj, nfc, ab = P.week_totals(raw[week])
    roster = {n for n, _g in W["roster"]}
    _pp, _pa = P.english_promoted(_p("raw_attend.csv"), week, roster)   # 영어반 행의 등반자(roster 편입자)
    if _pp or _pa: ok("출결", f"영어반·새친구 반 행 등반자 반영: 출석 {_pp} 결석 {_pa}")
    mj += len(_pp) + len(_pa); mc += len(_pp); ab = list(ab) + _pa
    _dj, _dc = P.nf_promoted(_p("raw_attend.csv"), week, roster); nfj -= _dj; nfc -= _dc   # 새친구 반 행의 등반자
    cur = [n for n in ab if n in roster]
    hist = {k: (set(P.week_totals(raw[k])[4]) | set(P.english_promoted(_p("raw_attend.csv"), k, roster)[1]) if k in raw
                else {x.strip() for x in W["absent"].get(k, "").split(",") if x.strip()})
            for k in sorted(set(list(W["report"]) + list(raw)))}
    jang = [n for n in cur if P.consec_absent(n, week, hist) >= 5]

    for label, got, want in [("재적", rep[1], mj), ("출석", rep[2], mc + nfc),
                             ("결석", rep[3], len(cur) - len(jang)),
                             ("장기", rep[4], len(jang)), ("새친구", rep[5], nfc)]:
        (ok if got == want else err)("출결", f"{label} weeks={got} 원천={want}")

    if W.get("nfclass", {}).get(week) != [nfj, nfc]:
        err("출결", f"nfclass {W.get('nfclass', {}).get(week)} ≠ 원천 [{nfj},{nfc}]")
    else:
        ok("출결", f"nfclass {[nfj, nfc]}")

    # ── A'. parse_lib 에 의존하지 않는 독립 불변식 ───────────────────────
    # (verify 가 parse_lib 로 재계산하므로, 집계 로직 자체가 틀리면 양쪽이 똑같이 틀린다.
    #  아래 검사는 명단 원문만 보므로 로직 버그와 독립적이다.)
    # 출석명단 원문에서 이름 중복 검출 (같은 사람이 두 반에 걸쳐 집계되면 이중계산)
    seen, dup = {}, collections.defaultdict(list)
    src_rows = attend_rows(_p("raw_attend.csv"), iso)
    for ban, present in src_rows:
        if ban not in P.MAIN_BAN and ban != P.NF_BAN: continue
        for n in present:
            if n in seen: dup[n].append(ban)
            else: seen[n] = ban
    if dup:
        for n, bans in dup.items():
            err("이중계산", f"'{n}' 이(가) {seen[n]} 과 {'/'.join(bans)} 에 중복 등장 — 재적·출석 이중계산")
    else:
        ok("이중계산", f"출석명단 {len(seen)}명 중복 없음")

    # 최신 주차라면 재적 == 현재 roster 인원수
    if week == max(W["report"]) and rep[1] != len(roster):
        err("불변식", f"재적 {rep[1]} ≠ roster 인원수 {len(roster)}")
    elif week == max(W["report"]):
        ok("불변식", f"재적 {rep[1]} = roster 인원수")

    # 반별 출석수 합 == 출석명단 인원수 합 (시트 셀 자체 정합성)
    cell_sum = sum(c for b, (j, c, a) in raw[week].items() if b in P.MAIN_BAN or b == P.NF_BAN)
    name_sum = sum(len(pr) for b, pr in src_rows if b in P.MAIN_BAN or b == P.NF_BAN)
    if cell_sum != name_sum:
        err("불변식", f"출석수 셀 합 {cell_sum} ≠ 출석명단 인원수 합 {name_sum}")
    else:
        ok("불변식", f"출석수 셀 = 명단 인원수 ({cell_sum}명)")

    # 결석 명단: 이름 단위 집합 비교
    saved = {P.norm_name(x) for x in W["absent"].get(week, "").split(",") if x.strip()}
    if saved != set(ab):
        err("결석명단", f"원천에만 {sorted(set(ab)-saved)} / weeks에만 {sorted(saved-set(ab))}")
    else:
        ok("결석명단", f"{len(ab)}명 일치")

    # ── B. 헌금: 행 수 · 항목 · 금액 · 명단 ──────────────────────────────
    src = hg.get(week, [])
    dst = [r for r in W["offerRows"] if r[0] == iso]
    if len(src) != len(dst):
        err("헌금행수", f"원천 {len(src)}행 ≠ weeks {len(dst)}행 — 병합 중 행 손실")
    else:
        ok("헌금행수", f"{len(src)}행")

    smap = {}
    for item, amt, lst in src: smap.setdefault(item, []).append((amt, lst))
    dmap = {}
    for r in dst: dmap.setdefault(r[1], []).append((r[2], r[3]))
    for item in sorted(set(smap) | set(dmap)):
        s_, d_ = sorted(smap.get(item, [])), sorted(dmap.get(item, []))
        if [a for a, _ in s_] != [a for a, _ in d_]:
            err("헌금항목", f"{item}: 원천 {[a for a,_ in s_]} ≠ weeks {[a for a,_ in d_]}")
            continue
        for (a, sl), (_, dl) in zip(s_, d_):
            sn, s_anon = names_of(sl); dn, d_anon = names_of(dl)
            if sn != dn or s_anon != d_anon:
                err("헌금명단", f"{item} {a:,}원 · 원천에만 {sorted(sn-dn)} / weeks에만 {sorted(dn-sn)}")
            else:
                ok("헌금명단", f"{item} {a:,}원 {len(sn)}명" + (" (무명)" if s_anon else ""))

    # 불변식: 헌금 행 합 == report 금액 합
    inv_src = sum(a for _i, a, _l in src)
    inv_rep = sum(rep[6:12])
    if inv_src != inv_rep:
        err("불변식", f"원천 헌금합 {inv_src:,} ≠ report 합 {inv_rep:,}")
    else:
        ok("불변식", f"헌금합 {inv_src:,}원 일치")
    # 항목별 슬롯 대조 (라벨 뒤바뀜 감지)
    slot = [0] * 6
    for item, amt, _l in src:
        if item in HG_SLOT: slot[HG_SLOT[item]] += amt
    if slot != list(rep[6:12]):
        err("불변식", f"항목별 금액 원천 {slot} ≠ report {list(rep[6:12])}")
    else:
        ok("불변식", f"항목별 금액 {slot}")

    # ── C. weeks.json ↔ index.html 임베드 ───────────────────────────────
    if len(D["weekly"]) != len(W["report"]):
        err("임베드", f"weekly {len(D['weekly'])}주 ≠ report {len(W['report'])}주")
    wk = D["weekly"][-1]
    lbl = f"{int(week[2:4])}/{int(week[4:6])}"
    if wk["label"] != lbl:
        err("임베드", f"최신주 라벨 {wk['label']} ≠ {lbl}")
    elif (wk["jae"], wk["chul"]) != (rep[1], rep[2]):
        err("임베드", f"{lbl} 재적/출석 {wk['jae']}/{wk['chul']} ≠ weeks {rep[1]}/{rep[2]}")
    else:
        ok("임베드", f"{lbl} 재적 {wk['jae']} 출석 {wk['chul']} ({wk['rate']}%)")

    orows = [r for r in D["offerList"]["rows"] if r["date"] == iso]
    if len(orows) != len(src):
        err("임베드헌금", f"화면 {len(orows)}행 ≠ 원천 {len(src)}행")
    for item, amt, lst in src:
        m = [r for r in orows if r["item"] == item and r["amt"] == amt]
        if not m:
            err("임베드헌금", f"{item} {amt:,}원 행이 화면에 없음"); continue
        sn, anon = names_of(lst)
        shown = set(m[0]["names"])
        missing = {n for n in sn if n not in shown and n not in (m[0].get("note") or "")}
        if missing:
            err("임베드헌금", f"{item} {amt:,}원 · 화면에서 누락된 이름 {sorted(missing)}")
        else:
            ok("임베드헌금", f"{item} {amt:,}원 {len(sn)}명 표시 확인")

    # ── D. 과거 불변성 ─────────────────────────────────────────────────
    if baseline and os.path.exists(baseline):
        B, btmpl, bfull = embed(baseline)
        if btmpl.encode() != tmpl.encode():
            err("불변성", "템플릿 본문이 직전 배포본과 다름 — 디자인 변경 발생")
        else:
            ok("불변성", "템플릿 본문 바이트 동일")
    if baseline and os.path.exists(baseline) and B.get("year", 2026) != D.get("year"):
        # 새해 첫 배포: 지난해 주차는 화면에서 빠지고 보관본(위 해시 검사)이 대신한다
        if str(B.get("year", 2026)) not in W.get("archiveSha", {}):
            err("불변성", f"{B.get('year', 2026)}년 보관본 없이 새해로 전환됨")
        if len(D["weekly"]) != 1:
            err("불변성", f"새해 첫 배포인데 주차가 {len(D['weekly'])}개")
        ok("불변성", f"새해 전환 {B.get('year', 2026)}→{D.get('year')} — 과거 주차 비교는 보관본으로 대체")
    elif baseline and os.path.exists(baseline):
        n = len(B["weekly"])
        if B["weekly"] != D["weekly"][:n]:
            err("불변성", "과거 주차 weekly 가 변경됨")
        else:
            ok("불변성", f"과거 {n}주 weekly 동일")
        # roster/newfriends: 새친구가 4주 출석 후 '등반'하면 재적 명부가 늘어나는 정상 구조.
        # 기존 항목이 그대로 유지된 채 신규 항목만 "추가"된 경우는 불변성 위반이 아니라 정상 편입으로 처리하고,
        # 기존 항목이 바뀌거나 사라지면(=진짜 손상) 그대로 ERROR 로 막는다.
        def _append_only(old, new, key=lambda x: x):
            if old is None or new is None: return False
            try:
                old_keys = [key(x) for x in old]; new_keys = [key(x) for x in new]
            except Exception:
                return False
            return len(new_keys) >= len(old_keys) and old_keys == new_keys[:len(old_keys)]
        for k in ("roster", "newfriends"):
            ov, nv = B.get(k), D.get(k)
            if ov == nv:
                continue
            if _append_only(ov, nv):
                warn("불변성", f"{k} {len(ov)}→{len(nv)}명 — 신규 편입(추가)만 확인, 기존 항목 변경 없음(등반 구조상 정상)")
            else:
                err("불변성", f"{k} 가 변경됨(기존 항목 수정/삭제 감지)")
        # singeup: 입회원서 신규 작성자 '추가'만 허용(기존 사람 값 변경/삭제는 ERROR). singeupMeta 는 updated 만 변경 허용.
        _bs, _ds = B.get("singeup") or {}, D.get("singeup") or {}
        if _bs != _ds:
            _chg = [n for n in _bs if _ds.get(n) != _bs[n]]
            if _chg: err("불변성", f"singeup 기존 값 변경/삭제 {_chg}")
            else: warn("불변성", f"singeup 신규 추가 {sorted(set(_ds)-set(_bs))} (기존 값 변경 없음)")
        _bm, _dm = dict(B.get("singeupMeta") or {}), dict(D.get("singeupMeta") or {})
        if _bm != _dm:
            _bm.pop("updated", None); _dm.pop("updated", None)
            if _bm != _dm: err("불변성", "singeupMeta 가 updated 외 항목까지 변경됨")
        b_o = [r for r in B["offerList"]["rows"] if r["date"] != iso]
        d_o = [r for r in D["offerList"]["rows"] if r["date"] != iso]
        # 신규 편입자(roster 추가)의 이름이 과거 행에서 비고(note) → 이름 칩(names)으로 옮겨간 것만은 정상 편입으로 허용
        _new = {r["name"] for r in (D.get("roster") or [])} - {r["name"] for r in (B.get("roster") or [])}
        def _promo_only(b, d):
            if {k: v for k, v in b.items() if k not in ("names", "note")} != {k: v for k, v in d.items() if k not in ("names", "note")}:
                return False
            moved = set(d["names"]) - set(b["names"])
            if not moved <= _new or set(b["names"]) - set(d["names"]): return False
            left = [x for x in (b.get("note") or "").replace(" · ", " ").split(" ") if x and x not in moved]
            right = [x for x in (d.get("note") or "").replace(" · ", " ").split(" ") if x]
            return left == right
        if len(b_o) == len(d_o) and b_o != d_o and all(b == d or _promo_only(b, d) for b, d in zip(b_o, d_o)):
            _rows = [f"{d['date']} {d['item']}" for b, d in zip(b_o, d_o) if b != d]
            warn("불변성", f"대상주 외 헌금 {len(_rows)}행 — 신규 편입자 {sorted(_new)} 이름 칩 전환만 확인 {_rows}")
        elif b_o != d_o:
            err("불변성", "대상 주차 외 헌금 행이 변경됨")
        else:
            ok("불변성", f"대상주 외 헌금 {len(d_o)}행 동일")
        if len(bfull.encode()) and len(full.encode()) < len(bfull.encode()) * 0.9:
            err("불변성", f"파일 크기 {len(full.encode()):,} < 직전 90% ({len(bfull.encode()):,})")

    # ── E. 필수 문자열 ─────────────────────────────────────────────────
    miss = [t for t in MUST_HAVE if t not in full]
    if miss: err("필수문자열", f"누락 {miss}")
    else:    ok("필수문자열", f"{len(MUST_HAVE)}종 모두 존재")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    base = None
    if "--baseline" in sys.argv:
        base = sys.argv[sys.argv.index("--baseline") + 1]
    if not args:
        raise SystemExit("사용법: python3 verify.py <YYMMDD> [--baseline 직전배포본.html]")
    main(args[0], base)

    for m in OKS:    print("  ✅", m)
    for m in WARNS:  print("  ⚠️ ", m)
    for m in ERRORS: print("  ❌", m)
    print("-" * 60)
    if ERRORS:
        print(f"검증 실패 — ERROR {len(ERRORS)}건. 업로드하지 말 것.")
        sys.exit(1)
    print(f"검증 통과 — 확인 {len(OKS)}건" + (f", 경고 {len(WARNS)}건" if WARNS else "") + ". 업로드 가능.")
