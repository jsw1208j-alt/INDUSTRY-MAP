"""시험용: GDELT 원본 파일(GKG, 15분 단위)을 받아 크기·시간·걸러진 기사 수를 잰다."""
import io, json, re, sys, time, urllib.request, zipfile
sys.path.insert(0, ".")
import collect as C, collect_public as P

UA = {"User-Agent": "supply-news-collector/1.0"}
def get(url):
    t = time.monotonic()
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        b = r.read()
    return b, time.monotonic() - t

cfg = P.load_public_config()["gdelt"]
chains, companies, filters = C.load_config()
tagger = P.english_tagger(P.english_names(), P.load_public_config().get("en_aliases", {}), set(P.load_public_config().get("en_skip", [])))
domains = cfg["domains"]
TITLE = re.compile(r"<PAGE_TITLE>(.*?)</PAGE_TITLE>", re.S)

last, _ = get("http://data.gdeltproject.org/gdeltv2/lastupdate.txt")
print(last.decode())
gkg = [l.split()[2] for l in last.decode().splitlines() if l.endswith(".gkg.csv.zip")][0]
stamp = re.search(r"/(\d{14})\.gkg", gkg).group(1)

# 최근 1시간 = 15분 파일 4개
from datetime import datetime, timedelta
base = datetime.strptime(stamp, "%Y%m%d%H%M%S")
total_bytes = total_sec = rows = with_title = allowed = 0
hits = {}
t_parse = 0
for k in range(4):
    ts = (base - timedelta(minutes=15 * k)).strftime("%Y%m%d%H%M%S")
    url = "http://data.gdeltproject.org/gdeltv2/%s.gkg.csv.zip" % ts
    try:
        b, sec = get(url)
    except Exception as e:
        print("실패", url, e); continue
    total_bytes += len(b); total_sec += sec
    t0 = time.monotonic()
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        data = z.read(z.namelist()[0]).decode("utf-8", "replace")
    for line in data.split("\n"):
        f = line.split("\t")
        if len(f) < 27: continue
        rows += 1
        url_a = f[4]
        hit = P.allowed_name(P.host_of(url_a), domains)
        if not hit: continue
        allowed += 1
        m = TITLE.search(f[26])
        if not m: continue
        with_title += 1
        title = P.clean_title(P.html_text(m.group(1)), hit[1])
        tags = tagger.tag(title)
        for ch in chains:
            terms = cfg["queries"].get(ch["id"], [])
            if C.title_matches_chain(title, terms, tags, set(ch.get("companies", []))):
                hits.setdefault(ch["id"], []).append((hit[1], title))
    t_parse += time.monotonic() - t0
    print("파일 %s: %.1f MB, 받기 %.1f초" % (ts, len(b) / 1e6, sec))

print("\n합계: %.1f MB, 받기 %.1f초, 처리 %.1f초" % (total_bytes / 1e6, total_sec, t_parse))
print("기사 %d건 → 허용 언론 %d건 → 제목 있는 것 %d건" % (rows, allowed, with_title))
n = sum(len(v) for v in hits.values())
print("산업에 들어간 기사 %d건 (중복 포함), 산업 %d개" % (n, len(hits)))
for cid, v in sorted(hits.items(), key=lambda x: -len(x[1])):
    print("\n[%s] %d건" % (cid, len(v)))
    for s, t in v[:4]:
        print("  %s | %s" % (s, t[:110]))

# 어떤 언론이 많이 잡히는지 (허용 목록 보정용) — 최근 2시간
import collections
cnt = collections.Counter(); ex = {}
for k in range(8):
    ts = (base - timedelta(minutes=15 * k)).strftime("%Y%m%d%H%M%S")
    try:
        b, _ = get("http://data.gdeltproject.org/gdeltv2/%s.gkg.csv.zip" % ts)
    except Exception:
        continue
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        data = z.read(z.namelist()[0]).decode("utf-8", "replace")
    for line in data.split("\n"):
        f = line.split("\t")
        if len(f) < 27: continue
        h = P.host_of(f[4]); cnt[h] += 1
        m = TITLE.search(f[26])
        if m and h not in ex: ex[h] = P.html_text(m.group(1))[:70]
print("\n2시간 동안 기사 %d건, 사이트 %d곳. 많은 순:" % (sum(cnt.values()), len(cnt)))
for h, n in cnt.most_common(70):
    print("%4d %-32s %s" % (n, h, ex.get(h, "")))
