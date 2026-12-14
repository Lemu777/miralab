#!/usr/bin/env bash
# miralab 全链自测：画像→清洗→负向→源文件不可变。退出码非 0 即失败。
set -u
cd "$(dirname "$0")/.."
PASS=0; FAIL=0
check() { # check <desc> <expect_exit> <actual_exit>
  if [ "$2" -eq "$3" ]; then echo "PASS: $1"; PASS=$((PASS+1)); else echo "FAIL: $1 (expect exit $2, got $3)"; FAIL=$((FAIL+1)); fi
}

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

# ① 画像
python3 scripts/profile.py examples/sample_data.csv --json "$TMP/profile.json" >/dev/null 2>&1
check "profile 正常路径" 0 $?
MIRALAB_TMP="$TMP" python3 - <<'PYEOF'
import json, os, sys
d = json.load(open(os.path.join(os.environ["MIRALAB_TMP"], "profile.json")))
errs = []
if d["rows"] != 30 or d["duplicate_rows"] != 1: errs.append("rows/dup")
by = {c["name"]: c for c in d["columns"]}
if by["age"].get("suspect_numeric_missing", {}).get("count") != 3: errs.append("sentinel")
if by["patient_id"].get("id_like") is not True: errs.append("id_like")
if by["respond"]["inferred"] != "bool": errs.append("bool")
if by["visit_date"]["inferred"] != "date": errs.append("date")
if len(d["warnings"]) < 5: errs.append("warnings")
sys.exit(1 if errs else 0)
PYEOF
check "画像内容断言" 0 $?

# ② 清洗
SRC_HASH=$(md5sum examples/sample_data.csv | cut -d' ' -f1)
python3 scripts/clean.py examples/sample_data.csv examples/clean-plan.json "$TMP/cleaned.csv" "$TMP/log.json" >/dev/null 2>&1
check "clean 正常路径" 0 $?
NEW_HASH=$(md5sum examples/sample_data.csv | cut -d' ' -f1)
[ "$SRC_HASH" = "$NEW_HASH" ]; check "源文件 md5 不变" 0 $?

MIRALAB_TMP="$TMP" python3 - <<'PYEOF'
import csv, json, os, sys
log = json.load(open(os.path.join(os.environ["MIRALAB_TMP"], "log.json")))
rows = list(csv.reader(open(os.path.join(os.environ["MIRALAB_TMP"], "cleaned.csv"))))
errs = []
if log["steps"][0]["op"] != "dedup" or log["steps"][0]["n_affected"] != 1: errs.append("dedup")
if log["steps"][1]["n_affected"] != 2: errs.append("group_drop")
if log["steps"][2]["n_affected"] != 5: errs.append("age_flag")
if len(rows) - 1 != 27: errs.append("final_rows")
if set(rows[0]) != {"patient_id","group","age","bp","respond","visit_date","age__flag","bp__flag"}: errs.append("cols")
# 台账递推闭合
r = log["steps"][0]["rows_in"]
for s in log["steps"]:
    if s["rows_in"] != r: errs.append("chain_break")
    r = s["rows_out"]
if r != 27: errs.append("chain_end")
sys.exit(1 if errs else 0)
PYEOF
check "清洗台账与输出断言" 0 $?

# ③ 负向
python3 scripts/clean.py examples/sample_data.csv examples/clean-plan.json examples/sample_data.csv "$TMP/l2.json" >/dev/null 2>&1
check "out==源 拒绝" 2 $?
printf '{"steps":[{"op":"badop"}]}' > "$TMP/bad.json"
python3 scripts/clean.py examples/sample_data.csv "$TMP/bad.json" "$TMP/o.csv" "$TMP/l3.json" >/dev/null 2>&1
check "未知 op 拒绝" 2 $?
python3 scripts/profile.py "$TMP/definitely_missing.csv" >/dev/null 2>&1
check "无文件退出码 2" 2 $?
printf 'a,b\n1\n2,3\n' > "$TMP/ragged.csv"
python3 scripts/profile.py "$TMP/ragged.csv" >/dev/null 2>&1
check "ragged 行拒绝" 2 $?

# ④ 编译
python3 -m py_compile scripts/profile.py scripts/clean.py; check "py_compile" 0 $?

echo "----"
echo "PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
