"""把外部评论数据集（CSV / JSONL / JSON）转换成项目内部的 reviews.json。

内部格式只有 8 个字段：
    id / game / version / user / score / likes / date / text

外部数据集五花八门（Steam 是布尔推荐、豆瓣是 5 星、TapTap 是 1-10 分，
字段名、时间格式、有无版本号各不相同），这个脚本负责把它们对齐。

用法：
    python scripts/import_reviews.py --input steam.csv --game 归墟 --out data/reviews.json
    python scripts/import_reviews.py --input x.jsonl --split-date 2026-09-01
    python scripts/import_reviews.py --input y.csv --map text=review_text --map score=stars

没有 version 列时，用 --split-date 按日期切成 before / after 两个版本，
compare_versions 就能正常工作；只有一个版本时归因照跑，对比会提示无法比较。
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import math
import os
import csv
import json
import pathlib
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

# 字段别名：从左到右优先匹配，大小写不敏感
ALIASES: dict[str, tuple[str, ...]] = {
    "game": ("game", "app_name", "appname", "app", "title", "game_name", "游戏",
             "游戏名称", "游戏名", "所属游戏", "产品名称"),
    "text": ("text", "review_text", "review", "content", "body", "comment", "评论", "内容",
             "评论内容", "评价内容", "评论正文", "正文"),
    "score": ("score", "rating", "stars", "star", "recommend", "recommendation", "评分",
              "打分", "分数", "星级"),
    "likes": ("likes", "like", "helpful", "votes", "upvotes", "helpfulness", "点赞",
              "点赞数", "点赞量", "获赞", "有用数"),
    "date": ("date", "posted", "timestamp", "created_at", "created", "time", "时间", "日期",
             "发布时间", "评论时间", "评价时间", "创建时间"),
    "version": ("version", "app_version", "build", "版本", "版本号", "客户端版本"),
    "user": ("user", "author", "steamid", "user_id", "uid", "用户", "用户名", "昵称"),
    "id": ("id", "review_id", "reviewid", "评论id", "编号"),
}

# 所有别名本身也是别的列名时，不许被"包含匹配"抢走（如 text 不能吃掉「评论时间」）
_RESERVED = {alias for aliases in ALIASES.values() for alias in aliases}

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun",
     "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


def pick(row: dict, field: str, overrides: dict[str, str]) -> str:
    """按别名表在原始行里找该字段，支持 --map 手动指定列名。"""
    if field in overrides:
        key = overrides[field]
        value = row.get(key, "")
        return "" if value is None else str(value).strip()
    lower = {str(k).strip().lower(): v for k, v in row.items()}
    # 先精确匹配，再退到"列名里包含别名"（中文表头常带后缀：游戏名称 / 评论内容 / 发布时间）
    for exact in (True, False):
        for cand in ALIASES[field]:
            for key, value in lower.items():
                if exact:
                    hit = key == cand
                else:
                    hit = cand in key and key not in _RESERVED
                if hit and value is not None and str(value).strip():
                    return str(value).strip()
    return ""


def _parse_date(raw: str) -> str:
    """把各种时间写法统一成 YYYY-MM-DD，解析失败返回空串（该条会被丢弃）。"""
    s = (raw or "").strip()
    if not s:
        return ""
    # Excel 日期序列号（1900 起算；1970-01-01 对应 25569）
    if re.fullmatch(r"\d{5}(?:\.\d+)?", s) and 20000 <= float(s) <= 60000:
        import datetime as dt
        return (dt.date(1899, 12, 30) + dt.timedelta(days=int(float(s)))).isoformat()
    # Unix 时间戳（秒或毫秒）
    if re.fullmatch(r"\d{10}|\d{13}", s):
        import datetime as dt
        ts = int(s) / (1000 if len(s) == 13 else 1)
        return dt.datetime.utcfromtimestamp(ts).strftime("%Y-%m-%d")
    # 2026-09-15 / 2026/9/15 / 2026.09.15
    m = re.match(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    # Posted November 23, 2016. / 23 November 2016
    m = re.search(r"([A-Za-z]{3,9})\s+(\d{1,2}),?\s+(\d{4})", s)
    if m and m.group(1)[:3].lower() in MONTHS:
        return f"{int(m.group(3)):04d}-{MONTHS[m.group(1)[:3].lower()]:02d}-{int(m.group(2)):02d}"
    m = re.search(r"(\d{1,2})\s+([A-Za-z]{3,9})\s+(\d{4})", s)
    if m and m.group(2)[:3].lower() in MONTHS:
        return f"{int(m.group(3)):04d}-{MONTHS[m.group(2)[:3].lower()]:02d}-{int(m.group(1)):02d}"
    # 2026年9月15日
    m = re.match(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})", s)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return ""


def parse_date(raw: str) -> str:
    """仅返回真实有效的日期；未知日期保留为空，不捏造 1970-01-01。"""
    try:
        value = _parse_date(raw)
        return dt.date.fromisoformat(value).isoformat() if value else ""
    except (ValueError, OverflowError, OSError):
        return ""


def score_value(raw: str) -> float:
    aliases = {"true": 1.0, "false": 0.0, "推荐": 1.0, "不推荐": 0.0}
    value = aliases.get(raw.lower())
    return float(raw) if value is None else value


def detect_scale(values: list[float]) -> str:
    """判断原始评分是哪种分制：bool（0/1 推荐）/ 5 星 / 10 分。"""
    if not values:
        return "10"
    uniq = set(values)
    if uniq <= {0.0, 1.0}:
        return "bool"
    if max(values) <= 5:
        return "5"
    return "10"


def normalize_score(raw: float, scale: str) -> float:
    """统一到项目内部 1-10 分制（NEGATIVE_MAX=4.0，POSITIVE_MIN=7.0）。"""
    if not math.isfinite(raw):
        raise ValueError("评分必须是有限数值")
    ceiling = {"bool": 1, "5": 5, "10": 10}[scale]
    floor = 0 if scale == "bool" else 1
    if not floor <= raw <= ceiling or (scale == "bool" and raw not in (0, 1)):
        raise ValueError(f"评分不在 {scale} 分制范围内")
    if scale == "bool":
        return 8.0 if raw >= 1 else 3.0      # 推荐/不推荐 → 好/差评区间
    if scale == "5":
        return round(raw * 2, 1)              # 5 星 → 10 分
    return round(max(1.0, min(10.0, raw)), 1)


SHEET_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def _col_index(ref: str) -> int:
    """A1 / BC12 → 0 基数（A=0, BC=54）。"""
    letters = "".join(ch for ch in ref if ch.isalpha()).upper()
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return max(n - 1, 0)


def read_xlsx(path: pathlib.Path) -> list[dict]:
    """.xlsx 读取器：直接用 zipfile + XML 解，不依赖 openpyxl。

    Excel 文件本质是一个 zip，里面是若干 XML；只需要 sharedStrings.xml
    （共享字符串表）和第一张工作表就能还原成二维表。
    """
    with zipfile.ZipFile(path) as z:
        if sum(info.file_size for info in z.infolist()) > 100 * 1024 * 1024:
            raise ValueError("Excel 解压后超过 100MB，请拆分文件")
        names = set(z.namelist())
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall(f"{SHEET_NS}si"):
                shared.append("".join(t.text or "" for t in si.iter(f"{SHEET_NS}t")))
        sheet = "xl/worksheets/sheet1.xml"
        if sheet not in names:
            cands = sorted(n for n in names if n.startswith("xl/worksheets/sheet"))
            if not cands:
                raise ValueError(f"{path.name} 里没找到工作表")
            sheet = cands[0]
        root = ET.fromstring(z.read(sheet))

    grid: list[list[str]] = []
    for row in root.iter(f"{SHEET_NS}row"):
        cells: dict[int, str] = {}
        for c in row.findall(f"{SHEET_NS}c"):
            kind = c.get("t")
            if kind == "inlineStr":
                node = c.find(f"{SHEET_NS}is")
                val = "".join(t.text or "" for t in node.iter(f"{SHEET_NS}t")) if node is not None else ""
            else:
                v = c.find(f"{SHEET_NS}v")
                raw = (v.text or "") if v is not None else ""
                val = shared[int(raw)] if (kind == "s" and raw.isdigit()) else raw
            cells[_col_index(c.get("r") or "A1")] = (val or "").strip()
        if cells:
            width = max(cells) + 1
            grid.append([cells.get(i, "") for i in range(width)])

    if not grid:
        return []
    header = [h.strip() for h in grid[0]]
    out = []
    for r in grid[1:]:
        if not any(x.strip() for x in r):
            continue
        out.append({header[i]: (r[i] if i < len(r) else "") for i in range(len(header)) if header[i]})
    return out


def load_rows(path: pathlib.Path) -> list[dict]:
    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xlsm"):
        return read_xlsx(path)
    if suffix == ".xls":
        raise ValueError("不支持旧版 .xls：请另存为 .xlsx 或 CSV UTF-8")
    if suffix == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))
    text = path.read_text(encoding="utf-8")
    if suffix == ".jsonl":
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    data = json.loads(text)
    if isinstance(data, dict):                    # 有些数据集外面包了一层 {"data": [...]}
        for key in ("data", "reviews", "items", "records"):
            if isinstance(data.get(key), list):
                return data[key]
        return [data]
    return data


def convert(src: pathlib.Path, game_override: str = "", split_date: str = "",
            version_override: str = "", overrides: dict[str, str] | None = None,
            limit: int = 0, score_scale: str = "auto") -> tuple[list[dict], str, dict]:
    """把文件里的行转成内部 8 字段记录。返回 (记录, 分制, 丢弃统计)。"""
    overrides = overrides or {}
    rows = load_rows(src)
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("数据必须是评论对象列表")
    if score_scale not in ("auto", "bool", "5", "10"):
        raise ValueError("分制必须为 auto/bool/5/10")
    if split_date and parse_date(split_date) != split_date:
        raise ValueError("切分日期必须是有效的 YYYY-MM-DD")
    for field, column in overrides.items():
        if field not in ALIASES or not isinstance(column, str):
            raise ValueError(f"未知映射字段：{field}")
        if rows and not any(column in row for row in rows):
            raise ValueError(f"未找到映射列：{column}")
    if limit:
        rows = rows[:limit]

    raw_scores: list[float] = []
    for row in rows:
        try:
            value = score_value(pick(row, "score", overrides))
            if math.isfinite(value):
                raw_scores.append(value)
        except ValueError:
            pass
    scale = detect_scale(raw_scores) if score_scale == "auto" else score_scale

    out: list[dict] = []
    skipped = {"无正文": 0, "无游戏名": 0, "无日期": 0, "无评分": 0}
    for i, row in enumerate(rows, start=1):
        text = pick(row, "text", overrides)
        if len(text) < 2:
            skipped["无正文"] += 1
            continue
        game = pick(row, "game", overrides) or game_override
        if not game:
            skipped["无游戏名"] += 1
            continue
        date = parse_date(pick(row, "date", overrides))
        try:
            score = normalize_score(score_value(pick(row, "score", overrides)), scale)
        except ValueError:
            skipped["无评分"] += 1
            continue

        if split_date and not date:
            skipped["无日期"] += 1
            continue  # 无法判断属于更新前还是更新后
        version = pick(row, "version", overrides) or version_override
        if not version and split_date and date:
            version = "before" if date < split_date else "after"
        if not version:
            version = "all"                  # 单版本：归因可跑，版本对比会提示无法比较

        likes_raw = pick(row, "likes", overrides)
        try:
            likes = int(float(likes_raw)) if likes_raw else 0
        except (ValueError, OverflowError):
            likes = 0

        out.append({
            "id": pick(row, "id", overrides) or f"r{i:04d}",
            "game": game,
            "version": version,
            "user": pick(row, "user", overrides) or f"u{i:05d}",
            "score": score,
            "likes": max(0, likes),
            "date": date,
            "text": text,
        })
    return out, scale, skipped


def import_file(src, out_path="data/reviews.json", merge: bool = False,
                game_override: str = "", split_date: str = "",
                version_override: str = "", overrides: dict[str, str] | None = None,
                limit: int = 0, score_scale: str = "auto", dry_run: bool = False,
                expected_digest: str | None = None) -> dict:
    """文件 → reviews.json。CLI 和 HTTP 接口共用这一份逻辑，避免两套实现走偏。"""
    src = pathlib.Path(src)
    if not src.exists():
        return {"ok": False, "error": f"找不到文件：{src.name}"}

    records, scale, skipped = convert(src, game_override, split_date, version_override, overrides, limit, score_scale)
    dst = pathlib.Path(out_path)
    before = dst.read_bytes() if dst.exists() else b""
    digest = hashlib.sha256(before).hexdigest()
    if expected_digest is not None and expected_digest != digest:
        return {"ok": False, "error": "语料在预览后已改变，请重新预览。", "conflict": True}
    added = len(records)
    dropped = {k: v for k, v in skipped.items() if v}
    if not added:
        return {"ok": False, "written": 0, "scale": scale, "dropped": dropped,
                "error": "没有解析出有效记录，请检查正文、游戏名、评分以及切分所需的日期。"}
    kept_n = 0
    replaced = []
    sample = records[:3]
    warnings = []
    if score_scale == 'auto':
        warnings.append(f"自动推测为 {scale} 分制，低分样本可能产生歧义，请核对预览或手动指定分制。")
    if any(not r['date'] for r in records):
        warnings.append("部分评论日期未知，保留用于版本归因，但会排除在时间窗统计之外。")
    if any(r['version'] == 'all' for r in records):
        warnings.append("部分评论没有版本，已归入 all；如需更新前后对比，请设置切分日期或使用明确时间窗口。")
    if merge and dst.exists():
        kept = json.loads(before.decode('utf-8'))  # 原语料损坏时停止，不静默丢弃
        new_games = {r["game"] for r in records}
        replaced = sorted({r['game'] for r in kept} & new_games)
        kept = [r for r in kept if r.get("game") not in new_games]
        kept_n = len(kept)
        records = kept + records
    # 保留已有唯一 ID；为碰撞或缺失的 ID 分配新 ID，防止跨游戏引用错位。
    used = set()
    for i, r in enumerate(records, 1):
        rid = str(r.get('id') or f'r{i:04d}')
        while rid in used:
            rid += '_new'
        r['id'] = rid
        used.add(rid)
    if not dry_run:
        dst.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=dst.parent,
                                         suffix='.tmp', delete=False) as tmp:
            tmp_path = pathlib.Path(tmp.name)
            try:
                json.dump(records, tmp, ensure_ascii=False, indent=1, allow_nan=False)
                tmp.flush()
                os.fsync(tmp.fileno())
            except BaseException:
                tmp.close()
                tmp_path.unlink(missing_ok=True)
                raise
        try:
            os.replace(tmp_path, dst)
        finally:
            tmp_path.unlink(missing_ok=True)
    games = sorted({r["game"] for r in records})
    return {
        "ok": True,
        "scale": scale,
        "written": added,
        "total": len(records),
        "kept": kept_n,
        "games": {g: sorted({r["version"] for r in records if r["game"] == g}) for g in games},
        "dropped": dropped,
        "preview": dry_run,
        "dataset_digest": digest,
        "replaced_games": replaced,
        "sample": sample,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="外部评论数据集 → reviews.json")
    ap.add_argument("--input", required=True, help="输入文件：.xlsx / .csv / .jsonl / .json")
    ap.add_argument("--out", default="data/reviews.json", help="输出路径")
    ap.add_argument("--merge", action="store_true",
                    help="并入已有文件（同名游戏的旧数据会被替换），不写就整表覆盖")
    ap.add_argument("--game", default="", help="数据集缺游戏名时统一用这个（单游戏数据集）")
    ap.add_argument("--split-date", default="", help="无 version 列时按此日期切成 before/after")
    ap.add_argument("--version", default="", help="数据集缺版本号时统一用这个（单版本数据集）")
    ap.add_argument("--map", action="append", default=[], metavar="FIELD=COL",
                    help="手动指定列名，如 --map text=review_text")
    ap.add_argument("--limit", type=int, default=0, help="只取前 N 条")
    ap.add_argument("--score-scale", choices=['auto', 'bool', '5', '10'], default='auto', help="原始评分分制")
    ap.add_argument("--dry-run", action='store_true', help="仅预览，不写入语料")
    ap.add_argument("--json", action="store_true", help="输出机器可读的结果（供页面调用）")
    args = ap.parse_args()

    result = import_file(
        args.input, out_path=args.out, merge=args.merge,
        game_override=args.game, split_date=args.split_date,
        version_override=args.version,
        overrides=dict(m.split("=", 1) for m in args.map),
        limit=args.limit,
        score_scale=args.score_scale, dry_run=args.dry_run,
    )

    if args.json:
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("ok") else (1 if result.get("error", "").startswith("找不到") else 2)

    if not result.get("ok"):
        print(result.get("error", "导入失败"))
        return 1 if str(result.get("error", "")).startswith("找不到") else 2

    print(f"识别分制：{result['scale']}（已归一化到 1-10）")
    print(f"{'预览' if args.dry_run else '写入'} {result['written']} 条 → {args.out}（合并后共 {result['total']} 条）")
    for warning in result['warnings']:
        print(f"提示：{warning}")
    print(f"游戏：{'、'.join(result['games'])}")
    for g, vs in result["games"].items():
        print(f"  {g}：版本 {'、'.join(vs)}")
    if result["dropped"]:
        print(f"丢弃：{result['dropped']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
