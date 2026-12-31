#!/usr/bin/env python3
"""data/hearings.json から静的サイト（public/）を生成する。標準ライブラリのみ。

トップ（県を選ぶ入口＋直近の期日）＋47都道府県ページ（/pref/<slug>/）＋
運営者ページ（/terms/、利用規約・プライバシー）、sitemap.xml、robots.txt、
404.html を出す。各ページに title / description /
canonical / OGP を入れるので、Google検索に載る形になる。

サイトのURLは環境変数 SITE_BASE_URL で指定する（例: https://xxx.web.app）。
未指定の場合は仮のURLを使い、警告を出す。
"""
import html
import json
import os
import shutil
import sys
import urllib.parse
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data" / "hearings.json"
PREFECTURES_FILE = ROOT / "updater" / "prefectures.json"
PUBLIC = ROOT / "public"
JST = timezone(timedelta(hours=9))
BASE_URL = os.environ.get("SITE_BASE_URL", "https://court-timetable.web.app").rstrip("/")
SITE_NAME = "裁判傍聴タイムテーブル"
WEEKDAYS = "月火水木金土日"

CSS = """
:root{--ink:#23202a;--navy:#26324d;--muted:#5f5a68;--line:#f0d9df;--pink:#d6336c;
--pink-deep:#b01e52;--pink-soft:#fff0f4;--pink-pale:#fff8fa;--card:#fff;--zero:#6f6878}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Hiragino Sans","Hiragino Kaku Gothic ProN",
"Noto Sans JP",sans-serif;color:var(--ink);background:var(--pink-pale);line-height:1.7;font-size:16px}
a{color:var(--navy);text-underline-offset:3px}
a:hover{color:var(--pink-deep)}
header.site{background:#fff;border-bottom:3px solid var(--pink);padding:16px 18px 13px;
box-shadow:0 1px 8px rgba(176,30,82,.07)}
header.site a{color:var(--navy);text-decoration:none;font-weight:800;font-size:1.22rem;letter-spacing:.02em}
header.site a::before{content:"";display:inline-block;width:.62em;height:.62em;border-radius:50%;
background:var(--pink);margin-right:.45em;vertical-align:.02em}
header.site p{margin:3px 0 0;font-size:.88rem;color:var(--muted)}
main{max-width:880px;margin:0 auto;padding:20px 16px 52px}
h1{font-size:1.62rem;line-height:1.35;margin:.35em 0 .45em;color:var(--navy);letter-spacing:.01em}
h2{font-size:1.18rem;margin:1.9em 0 .7em;color:var(--navy);border-left:5px solid var(--pink);
padding-left:.55em;line-height:1.4}
.lead{color:var(--muted);margin:.4em 0 1em}
.meta{font-size:.9rem;color:var(--muted)}
.notice{background:var(--pink-soft);border:1px solid #f5c6d4;border-radius:14px;
padding:14px 16px;font-size:.95rem}
.pref-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(158px,1fr));gap:9px}
.pref-grid a{display:flex;justify-content:space-between;align-items:center;gap:8px;background:var(--card);
border:1.5px solid var(--line);border-radius:14px;padding:12px 14px;min-height:52px;
text-decoration:none;color:var(--ink);font-weight:700;box-shadow:0 1px 4px rgba(35,32,42,.04);
transition:border-color .15s,transform .15s}
.pref-grid a.has{border-color:#f2b8ca}
.pref-grid a.has:hover,.pref-grid a:focus-visible{border-color:var(--pink);transform:translateY(-1px)}
.pref-grid a.zero{color:#6f6878;font-weight:600;background:#fdfcfd}
.badge{background:var(--pink);color:#fff;border-radius:999px;font-size:.78rem;font-weight:800;
padding:2px 10px;white-space:nowrap}
.badge.zero{background:var(--zero)}
.region{font-size:.95rem;color:var(--pink-deep);margin:1.35em 0 .5em;font-weight:800;letter-spacing:.06em}
.controls{position:sticky;top:0;background:rgba(255,248,250,.96);padding:12px 0 10px;z-index:5}
.controls .row{display:flex;flex-wrap:wrap;gap:7px}
button.filter{border:1.5px solid #ecc3cf;background:#fff;color:var(--navy);border-radius:999px;
padding:9px 16px;font-size:.95rem;font-weight:700;cursor:pointer;min-height:44px;transition:background .15s,color .15s}
button.filter:hover{border-color:var(--pink)}
button.filter[aria-pressed="true"]{background:var(--pink);color:#fff;border-color:var(--pink)}
input[type=search]{width:100%;padding:13px 14px;border:1.5px solid #ecc3cf;border-radius:14px;
font-size:16px;margin-top:9px;background:#fff;color:var(--ink)}
input[type=search]:focus{outline:3px solid #f8cfdb;border-color:var(--pink)}
.date-head{margin:1.5em 0 .6em;font-size:1.12rem;color:var(--navy);display:flex;align-items:center;gap:.55em}
.date-head::before{content:"";width:9px;height:9px;border-radius:50%;background:var(--pink);flex:none}
.date-head .rel{color:#fff;background:var(--pink);font-weight:800;font-size:.8rem;
border-radius:999px;padding:1px 10px}
.card{background:var(--card);border:1px solid var(--line);border-left:5px solid var(--pink);
border-radius:16px;padding:15px 17px;margin:0 0 10px;box-shadow:0 2px 10px rgba(176,30,82,.06)}
.card .top{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.time{font-size:1.38rem;font-weight:800;color:var(--navy);font-variant-numeric:tabular-nums;line-height:1.2}
.session{background:var(--pink-soft);color:var(--pink-deep);font-weight:800;border-radius:999px;
padding:2px 12px;font-size:.88rem}
.session.judgment{background:var(--pink-deep);color:#fff}
.case{font-weight:800;font-size:1.06rem;margin-top:5px;line-height:1.5}
.sub{color:var(--muted);font-size:.92rem}
.ticket{display:inline-block;background:var(--pink-deep);color:#fff;border-radius:10px;
padding:7px 12px;font-size:.93rem;margin-top:10px;font-weight:800;line-height:1.5}
.links{margin-top:10px;font-size:.95rem;display:flex;gap:8px 20px;flex-wrap:wrap}
.links a{font-weight:700;padding:4px 0}
.empty{background:#fff;border:1.5px dashed #e8b9c8;border-radius:16px;padding:20px 17px}
footer{max-width:880px;margin:0 auto;padding:6px 16px 44px;color:var(--muted);font-size:.88rem;
border-top:1px solid var(--line)}
footer .foot-nav{font-weight:700;font-size:.95rem}
.operator-box{background:#fff;border:1.5px solid #f2b8ca;border-left:5px solid var(--pink);
border-radius:16px;padding:16px 18px;margin:1em 0;box-shadow:0 2px 10px rgba(176,30,82,.06)}
.operator-box p{margin:.35em 0}
.operator-box .name{font-size:1.15rem;font-weight:800;color:var(--navy)}
.back-link{display:inline-block;margin-top:2em;font-weight:800;padding:10px 20px;border:1.5px solid #ecc3cf;
border-radius:999px;background:#fff;text-decoration:none}
.back-link:hover{border-color:var(--pink)}
.hidden{display:none!important}
.guide li{margin:.35em 0}
@media (max-width:520px){
 main{padding:16px 13px 44px}h1{font-size:1.42rem}
 .pref-grid{grid-template-columns:repeat(2,1fr)}
 .card{padding:14px 15px}.time{font-size:1.3rem}
}
@media (prefers-reduced-motion:reduce){*{transition:none!important}}
"""

