"""사실 요약 자동 실행 (설계서 F2 · 1주차)

지금까지는 2시간마다 Claude 세션을 사람이 열어 tools/digest_prompt.md 대로 요약했다.
세션이 끊기면 요약도 멈췄다 (2026-11-16 이후 하루 2~7건).
이 파일은 그 일을 GitHub Actions 안에서 Anthropic API 로 직접 돌린다. 사람 손이 필요 없다.

  1) python digest.py prep --since-last          → work/digest_input.json (기존과 같음)
  2) 산업 묶음을 몇 개씩 나눠 API 에 보낸다. 지시문은 tools/digest_prompt.md 의 3~6번 규칙을 그대로 쓴다.
     모델은 웹 검색 도구로 원문을 찾아 읽고, 초안 JSON 을 <draft>…</draft> 안에 돌려준다.
  3) 묶음별 초안을 합쳐 work/digest_draft.json 에 쓰고, 기존 검사기로 싣는다.
       python digest.py check --publish
       python digest.py check --draft work/digest_draft.json --store month --publish
     검사에서 떨어진 사실은 실리지 않는다 (지어서 통과시키는 길은 없다).
  4) data/digest_health.json 에 회차마다 실린 수·버린 수·실패한 묶음 수를 남긴다.
     하루 몇 건을 채워야 한다는 기준은 두지 않는다 (2026-11-25 제거: 소식이 적은 날 건수를 채우려 덜 중요한 사실을
     끌어올리게 만드는 지표라서). 대신 `--health` 는 요약이 '고장'났을 때만 1 을 돌려준다:
     최근 3회차 연속으로 묶음이 실패하고 하나도 못 실었을 때 → 워크플로 실패 → GitHub 가 저장소 주인에게 메일.

환경 변수
  ANTHROPIC_API_KEY  (필수, GitHub Secrets)
  ANTHROPIC_MODEL    (기본 claude-sonnet-5-5)
  ANTHROPIC_TOOLS    (선택, JSON 배열. 기본은 웹 검색 도구 하나)
  DIGEST_BATCH       (선택, 한 번에 보낼 기사 묶음 수, 기본 30)

  python tools/auto_digest.py            # 한 회차 실행
  python tools/auto_digest.py --dry-run  # API 를 부르지 않고 나눌 묶음만 출력
  python tools/auto_digest.py --health   # 고장 검사 (최근 3회차 연속 묶음 실패 + 실린 것 0 이면 종료 코드 1)
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, "work")
INPUT = os.path.join(WORK, "digest_input.json")
DRAFT = os.path.join(WORK, "digest_draft.json")
PROMPT = os.path.join(ROOT, "tools", "digest_prompt.md")
RECENT = os.path.join(ROOT, "data", "digest.json")
MONTH = os.path.join(ROOT, "data", "digest_month.json")
HEALTH = os.path.join(ROOT, "data", "digest_health.json")

API_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_TOOLS = [{"type": "web_search_20250305", "name": "web_search", "max_uses": 12}]
BROKEN_RUNS = 3         # 이 회차 수만큼 연속으로 '묶음 실패 + 실린 것 0' 이면 고장으로 본다
KEEP_RUNS_DAYS = 30
MAX_ARTICLES = 5        # 묶음마다 모델에게 보여 줄 기사 수
MAX_TURNS = 6           # 서버 도구가 pause_turn 으로 멈추면 이어서 부르는 횟수


def load(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write("\n")


def now_utc():
    return dt.datetime.now(dt.timezone.utc)


# ── 지시문 ────────────────────────────────────────────────────────────────

def rules_text(md):
    """digest_prompt.md 에서 3~6번(읽는 법·형식·쓰는 규칙·호재 악재 표시)만 떼어 온다.
    저장소 받기·커밋 같은 세션용 단계(1·2·7~11번)는 이 스크립트가 대신한다."""
    m = re.search(r"^3\. .*?(?=^7\. )", md, re.S | re.M)
    return (m.group(0) if m else md).strip()


SYSTEM_HEAD = """너는 한다리(공급망 투자 정보 앱)의 사실 요약 담당이다. 지켜보는 사람이 없으니 질문하지 말고 끝까지 한다.
받은 기사 묶음을 읽고, 아래 규칙대로 확인된 사실만 골라 초안 JSON 을 만든다.
- 구글 뉴스 링크는 바로 열리지 않는다. 제목으로 web_search 를 써서 원문을 찾아 읽고, 찾은 원문 링크를 sources 에 적는다.
- 원문을 못 찾으면 제목에 적힌 것만 쓴다. 짐작해서 보태지 않는다. 쓸 만한 사실이 없으면 그 산업은 비운다.
- '이미 실린 사실' 목록과 같은 일은 쓰지 않는다. 새 진행이 있으면 update_of 에 그 id 를 적는다.
- 마지막 답에는 초안 JSON 하나만 <draft> 와 </draft> 사이에 넣는다. 형식: {"chains": {"<산업 id>": [사실, ...]}}
  window 는 넣지 않아도 된다 (스크립트가 넣는다)."""


def system_prompt(md):
    return SYSTEM_HEAD + "\n\n=== 규칙 (tools/digest_prompt.md 3~6번) ===\n" + rules_text(md)


def trim_cluster(c):
    out = {k: c[k] for k in ("cluster_id", "published", "count", "companies", "rescued", "dart", "weighty") if k in c}
    out["articles"] = [{k: a.get(k) for k in ("title", "source", "tier", "link", "published")} for a in c.get("articles", [])[:MAX_ARTICLES]]
    return out


def recent_facts(chains, days=14):
    """중복을 막으려고 모델에게 보여 줄 이미 실린 사실 (id·날짜·문장 앞부분)."""
    month = load(MONTH, {}) or {}
    recent = load(RECENT, {}) or {}
    cut = (now_utc() - dt.timedelta(days=days)).date().isoformat()
    out = {}
    for store in (month.get("chains") or {}, recent.get("chains") or {}):
        for ch in chains:
            for f in store.get(ch) or []:
                if (f.get("date") or "") >= cut:
                    out.setdefault(ch, {})[f["id"]] = {"id": f["id"], "date": f.get("date"), "text": (f.get("text") or "")[:120]}
    return {ch: list(v.values())[-40:] for ch, v in out.items()}


def batches(inp, size):
    """기사 묶음 수가 size 를 넘지 않게 산업을 나눈다. 기사 수가 많은 산업부터."""
    chains = sorted(inp.get("chains", {}).items(), key=lambda kv: -sum(c.get("count", 1) for c in kv[1]))
    out, cur, n = [], {}, 0
    for ch, cl in chains:
        if not cl:
            continue
        if cur and n + len(cl) > size:
            out.append(cur)
            cur, n = {}, 0
        cur[ch] = [trim_cluster(c) for c in cl]
        n += len(cl)
    if cur:
        out.append(cur)
    return out


def user_message(batch, window):
    return ("요약 구간: " + json.dumps(window, ensure_ascii=False) +
            "\n\n=== 이미 실린 사실 (최근 14일) ===\n" + json.dumps(recent_facts(list(batch)), ensure_ascii=False) +
            "\n\n=== 기사 묶음 ===\n" + json.dumps(batch, ensure_ascii=False) +
            "\n\n위 묶음에서 사실을 골라 <draft>…</draft> 로 답하라.")


# ── API ───────────────────────────────────────────────────────────────────

def call_api(messages, system, key, model, tools, post=None):
    """Messages API 한 번. post 는 시험에서 바꿔 끼운다."""
    body = {"model": model, "max_tokens": 16000, "system": system, "messages": messages}
    if tools:
        body["tools"] = tools
    if post:
        return post(body)
    req = urllib.request.Request(API_URL, data=json.dumps(body).encode("utf-8"), method="POST", headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read().decode("utf-8"))


def run_batch(batch, window, system, key, model, tools, post=None):
    """서버 도구(웹 검색)가 길어져 pause_turn 으로 멈추면 그대로 이어 부른다."""
    messages = [{"role": "user", "content": user_message(batch, window)}]
    texts = []
    for _ in range(MAX_TURNS):
        res = call_api(messages, system, key, model, tools, post)
        content = res.get("content") or []
        texts += [b.get("text", "") for b in content if b.get("type") == "text"]
        if res.get("stop_reason") != "pause_turn":
            break
        messages = messages + [{"role": "assistant", "content": content}]
    return "\n".join(texts)


def extract_draft(text):
    """<draft>…</draft> 안의 JSON. 없거나 깨지면 None (그 묶음은 이번 회차에 건너뛴다)."""
    m = re.findall(r"<draft>\s*(.*?)\s*</draft>", text or "", re.S)
    if not m:
        return None
    raw = m[-1].strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    try:
        d = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(d, dict) or not isinstance(d.get("chains"), dict):
        return None
    return d


def merge(drafts, window, allowed):
    """묶음별 초안을 하나로. 받은 적 없는 산업 id 는 버린다 (모델이 지어낸 산업 차단)."""
    out = {"window": window, "chains": {}}
    for d in drafts:
        for ch, facts in (d.get("chains") or {}).items():
            if ch not in allowed or not isinstance(facts, list):
                continue
            out["chains"].setdefault(ch, []).extend(f for f in facts if isinstance(f, dict))
    return out


# ── 실린 수 기록 ──────────────────────────────────────────────────────────

def count_published(before, after):
    """이번 회차에 새로 실린 사실 수 (digest_month 기준, id 비교)."""
    ids = lambda d: {f.get("id") for v in ((d or {}).get("chains") or {}).values() for f in v}
    return len(ids(after) - ids(before))


def record_run(health, n, dropped, at=None, failed=0):
    at = at or now_utc()
    runs = [r for r in (health or {}).get("runs", []) if r.get("at", "") >= (at - dt.timedelta(days=KEEP_RUNS_DAYS)).isoformat()]
    runs.append({"at": at.isoformat(timespec="seconds"), "published": n, "dropped": dropped, "failed": failed})
    return {"runs": runs}


def broken(health):
    """최근 BROKEN_RUNS 회차가 모두 '묶음 실패 1개 이상 + 실린 것 0' 이면 고장 (소식이 적어 0건인 것과 구별)"""
    runs = (health or {}).get("runs", [])[-BROKEN_RUNS:]
    return len(runs) == BROKEN_RUNS and all(r.get("failed", 0) > 0 and r.get("published", 0) == 0 for r in runs)


def last24(health, at=None):
    at = at or now_utc()
    cut = (at - dt.timedelta(hours=24)).isoformat()
    return sum(r.get("published", 0) for r in (health or {}).get("runs", []) if r.get("at", "") >= cut)


def sh(*args):
    p = subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, text=True)
    sys.stdout.write(p.stdout)
    sys.stderr.write(p.stderr)
    return p


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--health", action="store_true")
    a = ap.parse_args(argv)

    if a.health:
        h = load(HEALTH, {}) or {}
        print(f"최근 24시간 실린 사실 {last24(h)}건 (참고용, 기준 없음)")
        if broken(h):
            print(f"최근 {BROKEN_RUNS}회차 연속으로 묶음이 실패하고 하나도 싣지 못함 — 요약이 고장났을 수 있음")
            return 1
        return 0

    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not key and not a.dry_run:
        print("ANTHROPIC_API_KEY 가 없어 건너뜀 (Settings → Secrets and variables → Actions 에 넣으면 다음 회차부터 돈다)")
        return 0

    p = sh("digest.py", "prep", "--since-last")
    if p.returncode != 0:
        return p.returncode
    inp = load(INPUT, {})
    window = inp.get("window") or {}
    size = int(os.environ.get("DIGEST_BATCH", "30"))
    bs = batches(inp, size)
    print(f"묶음 {len(bs)}개로 나눔: " + " | ".join(",".join(b) for b in bs))
    if a.dry_run or not bs:
        return 0

    model = os.environ.get("ANTHROPIC_MODEL") or DEFAULT_MODEL
    tools = json.loads(os.environ["ANTHROPIC_TOOLS"]) if os.environ.get("ANTHROPIC_TOOLS") else DEFAULT_TOOLS
    with open(PROMPT, encoding="utf-8") as f:
        system = system_prompt(f.read())

    drafts, failed = [], 0
    for i, b in enumerate(bs, 1):
        try:
            d = extract_draft(run_batch(b, window, system, key, model, tools))
        except Exception as e:  # 한 묶음이 실패해도 다음 묶음은 돈다
            print(f"✗ 묶음 {i}: API 실패 {e}")
            d = None
        if d is None:
            failed += 1
            print(f"✗ 묶음 {i}: 초안을 못 받음 → 이번 회차 건너뜀")
            continue
        drafts.append(d)
        print(f"묶음 {i}: 사실 {sum(len(v) for v in d['chains'].values())}개 초안")

    draft = merge(drafts, window, set(inp.get("chains", {})))
    save(DRAFT, draft)
    total = sum(len(v) for v in draft["chains"].values())
    before = load(MONTH, {})
    if total:
        sh("digest.py", "check", "--publish")
        sh("digest.py", "check", "--draft", DRAFT, "--store", "month", "--publish")
    n = count_published(before, load(MONTH, {}))
    save(HEALTH, record_run(load(HEALTH, {}), n, total - n, failed=failed))
    print(f"초안 {total}개 → 실림 {n}개 (묶음 실패 {failed}) · 최근 24시간 {last24(load(HEALTH, {}))}건")
    return 0


if __name__ == "__main__":
    sys.exit(main())
