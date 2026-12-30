#!/usr/bin/env python3
"""裁判所公式ページから傍聴可能な期日を取得し、data/hearings.json に正規化する。

AIは一切使わない決定的なスクリプト。Python標準ライブラリのみ。
取得対象は公式に事前公開されている3種類だけ:
  1. 裁判員裁判開廷期日情報（各地裁ページ、updater/prefectures.json）
  2. 最高裁判所開廷期日情報
  3. 傍聴券交付情報（全国一覧＋詳細ページ）

- 1日1回程度の低頻度取得を想定。リクエスト間に間隔を入れる。
- 取得・解析に失敗したソースは前回データを保持する。
- 全体が空になる場合は異常終了し、既存の公開データを壊さない。
- 被告人の実名は含めない（罪名・事件番号まで）。
"""
import argparse
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PREFECTURES_FILE = ROOT / "updater" / "prefectures.json"
DATA_FILE = ROOT / "data" / "hearings.json"
BOTYO_LIST_URL = "https://www.courts.go.jp/courthouse/kengaku/botyo_koufu/index.html?id=6"
USER_AGENT = "CourtTimetableBot/1.0 (+https://github.com/; daily court hearing timetable; contact via site)"
JST = timezone(timedelta(hours=9))
REQUEST_INTERVAL_SEC = 1.0
TIMEOUT_SEC = 30

# 高等裁判所など、prefectures.json に無い裁判所名 -> 都道府県
HIGH_COURT_PREFECTURE = {
    "札幌高等裁判所": "北海道", "仙台高等裁判所": "宮城県",
    "東京高等裁判所": "東京都", "名古屋高等裁判所": "愛知県",
    "大阪高等裁判所": "大阪府", "広島高等裁判所": "広島県",
    "高松高等裁判所": "香川県", "福岡高等裁判所": "福岡県",
    "知的財産高等裁判所": "東京都", "最高裁判所": "東京都",
}


def norm(s):
    """全角英数字・記号を半角化し、空白を整える。"""
    if s is None:
        return ""
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("　", " ")
    return re.sub(r"\s+", " ", s).strip()


def reiwa_to_date(text):
    m = re.search(r"令和\s*(\d+)\s*年\s*(\d+)\s*月\s*(\d+)\s*日", norm(text))
    if m:
        y, mo, d = int(m.group(1)) + 2018, int(m.group(2)), int(m.group(3))
        return f"{y:04d}-{mo:02d}-{d:02d}"
    m = re.search(r"(20\d\d)\s*年\s*(\d+)\s*月\s*(\d+)\s*日", norm(text))
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return None


def parse_time_minutes(text):
    """'10:00' '午前10時00分' '午後3時10分' '13時30分' 等を分に変換。"""
    t = norm(text)
    m = re.search(r"(午前|午後)?\s*(\d{1,2})\s*[:時]\s*(\d{1,2})?\s*分?", t)
    if not m:
        return None
    ampm, h, mi = m.group(1), int(m.group(2)), int(m.group(3) or 0)
    if ampm == "午後" and h < 12:
        h += 12
    if ampm == "午前" and h == 12:
        h = 0
    if h > 23 or mi > 59:
        return None
    return h * 60 + mi


def fmt_minutes(minutes):
    if minutes is None:
        return None
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