JS = """
(function(){
  var buttons=document.querySelectorAll('button.filter');
  var search=document.querySelector('input[type=search]');
  var cards=[].slice.call(document.querySelectorAll('.card[data-date]'));
  if(!cards.length)return;
  var filter='all';
  function todayStr(offset){
    var d=new Date();d.setDate(d.getDate()+offset);
    return d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0');
  }
  function apply(){
    var q=(search&&search.value||'').trim();
    var t0=todayStr(0),t1=todayStr(1),t7=todayStr(7);
    cards.forEach(function(c){
      var ok=true;
      if(filter==='today')ok=c.dataset.date===t0;
      else if(filter==='tomorrow')ok=c.dataset.date===t1;
      else if(filter==='week')ok=c.dataset.date>=t0&&c.dataset.date<=t7;
      else if(filter==='judgment')ok=c.dataset.judgment==='1';
      else if(filter==='ticket')ok=c.dataset.ticket==='1';
      if(ok&&q)ok=(c.dataset.search||'').indexOf(q)!==-1;
      c.classList.toggle('hidden',!ok);
    });
    document.querySelectorAll('.date-group').forEach(function(g){
      var any=g.querySelector('.card:not(.hidden)');
      g.classList.toggle('hidden',!any);
    });
    var none=document.getElementById('no-results');
    if(none)none.classList.toggle('hidden',cards.some(function(c){return !c.classList.contains('hidden')}));
  }
  buttons.forEach(function(b){b.addEventListener('click',function(){
    filter=b.dataset.filter;
    buttons.forEach(function(x){x.setAttribute('aria-pressed',x===b?'true':'false')});
    apply();
  })});
  if(search)search.addEventListener('input',apply);
})();
"""


