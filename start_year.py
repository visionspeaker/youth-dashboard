# -*- coding: utf-8 -*-
"""연도 전환 도구. weeks.json 은 항상 한 해치만 담고, 지난해는 <연도>/ 폴더에 그대로 보관한다.

  python3 start_year.py archive          현재 weeks.json 의 해를 <연도>/index.html·weeks.json 으로 보관(다시 실행하면 새로 만듦)
  python3 start_year.py switch <raw.csv> <YYMMDD>
                                         weeks_<새해>.json 으로 전환. 새해 첫 주차 원천 명단이 준비한 재적과 같을 때만 진행
새해 준비 파일 weeks_<새해>.json: roster(진급·졸업·신입 반영), singeup, carry 등. 주차 자료는 비워 둔다.
"""
import sys, os, json, csv, hashlib, shutil, subprocess
import parse_lib as P
HERE=os.path.dirname(os.path.abspath(__file__))
def _p(*n): return os.path.join(HERE,*n)
def load(p): return json.load(open(p,encoding="utf-8"))

def archive():
    subprocess.run([sys.executable,_p("compute.py")],check=True)
    d=load(_p("data.json")); y=d["year"]; d["archive"]=True
    h=open(_p("template.html"),encoding="utf-8").read()
    assert h.count("@@DATA_JSON@@")==1
    for f in ("apple-touch-icon.png","favicon-32.png","manifest.webmanifest"):
        assert h.count(f'href="{f}"')==1, f
        h=h.replace(f'href="{f}"',f'href="../{f}"')
    os.makedirs(_p(str(y)),exist_ok=True)
    open(_p(str(y),"index.html"),"w",encoding="utf-8").write(h.replace("@@DATA_JSON@@",json.dumps(d,ensure_ascii=False)))
    shutil.copyfile(_p("weeks.json"),_p(str(y),"weeks.json"))
    print(f"보관: {y}/index.html ({len(d['weekly'])}주)")

def switch(raw_csv,week):
    old=load(_p("weeks.json")); oy=int(old.get("year",2026)); ny=oy+1
    if not week.startswith(f"{ny%100:02d}"): raise SystemExit(f"{week} 는 {ny}년 주차가 아님")
    if open(_p("weeks.json"),"rb").read()!=open(_p(str(oy),"weeks.json"),"rb").read():
        raise SystemExit(f"{oy}/weeks.json 이 현재 자료와 다름 — archive 를 다시 실행할 것")
    if not os.path.exists(_p(f"weeks_{ny}.json")): raise SystemExit(f"weeks_{ny}.json 없음 — 새해 재적 준비 필요")
    new=load(_p(f"weeks_{ny}.json")); assert new["year"]==ny and not new["report"]
    grade=dict(map(tuple,new["roster"])); src={}
    for r in csv.DictReader(open(raw_csv,encoding="utf-8")):
        if P.iso2key(r["날짜"])!=week: continue
        b=r["반"].strip()
        if b not in P.KNOWN_BAN: raise SystemExit(f"모르는 반 이름: {b}")
        if b in P.MAIN_BAN or b in P.PROMO_BAN:
            for n in P.split_names(r["출석명단"])+P.split_names(r["결석명단"]):
                if b in P.MAIN_BAN or n in grade: src[n]=P.BAN2GRADE.get(b) or grade[n]
    only_new=sorted(set(grade)-set(src)); only_src=sorted(set(src)-set(grade))
    gdiff=[f"{n}(준비 {grade[n]}·원천 {src[n]})" for n in sorted(set(src)&set(grade)) if src[n]!=grade[n]]
    if only_new or only_src or gdiff:
        raise SystemExit(f"새해 재적 불일치 — 전환하지 않음. 준비 명단에만 {only_new} / 원천에만 {only_src} / 학년 다름 {gdiff}")
    new["archives"]=sorted(set(old.get("archives",[]))|{oy},reverse=True)
    new["archiveSha"]={**old.get("archiveSha",{}),str(oy):hashlib.sha256(open(_p(str(oy),"index.html"),"rb").read()).hexdigest()}
    json.dump(new,open(_p("weeks.json"),"w",encoding="utf-8"),ensure_ascii=False,indent=1)
    print(f"전환 완료: {oy} → {ny}, 재적 {len(grade)}명")

if __name__=="__main__":
    a=sys.argv[1:]
    if a==["archive"]: archive()
    elif len(a)==3 and a[0]=="switch": switch(a[1],a[2])
    else: raise SystemExit(__doc__)
