// 출시판 만들기: 공개해도 되는 파일만 public/ 폴더에 담는다.
//
//   node build_public.mjs
//
// 출시판 Vercel 프로젝트가 배포할 때마다 이 스크립트를 돌리고 public/ 폴더만 올린다.
// 개인판(industry-map-drab)은 이 스크립트와 상관없이 저장소를 그대로 올린다.
//
// 원칙: '빼는 목록'이 아니라 '넣는 목록'. 여기 적지 않은 파일은 출시판에 절대 안 들어간다.
// 그래서 나중에 저장소에 새 파일이 생겨도 실수로 공개될 일이 없다.
// 특히 구글 뉴스로 모은 data/news.json 은 출시판에 들어가면 안 된다.

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.dirname(fileURLToPath(import.meta.url));
const OUT = path.join(ROOT, "public");

// 정식 공개 전까지 false. false 면 robots.txt 로 검색 수집을 막는다.
const LAUNCHED = false;

// ── 넣는 목록
const FILES = [
  "index.html",          // 뉴스 화면
  "map.html",            // 공급망 지도
  "company.html",        // 기업 카드 화면
  "newsfilter.js",       // 언론 필터 (화면 공용)
  "config/chains.json",  // 산업·검색어·종목 (뉴스 화면이 산업 이름을 읽음)
  "config/companies.json",
  "config/sources.json", // 언론 등급
  "data/outlook.json",   // 2027 전망
];
const DIRS = [
  ["data/cards", /\.json$/],   // 기업 카드 (DART·SEC 공시 + 지도 내용)
];
// 출시판 뉴스: 이용이 허락된 자료만 모으는 수집기가 만드는 파일. 아직 없으면 건너뛴다.
const OPTIONAL = [
  "data/public_news.json",
];

// ── 출시판에 있으면 안 되는 것 (넣는 목록을 잘못 고쳤을 때를 대비한 2차 검사)
const FORBIDDEN_FILES = ["data/news.json", "data/status.json", "data/digest.json", "data/digest_month.json", "data/brief.json", "data/earnings.json", "data/metrics.json", "data/issues.json", "data/catalysts.json", "data/outlook_track.json", "data/themes.json", "data/buzz.json", "data/buzz_hist.json", "data/trends.json", "data/corrections.json", "data/lead.json", "v2.html", "map2.html"];   // corrections·lead: 구글 뉴스 요약의 사실을 담는다
const FORBIDDEN_DIRS = ["data/train/", "work/"];                    // 학습 기록(요약 재료 제목)·작업 파일   // digest.json·v2.html: 구글 뉴스 기사로 만든 요약 (개인판 2)
const FORBIDDEN_EXT = [".py", ".yml", ".yaml", ".md", ".txt"];   // robots.txt 는 아래에서 따로 만든다
const FORBIDDEN_TEXT = ["news.google.com"];                       // 구글 뉴스 링크가 섞여 들어오면 멈춘다

// ── 기업 카드의 개인판 전용 출처 (HEF-T01 F-001)
// 카드 sources[] 에 구글 뉴스 링크가 섞이면 예전에는 출시판 빌드 전체가 멈췄다 (2026-12 기준 amzn·nvda·tsla).
// 개인판 카드는 그대로 두고, 출시판에 복사할 때만 그 출처 항목과 그 출처를 가리키는 src 참조를 뺀다.
// 출처 목록(sources) 밖 — 본문·만약에 문장 등 — 에 링크가 있으면 여기서 빼지 않고 아래 2차 검사에서 멈춘다.
const PERSONAL_ONLY_HOSTS = ["news.google.com"];

function personalOnlyUrl(u) {
  try {
    const h = new URL(String(u)).hostname.toLowerCase();
    return PERSONAL_ONLY_HOSTS.some((x) => h === x || h.endsWith("." + x));
  } catch (e) {
    return false;
  }
}

// 카드 JSON 에서 개인판 전용 출처를 빼고 { card, removed: [id…] } 를 돌려준다. 원본 객체는 바꾸지 않는다.
export function publicCard(card) {
  const sources = Array.isArray(card && card.sources) ? card.sources : [];
  const removed = sources.filter((s) => s && personalOnlyUrl(s.url)).map((s) => s.id);
  if (!removed.length) return { card, removed };
  const drop = new Set(removed);
  const clean = (o, key) => {
    if (Array.isArray(o)) {
      const arr = o.map((v) => clean(v, null));
      return key === "src" ? arr.filter((v) => !(typeof v === "string" && drop.has(v))) : arr;
    }
    if (o && typeof o === "object") {
      const out = {};
      for (const [k, v] of Object.entries(o)) out[k] = clean(v, k);
      return out;
    }
    if (key === "src" && typeof o === "string" && drop.has(o)) return undefined;   // src 가 문자열 하나인 칸
    return o;
  };
  const out = clean(card, null);
  out.sources = sources.filter((s) => !(s && personalOnlyUrl(s.url))).map((s) => clean(s, null));
  return { card: out, removed };
}