def esc(s):
    return html.escape(str(s), quote=True) if s is not None else ""


def date_label(date_str, today):
    d = datetime.strptime(date_str, "%Y-%m-%d")
    rel = ""
    delta = (d.date() - today).days
    if delta == 0:
        rel = "今日"
    elif delta == 1:
        rel = "明日"
    label = f"{d.month}月{d.day}日（{WEEKDAYS[d.weekday()]}）"
    if d.year != today.year:
        label = f"{d.year}年{label}"
    return label, rel


def calendar_link(h):
    if not h.get("startTime"):
        return None
    start = datetime.strptime(h["date"] + " " + h["startTime"], "%Y-%m-%d %H:%M")
    end = start + timedelta(hours=1)
    fmt = "%Y%m%dT%H%M%S"
    params = {
        "action": "TEMPLATE",
        "text": f"裁判傍聴 {h['courtName']} {h['caseName'] or ''}".strip(),
        "dates": f"{start.strftime(fmt)}/{end.strftime(fmt)}",
        "ctz": "Asia/Tokyo",
        "location": h["courtName"] + (f" {h['courtroom']}" if h.get("courtroom") else ""),
        "details": "期日は変更されることがあります。出発前に裁判所公式ページで確認してください。\n"
                   + (h.get("sourceUrl") or ""),
    }
    return "https://calendar.google.com/calendar/render?" + urllib.parse.urlencode(params)


def card_html(h, today, show_prefecture=False):
    label, rel = date_label(h["date"], today)
    session = h.get("sessionLabel") or ""
    is_judgment = "判決" in session
    ticket = ""
    if h.get("ticketType"):
        kind = "抽選" if h["ticketType"] == "lottery" else "先着順"
        parts = [f"傍聴券あり（{kind}）"]
        if h.get("gatherTime"):
            parts.append(f"集合 {h['gatherTime']}まで")
        if h.get("gatherPlace"):
            parts.append(esc(h["gatherPlace"]))
        ticket = f'<div class="ticket">{" ／ ".join(parts)}</div>'
    sub = []
    if show_prefecture:
        sub.append(esc(h["prefecture"]))
    sub.append(esc(h["courtName"]))
    if h.get("courtroom"):
        sub.append(esc(h["courtroom"]))
    if h.get("caseNumber"):
        sub.append(esc(h["caseNumber"]))
    links = []
    if h.get("sourceUrl"):
        links.append(f'<a href="{esc(h["sourceUrl"])}" rel="noopener">裁判所公式ページ</a>')
    if h.get("ticketSourceUrl"):
        links.append(f'<a href="{esc(h["ticketSourceUrl"])}" rel="noopener">傍聴券の案内</a>')
    cal = calendar_link(h)
    if cal:
        links.append(f'<a href="{esc(cal)}" rel="noopener">カレンダーに追加</a>')
    search_text = esc(" ".join(filter(None, [h.get("caseName"), h["courtName"],
                                             h.get("caseNumber"), h["prefecture"]])))
    return f"""<article class="card" data-date="{h['date']}" data-judgment="{1 if is_judgment else 0}"
 data-ticket="{1 if h.get('ticketType') else 0}" data-search="{search_text}">
<div class="top"><span class="time">{esc(h.get('startTime') or '時刻未定')}</span>
{f'<span class="session{" judgment" if is_judgment else ""}">{esc(session)}</span>' if session else ''}
<span class="sub">{label}{f' <span class="rel">{rel}</span>' if rel else ''}</span></div>
<div class="case">{esc(h.get('caseName') or '事件名未掲載')}</div>
<div class="sub">{' ／ '.join(sub)}</div>
{ticket}
{f'<div class="sub">{esc(h["note"])}</div>' if h.get('note') else ''}
<div class="links">{''.join(links)}</div>
</article>"""


