#!/usr/bin/env python3
"""清洗执行器：按显式配置对研究表做可追溯清洗。源文件只读，输出派生副本+清洗台账。

用法:
  python3 clean.py <data.csv> <plan.json> <out.csv> <log.json> [--delim ,]

plan.json 格式（steps 按序执行）:
{"steps": [
  {"op": "select",  "cols": ["a", "b"]},                       # 保留列（重排按此序）
  {"op": "rename",  "from": "旧名", "to": "新名"},
  {"op": "coerce",  "col": "age", "to": "int|float|text",
                     "on_fail": "flag|drop|keep"},              # 解析失败的处置
  {"op": "missing", "col": "bp", "tokens": [""], 
                     "action": "drop_rows|fill:<value>|flag"},  # fill 值按原文写入，不做类型转换
  {"op": "outlier", "col": "bp", "rule": "iqr|zscore|values",
                     "k": 1.5, "z": 3.0, "values": [..], "action": "drop|flag|clip"},
  {"op": "dedup",   "keys": ["id"] | null, "keep": "first"}    # null=整行重复
]}

台账 log.json：每步 {op, params, rows_in, rows_out, n_affected, note}。
flag 动作新增 `<col>__flag` 布尔列（True=命中）。iqr/zscore 阈值由本列数据计算。
退出码: 0 ok / 2 用法、配置或数据错误。仅标准库。永远不写源文件。
"""
import argparse
import csv
import json
import statistics
import sys
from pathlib import Path

TEXT_MISSING_TOKENS = {"", ".", "-", "na", "n/a", "nan", "none", "null", "missing", "unknown", "未知", "缺失"}


def err(msg):
    print(f"clean: {msg}", file=sys.stderr)
    return 2


def load_table(path, delim):
    path = Path(path)
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f, delimiter=delim))
    if not rows:
        return None, None
    return rows[0], rows[1:]


def save_table(path, header, rows, delim):
    path = Path(path)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=delim)
        w.writerow(header)
        w.writerows(rows)


def parse_value(s, col_type):
    if col_type == "int":
        return int(s)
    if col_type == "float":
        return float(s)
    return s


def coerce_rows(rows, j, to):
    """返回 (解析成功的 float/int 列表, 失败行索引列表)；text 则 (None, [])。"""
    if to == "text":
        return None, []
    ok, bad = [], []
    for i, r in enumerate(rows):
        s = r[j].strip().lower()
        if s in TEXT_MISSING_TOKENS:
            continue
        try:
            ok.append(parse_value(r[j].strip(), to))
        except ValueError:
            bad.append(i)
    return ok, bad


