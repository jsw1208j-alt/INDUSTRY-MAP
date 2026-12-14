"""G5B_RUNS.jsonl 에서 오늘(한국 시간, UTC+9) 끝난 실행의 DART 호출 수 합계를 출력한다."""
import datetime as dt, json, os, sys

KST = dt.timezone(dt.timedelta(hours=9))


def used_on(path, day):
    n = 0
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            t = dt.datetime.fromisoformat(r["finished_at_utc"].replace("Z", "+00:00"))
            if t.astimezone(KST).date() == day:
                n += int(r.get("calls") or 0)
    return n


if __name__ == "__main__":
    print(used_on(sys.argv[1], dt.datetime.now(KST).date()))