def timetable_html(hearings, today, show_prefecture=False):
    groups = defaultdict(list)
    for h in hearings:
        groups[h["date"]].append(h)
    out = []
    for date in sorted(groups):
        label, rel = date_label(date, today)
        cards = "\n".join(card_html(h, today, show_prefecture) for h in groups[date])
        rel_html = f' <span class="rel">{rel}</span>' if rel else ''
        out.append(f'<section class="date-group"><h3 class="date-head">{label}'
                   f'{rel_html}</h3>{cards}</section>')
    out.append('<div id="no-results" class="empty hidden">条件に合う期日はありません。</div>')
    return "\n".join(out)


def controls_html():
    buttons = [("all", "すべて"), ("today", "今日"), ("tomorrow", "明日"),
               ("week", "今後7日間"), ("judgment", "判決のみ"), ("ticket", "傍聴券ありのみ")]
    btns = "".join(
        f'<button type="button" class="filter" data-filter="{k}" '
        f'aria-pressed="{"true" if k == "all" else "false"}">{label}</button>'
        for k, label in buttons)
    return (f'<div class="controls"><div class="row">{btns}</div>'
            '<input type="search" placeholder="罪名・裁判所名で検索" aria-label="検索"></div>')


def page_html(title, description, path, body, updated_label):
    canonical = BASE_URL + path
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="google-site-verification" content="PP8dHkQhZz4bI91T2FP7xo1FaNU_qWdIJHQIYro5bO4">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<link rel="canonical" href="{esc(canonical)}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{SITE_NAME}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:url" content="{esc(canonical)}">
<meta name="twitter:card" content="summary">
<link rel="stylesheet" href="/assets/style.css">
</head>
<body>
<header class="site"><a href="/">{SITE_NAME}</a>
<p>いつ・どこで・何の裁判があるかを、裁判所の公式情報から日付順にまとめています。</p></header>
<main>
{body}
</main>
<footer>
<p>出典: 裁判所ウェブサイト（裁判員裁判開廷期日情報・傍聴券交付情報・最高裁判所開廷期日情報）。
最終確認: {esc(updated_label)}。期日・法廷・集合時刻は変更や取消のことがあります。
出発前に必ず裁判所公式ページで確認してください。</p>
<p>通常の裁判の全予定はネットに公開されていません。当日の予定は裁判所の開廷表で確認してください。
被告人の実名は掲載していません。</p>
<p class="foot-nav"><a href="/terms/">利用規約・プライバシー・運営者情報</a></p>
</footer>
<script src="/assets/app.js" defer></script>
</body>
</html>
"""


GUIDE_HTML = """<h2>はじめての裁判傍聴</h2>
<ul class="guide">
<li>予約・申込み・身分証は不要で、無料です。公開法廷の裁判は原則誰でも傍聴できます。</li>
<li>裁判は平日のみ。午前10時ごろ、午後1時すぎに始まることが多いです。</li>
<li>傍聴券が必要な事件は、開廷時刻ではなく集合時刻までに指定場所へ行ってください（抽選・先着）。</li>
<li>法廷内ではスマホの電源を切り、撮影・録音は禁止。メモは取れます。満席だと入れません。</li>
<li>少年事件や離婚などの家事事件は非公開で傍聴できません。</li>
</ul>"""


TERMS_HTML = """<h1>利用規約・プライバシー・運営者情報</h1>

<h2>運営者情報</h2>
<div class="operator-box">
<p class="name">運営者: ヌマテラス</p>
<p>ご連絡は、noteの記事へのコメント、またはInstagram（@numaterasu）のDMからお願いします。<br>
<a href="https://note.com/humble_ruff6279" rel="noopener">note「ヌマテラス」</a> ／
<a href="https://www.instagram.com/numaterasu/" rel="noopener">Instagram @numaterasu</a></p>
<p>すべてのお問い合わせに返信できるとは限りません。</p>
</div>

