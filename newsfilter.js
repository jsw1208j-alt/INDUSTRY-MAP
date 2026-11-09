/* 언론 필터: 뉴스 화면(index.html)과 지도 화면(map.html)이 함께 쓴다.
   언론사 등급은 config/sources.json, 고른 설정은 이 기기 브라우저에 저장된다. */
(function () {
  "use strict";
  // 출시판(공시·보도자료)은 언론 등급 대신 '자료 종류'로 거른다. 같은 장치를 쓰고 이름과 나누는 기준만 바꾼다.
  var PUB = (window.EDITION || {}).id === "public";
  var KEY = PUB ? "supply-news.filter.public.v1" : "supply-news.filter.v1";
  var TIERS = PUB ? [1, 2, 3] : [1, 2, 3, 4, 5];
  var cfg = PUB ? {
    default_tier: 3,
    tier_names: { 1: "국내 공시", 2: "미국 공시", 3: "정부 보도자료" },
    tier_short: { 1: "국내 공시", 2: "미국 공시", 3: "정부 보도자료" }
  } : {
    default_tier: 5,
    tier_names: { 1: "통신사·주요 경제지", 2: "종합지·방송", 3: "산업 전문지", 4: "온라인 경제지·기타 일간", 5: "기타" },
    tier_short: { 1: "통신·경제지", 2: "종합지·방송", 3: "전문지", 4: "온라인·기타", 5: "기타" }
  };
  var WORD = PUB
    ? { filter: "자료 필터", bar: "자료 종류", pick: "출처 고르기", pickTitle: "볼 자료 고르기", all: "모든 자료", unit: "" }
    : { filter: "언론 필터", bar: "언론 등급", pick: "언론사 고르기", pickTitle: "볼 언론 고르기", all: "모든 언론", unit: "등급" };
  var byName = {}, byDomain = [], listeners = [];
  var st = read();

  // ── 저장
  function read() {
    try {
      var p = JSON.parse(localStorage.getItem(KEY) || "null");
      if (p && typeof p === "object") {
        return {
          hideTiers: (Array.isArray(p.hideTiers) ? p.hideTiers : []).map(Number).filter(function (t) { return TIERS.indexOf(t) >= 0; }),
          hideSrc: (Array.isArray(p.hideSrc) ? p.hideSrc : []).filter(function (x) { return typeof x === "string"; })
        };
      }
    } catch (e) {}
    return { hideTiers: [], hideSrc: [] };
  }
  function write() { try { localStorage.setItem(KEY, JSON.stringify(st)); } catch (e) {} }
  function changed() {
    write();
    listeners.slice().forEach(function (f) { try { f(); } catch (e) { if (window.console) console.error(e); } });
  }

  // ── 등급
  function key(n) { return String(n || "").replace(/\s+/g, "").toLowerCase(); }
  function host(u) {
    if (!u) return "";
    try { return new URL(u).hostname.replace(/^www\./, "").toLowerCase(); } catch (e) { return ""; }
  }
  function setConfig(c) {
    if (PUB || !c || !c.tiers) return;
    cfg.default_tier = Number(c.default_tier) || 5;
    if (c.tier_names) cfg.tier_names = c.tier_names;
    if (c.tier_short) cfg.tier_short = c.tier_short;
    byName = {}; byDomain = [];
    Object.keys(c.tiers).forEach(function (t) {
      var spec = c.tiers[t] || {}, n = Number(t);
      (spec.names || []).forEach(function (x) { byName[key(x)] = n; });
      (spec.domains || []).forEach(function (d) { byDomain.push([String(d).toLowerCase().replace(/^\./, ""), n]); });
    });
    byDomain.sort(function (a, b) { return b[0].length - a[0].length; });
  }
  function tierOf(source, site) {
    var h = host(site);
    if (PUB) {
      if (h === "dart.fss.or.kr" || /DART/.test(source || "")) return 1;
      if (h === "sec.gov" || /SEC/.test(source || "")) return 2;
      return 3;
    }
    if (h) {
      for (var i = 0; i < byDomain.length; i++) {
        var d = byDomain[i][0];
        if (h === d || h.slice(-(d.length + 1)) === "." + d) return byDomain[i][1];
      }
    }
    return byName[key(source)] || cfg.default_tier;
  }
  function allowed(a) { return st.hideTiers.indexOf(a.tier) < 0 && st.hideSrc.indexOf(a.source) < 0; }

  // ── 기사 묶음 거르기
  function articles(it) {
    var list = it.articles && it.articles.length ? it.articles
      : [{ title: it.title, link: it.link, source: it.source, site: "", published: it.published }];
    return list.map(function (a) { return Object.assign({}, a, { tier: tierOf(a.source, a.site) }); });
  }
  /* 묶음 하나를 필터에 맞게 바꾼다. 남는 기사가 없으면 null.
     대표 제목은 남은 기사 중 등급이 가장 높은(같으면 먼저 나온) 기사. */
  function view(it) {
    var all = articles(it), ok = all.filter(allowed);
    if (!ok.length) return null;
    ok.sort(function (a, b) { return a.tier - b.tier || new Date(a.published) - new Date(b.published); });
    var top = ok[0], first = ok.reduce(function (m, a) { return new Date(a.published) < new Date(m) ? a.published : m; }, ok[0].published);
    return Object.assign({}, it, {
      title: top.title, link: top.link, source: top.source, tier: top.tier, published: first,
      articles: ok, hidden: all.length - ok.length,
      count: ok.length === all.length ? Math.max(it.count || 1, ok.length) : ok.length
    });
  }
  function apply(chains) {
    var out = {};
    Object.keys(chains || {}).forEach(function (k) { out[k] = (chains[k] || []).map(view).filter(Boolean); });
    return out;
  }
  function outlets(chains) {
    var m = {}, seen = {};
    Object.keys(chains || {}).forEach(function (k) {
      (chains[k] || []).forEach(function (it) {
        if (seen[it.id]) return; seen[it.id] = 1;
        articles(it).forEach(function (a) {
          var nm = a.source || "출처 미상";
          var o = m[nm] || (m[nm] = { name: nm, n: 0, tier: a.tier });
          o.n++;
        });
      });
    });
    st.hideSrc.forEach(function (nm) { if (!m[nm]) m[nm] = { name: nm, n: 0, tier: tierOf(nm, "") }; });
    return m;
  }

  // ── 바꾸기
  function toggleTier(t) {
    var i = st.hideTiers.indexOf(t);
    if (i >= 0) st.hideTiers.splice(i, 1); else st.hideTiers.push(t);
    changed();
  }
  function toggleSrc(nm) {
    var i = st.hideSrc.indexOf(nm);
    if (i >= 0) st.hideSrc.splice(i, 1); else st.hideSrc.push(nm);
    changed();
  }
  function upTo(maxTier) { st.hideTiers = TIERS.filter(function (t) { return t > maxTier; }); changed(); }
  function reset() { st = { hideTiers: [], hideSrc: [] }; changed(); }
  function active() { return st.hideTiers.length > 0 || st.hideSrc.length > 0; }
  function summary() {
    if (!active()) return WORD.all;
    if (PUB) {
      var onP = TIERS.filter(function (t) { return st.hideTiers.indexOf(t) < 0; });
      return (onP.length ? onP.map(function (t) { return cfg.tier_short[t]; }).join("·") : "모두 끔") + (st.hideSrc.length ? " · " + st.hideSrc.length + "곳 제외" : "");
    }
    var on = TIERS.filter(function (t) { return st.hideTiers.indexOf(t) < 0; });
    var s = !on.length ? "모든 등급 끔" : on.length === TIERS.length ? "모든 등급" : on.length === 1 ? on[0] + "등급만" : on.join("·") + "등급";
    if (st.hideSrc.length) s += " · " + st.hideSrc.length + "곳 제외";
    return s;
  }

  // ── 화면 조각
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function barHtml() {
    return '<div class="nf-bar" role="group" aria-label="' + WORD.filter + '"><span class="nf-lbl">' + WORD.bar + '</span><div class="nf-tiers">' +
      TIERS.map(function (t) {
        return '<button type="button" class="nf-t" data-nf-tier="' + t + '" aria-pressed="' + (st.hideTiers.indexOf(t) < 0) + '" title="' + esc(cfg.tier_names[t] || "") + '">' + (PUB ? "" : "<b>" + t + "</b>") + esc(cfg.tier_short[t] || cfg.tier_names[t] || "") + "</button>";
      }).join("") + '</div><button type="button" class="nf-open" data-nf-open>' + WORD.pick +
      (st.hideSrc.length ? ' <span class="nf-n">' + st.hideSrc.length + "곳 제외</span>" : "") + "</button>" +
      (active() ? '<button type="button" class="nf-reset" data-nf-reset>모두 보기</button>' : "") + "</div>";
  }
  function panelHtml(chains) {
    var m = outlets(chains), groups = {};
    Object.keys(m).forEach(function (nm) { var o = m[nm]; (groups[o.tier] = groups[o.tier] || []).push(o); });
    var h = PUB
      ? '<div class="nf-panel"><p class="nf-help">종류를 끄면 그 종류 자료가 모두 숨고, 켜 둔 종류 안에서는 출처를 하나씩 끌 수 있습니다. 설정은 이 기기에 저장되고 뉴스·지도 화면에 함께 적용됩니다.</p>' +
        '<div class="nf-presets"><button type="button" data-nf-reset>모두 보기</button></div>'
      : '<div class="nf-panel"><p class="nf-help">등급을 끄면 그 등급 언론이 모두 숨고, 켜 둔 등급 안에서는 언론사를 하나씩 끌 수 있습니다. 비슷한 기사 묶음은 남은 언론 중 등급이 가장 높은 곳의 제목으로 바뀝니다. 설정은 이 기기에 저장되고 뉴스·지도 화면에 함께 적용됩니다.</p>' +
      '<div class="nf-presets"><button type="button" data-nf-preset="1">1등급만</button><button type="button" data-nf-preset="2">1~2등급</button><button type="button" data-nf-preset="3">1~3등급</button><button type="button" data-nf-preset="4">1~4등급</button><button type="button" data-nf-reset>모두 보기</button></div>';
    TIERS.forEach(function (t) {
      var list = (groups[t] || []).sort(function (a, b) { return b.n - a.n || a.name.localeCompare(b.name, "ko"); });
      var off = st.hideTiers.indexOf(t) >= 0;
      h += '<section class="nf-g' + (off ? " off" : "") + '"><label class="nf-gh"><input type="checkbox" data-nf-tier="' + t + '"' + (off ? "" : " checked") + '><span>' + (PUB ? "<b>" + esc(cfg.tier_names[t] || "") + "</b>" : "<b>" + t + "등급</b> " + esc(cfg.tier_names[t] || "")) + '</span><span class="nf-c">' + list.length + "곳</span></label>";
      h += list.length ? '<ul class="nf-list">' + list.map(function (o) {
        return '<li><label><input type="checkbox" data-nf-src="' + esc(o.name) + '"' + (st.hideSrc.indexOf(o.name) < 0 ? " checked" : "") + (off ? " disabled" : "") + "><span>" + esc(o.name) + '</span><span class="nf-c">' + o.n + "건</span></label></li>";
      }).join("") + "</ul>" : '<p class="nf-none">' + (PUB ? "지금 모인 자료 중엔 이 종류가 없습니다." : "지금 모인 기사 중엔 이 등급 언론이 없습니다.") + '</p>';
      h += "</section>";
    });
    return h + (PUB ? "</div>" : '<p class="nf-help">등급표는 저장소의 config/sources.json 에서 고칠 수 있습니다.</p></div>');
  }
  /* 창 안을 다시 그리되 스크롤 위치와 누르던 칸을 지킨다 */
  function rerender(box, html) {
    if (!box) return;
    var y = box.scrollTop, a = document.activeElement, sel = null;
    if (a && box.contains(a)) {
      if (a.hasAttribute("data-nf-src")) sel = '[data-nf-src="' + (window.CSS && CSS.escape ? CSS.escape(a.getAttribute("data-nf-src")) : a.getAttribute("data-nf-src")) + '"]';
      else if (a.hasAttribute("data-nf-tier")) sel = 'input[data-nf-tier="' + a.getAttribute("data-nf-tier") + '"]';
      else if (a.hasAttribute("data-nf-preset")) sel = '[data-nf-preset="' + a.getAttribute("data-nf-preset") + '"]';
    }
    box.innerHTML = html;
    box.scrollTop = y;
    if (sel) { try { var el = box.querySelector(sel); if (el) el.focus({ preventScroll: true }); } catch (e) {} }
  }

  // ── 누름 처리 (두 화면 공통)
  document.addEventListener("click", function (e) {
    var b = e.target && e.target.closest && e.target.closest("button[data-nf-tier], button[data-nf-reset], button[data-nf-preset]");
    if (!b) return;
    if (b.hasAttribute("data-nf-reset")) reset();
    else if (b.hasAttribute("data-nf-preset")) upTo(Number(b.getAttribute("data-nf-preset")));
    else toggleTier(Number(b.getAttribute("data-nf-tier")));
  });
  document.addEventListener("change", function (e) {
    var t = e.target;
    if (!t || !t.matches) return;
    if (t.matches("input[data-nf-tier]")) toggleTier(Number(t.getAttribute("data-nf-tier")));
    else if (t.matches("input[data-nf-src]")) toggleSrc(t.getAttribute("data-nf-src"));
  });
  window.addEventListener("storage", function (e) {   // 다른 탭에서 바꾼 설정 따라가기
    if (e.key !== KEY) return;
    st = read();
    listeners.slice().forEach(function (f) { try { f(); } catch (err) {} });
  });

  // ── 모양 (두 화면이 같은 색 이름표를 쓴다)
  var css = document.createElement("style");
  css.textContent =
    ".nf-bar{display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px}" +
    ".nf-lbl{font-family:var(--font-mono);font-size:11px;letter-spacing:.06em;color:var(--muted)}" +
    ".nf-tiers{display:flex;flex-wrap:wrap;gap:4px}" +
    ".nf-t{display:inline-flex;align-items:baseline;gap:5px;border:1px dashed var(--line);background:transparent;border-radius:999px;padding:4px 10px;font:inherit;font-size:12.5px;line-height:1.4;cursor:pointer;color:var(--muted);white-space:nowrap}" +
    ".nf-t b{font-family:var(--font-mono);font-weight:500;font-size:11.5px}" +
    ".nf-t[aria-pressed=\"true\"]{border-style:solid;background:var(--accent-soft);border-color:var(--accent-line);color:var(--ink)}" +
    ".nf-t[aria-pressed=\"true\"] b{color:var(--accent)}" +
    ".nf-open,.nf-reset,.nf-presets button{border:1px solid var(--line);background:var(--surface);border-radius:999px;padding:4px 11px;font:inherit;font-size:12.5px;line-height:1.4;cursor:pointer;color:var(--ink);white-space:nowrap}" +
    ".nf-reset{border-style:dashed;color:var(--muted)}" +
    ".nf-t:hover,.nf-open:hover,.nf-reset:hover,.nf-presets button:hover{border-color:var(--accent)}" +
    ".nf-n{color:var(--cross-ink,var(--accent));font-weight:600}" +
    ".nf-panel{display:grid;gap:16px}" +
    ".nf-help{font-size:13px;color:var(--muted);margin:0;max-width:62ch}" +
    ".nf-presets{display:flex;flex-wrap:wrap;gap:6px}" +
    ".nf-g{display:grid;gap:4px}" +
    ".nf-gh{display:flex;align-items:center;gap:10px;padding:8px 10px;border-radius:10px;background:var(--surface-2);cursor:pointer;font-size:14px}" +
    ".nf-gh>span:nth-child(2){flex:1;min-width:0}" +
    ".nf-c{font-family:var(--font-mono);font-size:11.5px;color:var(--muted);white-space:nowrap}" +
    ".nf-list{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:0 6px}" +
    ".nf-list label{display:flex;align-items:center;gap:8px;padding:6px 10px;border-radius:8px;cursor:pointer;font-size:14px}" +
    ".nf-list label:hover{background:var(--surface-2)}" +
    ".nf-list label>span:nth-child(2){flex:1;min-width:0;overflow-wrap:anywhere}" +
    ".nf-g.off .nf-list{opacity:.45}.nf-g.off .nf-list label{cursor:default}" +
    ".nf-none{font-size:12.5px;color:var(--muted);margin:0;padding:2px 10px}" +
    ".nf-panel input[type=checkbox]{width:16px;height:16px;accent-color:var(--accent);flex:none;margin:0}";
  document.head.appendChild(css);

  window.NF = {
    setConfig: setConfig, tierOf: tierOf, apply: apply, view: view, active: active, summary: summary,
    barHtml: barHtml, panelHtml: panelHtml, rerender: rerender, reset: reset,
    names: function () { return cfg.tier_names; },
    word: WORD, isPublic: PUB,
    onChange: function (f) { listeners.push(f); }
  };
})();
