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
import csv
import json
import pathlib
import re
import sys

# 字段别名：从左到右优先匹配，大小写不敏感
ALIASES: dict[str, tuple[str, ...]] = {
    "game": ("game", "app_name", "appname", "app", "title", "game_name", "游戏"),
    "text": ("text", "review_text", "review", "content", "body", "comment", "评论", "内容"),
    "score": ("score", "rating", "stars", "star", "recommend", "recommendation", "评分"),
    "likes": ("likes", "like", "helpful", "votes", "upvotes", "helpfulness", "点赞"),
    "date": ("date", "posted", "timestamp", "created_at", "created", "time", "时间", "日期"),
    "version": ("version", "app_version", "build", "版本"),
    "user": ("user", "author", "steamid", "user_id", "uid", "用户"),
    "id": ("id", "review_id", "reviewid"),
}

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun",
     "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


def pick(row: dict, field: str, overrides: dict[str, str]) -> str:
    """按别名表在原始行里找该字段，支持 --map 手动指定列名。"""
    if field in overrides:
        key = overrides[field]
        return str(row.get(key, "") or "").strip()
    lower = {str(k).strip().lower(): v for k, v in row.items()}
    for cand in ALIASES[field]:
        if cand in lower and str(lower[cand]).strip():
            return str(lower[cand]).strip()
    return ""


def parse_date(raw: str) -> str:
    """把各种时间写法统一成 YYYY-MM-DD，解析失败返回空串（该条会被丢弃）。"""
    s = (raw or "").strip()
    if not s:
        return ""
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
    if scale == "bool":
        return 8.0 if raw >= 1 else 3.0      # 推荐/不推荐 → 好/差评区间
    if scale == "5":
        return round(raw * 2, 1)              # 5 星 → 10 分
    return round(max(1.0, min(10.0, raw)), 1)


def load_rows(path: pathlib.Path) -> list[dict]:
    suffix = path.suffix.lower()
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


def main() -> int:
    ap = argparse.ArgumentParser(description="外部评论数据集 → reviews.json")
    ap.add_argument("--input", required=True, help="输入文件：.csv / .jsonl / .json")
    ap.add_argument("--out", default="data/reviews.json", help="输出路径")
    ap.add_argument("--game", default="", help="数据集缺游戏名时统一用这个（单游戏数据集）")
    ap.add_argument("--split-date", default="", help="无 version 列时按此日期切成 before/after")
    ap.add_argument("--version", default="", help="数据集缺版本号时统一用这个（单版本数据集）")
    ap.add_argument("--map", action="append", default=[], metavar="FIELD=COL",
                    help="手动指定列名，如 --map text=review_text")
    ap.add_argument("--limit", type=int, default=0, help="只取前 N 条")
    args = ap.parse_args()

    overrides = dict(m.split("=", 1) for m in args.map)
    src = pathlib.Path(args.input)
    if not src.exists():
        print(f"找不到文件：{src}")
        return 1

    rows = load_rows(src)
    if args.limit:
        rows = rows[: args.limit]

    # 第一遍：抽 score 判断分制
    raw_scores: list[float] = []
    for row in rows:
        s = pick(row, "score", overrides)
        try:
            raw_scores.append(float(s))
        except ValueError:
            pass
    scale = detect_scale(raw_scores)

    out: list[dict] = []
    skipped = {"无正文": 0, "无游戏名": 0, "无日期": 0, "无评分": 0}
    for i, row in enumerate(rows, start=1):
        text = pick(row, "text", overrides)
        if len(text) < 2:
            skipped["无正文"] += 1
            continue
        game = pick(row, "game", overrides) or args.game
        if not game:
            skipped["无游戏名"] += 1
            continue
        date = parse_date(pick(row, "date", overrides))
        score_raw = pick(row, "score", overrides)
        try:
            score = normalize_score(float(score_raw), scale)
        except ValueError:
            skipped["无评分"] += 1
            continue

        version = pick(row, "version", overrides) or args.version
        if not version and args.split_date and date:
            version = "before" if date < args.split_date else "after"
        if not version:
            version = "all"                  # 单版本：归因可跑，版本对比会提示无法比较

        if not date:
            date = "1970-01-01"              # 缺日期不丢弃，塞到最前面，避免版本排序错乱

        likes_raw = pick(row, "likes", overrides)
        try:
            likes = int(float(likes_raw)) if likes_raw else 0
        except ValueError:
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

    dst = pathlib.Path(args.out)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    games = sorted({r["game"] for r in out})
    print(f"识别分制：{scale}（已归一化到 1-10）")
    print(f"写入 {len(out)} 条 → {dst}")
    print(f"游戏：{'、'.join(games) if games else '（空）'}")
    for g in games:
        vs = sorted({r["version"] for r in out if r["game"] == g})
        print(f"  {g}：{len([r for r in out if r['game'] == g])} 条，版本 {'、'.join(vs)}")
    dropped = {k: v for k, v in skipped.items() if v}
    if dropped:
        print(f"丢弃：{dropped}")
    return 0 if out else 2


if __name__ == "__main__":
    sys.exit(main())