<h2>このサイトについて</h2>
<p>当サイトは、裁判所が公式に事前公開している期日（裁判員裁判開廷期日情報・
傍聴券交付情報・最高裁判所開廷期日情報）を、都道府県ごとのタイムテーブルに
まとめた非公式サイトです。裁判所の公式サイトではありません。</p>
<p>通常の裁判の全予定はネットに公開されていないため、当サイトに載るのは
事前公開されている期日だけです。当日の予定は裁判所の開廷表で確認してください。</p>

<h2>出典</h2>
<p>掲載している期日情報の出典は、裁判所ウェブサイト（courts.go.jp）の各公式ページです。
各期日のカードから公式ページへリンクしています。</p>
<p>被告人の実名は掲載していません。事件名は罪名と事件番号までです。</p>

<h2>注意・免責</h2>
<ul class="guide">
<li>期日・開廷時刻・法廷・傍聴券の集合時刻や場所は、変更や取消しがあり得ます。
出かける前に必ず裁判所の公式ページで最新の情報を確認してください。</li>
<li>当サイトの情報は、公式ページを機械的に取得してまとめたものです。
取得や掲載の遅れ、誤りがある場合があります。</li>
<li>当サイトの情報を利用して生じた不利益について、運営者は責任を負えません。</li>
</ul>

<h2>プライバシー</h2>
<p>当サイトはアクセス解析ツールや広告を設置していません。
訪問者の個人情報を収集しておらず、氏名やメールアドレスなどの入力欄もありません。
Cookieも使用していません。</p>

<p><a class="back-link" href="/">トップへ戻る</a></p>"""


def main():
    if "YOUR" in BASE_URL or "example" in BASE_URL:
        print("警告: SITE_BASE_URL が仮のURLです", file=sys.stderr)
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    prefectures = json.loads(PREFECTURES_FILE.read_text(encoding="utf-8"))
    hearings = data["hearings"]
    today = datetime.now(JST).date()
    updated = data.get("updatedAt", "")
    try:
        updated_label = datetime.fromisoformat(updated).strftime("%Y年%m月%d日 %H:%M")
    except ValueError:
        updated_label = updated or "不明"

    by_pref = defaultdict(list)
    for h in hearings:
        by_pref[h["prefecture"]].append(h)

    if PUBLIC.exists():
        shutil.rmtree(PUBLIC)
    (PUBLIC / "assets").mkdir(parents=True)
    (PUBLIC / "assets" / "style.css").write_text(CSS, encoding="utf-8")
    (PUBLIC / "assets" / "app.js").write_text(JS, encoding="utf-8")

    counts = data.get("counts", {})
    # トップ
    upcoming = hearings[:20]
    regions = []
    seen_regions = []
    for pref in prefectures:
        if pref["region"] not in seen_regions:
            seen_regions.append(pref["region"])
    for region in seen_regions:
        links = []
        for pref in [p for p in prefectures if p["region"] == region]:
            n = len(by_pref.get(pref["name"], []))
            badge = f'<span class="badge">{n}件</span>' if n else '<span class="badge zero">0件</span>'
            links.append(f'<a class="{"has" if n else "zero"}" href="/pref/{pref["slug"]}/">'
                         f'<span>{esc(pref["name"])}</span>{badge}</a>')
        regions.append(f'<p class="region">{esc(region)}</p>'
                       f'<div class="pref-grid">{"".join(links)}</div>')
    body = f"""<h1>裁判傍聴タイムテーブル</h1>