// ── 출시판 설정 (public/edition.js 로 쓴다)
const EDITION = {
  id: "public",
  news: "data/public_news.json",
  note: "출시판 뉴스는 이용 조건이 확인된 자료만 모읍니다. 지도에 있는 한국 상장사의 주요 공시(금융감독원 DART), 미국·해외 상장사의 SEC 공시(8-K·6-K), 정부 부처 보도자료(공공누리 제1유형)입니다. 제목과 원문 링크만 싣고 본문은 싣지 않습니다. 종목 칩은 제목에 그 회사 이름이 나온 경우에만 붙습니다. 투자 권유가 아닙니다.",
  // 뉴스 화면 맨 위 설명 ({n} 은 산업 수)
  lede: "공급망 지도의 {n}개 산업에 걸친 회사들의 공시와 정부 보도자료를 매시간 모았습니다. 국내 공시는 금융감독원 DART, 미국·해외 상장사는 SEC 공시이고, 산업통상부·과학기술정보통신부 보도자료를 더했습니다. 종목 이름을 누르면 그 회사 소식만 봅니다.",
  // AI 기본법: AI 도움을 받아 만든 내용임을 알린다. 모든 화면 아래에 나온다.
  ai_note: "공급망 지도의 회사 설명·관계 설명과 일부 기업 카드 문장은 AI(Claude)의 도움을 받아 작성했고, 숫자는 공시 원문 그대로입니다. 틀린 곳이 있을 수 있으니 원문 링크로 확인하세요.",
  // 자료 출처. 화면 아래에 링크로 나온다. 수집기가 data/public_news.json 에 적은 목록을 쓴다
  // (공공누리 제1유형·GDELT 는 출처 표시가 이용 조건이라 실제로 쓴 자료만 정확히 적어야 한다).
  credits: [{ name: "금융감독원 전자공시시스템(DART)", url: "https://dart.fss.or.kr" }],
};

function creditsFromData() {
  try {
    const d = JSON.parse(fs.readFileSync(path.join(ROOT, "data/public_news.json"), "utf8"));
    const ok = (d.credits || []).filter((c) => c && typeof c.name === "string" && /^https:\/\//.test(c.url || ""));
    return ok.length ? ok.map((c) => ({ name: c.name, url: c.url })) : null;
  } catch (e) {
    return null;
  }
}

function fail(msg) {
  console.error("출시판 만들기 실패: " + msg);
  process.exit(1);
}

function copy(rel) {
  const src = path.join(ROOT, rel);
  if (!fs.existsSync(src)) fail(rel + " 이 저장소에 없습니다.");
  const dst = path.join(OUT, rel);
  fs.mkdirSync(path.dirname(dst), { recursive: true });
  fs.copyFileSync(src, dst);
}

function walk(dir) {
  const out = [];
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) out.push(...walk(p));
    else out.push(p);
  }
  return out;
}

export function build() {
  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });

  for (const rel of FILES) copy(rel);
  const stripped = [];
  for (const [dir, re] of DIRS) {
    const abs = path.join(ROOT, dir);
    if (!fs.existsSync(abs)) fail(dir + " 폴더가 없습니다.");
    for (const name of fs.readdirSync(abs)) {
      if (!re.test(name)) continue;
      const rel = path.join(dir, name);
      if (dir !== "data/cards") { copy(rel); continue; }
      let card;
      try {
        card = JSON.parse(fs.readFileSync(path.join(ROOT, rel), "utf8"));
      } catch (e) {
        fail(rel + " 가 JSON 형식이 아닙니다 (" + e.message + ").");
      }
      const r = publicCard(card);
      const dst = path.join(OUT, rel);
      fs.mkdirSync(path.dirname(dst), { recursive: true });
      if (!r.removed.length) fs.copyFileSync(path.join(ROOT, rel), dst);   // 바꿀 것이 없으면 원본 바이트 그대로
      else {
        fs.writeFileSync(dst, JSON.stringify(r.card));
        stripped.push(rel.split(path.sep).join("/") + " (" + r.removed.join(", ") + ")");
      }
    }
  }
  build.stripped = stripped;
  for (const rel of OPTIONAL) if (fs.existsSync(path.join(ROOT, rel))) copy(rel);

  const edition = { ...EDITION, credits: creditsFromData() || EDITION.credits };
  fs.writeFileSync(
    path.join(OUT, "edition.js"),
    "// 출시판 설정. build_public.mjs 가 만든 파일입니다. 저장소의 edition.js 는 개인판 설정입니다.\n" +
      "window.EDITION = " + JSON.stringify(edition, null, 2) + ";\n"
  );
  fs.writeFileSync(
    path.join(OUT, "robots.txt"),
    LAUNCHED ? "User-agent: *\nAllow: /\n" : "# 정식 공개 전: 검색 수집 막음\nUser-agent: *\nDisallow: /\n"
  );

  // ── 2차 검사
  const files = walk(OUT).map((p) => path.relative(OUT, p).split(path.sep).join("/"));
  for (const f of files) {
    if (FORBIDDEN_FILES.includes(f)) fail(f + " 는 출시판에 들어가면 안 됩니다.");
    if (FORBIDDEN_DIRS.some((d) => f.startsWith(d))) fail(f + " 는 출시판에 들어가면 안 되는 폴더입니다.");
    if (f !== "robots.txt" && FORBIDDEN_EXT.some((x) => f.endsWith(x))) fail(f + " 는 출시판에 들어가면 안 되는 종류입니다.");
    const text = fs.readFileSync(path.join(OUT, f), "utf8");
    for (const t of FORBIDDEN_TEXT) if (text.includes(t)) fail(f + " 안에 '" + t + "' 가 들어 있습니다.");
  }
  return files;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const files = build();
  const cards = files.filter((f) => f.startsWith("data/cards/")).length;
  console.log("출시판 완료: 파일 " + files.length + "개 (기업 카드 " + cards + "개) → public/");
  const st = build.stripped || [];
  console.log("개인판 전용 출처를 뺀 카드: " + st.length + "개" + (st.length ? " — " + st.join(" · ") : ""));
  console.log("공개 뉴스 파일: " + (files.includes("data/public_news.json") ? "있음" : "아직 없음 (뉴스 화면에 '준비 중' 표시)"));
  console.log("검색 수집: " + (LAUNCHED ? "허용" : "막음 (정식 공개 전)"));
}