def op_outlier_find(rows, j, rule, k, z, explicit):
    vals = []
    unparseable = []
    for i, r in enumerate(rows):
        try:
            vals.append((i, float(r[j])))
        except ValueError:
            unparseable.append(i)
    hits = set()  # 不可解析/缺失 ≠ 外点，不并入命中
    if rule == "iqr":
        if len(vals) < 4:
            return hits, "iqr 需 ≥4 个数值", True
        xs = [v for _, v in vals]
        q = statistics.quantiles(xs, n=4)
        lo, hi = q[0] - k * (q[2] - q[0]), q[2] + k * (q[2] - q[0])
        hits |= {i for i, v in vals if v < lo or v > hi}
    elif rule == "zscore":
        if len(vals) < 2:
            return hits, "zscore 需 ≥2 个数值", True
        mu, sd = statistics.fmean(v for _, v in vals), statistics.pstdev([v for _, v in vals])
        if sd == 0:
            return hits, "列方差为 0，无法 zscore", True
        hits |= {i for i, v in vals if abs((v - mu) / sd) > z}
    elif rule == "values":
        sset = {float(x) for x in explicit}
        hits |= {i for i, v in vals if v in sset}
    else:
        return hits, f"未知 rule: {rule}", True
    note = f"不可解析 {len(unparseable)} 行未计入" if unparseable else ""
    return hits, note, False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("plan")
    ap.add_argument("out")
    ap.add_argument("log")
    ap.add_argument("--delim", default=",")
    args = ap.parse_args()
    for p, label in ((args.data, "data"), (args.plan, "plan")):
        if not Path(p).is_file():
            return err(f"not found {label}: {p}")
    try:
        plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return err(f"bad plan json: {e}")
    steps = plan.get("steps")
    if not isinstance(steps, list) or not steps:
        return err("plan.steps must be a non-empty list")
    if Path(args.out).resolve() == Path(args.data).resolve():
        return err("out 路径不得等于源文件（清洗只产生派生副本）")

    header, rows = load_table(args.data, args.delim)
    if header is None:
        return err("empty data file")
    ragged = [i for i, r in enumerate(rows) if len(r) != len(header)]
    if ragged:
        return err(f"ragged rows（列数不齐，先修源或用 profile 定位）: 行号 {ragged[:20]}")
    pre_flags = {h for h in header if h.endswith("__flag")}
    idx = {name: j for j, name in enumerate(header)}
    log = []

    def add_step(op, params, rows_in, rows_out, n_affected, note=""):
        log.append({"op": op, "params": params, "rows_in": rows_in,
                    "rows_out": rows_out, "n_affected": n_affected, "note": note})

    for si, step in enumerate(steps):
        op = step.get("op")
        rows_in = len(rows)
        if op == "select":
            cols = step.get("cols")
            if not cols or any(c not in idx for c in cols):
                return err(f"step {si} select: cols 必须为现有列的非空子集")
            keep = [idx[c] for c in cols]
            header[:] = [header[j] for j in keep]
            rows = [[r[j] for j in keep] for r in rows]
            idx = {name: j for j, name in enumerate(header)}
            add_step("select", cols, rows_in, len(rows), len(cols), "列保留并重排")
        elif op == "rename":
            f, t = step.get("from"), step.get("to")
            if f not in idx or not t or t in idx:
                return err(f"step {si} rename: {f!r}→{t!r} 非法（from 须存在，to 须不存在）")
            header[idx[f]] = t
            idx[t] = idx.pop(f)
            add_step("rename", {"from": f, "to": t}, rows_in, rows_in, 1)
        elif op == "coerce":
            col, to = step.get("col"), step.get("to")
            on_fail = step.get("on_fail", "keep")
            if col not in idx or to not in ("int", "float", "text"):
                return err(f"step {si} coerce: col/to 非法")
            j = idx[col]
            _, bad = coerce_rows(rows, j, to)
            n_bad = len(bad)
            if on_fail == "drop" and n_bad:
                rows = [r for i, r in enumerate(rows) if i not in set(bad)]
            elif on_fail == "flag":
                fcol = f"{col}__flag"
                if fcol in pre_flags:
                    return err(f"{fcol} 为保留名（源数据已有同名 __flag 列）")
                if fcol not in idx:
                    header.append(fcol)
                    idx[fcol] = len(header) - 1
                    for r in rows:
                        r.append("False")
                bset = set(bad)
                for i, r in enumerate(rows):
                    r[idx[fcol]] = "True" if i in bset else r[idx[fcol]]
            add_step("coerce", {"col": col, "to": to, "on_fail": on_fail},
                     rows_in, len(rows), n_bad, f"解析失败 {n_bad} 行")
        elif op == "missing":
            col = step.get("col")
            action = step.get("action", "")
            tokens = {t.strip().lower() for t in step.get("tokens", list(TEXT_MISSING_TOKENS))}
            if col not in idx:
                return err(f"step {si} missing: col {col!r} 不存在")
            j = idx[col]
            miss_rows = [i for i, r in enumerate(rows) if r[j].strip().lower() in tokens]
            n_miss = len(miss_rows)
            if action == "drop_rows":
                mset = set(miss_rows)
                rows = [r for i, r in enumerate(rows) if i not in mset]
            elif action.startswith("fill:"):
                fillv = action.split(":", 1)[1]  # 按原文写入，不做类型转换（台账如实）
                for i in miss_rows:
                    rows[i][j] = fillv
            elif action == "flag":
                fcol = f"{col}__flag"
                if fcol in pre_flags:
                    return err(f"{fcol} 为保留名（源数据已有同名 __flag 列）")
                if fcol not in idx:
                    header.append(fcol)
                    idx[fcol] = len(header) - 1
                    for r in rows:
                        r.append("False")
                mset = set(miss_rows)
                for i, r in enumerate(rows):
                    if i in mset:
                        r[idx[fcol]] = "True"
            else:
                return err(f"step {si} missing: action 须为 drop_rows/fill:<v>/flag")
            add_step("missing", {"col": col, "action": action, "tokens_n": len(tokens)},
                     rows_in, len(rows), n_miss)
        elif op == "outlier":
            col = step.get("col")
            action = step.get("action", "")
            if col not in idx:
                return err(f"step {si} outlier: col {col!r} 不存在")
            j = idx[col]
            hits, note, fatal = op_outlier_find(rows, j, step.get("rule", "iqr"),
                                                step.get("k", 1.5), step.get("z", 3.0), step.get("values", []))
            if fatal:
                return err(f"step {si} outlier: {note}")
            if action == "drop":
                rows = [r for i, r in enumerate(rows) if i not in hits]
            elif action == "flag":
                fcol = f"{col}__flag"
                if fcol in pre_flags:
                    return err(f"{fcol} 为保留名（源数据已有同名 __flag 列）")
                if fcol not in idx:
                    header.append(fcol)
                    idx[fcol] = len(header) - 1
                    for r in rows:
                        r.append("False")
                for i, r in enumerate(rows):
                    if i in hits:
                        r[idx[fcol]] = "True"
            elif action == "clip":
                if step.get("rule") != "iqr":
                    return err(f"step {si} outlier: clip 仅支持 iqr 规则（zscore/values 请用 flag+显式改值）")
                parse_ok = []
                for i, r in enumerate(rows):
                    try:
                        parse_ok.append(float(r[j]))
                    except ValueError:
                        pass
                if len(parse_ok) >= 4:
                    q = statistics.quantiles(parse_ok, n=4)
                    lo, hi = q[0] - step.get("k", 1.5) * (q[2] - q[0]), q[2] + step.get("k", 1.5) * (q[2] - q[0])
                    for i, r in enumerate(rows):
                        try:
                            v = float(r[j])
                            r[j] = str(min(max(v, lo), hi))
                        except ValueError:
                            pass
            else:
                return err(f"step {si} outlier: action 须为 drop/flag/clip")
            add_step("outlier", {"col": col, "rule": step.get("rule", "iqr"), "action": action},
                     rows_in, len(rows), len(hits), note or "")
        elif op == "dedup":
            keys = step.get("keys")
            keep = step.get("keep", "first")
            if keep != "first":
                return err(f"step {si} dedup: 仅支持 keep=first（保留首现，保序可复现）")
            if keys is None:
                seen, out = set(), []
                for r in rows:
                    key = tuple(r)
                    if key not in seen:
                        seen.add(key)
                        out.append(r)
            elif keys == []:
                return err(f"step {si} dedup: keys 不得为空列表（空=全行同键；整行去重请用 null）")
            else:
                if any(c not in idx for c in keys):
                    return err(f"step {si} dedup: keys 含未知列")
                js = [idx[c] for c in keys]
                seen, out = set(), []
                for r in rows:
                    key = tuple(r[j] for j in js)
                    if key not in seen:
                        seen.add(key)
                        out.append(r)
            n_removed = rows_in - len(out)
            rows = out
            add_step("dedup", {"keys": keys, "keep": keep}, rows_in, len(rows), n_removed)
        else:
            return err(f"step {si}: 未知 op {op!r}")

    save_table(args.out, header, rows, args.delim)
    Path(args.log).write_text(
        json.dumps({"source": Path(args.data).name, "steps": log,
                    "final": {"rows": len(rows), "cols": len(header)}}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    dropped = sum(s["rows_in"] - s["rows_out"] for s in log)
    print(f"clean: {log[0]['rows_in']} rows -> {len(rows)} rows, {len(log)} steps, {dropped} rows removed -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
