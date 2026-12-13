"""Gate 5-B 공시 판본 색인 (호출 0회). 수집한 list 원문에서 접수번호 단위 색인과 최초↔정정 연결을 만든다.

- 원문 값은 그대로 옮긴다(report_nm, rcept_dt, rm). 보고서 종류·대상 기간은 report_nm 에서만 읽고, 읽지 못하면 빈칸.
- 판본 연결 키: (corp_code, 보고서 종류, 대상 기간 문자열). 같은 키 안에서 접수번호 순서로 version_seq 를 매긴다.
  분기보고서의 reprt_code(11013/11014)는 그 시점 결산월 근거 없이 정하지 않는다(빈칸).
  최초(제목에 [..정정]/[첨부..] 꼬리표 없음)가 없으면 original_rcept_no 빈칸 + link_status=ORIGINAL_NOT_IN_LIST.
- DART 목록은 첨부추가·첨부정정이 붙은 보고서의 최초 판본 제목에도 꼬리표를 붙여 보여 주는 경우가 있다
  (예: 최초 접수 건의 제목이 '[첨부추가]반기보고서'). 그래서 꼬리표 없는 판본이 없으면 ORIGINAL_NOT_IN_LIST 로 남기고
  가장 이른 접수번호(first_rcept_in_chain)만 적는다. 그 건이 최초인지는 원문으로 확인해야 한다.
- 최신 판본을 최초로 간주하지 않는다. version_seq=1 이 아니면 최초가 아니다.
사용: python -I receipts.py RESTORE_DIR(list/ 가 풀린 폴더 또는 묶음 폴더) OUT_DIR
"""
import collections, csv, json, os, re, sys, tarfile

KINDS = [("사업보고서", "11011"), ("반기보고서", "11012"), ("분기보고서", None)]
TAG = re.compile(r"^\s*\[([^\]]+)\]\s*")


def parse(nm):
    tags = []
    s = nm
    while True:
        m = TAG.match(s)
        if not m:
            break
        tags.append(m.group(1)); s = s[m.end():]
    km = re.match(r"(사업보고서|반기보고서|분기보고서)\s*\(", s)
    kind = km.group(1) if km else ""
    per = re.search(r"\((\d{4}\.\d{2})\)", s)
    per = per.group(1) if per else ""
    code = ""
    if kind == "사업보고서":
        code = "11011"
    elif kind == "반기보고서":
        code = "11012"
    # 분기보고서의 1분기/3분기 구분은 결산월이 있어야 정해진다. 현재 결산월을 과거에 소급하지 않으므로 비워 둔다.
    return tags, kind, per, code


def iter_lists(src):
    for root, _, files in os.walk(src):
        for f in sorted(files):
            p = os.path.join(root, f)
            if f.endswith(".tar.gz"):
                with tarfile.open(p, "r:gz") as t:
                    for m in t.getmembers():
                        if m.isfile() and m.name.startswith("list/"):
                            yield m.name, t.extractfile(m).read()
            elif f.endswith(".json") and "/list/" in p.replace(os.sep, "/"):
                yield p, open(p, "rb").read()


def main():
    src, out = sys.argv[1], sys.argv[2]
    rows, seen = [], set()
    for name, b in iter_lists(src):
        j = json.loads(b.decode("utf-8"))
        for r in j.get("list", []) or []:
            if r["rcept_no"] in seen:
                continue
            seen.add(r["rcept_no"])
            tags, kind, per, code = parse(r["report_nm"])
            rows.append({"corp_code": r["corp_code"], "rcept_no": r["rcept_no"], "rcept_dt": r["rcept_dt"],
                         "report_nm": r["report_nm"], "rm": r.get("rm", ""), "corp_cls_at_query": r.get("corp_cls", ""),
                         "tags": "|".join(tags), "report_kind": kind, "period": per, "reprt_code": code,
                         "is_original": "True" if not tags else "False", "source_file": name})
    g = collections.defaultdict(list)
    for r in rows:
        g[(r["corp_code"], r["report_kind"], r["period"])].append(r)
    for k, v in g.items():
        v.sort(key=lambda r: r["rcept_no"])
        orig = [r for r in v if r["is_original"] == "True"]
        for i, r in enumerate(v, 1):
            r["version_seq"] = i
            r["n_versions"] = len(v)
            r["original_rcept_no"] = orig[0]["rcept_no"] if orig else ""
            r["first_rcept_in_chain"] = v[0]["rcept_no"]  # 가장 이른 접수번호(목록 제목만으로 최초 여부를 단정하지 않음)
            r["link_status"] = ("OTHER_PERIODIC_DOC" if not k[1] else "ORIGINAL_NOT_IN_LIST" if not orig else
                                "MULTIPLE_ORIGINALS" if len(orig) > 1 else "LINKED")
    rows.sort(key=lambda r: (r["corp_code"], r["rcept_no"]))
    os.makedirs(out, exist_ok=True)
    f = ["corp_code", "rcept_no", "rcept_dt", "report_nm", "rm", "corp_cls_at_query", "tags", "report_kind", "period",
         "reprt_code", "is_original", "version_seq", "n_versions", "original_rcept_no", "first_rcept_in_chain", "link_status", "source_file"]
    with open(os.path.join(out, "G5B_RECEIPT_INDEX.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=f); w.writeheader(); w.writerows(rows)
    s = {"receipts": len(rows), "corps": len({r["corp_code"] for r in rows}),
         "originals": sum(r["is_original"] == "True" for r in rows),
         "corrections_or_attachments": sum(r["is_original"] == "False" for r in rows),
         "tags": dict(collections.Counter(t for r in rows for t in r["tags"].split("|") if t)),
         "link_status": dict(collections.Counter(r["link_status"] for r in rows)),
         "by_kind": dict(collections.Counter(r["report_kind"] for r in rows))}
    json.dump(s, open(os.path.join(out, "G5B_RECEIPT_INDEX_SUMMARY.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print(json.dumps(s, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
