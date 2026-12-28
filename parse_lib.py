# -*- coding: utf-8 -*-
"""중고등부 출석 원천 탭 파싱 공용 로직.
원천 탭 = 교사앱 출석체크가 쌓이는 시트(한 행=한 주차·한 반):
  날짜 | 반 | 출석수 | 재적수 | 출석명단 | 결석명단(사유) | 저장시각
검증: 2026 1~8월 31주 전부 사역보고서 집계와 일치(재적/출석/결석/장기/명단/새친구).
"""
import re, csv, collections

MAIN_BAN = {g+s for g in ("중1","중2","중3","고1","고2","고3") for s in ("","남","여")}  # 학생 반(새친구·영어반 제외)
# 영어반: 8/16 등반 후 8/23 부터 앨런·반잭키·반레이첼이 학년 반 명단에 편입되어 이중계산 발생 → 집계 제외.
# (영어반 행은 8/16·8/23 뿐이고 결석명단이 비어 있어 과거 결석 이력에 영향 없음. weeks.json 과거 주차는 고정.)
NF_BAN = "새친구"
# 반 -> 학년 매핑 (중2남/중2여 -> 중2 로 합산)
BAN2GRADE = {b: b[:2] for b in MAIN_BAN}   # 2027년부터 중3남/중3여
KNOWN_BAN = MAIN_BAN | {NF_BAN, "영어반", "특이사항", "장결"}   # 이 밖의 반 이름이 나오면 집계 누락이므로 중단
NAME_FIX = {"반소영":"반잭키", "반재키":"반잭키", "레이첼":"반레이첼", "김한새":"리암"}  # 시트 오타 보정(compute.py norm 과 동일)

# 헌금 항목 정규화 (2026-09-21 반영)
# 원천 탭은 생일감사헌금을 '기타'로 입력하지만 사역보고서는 '감사헌금(생일)'로 분류한다.
# '기타' 중 명단에 '생일'이 들어간 행만 감사헌금으로 승격한다.
# 지목헌금(예: "지목헌금 박션")·찬조(예: "찬조 강순애 권사")는 '기타'로 그대로 둔다.
# ⚠ 리라벨 금지 규칙의 예외. 같은 날 기존 감사헌금 행과 금액까지 같으면
#    (날짜,항목,금액) 병합키가 겹쳐 행이 소실되므로 ingest 에서 반드시 검사한다.
def norm_item(item, names=""):
    it = (item or "").strip()
    if it == "기타" and "생일" in (names or ""):
        return "감사헌금"
    return it

def norm_name(n):
    n = n.split("(")[0]              # 이름은 항상 첫 '(' 앞 (사유·중첩괄호 제거)
    n = re.sub(r"\s+","",n).strip()  # 한글 이름 내부 공백 제거
    return NAME_FIX.get(n, n)

def split_names(cell):
    """쉼표 분리하되 괄호(사유) 안의 쉼표는 무시. 중첩 괄호 지원."""
    out=[]; buf=""; depth=0
    for ch in (cell or ""):
        if ch=="(": depth+=1; buf+=ch
        elif ch==")": depth=max(0,depth-1); buf+=ch
        elif ch=="," and depth==0: out.append(buf); buf=""
        else: buf+=ch
    if buf.strip(): out.append(buf)
    return [norm_name(x) for x in out if x.strip()]

def iso2key(iso):
    y,m,d = iso.split("-"); return f"{int(y)%100:02d}{int(m):02d}{int(d):02d}"

def load_raw(path):
    """raw_attend.csv -> {YYMMDD: {'ban':{반:(재적,출석,[결석명단])}}}. 중복행(날짜+반)은 마지막 값 채택."""
    wk = collections.defaultdict(dict)
    for r in csv.DictReader(open(path,encoding="utf-8")):
        k = iso2key(r["날짜"]); ban=r["반"].strip()
        jae=int(r["재적수"] or 0); chul=int(r["출석수"] or 0)
        absent = split_names(r.get("결석명단",""))
        wk[k][ban] = (jae, chul, absent)   # 동일 (날짜,반) 재저장 시 최신으로 덮어씀
    return wk

def week_totals(banmap):
    """한 주차 반별 dict -> (재적, 출석, 새친구재적, 새친구출석, [결석명단합])."""
    mj=mc=0; nfj=nfc=0; absent=[]
    for ban,(jae,chul,ab) in banmap.items():
        if ban in MAIN_BAN:
            mj+=jae; mc+=chul; absent+=ab
        elif ban==NF_BAN:
            nfj+=jae; nfc+=chul
    return mj, mc, nfj, nfc, absent

def consec_absent(name, upto_key, absent_by_week):
    """upto_key 주차에서 뒤로 연속 결석 주수."""
    weeks=sorted(absent_by_week)
    if upto_key not in weeks: return 0
    i=weeks.index(upto_key); c=0
    while i>=0 and name in absent_by_week[weeks[i]]:
        c+=1; i-=1
    return c


PROMO_BAN = ("영어반", NF_BAN)  # 등반자가 남아 있을 수 있는 비학생 반

def _promoted(path, key, roster):
    """영어반·새친구 반 행에 입력된 등반자(roster 편입자) -> (출석[], 결석[], 새친구반 출석수, 새친구반 결석수).
    한 사람은 한 번만 센다(출석이 결석보다 우선)."""
    rows = [r for r in csv.DictReader(open(path, encoding="utf-8")) if iso2key(r["날짜"]) == key]
    main = set()
    for r in rows:
        if r["반"].strip() in MAIN_BAN:
            main.update(split_names(r.get("출석명단", ""))); main.update(split_names(r.get("결석명단", "")))
    pres, absn, nfp, nfa = [], [], 0, 0
    for ban in PROMO_BAN:
        for r in rows:
            if r["반"].strip() != ban: continue
            for n in split_names(r.get("출석명단", "")):
                if n in roster and n not in main and n not in pres:
                    if n in absn: absn.remove(n)
                    pres.append(n); nfp += ban == NF_BAN
            for n in split_names(r.get("결석명단", "")):
                if n in roster and n not in main and n not in pres and n not in absn:
                    absn.append(n); nfa += ban == NF_BAN
    return pres, absn, nfp, nfa

def english_promoted(path, key, roster):
    """영어반·새친구 반 행에 입력된 등반자(roster 편입자) -> (출석[], 결석[]).
    교사가 등반자(예: 일라이 9/27, 리암 10/4 = 영어반 / 이주원 10/11 = 새친구 반)를 학년 반이 아닌 행에 입력하는 경우,
    학년 반 명단(MAIN_BAN)에 이미 있는 사람은 제외(앨런 등 이중계산 방지)하고 roster 에 있는 사람만
    재적·출석·결석에 포함한다. (2026-10-06 영어반, 2026-10-12 새친구 반 확장 — 사용자 승인)"""
    return _promoted(path, key, roster)[:2]

def nf_promoted(path, key, roster):
    """새친구 반 행에 남아 있는 등반자 수 -> (재적 차감, 출석 차감). week_totals 의 새친구 재적/출석에서 뺀다."""
    _p, _a, nfp, nfa = _promoted(path, key, roster)
    return nfp + nfa, nfp
