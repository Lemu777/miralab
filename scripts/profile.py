#!/usr/bin/env python3
"""体检脚本：对 CSV/TSV 研究表做结构与质量画像。只读，永不修改源文件。

用法:
  python3 profile.py <data.csv> [--json OUT.json] [--include-examples]
  python3 profile.py <data.tsv>            # 按扩展名自动选分隔符，也可 --delim ;

输出 JSON（stdout 或 --json 落盘）:
  rows/cols、duplicate_rows、逐列画像：
  - inferred: int/float/bool/date/text/constant/id_like（≥80% 可解析即认）
  - missing: 计数 + 命中 token 分布（空串/./-/NA/N/A/nan/null/missing/unknown/未知/缺失）
  - numeric: min/max/mean/median/p25/p75 + iqr_outliers 计数
  - text: top_values 频次前5；id_like 判定（唯一数==行数且列名含 id/编号）
  - suspect_numeric_missing: 数值列命中 -999/-99/999 等哨兵值 → 只提示，不当缺失
哲学：profile 只画像不决策；一切清洗动作由 clean.py 的显式配置执行。
退出码: 0 ok / 2 用法或文件错误。仅标准库，无第三方依赖。
"""
import argparse
import csv
import json
import math
import statistics
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

TEXT_MISSING_TOKENS = {"", ".", "-", "na", "n/a", "nan", "none", "null", "missing", "unknown", "未知", "缺失"}
SENTINEL_VALUES = {-9999, -999, -99}  # 只列负哨兵；正 99/999 常为合法测量值


def detect_dialect(path):
    name = path.name.lower()
    if name.endswith(".tsv"):
        return "\t"
    for ext, d in ((".csv", ","), (".psv", "|")):
        if name.endswith(ext):
            return d
    return ","


def parse_bool(s):
    low = s.strip().lower()
    return {"true": True, "false": False, "是": True, "否": False, "yes": True, "no": False}.get(low)


def parse_date(s):
    t = s.strip()
    if len(t) < 8 or not any(ch.isdigit() for ch in t):
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M"):
        try:
            return datetime.strptime(t, fmt)
        except ValueError:
            continue
    return None


def try_float(s):
    try:
        x = float(s)
    except (ValueError, TypeError):
        return None
    return x if math.isfinite(x) else None  # inf/nan 拒绝，防毒化统计


def try_int(s):
    t = s.strip()
    if t and (t.lstrip("+-").isdigit()):
        try:
            return int(t)
        except ValueError:
            return None
    return None