class PageParser(HTMLParser):
    """表（caption・行・セル）と、表の直前のテキストブロック、リンクを集める。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables = []          # {caption, rows:[[cell,...]], preceding:[text,...]}
        self.links = []           # {href, text, preceding_date}
        self._blocks = []         # 直近のテキストブロック
        self._table = None
        self._row = None
        self._cell = None
        self._caption = None
        self._block = None
        self._link = None
        self._skip = 0
        self._text_chunks = []    # 表の外のテキスト（事件名の手がかり）
        self._table_depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("script", "style", "noscript"):
            self._skip += 1
            return
        if self._skip:
            return
        if tag == "table":
            self._table_depth += 1
            self._table = {"caption": "", "rows": [], "preceding": list(self._blocks[-4:]),
                           "preceding_text": " ".join(self._text_chunks[-60:])}
        elif tag == "caption" and self._table is not None:
            self._caption = []
        elif tag == "tr" and self._table is not None:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag in ("p", "h1", "h2", "h3", "h4", "h5", "li", "dt", "dd"):
            if self._table is None:
                self._block = []
        elif tag == "a" and attrs.get("href"):
            self._link = {"href": attrs["href"], "text": [],
                          "preceding": list(self._blocks[-3:])}
        elif tag == "br":
            for buf in (self._cell, self._caption, self._block):
                if buf is not None:
                    buf.append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript"):
            self._skip = max(0, self._skip - 1)
            return
        if self._skip:
            return
        if tag == "caption" and self._caption is not None and self._table is not None:
            self._table["caption"] = norm(" ".join(self._caption))
            self._caption = None
        elif tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(norm(" ".join(self._cell)))
            self._cell = None
        elif tag == "tr" and self._row is not None and self._table is not None:
            if any(self._row):
                self._table["rows"].append(self._row)
            self._row = None
        elif tag == "table" and self._table is not None:
            self.tables.append(self._table)
            self._table = None
            self._table_depth = max(0, self._table_depth - 1)
        elif tag in ("p", "h1", "h2", "h3", "h4", "h5", "li", "dt", "dd"):
            if self._block is not None:
                text = norm(" ".join(self._block))
                if text:
                    self._blocks.append(text)
                self._block = None
        elif tag == "a" and self._link is not None:
            self._link["text"] = norm(" ".join(self._link["text"]))
            self.links.append(self._link)
            self._link = None

    def handle_data(self, data):
        if self._skip:
            return
        for buf in (self._cell, self._caption, self._block):
            if buf is not None:
                buf.append(data)
        if self._link is not None:
            self._link["text"].append(data)
        if self._table_depth == 0 and data.strip():
            self._text_chunks.append(norm(data))


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                                "Accept-Language": "ja"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as res:
        raw = res.read()
    for enc in ("utf-8", "cp932", "euc_jp"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


CASE_NUMBER_RE = re.compile(
    r"(令和\s*\d+\s*年\s*(?:合|刑)?\s*[（(][^）)]{1,6}[）)]\s*第\s*\d+\s*号\s*等?)")


def extract_case(text):
    """'事件名 殺人 (事件番号 令和7年合(わ)第55号)' 等から (事件名, 事件番号) を得る。"""
    t = norm(text)
    m = CASE_NUMBER_RE.search(t)
    number = norm(m.group(1)).replace(" ", "") if m else None
    name = t
    if m:
        name = t[:m.start()]
    name = re.sub(r"事件名", "", name)
    name = name.strip(" 　（()）:：")
    name = re.sub(r"[（(]?\s*事件番号\s*[:：]?\s*$", "", name)
    name = re.sub(r"^\s*【[^】]*】\s*", "", name)  # 【刑事1部】等の部名を落とす
    name = name.strip(" 　（()）:：")
    return (name or None), number


def extract_case_tail(text):
    """表の直前テキストの末尾から事件名・事件番号を取り出す（形式差を吸収）。"""
    t = norm(text)
    if not t:
        return None, None
    # 「事件名 …」があれば、最後の出現以降だけを見る（前の事件と混ざらないように）
    if "事件名" in t:
        segment = t[t.rfind("事件名"):]
        name, number = extract_case(segment)
        if name or number:
            return name, number
    # 事件番号→事件名 / 事件名→事件番号 の両形式。直前の注意書き以降だけを見る
    segment = re.split(r"。|こちら|ください", t)[-1].strip()
    num = r"(令和\s*\d+\s*年\s*(?:合|刑)?\s*[（(][^）)]{1,6}[）)]\s*第\s*\d+\s*号\s*等?)"
    ms = list(re.finditer(num, segment))
    if ms:
        m = ms[-1]  # 直前の事件は最後の事件番号のもの
        tail = segment[m.end():].strip(" 　（()）:：")
        if 2 <= len(tail) <= 80 and "期日" not in tail and "更新" not in tail:
            return tail, norm(m.group(1)).replace(" ", "")
        # 事件名は、ひとつ前の事件番号の後ろから今回の事件番号の手前まで
        head_start = ms[-2].end() if len(ms) > 1 else 0
        head = segment[head_start:m.start()].strip(" 　（()）:：")
        name, number = extract_case(head + " (" + m.group(1) + ")")
        if name and len(name) <= 80:
            return name, number
    return None, None


def column_map(header):
    """見出し行から列の役割を判定する。"""
    cols = {}
    for i, h in enumerate(header):
        h = norm(h)
        if "期日" in h:
            cols.setdefault("date", i)
        elif "開廷時刻" in h or h == "時刻":
            cols.setdefault("time", i)
        elif "公判回数" in h or "公開回数" in h or "回数" in h:
            cols.setdefault("session", i)
        elif "開廷場所" in h or "法廷" in h:
            cols.setdefault("courtroom", i)
        elif "備考" in h:
            cols.setdefault("note", i)
        elif "事件番号" in h:
            cols.setdefault("number", i)
        elif "事件名" in h:
            cols.setdefault("name", i)
        elif "弁論" in h or "判決" in h:
            cols.setdefault("session", i)
    return cols


def parse_saibanin(html_text, court, prefecture, today):
    parser = PageParser()
    parser.feed(html_text)
    hearings = []
    for table in parser.tables:
        rows = table["rows"]
        if not rows:
            continue
        header_idx, cols = None, {}
        for i, row in enumerate(rows[:3]):
            c = column_map(row)
            if "date" in c and "time" in c:
                header_idx, cols = i, c
                break
        if header_idx is None:
            continue
        # 事件名・事件番号: caption → ヘッダ前の行 → 直前テキストの順に探す
        name, number = extract_case(table["caption"])
        if not name or not number:
            for row in rows[:header_idx]:
                n2, num2 = extract_case(" ".join(row))
                if n2 or num2:
                    name, number = name or n2, number or num2
        if not name or not number:
            n2, num2 = extract_case_tail(table.get("preceding_text", ""))
            name, number = name or n2, number or num2
        if not name:
            continue
        for row in rows[header_idx + 1:]:
            def cell(key):
                i = cols.get(key)
                return row[i] if i is not None and i < len(row) else ""
            date = reiwa_to_date(cell("date"))
            if not date or date < today:
                continue
            note = cell("note") or None
            if note and ("取消" in note or "取り消し" in note):
                continue
            hearings.append({
                "date": date,
                "startTime": fmt_minutes(parse_time_minutes(cell("time"))),
                "prefecture": prefecture,
                "courtName": court["courtName"],
                "courtroom": cell("courtroom") or None,
                "caseName": name,
                "caseNumber": number,
                "sessionLabel": cell("session") or None,
                "note": note if note and note not in ("-", "―") else None,
                "ticketType": None,
                "gatherTime": None,
                "gatherPlace": None,
                "sourceType": "saibanin",
                "sourceUrl": court["sourceUrl"],
            })
    return hearings


def parse_saikosai(html_text, court, prefecture, today):
    parser = PageParser()
    parser.feed(html_text)
    hearings = []
    for table in parser.tables:
        rows = table["rows"]
        if not rows:
            continue
        cols = column_map(rows[0])
        if "date" not in cols or "name" not in cols:
            continue
        current_date, current_time, current_ticket, current_session = None, None, None, None
        for row in rows[1:]:
            # rowspan の行は先頭セル（期日）が無い
            has_date = bool(row) and reiwa_to_date(row[0])
            if has_date:
                current_date = reiwa_to_date(row[0])
                current_time = fmt_minutes(parse_time_minutes(row[0].split("日", 1)[-1]))
                cells = row
                ticket_cell = row[cols["note"]] if "note" in cols and cols["note"] < len(row) else ""
                current_ticket = ("lottery" if "抽選" in ticket_cell else
                                  "firstcome" if "先着" in ticket_cell else None)
                current_session = row[cols["session"]] if "session" in cols and cols["session"] < len(row) else None
            else:
                cells = [None] + row  # 期日セル分をずらす
            def cell(key):
                i = cols.get(key)
                return cells[i] if i is not None and i < len(cells) and cells[i] else ""
            if not current_date or current_date < today:
                continue
            name = re.sub(r"事案の概要.*$", "", cell("name")).strip()
            name = re.sub(r"\(PDF:[^)]*\)", "", name).strip()
            number = re.sub(r"\(PDF:[^)]*\)", "", cell("number")).replace(" ", "").strip() or None
            if not name:
                continue
            courtroom = cell("courtroom").split(" ")[0] if cell("courtroom") else None
            hearings.append({
                "date": current_date,
                "startTime": current_time,
                "prefecture": prefecture,
                "courtName": court["courtName"],
                "courtroom": courtroom,
                "caseName": name,
                "caseNumber": number,
                "sessionLabel": cell("session") or current_session,
                "note": None,
                "ticketType": current_ticket,
                "gatherTime": None,
                "gatherPlace": None,
                "sourceType": "saikosai",
                "sourceUrl": court["sourceUrl"],
            })
    return hearings


def parse_botyo_detail(html_text, url, slug_to_prefecture, court_to_prefecture):
    """傍聴券交付情報の詳細ページ。ラベルと値の並びから読む。"""
    parser = PageParser()
    parser.feed(html_text)
    blocks = parser._blocks
    # ラベル直後のブロックを値として拾う（重複掲載があるので最初の組を使う）
    values = {}
    for i, b in enumerate(blocks[:-1]):
        if b in ("裁判所名", "日時・場所", "事件名", "備考") and b not in values:
            values[b] = blocks[i + 1]
    if "事件名" not in values or "日時・場所" not in values:
        return None
    court_raw = values.get("裁判所名", "")
    court_name = court_raw.split(" ")[0] if court_raw else ""
    when = values["日時・場所"]
    date = reiwa_to_date(when)
    if not date:
        return None
    # 集合時刻: 日付の後ろの最初の時刻。場所: 時刻（範囲なら終了時刻）の後ろ
    rest = re.sub(r"^.*?\d+\s*日", "", norm(when), count=1)
    gather = parse_time_minutes(rest)
    place = re.sub(r"^(午前|午後)?\s*\d+\s*時\s*\d+\s*分\s*(～|~|から)?\s*"
                   r"((午前|午後)?\s*\d+\s*時\s*\d+\s*分)?", "", rest).strip() or None
    name, number = extract_case(values["事件名"])
    note = values.get("備考") or None
    start = None
    if note:
        m = re.search(r"開廷時刻\s*[：は]?\s*((?:午前|午後)?\s*\d+\s*時\s*\d+\s*分)", note)
        if m:
            start = parse_time_minutes(m.group(1))
    slug = urllib.parse.urlparse(url).path.strip("/").split("/")[0]
    prefecture = (court_to_prefecture.get(court_name)
                  or HIGH_COURT_PREFECTURE.get(court_name)
                  or slug_to_prefecture.get(slug))
    return {
        "date": date,
        "startTime": fmt_minutes(start if start is not None else gather),
        "prefecture": prefecture,
        "courtName": court_name,
        "courtroom": None,
        "caseName": name,
        "caseNumber": number,
        "sessionLabel": None,
        "note": note,
        "ticketType": "lottery" if note and "抽選" in note else "firstcome",
        "gatherTime": fmt_minutes(gather),
        "gatherPlace": place,
        "sourceType": "botyo",
        "sourceUrl": url,
    }


def load_previous():
    if DATA_FILE.exists():
        try:
            return json.loads(DATA_FILE.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return None
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true",
                    help="件数が大幅に減っても書き込む")
    args = ap.parse_args()

    prefectures = json.loads(PREFECTURES_FILE.read_text(encoding="utf-8"))
    today = datetime.now(JST).strftime("%Y-%m-%d")
    previous = load_previous() or {}
    prev_by_source = previous.get("bySource", {})

    slug_to_prefecture = {}
    court_to_prefecture = {}
    for pref in prefectures:
        for court in pref["courts"]:
            court_to_prefecture[court["courtName"]] = pref["name"]
            slug = urllib.parse.urlparse(court["sourceUrl"]).path.strip("/").split("/")[0]
            slug_to_prefecture.setdefault(slug, pref["name"])

    by_source = {}
    failures = []
    fetched = 0

    # 1-2. 裁判員裁判＋最高裁（61ページ）
    for pref in prefectures:
        for court in pref["courts"]:
            source_id = court["sourceUrl"]
            try:
                html_text = fetch(source_id)
                if court.get("type") == "saikosai":
                    rows = parse_saikosai(html_text, court, pref["name"], today)
                else:
                    rows = parse_saibanin(html_text, court, pref["name"], today)
                by_source[source_id] = rows
                fetched += 1
                print(f"OK  {court['courtName']}: {len(rows)}件")
            except Exception as e:  # 取得・解析失敗は前回保持
                failures.append({"source": source_id, "error": str(e)})
                by_source[source_id] = prev_by_source.get(source_id, [])
                print(f"NG  {court['courtName']}: {e}（前回{len(by_source[source_id])}件を保持）",
                      file=sys.stderr)
            time.sleep(REQUEST_INTERVAL_SEC)

    # 3. 傍聴券交付情報（全国一覧＋詳細）
    botyo_id = BOTYO_LIST_URL
    try:
        list_html = fetch(botyo_id)
        parser = PageParser()
        parser.feed(list_html)
        detail_urls = []
        for link in parser.links:
            href = link["href"]
            if "boutyokenkoufu/" in href and re.search(r"/\d+/index\.html$", href):
                detail_urls.append(urllib.parse.urljoin(botyo_id, href))
        detail_urls = sorted(set(detail_urls))
        rows = []
        for url in detail_urls:
            time.sleep(REQUEST_INTERVAL_SEC)
            try:
                row = parse_botyo_detail(fetch(url), url,
                                         slug_to_prefecture, court_to_prefecture)
                if row and row["date"] >= today and row["prefecture"]:
                    rows.append(row)
            except Exception as e:
                failures.append({"source": url, "error": str(e)})
                print(f"NG  傍聴券詳細 {url}: {e}", file=sys.stderr)
        by_source[botyo_id] = rows
        fetched += 1
        print(f"OK  傍聴券交付情報: 詳細{len(detail_urls)}件中 {len(rows)}件")
    except Exception as e:
        failures.append({"source": botyo_id, "error": str(e)})
        by_source[botyo_id] = prev_by_source.get(botyo_id, [])
        print(f"NG  傍聴券交付情報: {e}（前回保持）", file=sys.stderr)

    # 統合: 傍聴券情報は同じ期日（日付・裁判所・事件番号 or 事件名）に付け替える
    hearings = []
    for source_id, rows in by_source.items():
        if source_id != botyo_id:
            hearings.extend(rows)
    botyo_only = 0
    for b in by_source.get(botyo_id, []):
        match = None
        for h in hearings:
            if h["date"] != b["date"]:
                continue
            same_number = b["caseNumber"] and h["caseNumber"] and \
                norm(b["caseNumber"]) == norm(h["caseNumber"])
            same_case = (h["courtName"] == b["courtName"]
                         and norm(h["caseName"] or "") == norm(b["caseName"] or ""))
            if same_number or same_case:
                match = h
                break
        if match:
            match["ticketType"] = b["ticketType"]
            match["gatherTime"] = b["gatherTime"]
            match["gatherPlace"] = b["gatherPlace"]
            match["ticketSourceUrl"] = b["sourceUrl"]
            if b["note"]:
                match["note"] = b["note"]
        else:
            hearings.append(b)
            botyo_only += 1

    # 重複除去と並び替え
    seen, unique = set(), []
    for h in sorted(hearings, key=lambda x: (x["date"], x["startTime"] or "99:99",
                                             x["prefecture"] or "", x["courtName"])):
        key = (h["date"], h["startTime"], h["courtName"], h["caseNumber"],
               h["caseName"], h["sessionLabel"])
        if key not in seen:
            seen.add(key)
            unique.append(h)
    hearings = unique

    prev_total = len(previous.get("hearings", []))
    if not hearings:
        print("ERROR: 期日が0件のため書き込みを中止しました（既存データを保持）",
              file=sys.stderr)
        return 1
    if prev_total and len(hearings) < prev_total * 0.5 and not args.force:
        print(f"ERROR: 件数が前回{prev_total}件から{len(hearings)}件へ半減したため"
              "中止しました。公式ページの形式変更の可能性があります。"
              "問題なければ --force で書き込めます。", file=sys.stderr)
        return 1

    counts = {
        "total": len(hearings),
        "saibanin": sum(1 for h in hearings if h["sourceType"] == "saibanin"),
        "saikosai": sum(1 for h in hearings if h["sourceType"] == "saikosai"),
        "botyoOnly": botyo_only,
        "ticket": sum(1 for h in hearings if h["ticketType"]),
        "prefecturesWithData": len({h["prefecture"] for h in hearings}),
    }
    output = {
        "updatedAt": datetime.now(JST).isoformat(timespec="seconds"),
        "todayJst": today,
        "counts": counts,
        "sourcesFetched": fetched,
        "sourcesFailed": failures,
        "hearings": hearings,
        "bySource": by_source,
    }
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = DATA_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(output, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(DATA_FILE)
    print(f"完了: 合計{counts['total']}件（裁判員{counts['saibanin']}・"
          f"最高裁{counts['saikosai']}・傍聴券のみ{counts['botyoOnly']}・"
          f"傍聴券あり{counts['ticket']}）{counts['prefecturesWithData']}都道府県、"
          f"失敗{len(failures)}ソース")
    return 0


if __name__ == "__main__":
    sys.exit(main())
