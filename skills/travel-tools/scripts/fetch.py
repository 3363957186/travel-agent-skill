#!/usr/bin/env python3
"""抓官方页面、记事实：事实的读取日期、指纹和原文片段由脚本写，不由模型写。

用法:
    # 读：只看页面正文，不入库（找线索、确认页面上写了什么）
    python3 scripts/fetch.py read <url>
    python3 scripts/fetch.py read <url> --grep "February|2 月"      # 只看含关键词的行

    # 记：一条事实 = 一个页面 + 一段页面上真的有的原文 + 你的一句结论
    python3 scripts/fetch.py fact <url> --object 泰国 --item 季节 --month 2 \\
        --claim "甲米 2 月平均降水 30mm 以下，旱季" --quote "February 25.3"
    （事实库默认是工作区共用的 trips/_facts/事实.jsonl；--facts 只在测试时用）

    # 景区/博物馆/运营方官网不在名单里：声明它是谁的官网（审计时人工过目）
    python3 scripts/fetch.py fact <url> --official "攀牙湾国家公园管理处" …

    python3 scripts/fetch.py list [--object 泰国]                  # 看共用库里的事实

    # 预算估算（不是事实）：攻略类来源（Lonely Planet 等，名单里类型 guide），记进估算库，ID 为 E-xxx
    python3 scripts/fetch.py ref <url> --object 泰国 --item 住宿 \
        --claim "曼谷青旅床位 10 美元以下" --quote "rates start from less than US$10"
    # 用户自己贴来的内容（例如小红书笔记，脚本抓不到）：没有 url，原文就是用户贴的那段
    python3 scripts/fetch.py ref --user "用户提供：小红书笔记" --object … --item … --claim … --quote "<用户原话>"

适用条件（v0.7 共用事实库）:
    事实跨行程共用，所以每条要写清适用于什么情况，查库时只用覆盖本趟的：
      季节 --month 2[,3]      直飞/航班 --season 2026冬春 [--hub HGH]
      节假日/人流 --year 2027  签证 --passport 中国普通护照（默认）
      开放/预约/门票 --month 2  出行提醒：不用写（7 天有效）
    同一页面、同一句原话、同样适用条件的事实已在库里且没过期 → 直接给出已有 ID，不重复入库。

规则:
    - 域名按 data/official-domains.tsv 判：allow 直接放行；block 一律拒绝（代理、存档、百科、社区、OTA）；
      名单外的默认拒绝，除非用 --official 声明（事实库里标 declared=true）。跳转后的最终域名也要再判一次。
    - --quote 必须在抓到的正文里找得到（忽略空白和大小写），找不到就不入库。
    - --claim 里有数字时，原文里也要有：至少一半的数字（且至少一个）出现在 --quote 里
      （英文月份名算对应的月份数字）。一句结论只写原文撑得住的数，别把几页的内容拼进一条。
    - fact 只收官方（allow / --official）；ref 另外收攻略类（guide），但 ref 只能用在预算块。
    - 抓不到（403 / 429 / 超时 / 只有 JS 壳）就是抓不到：不许换代理或存档站，换别的官方源或写"未核实"。
    - 每条事实一行 JSON：id、url、final_url、domain、declared、sha256、fetched_at、object、item、claim、quote。

退出码: 0 = 成功; 1 = 被拒绝或抓取失败; 2 = 用法错误。
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
UA = "travel-planner-skill/0.3 (official-source fact check)"
MAX_BYTES = 15 * 1024 * 1024


# ---------------------------------------------------------------- 域名规则

def rules() -> list[tuple[str, str, str]]:
    f = DATA_DIR / "official-domains.tsv"
    text = re.sub(r"<!--.*?-->", "", f.read_text(encoding="utf-8"), flags=re.S)
    out = []
    for ln in text.splitlines():
        parts = [x.strip() for x in ln.split("\t")]
        if len(parts) >= 2 and parts[0]:
            out.append((parts[0].lower(), parts[1].lower(), parts[2] if len(parts) > 2 else ""))
    return out


def judge(host: str) -> tuple[str, str]:
    """返回 (allow / block / unknown, 说明)。block 优先。"""
    host = host.lower().split(":")[0].rstrip(".")
    hit_allow = None
    for rule, kind, note in rules():
        if rule.startswith("."):
            ok = host.endswith(rule) or host == rule[1:]
        else:
            ok = host == rule or host.endswith("." + rule)
        if ok and kind == "block":
            return "block", note
        if ok and kind == "allow" and not hit_allow:
            hit_allow = note
        if ok and kind == "guide" and not hit_allow:
            hit_allow = "guide:" + note
    if hit_allow and hit_allow.startswith("guide:"):
        return "guide", hit_allow[6:]
    return ("allow", hit_allow) if hit_allow else ("unknown", "")


# ---------------------------------------------------------------- 抓取

def _ctx() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _curl(url: str, data: bytes | None, headers: dict) -> tuple[int, str, bytes, str]:
    """证书链不全时（Python 自带的根证书包缺中间证书）改用系统 curl：照常校验证书，不跳过校验。"""
    if not shutil.which("curl"):
        raise ConnectionError("证书校验失败，且本机没有 curl")
    with tempfile.NamedTemporaryFile() as body, tempfile.NamedTemporaryFile() as hdr:
        cmd = ["curl", "-sS", "-L", "--max-time", "60", "-o", body.name, "-D", hdr.name,
               "-w", "%{http_code} %{url_effective}"]
        for k, v in headers.items():
            cmd += ["-H", f"{k}: {v}"]
        if data is not None:
            cmd += ["--data-binary", "@-"]
        r = subprocess.run(cmd + [url], input=data, capture_output=True)
        if r.returncode != 0:
            raise ConnectionError(f"curl 失败：{r.stderr.decode('utf-8', 'replace').strip()[:120]}")
        code, final = r.stdout.decode().split(" ", 1)
        raw = Path(body.name).read_bytes()[:MAX_BYTES]
        ctype = next((ln.split(":", 1)[1].strip() for ln in Path(hdr.name).read_text("latin-1").splitlines()[::-1]
                      if ln.lower().startswith("content-type:")), "")
    if int(code) >= 400:
        raise urllib.error.HTTPError(url, int(code), "curl", None, None)
    return int(code), final, raw, ctype


def get(url: str, data: bytes | None = None, headers: dict | None = None) -> tuple[int, str, bytes, str]:
    """data 不为空就是 POST。headers 只放浏览器页面本来就会带的（Referer、X-Requested-With、Content-Type），
    不伪装 User-Agent，不带签名/令牌，不绕过访问控制。"""
    h = {"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8", **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=40, context=_ctx()) as r:
            body = r.read(MAX_BYTES + 1)
            return r.status, r.geturl(), body[:MAX_BYTES], r.headers.get("Content-Type", "")
    except urllib.error.URLError as e:
        if isinstance(getattr(e, "reason", None), ssl.SSLCertVerificationError) and "expired" not in str(e.reason):
            return _curl(url, data, h)
        raise


def to_text(raw: bytes, ctype: str) -> str:
    if "pdf" in ctype.lower() or raw[:5] == b"%PDF-":
        if not shutil.which("pdftotext"):
            raise RuntimeError("这是 PDF，本机没有 pdftotext，无法校验原文。换 HTML 页面，或写未核实。")
        with tempfile.NamedTemporaryFile(suffix=".pdf") as tf:
            tf.write(raw)
            tf.flush()
            return subprocess.run(["pdftotext", "-layout", tf.name, "-"], capture_output=True, text=True).stdout
    m = re.search(r"charset=([\w-]+)", ctype, re.I) or re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", raw[:4000], re.I)
    enc = (m.group(1).decode() if isinstance(m.group(1), bytes) else m.group(1)) if m else "utf-8"
    try:
        s = raw.decode(enc, "replace")
    except LookupError:
        s = raw.decode("utf-8", "replace")
    s = re.sub(r"(?is)<(script|style|noscript|template)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</(p|div|li|tr|h\d|td|th)>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t 　]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n", s)
    return s.strip()


def squash(s: str) -> str:
    return re.sub(r"\s+", "", s).lower()


def fetch(url: str, official: str | None, guide_ok: bool = False,
          data: bytes | None = None, headers: dict | None = None) -> dict:
    if not re.match(r"https?://", url):
        raise ValueError("url 要以 http:// 或 https:// 开头")
    host = urllib.parse.urlparse(url).hostname or ""
    verdict, note = judge(host)
    if verdict == "block":
        raise PermissionError(f"拒绝：{host} 在禁用名单（{note}）。抓不到原站就换别的官方源或写未核实，不许走代理/存档。")
    if verdict == "guide" and not guide_ok:
        raise PermissionError(f"拒绝：{host} 是攻略类来源（{note}），只能用 fetch.py ref 记预算估算，不能当事实。")
    if verdict == "unknown" and not official:
        raise PermissionError(f"拒绝：{host} 不在官方域名名单里。如果它确实是景区/博物馆/运营方官网，"
                              f"加 --official \"<机构名>\" 声明；否则换官方源。")
    try:
        status, final, raw, ctype = get(url, data, headers)
    except urllib.error.HTTPError as e:
        raise ConnectionError(f"抓不到（HTTP {e.code}）。{'站点拒绝脚本访问；' if e.code in (401, 403, 429) else ''}"
                              "不许换代理或存档站：换别的官方源，或在产出里写未核实。")
    except Exception as e:
        raise ConnectionError(f"抓不到（{type(e).__name__}: {e}）。换别的官方源，或写未核实。")
    fhost = urllib.parse.urlparse(final).hostname or ""
    fverdict, fnote = judge(fhost)
    if fverdict == "block":
        raise PermissionError(f"拒绝：跳转到了 {fhost}（{fnote}）")
    if fverdict == "guide" and not guide_ok:
        raise PermissionError(f"拒绝：跳转到了攻略类来源 {fhost}，只能用 fetch.py ref 记预算估算。")
    if fverdict == "unknown" and not official:
        raise PermissionError(f"拒绝：跳转到了名单外的 {fhost}。确认是官网就加 --official 声明。")
    text = to_text(raw, ctype)
    return {"url": url, "final_url": final, "domain": fhost, "status": status,
            "declared": fverdict == "unknown", "official": official or fnote or note,
            "sha256": hashlib.sha256(raw).hexdigest(), "text": text, "raw": raw,
            "fetched_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")}



# ---------------------------------------------------------------- 共用库（v0.7）

def ws_root(start: Path | None = None) -> Path:
    """工作区根目录：环境变量 TRAVEL_WS，或从当前目录往上找第一个含 trips/ 的目录。"""
    import os
    env = os.environ.get("TRAVEL_WS")
    if env:
        return Path(env).expanduser().resolve()
    d = (start or Path.cwd()).resolve()
    for p in [d, *d.parents]:
        if (p / "trips").is_dir():
            return p
    raise FileNotFoundError("找不到工作区（往上没有 trips/ 目录）：在工作区根目录运行，或设 TRAVEL_WS")


SHARED = {"facts": "事实.jsonl", "est": "估算.jsonl", "guides": "攻略.jsonl"}


def shared(kind: str, start: Path | None = None) -> Path:
    return ws_root(start) / "trips" / "_facts" / SHARED[kind]


# (类别, item 正则, 有效天数, 必填适用条件)
CATS = [
    ("出行提醒", r"出行提醒|安全|风险", 7, ()),
    ("签证", r"签证|入境|移民|免签|ETA|电子入境", 7, ("passport",)),
    ("季节", r"季节|气候|平年|降水|气温|雨季|旱季|台风|天气", 365, ("month",)),
    ("航班", r"航班|可达|直飞|时刻|航线", 180, ("season",)),
    ("人流", r"人流|节假日|假期|公假|放假", 400, ("year",)),
    ("开放", r"开放|闭园|开园|门票|票价|营业|预约|限流|关闭|船|渡轮|玩法", 30, ("month",)),
]
OTHER = ("其他", "", 30, ())
APPLY_KEYS = ("month", "year", "season", "hub", "passport")


def cat_of(rec: dict) -> tuple[str, str, int, tuple]:
    for c in CATS:
        if re.search(c[1], rec.get("item", "")):
            return c
    text = f"{rec.get('item', '')} {rec.get('claim', '')}"
    for c in CATS:
        if re.search(c[1], text):
            return c
    return OTHER


def parse_applies(o: dict) -> dict:
    a = {}
    if o.get("--month"):
        a["month"] = sorted({int(x) for x in re.split(r"[,，\s]+", o["--month"]) if x.strip()})
    if o.get("--year"):
        a["year"] = int(o["--year"])
    for k in ("season", "hub", "passport"):
        if o.get("--" + k):
            a[k] = o["--" + k].strip()
    return a


def age_days(rec: dict) -> int:
    try:
        return (datetime.now(timezone.utc).astimezone() - datetime.fromisoformat(rec["fetched_at"])).days
    except (KeyError, ValueError):
        return 10 ** 6


def read_lib(path: Path) -> list[dict]:
    out = []
    if path.is_file():
        for ln in path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(ln))
            except json.JSONDecodeError:
                pass
    return out


# ---------------------------------------------------------------- 命令

def opts(argv: list[str], names: tuple[str, ...]) -> tuple[dict, list[str]]:
    o, rest, i = {}, [], 0
    while i < len(argv):
        if argv[i] in names and i + 1 < len(argv):
            o[argv[i]] = argv[i + 1]
            i += 2
        else:
            rest.append(argv[i])
            i += 1
    return o, rest


MONTHS = {m: i + 1 for i, ms in enumerate(
    ["january jan", "february feb", "march mar", "april apr", "may", "june jun", "july jul",
     "august aug", "september sept sep", "october oct", "november nov", "december dec"]) for m in ms.split()}
NUM_RE = re.compile(r"\d+(?:[.,]\d+)*")


def numbers(s: str, months: bool = False) -> set[str]:
    out = set()
    for m in NUM_RE.findall(s):
        v = m.replace(",", "")
        out.add(v.rstrip("0").rstrip(".") if "." in v else str(int(v)))
    if months:
        for w in re.findall(r"[A-Za-z]+", s):
            if w.lower() in MONTHS:
                out.add(str(MONTHS[w.lower()]))
    return out


def number_gap(claim: str, quote: str) -> list[str]:
    """结论里的数字有一半以上不在原文里，就返回缺的那些；没问题返回空。"""
    want = numbers(claim)
    if not want:
        return []
    have = numbers(quote, months=True)
    miss = sorted(want - have)
    return miss if (len(want) - len(miss)) * 2 < len(want) or len(miss) == len(want) else []


def next_id(path: Path, prefix: str = "F") -> str:
    """加文件锁：几个子 agent 同时写同一个库时不会拿到同一个 ID。"""
    n = 0
    if path.is_file():
        for ln in path.read_text(encoding="utf-8").splitlines():
            m = re.search(rf'"id"\s*:\s*"{prefix}-(\d+)"', ln)
            if m:
                n = max(n, int(m.group(1)))
    return f"{prefix}-{n + 1:03d}"


def append_locked(path: Path, rec: dict, prefix: str) -> str:
    import fcntl
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(str(path) + ".lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        rec["id"] = next_id(path, prefix)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec["id"]


def cmd_read(argv: list[str]) -> int:
    o, rest = opts(argv, ("--official", "--grep", "--max"))
    if not rest:
        print("用法：fetch.py read <url> [--grep 关键词] [--official 机构]")
        return 2
    try:
        r = fetch(rest[0], o.get("--official"))
    except (PermissionError, ConnectionError, ValueError, RuntimeError) as e:
        print(f"❌ {e}")
        return 1
    print(f"# {r['final_url']}\n域名：{r['domain']}（{'声明官网：' + r['official'] if r['declared'] else r['official']}）"
          f"  读取：{r['fetched_at']}  正文 {len(r['text'])} 字\n")
    if len(r["text"]) < 200:
        print("⚠️ 正文很短，可能是 JS 渲染的空壳。抓不到就是抓不到：换别的官方页面，或写未核实。\n")
    if "--grep" in o:
        pat = re.compile(o["--grep"], re.I)
        lines = [ln for ln in r["text"].splitlines() if pat.search(ln)]
        print("\n".join(lines[:80]) or "（没有匹配的行）")
    else:
        lim = int(o.get("--max", "6000"))
        print(r["text"][:lim] + ("\n…（截断，用 --grep 找具体内容）" if len(r["text"]) > lim else ""))
    return 0


def cmd_fact(argv: list[str]) -> int:
    o, rest = opts(argv, ("--facts", "--object", "--item", "--claim", "--quote", "--official", *("--" + k for k in APPLY_KEYS)))
    need = ["--object", "--item", "--claim", "--quote"]
    miss = [k for k in need if k not in o]
    if not rest or miss:
        print(f"用法：fetch.py fact <url> {' '.join(k + ' …' for k in need)} [适用条件] [--official 机构]\n缺：{' '.join(miss) or 'url'}")
        return 2
    try:
        lib = Path(o["--facts"]) if o.get("--facts") else shared("facts")
    except FileNotFoundError as e:
        print(f"❌ {e}")
        return 2
    applies = parse_applies(o)
    if "passport" not in applies and cat_of({"item": o["--item"]})[0] == "签证":
        applies["passport"] = "中国普通护照"
    cname, _, _, req = cat_of({"item": o["--item"], "claim": o["--claim"]})
    lack = [k for k in req if k not in applies]
    if lack:
        flag = {"month": "--month 2", "year": "--year 2027", "season": "--season 2026冬春", "passport": "--passport 中国普通护照"}
        print(f"❌ {cname}类事实要写适用条件：{'、'.join(flag[k] for k in lack)}（这条事实适用于什么情况；共用库靠它判断别的行程能不能用）。没入库。")
        return 2
    quote = o["--quote"].strip()
    if len(squash(quote)) < 4:
        print("❌ --quote 太短：至少 4 个字符，要能在页面上定位到。")
        return 2
    for r in read_lib(lib):     # 同一页面、同一句原话、同样适用条件，没过期 → 用已有的
        if (r.get("url") == rest[0] and squash(r.get("quote", "")) == squash(quote)
                and r.get("applies", {}) == applies and age_days(r) <= cat_of(r)[2]):
            print(f"✅ {r['id']} 已在共用库里（{r['fetched_at'][:10]} 读取，没过期），直接用这个 ID\n"
                  f"   {r['object']}·{r['item']}：{r['claim']}")
            return 0
    try:
        r = fetch(rest[0], o.get("--official"))
    except (PermissionError, ConnectionError, ValueError, RuntimeError) as e:
        print(f"❌ {e}")
        return 1
    if squash(quote) not in squash(r["text"]):
        print(f"❌ 原文片段在页面正文里找不到：「{quote[:40]}」\n"
              "   先用 fetch.py read <url> --grep … 找到页面上的原话，再原样复制进 --quote。没入库。")
        return 1
    gap = number_gap(o["--claim"], quote)
    if gap:
        print(f"❌ 结论里的数字原文撑不住：{'、'.join(gap)} 不在 --quote 里。\n"
              "   要么把含这些数字的原话一起复制进 --quote，要么拆成几条事实、每条只写原文里有的数。没入库。")
        return 1
    rec = {"id": "", "object": o["--object"], "item": o["--item"], "claim": o["--claim"], "quote": quote,
           "applies": applies, "url": r["url"], "final_url": r["final_url"], "domain": r["domain"],
           "declared": r["declared"], "official": r["official"], "status": r["status"], "sha256": r["sha256"],
           "fetched_at": r["fetched_at"]}
    fid = append_locked(lib, rec, "F")
    tag = "（声明官网，审计时人工过目）" if r["declared"] else ""
    cond = "，".join(f"{k}={v}" for k, v in applies.items()) or "无"
    print(f"✅ {fid} 已入库{tag}\n   {o['--object']}·{o['--item']}：{o['--claim']}\n"
          f"   适用：{cond}｜{r['official']}｜{r['final_url']}｜{r['fetched_at'][:10]} 读取")
    return 0


def cmd_reuse(argv: list[str]) -> int:
    print("v0.7 起事实库是工作区共用的（trips/_facts/事实.jsonl），不需要 reuse：用 facts.py find 查本趟能用的 ID。")
    return 2


def cmd_ref(argv: list[str]) -> int:
    """预算估算：官方或攻略类来源，或用户自己贴的内容。记进估算库，ID 为 E-xxx，kind=estimate。"""
    o, rest = opts(argv, ("--est", "--object", "--item", "--claim", "--quote", "--official", "--user"))
    need = ["--object", "--item", "--claim", "--quote"]
    if "--est" not in o:
        try:
            o["--est"] = str(shared("est"))
        except FileNotFoundError as e:
            print(f"❌ {e}")
            return 2
    miss = [k for k in need if k not in o]
    if miss or not (rest or "--user" in o):
        print(f"用法：fetch.py ref <url> | --user \"用户提供：…\"  {' '.join(k + ' …' for k in need)}\n缺：{' '.join(miss) or 'url 或 --user'}")
        return 2
    quote = o["--quote"].strip()
    if len(squash(quote)) < 4:
        print("❌ --quote 太短：至少 4 个字符。")
        return 2
    now = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    if "--user" in o and not rest:
        rec = {"id": "", "kind": "estimate", "object": o["--object"], "item": o["--item"], "claim": o["--claim"],
               "quote": quote, "url": "user:", "final_url": "", "domain": "", "declared": False,
               "official": o["--user"], "status": 0, "sha256": hashlib.sha256(quote.encode()).hexdigest(),
               "fetched_at": now}
    else:
        try:
            r = fetch(rest[0], o.get("--official"), guide_ok=True)
        except (PermissionError, ConnectionError, ValueError, RuntimeError) as e:
            print(f"❌ {e}")
            return 1
        if squash(quote) not in squash(r["text"]):
            print(f"❌ 原文片段在页面正文里找不到：「{quote[:40]}」。没入库。")
            return 1
        gap = number_gap(o["--claim"], quote)
        if gap:
            print(f"❌ 估算里的数字原文撑不住：{'、'.join(gap)} 不在 --quote 里。没入库。")
            return 1
        rec = {"id": "", "kind": "estimate", "object": o["--object"], "item": o["--item"], "claim": o["--claim"],
               "quote": quote, "url": r["url"], "final_url": r["final_url"], "domain": r["domain"],
               "declared": r["declared"], "official": r["official"], "status": r["status"],
               "sha256": r["sha256"], "fetched_at": r["fetched_at"]}
    eid = append_locked(Path(o["--est"]), rec, "E")
    print(f"✅ {eid} 已入估算库（只能用在预算块）\n   {o['--object']}·{o['--item']}：{o['--claim']}\n"
          f"   {rec['official']}｜{rec['final_url'] or '用户提供'}｜{now[:10]}")
    return 0


def cmd_list(argv: list[str]) -> int:
    o, _ = opts(argv, ("--facts", "--est", "--object"))
    try:
        p = Path(o.get("--facts") or o.get("--est") or shared("facts"))
    except FileNotFoundError as e:
        print(f"❌ {e}")
        return 2
    if not p.is_file():
        print(f"（{p} 还是空的）")
        return 0
    for f in read_lib(p):
        if o.get("--object") and o["--object"] not in f.get("object", ""):
            continue
        cond = ",".join(f"{k}={v}" for k, v in f.get("applies", {}).items())
        print(f"{f['id']}  {f['object']}·{f['item']}  {f['claim']}  ｜{f['domain']}"
              f"{'（声明）' if f.get('declared') else ''}｜{f['fetched_at'][:10]}{'｜' + cond if cond else ''}")
    return 0


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return 2
    sub, argv = sys.argv[1], sys.argv[2:]
    if sub == "read":
        return cmd_read(argv)
    if sub == "fact":
        return cmd_fact(argv)
    if sub == "ref":
        return cmd_ref(argv)
    if sub == "reuse":
        return cmd_reuse(argv)
    if sub == "list":
        return cmd_list(argv)
    print(f"未知子命令：{sub}\n")
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