def infer_column(name, values, n_rows):
    """values: 原始字符串列表（含缺失 token）。返回画像 dict。"""
    nonmissing = [v for v in values if v.strip().lower() not in TEXT_MISSING_TOKENS]
    miss_count = len(values) - len(nonmissing)
    miss_tokens = Counter(v.strip().lower() for v in values if v.strip().lower() in TEXT_MISSING_TOKENS)

    uniq = set(nonmissing)
    pic = {"name": name, "n_valid": len(nonmissing), "missing": {"count": miss_count, "tokens": dict(miss_tokens)}}

    if not nonmissing:
        pic["inferred"] = "constant"
        pic["constant_value"] = None
        return pic
    if len(uniq) == 1:
        pic["inferred"] = "constant"
        pic["constant_value"] = next(iter(uniq))
        return pic

    # 类型推断（≥80% 可解析即认，取首个达标者）
    ratio = lambda k: k / len(nonmissing)
    ints = [x for x in (try_int(v) for v in nonmissing) if x is not None]
    floats = [x for x in (try_float(v) for v in nonmissing) if x is not None]
    bools = [x for x in (parse_bool(v) for v in nonmissing) if x is not None]
    dates = [x for x in (parse_date(v) for v in nonmissing) if x is not None]
    if ratio(len(ints)) >= 0.8:
        pic["inferred"] = "int"
        nums = ints
    elif ratio(len(floats)) >= 0.8:
        pic["inferred"] = "float"
        nums = floats
    elif ratio(len(bools)) >= 0.8:
        pic["inferred"] = "bool"
        nums = None
    elif ratio(len(dates)) >= 0.8:
        pic["inferred"] = "date"
        nums = None
    else:
        pic["inferred"] = "text"
        nums = None

    if nums is not None:
        nums_sorted = sorted(nums)
        if len(nums) >= 4:
            q = statistics.quantiles(nums, n=4)
            p25, p75 = q[0], q[2]
            iqr = p75 - p25
            lo, hi = p25 - 1.5 * iqr, p75 + 1.5 * iqr
            n_out = sum(1 for x in nums if x < lo or x > hi)
            pic["numeric"] = {
                "min": nums_sorted[0],
                "max": nums_sorted[-1],
                "mean": round(statistics.fmean(nums), 6),
                "median": statistics.median(nums),
                "p25": p25,
                "p75": p75,
                "iqr_outliers": n_out,
            }
        else:
            # n<4 时 IQR 无意义（退化为极差），不报外点
            pic["numeric"] = {
                "min": nums_sorted[0],
                "max": nums_sorted[-1],
                "mean": round(statistics.fmean(nums), 6),
                "median": statistics.median(nums),
                "p25": None,
                "p75": None,
                "iqr_outliers": None,
                "note": "n<4，IQR 外点检测不适用",
            }
        sentinels = sorted({x for x in nums if x in SENTINEL_VALUES})
        if sentinels:
            pic["suspect_numeric_missing"] = {
                "values": sentinels,
                "count": sum(1 for x in nums if x in SENTINEL_VALUES),
                "note": "疑似哨兵缺失值，是否当缺失由清洗配置决定",
            }

    if pic["inferred"] in ("int", "float", "bool", "date") or True:
        cnt = Counter(nonmissing)
        pic["top_values"] = [{"value": v, "n": n} for v, n in cnt.most_common(5)]
    pic["unique"] = len(uniq)
    low_name = name.lower()
    if ("id" in low_name or "编号" in name or "序号" in name) and len(uniq) / len(nonmissing) >= 0.9:
        pic["id_like"] = True
    return pic


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("--json")
    ap.add_argument("--include-examples", action="store_true")
    ap.add_argument("--delim")
    args = ap.parse_args()
    path = Path(args.data)
    if not path.is_file():
        print(f"profile: not found: {path}", file=sys.stderr)
        return 2
    delim = args.delim or detect_dialect(path)
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f, delimiter=delim)
        try:
            header = next(reader)
        except StopIteration:
            print("profile: empty file", file=sys.stderr)
            return 2
        rows = [r for r in reader]
    # 行内列数对齐检查
    ragged = [i + 2 for i, r in enumerate(rows) if len(r) != len(header)]
    if ragged:
        print(f"profile: ragged rows (line numbers): {ragged[:20]}", file=sys.stderr)
        return 2

    columns = []
    for j, col_name in enumerate(header):
        vals = [r[j] for r in rows]
        pic = infer_column(col_name, vals, len(rows))
        if args.include_examples and pic.get("inferred") not in ("constant",):
            pic["examples"] = [v for v in vals if v.strip()][:3]
        columns.append(pic)

    seen = Counter(tuple(r) for r in rows)
    dup = sum(n - 1 for n in seen.values() if n > 1)
    report = {
        "file": path.name,
        "delimiter": repr(delim),
        "rows": len(rows),
        "cols": len(header),
        "duplicate_rows": dup,
        "columns": columns,
    }
    warns = []
    for c in columns:
        if c["missing"]["count"] > 0:
            warns.append(f"列 {c['name']}: 缺失 {c['missing']['count']}/{len(rows)}")
        if "suspect_numeric_missing" in c:
            warns.append(f"列 {c['name']}: 疑似哨兵值 {c['suspect_numeric_missing']['values']}")
        if c.get("id_like"):
            dup_n = c["n_valid"] - c["unique"]
            warns.append(
                f"列 {c['name']}: 疑似 ID 列（勿做统计变量）"
                + (f"，且有重复值（{dup_n} 行），可能存在合并事故" if dup_n > 0 else "")
            )
        if c["inferred"] == "text" and c["n_valid"] > 0:
            tv = [t["value"] for t in c.get("top_values", [])]
            if any("," in v for v in tv):
                try:
                    import re
                    sample = [v for v in (x.strip() for x in
                              [r[header.index(c["name"])] for r in rows]) if v]
                    numlike = sum(1 for v in sample
                                  if re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", v))
                    if sample and numlike / len(sample) >= 0.8:
                        warns.append(f"列 {c['name']}: 疑似千分位数字（{numlike}/{len(sample)}），去逗号后才可作数值")
                except ValueError:
                    pass
    if dup:
        warns.append(f"完全重复行 {dup} 行")
    report["warnings"] = warns

    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.json:
        Path(args.json).write_text(text, encoding="utf-8")
        print(f"profile: {len(rows)}x{len(header)} -> {args.json} ({len(warns)} warning(s))")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