<p class="lead">裁判所が公式に事前公開している期日（裁判員裁判・傍聴券が必要な注目事件・最高裁）を、
都道府県ごとに日付順でまとめました。現在 {counts.get('total', len(hearings))} 件、
{counts.get('prefecturesWithData', len(by_pref))} 都道府県分を掲載しています。</p>
<div class="notice">通常の裁判の全予定はネットに公開されていないため、このサイトに載るのは
事前公開されている期日だけです。当日の予定は裁判所の開廷表で確認してください。</div>
<h2>都道府県を選ぶ</h2>
{''.join(regions)}
<h2>直近の期日</h2>
{controls_html()}
{timetable_html(upcoming, today, show_prefecture=True)}
{GUIDE_HTML}"""
    (PUBLIC / "index.html").write_text(
        page_html(f"{SITE_NAME}｜いつ・どこで・何の裁判があるか",
                  "裁判所が公式に事前公開している裁判の期日を都道府県ごとに日付順でまとめた"
                  "タイムテーブル。裁判員裁判、傍聴券が必要な注目事件、最高裁の開廷予定と集合時刻が分かります。",
                  "/", body, updated_label), encoding="utf-8")

    # 都道府県ページ
    urls = ["/"]
    for pref in prefectures:
        rows = by_pref.get(pref["name"], [])
        court_links = "".join(
            f'<li>{esc(c["courtName"])}: <a href="{esc(c["sourceUrl"])}" rel="noopener">公式の開廷期日情報</a>'
            f' ／ <a href="{esc(c["guideUrl"])}" rel="noopener">見学・傍聴案内</a></li>'
            for c in pref["courts"])
        if rows:
            main_part = controls_html() + timetable_html(rows, today)
        else:
            main_part = """<div class="empty"><p><strong>公式に事前公開されている期日は現在ありません。</strong></p>
<p>通常の裁判は当日、裁判所のロビーや法廷入口の開廷表で確認できます。
平日の午前10時ごろ、または午後1時すぎに裁判所へ行くと選べる裁判が多いです。
心配なときは裁判所へ電話で「傍聴できる裁判がありますか」と聞いてみてください。</p></div>"""
        body = f"""<p class="meta"><a href="/">トップ</a> ＞ {esc(pref['name'])}</p>
<h1>{esc(pref['name'])}の裁判傍聴タイムテーブル</h1>
<p class="lead">{esc(pref['name'])}で傍聴できる、公式に事前公開されている裁判の期日です。
現在 {len(rows)} 件を掲載しています。</p>
{main_part}
<h2>{esc(pref['name'])}の裁判所（公式リンク）</h2>
<ul>{court_links}</ul>
{GUIDE_HTML}"""
        dest = PUBLIC / "pref" / pref["slug"]
        dest.mkdir(parents=True)
        (dest / "index.html").write_text(
            page_html(f"{pref['name']}の裁判傍聴タイムテーブル｜{SITE_NAME}",
                      f"{pref['name']}で傍聴できる裁判の期日を日付順にまとめたタイムテーブル。"
                      "開廷時刻、法廷、事件名、判決・公判回数、傍聴券の集合時刻が分かります。",
                      f"/pref/{pref['slug']}/", body, updated_label), encoding="utf-8")
        urls.append(f"/pref/{pref['slug']}/")

    # 運営者ページ（利用規約・プライバシー）
    terms_dest = PUBLIC / "terms"
    terms_dest.mkdir(parents=True)
    (terms_dest / "index.html").write_text(
        page_html(f"利用規約・プライバシー・運営者情報｜{SITE_NAME}",
                  "裁判傍聴タイムテーブルの運営者情報（運営者: ヌマテラス、連絡はnoteから）、"
                  "出典、注意・免責、プライバシーについて。",
                  "/terms/", TERMS_HTML, updated_label), encoding="utf-8")
    urls.append("/terms/")

    # 404 / sitemap / robots
    (PUBLIC / "404.html").write_text(
        page_html(f"ページが見つかりません｜{SITE_NAME}", "ページが見つかりませんでした。",
                  "/404.html",
                  '<h1>ページが見つかりません</h1><p><a href="/">トップへ戻る</a></p>',
                  updated_label), encoding="utf-8")
    lastmod = today.isoformat()
    sitemap = ['<?xml version="1.0" encoding="UTF-8"?>',
               '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for url in urls:
        sitemap.append(f"<url><loc>{esc(BASE_URL + url)}</loc><lastmod>{lastmod}</lastmod></url>")
    sitemap.append("</urlset>")
    (PUBLIC / "sitemap.xml").write_text("\n".join(sitemap) + "\n", encoding="utf-8")
    (PUBLIC / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {BASE_URL}/sitemap.xml\n", encoding="utf-8")

    print(f"生成完了: トップ1 + 都道府県{len(prefectures)} + 運営者1 + 404、"
          f"sitemap {len(urls)} URL、期日{len(hearings)}件")
    return 0


if __name__ == "__main__":
    sys.exit(main())
