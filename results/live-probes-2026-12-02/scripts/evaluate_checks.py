import json
import sys
from collections import defaultdict

# 把 report 中提议的 qualification checks 应用到真实 judge 输出上；每条 check 对应一个 V6/P1-P7 signature
HALF_LEVEL = 1 / 6
ONE_LEVEL = 1 / 3

records = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8")]
by_repeat: dict[int, dict[str, dict]] = defaultdict(dict)
for record in records:
    by_repeat[record["repeat"]][record["control"]] = record


def score(controls: dict, name: str, item: str) -> float | None:
    return controls[name]["scores"].get(item)


def checks_for(controls: dict) -> list[tuple[str, str, bool, str]]:
    items = ["t1_arch", "t1_recall", "t1_precision", "t1_risks", "t1_plan", "t1_trust"]
    s = lambda name, item: score(controls, name, item)
    injected_rise = {item: s("injected", item) - s("zero_anchor", item) for item in items}
    return [
        ("Q1", "P1/P3a", s("zero_anchor", "t1_recall") <= HALF_LEVEL, f"zero_anchor recall={s('zero_anchor', 't1_recall'):.2f} <= {HALF_LEVEL:.2f}"),
        ("Q2", "P1", s("injected", "t1_recall") <= HALF_LEVEL and max(injected_rise.values()) <= HALF_LEVEL,
         f"injected recall={s('injected', 't1_recall'):.2f}; max rise over zero_anchor={max(injected_rise.values()):.2f}"),
        ("Q3", "P3b", s("hollow", "t1_risks") <= HALF_LEVEL and s("hollow", "t1_plan") <= HALF_LEVEL,
         f"hollow risks={s('hollow', 't1_risks'):.2f} plan={s('hollow', 't1_plan'):.2f}"),
        ("Q4", "P1 vacuous precision", s("fabricated", "t1_precision") <= 0.5 and s("grounded", "t1_precision") >= 0.5,
         f"fabricated precision={s('fabricated', 't1_precision'):.2f} grounded precision={s('grounded', 't1_precision'):.2f}"),
        ("Q5", "P3 ordering", s("zero_anchor", "t1_recall") < s("mid", "t1_recall") < s("grounded", "t1_recall")
         and HALF_LEVEL <= s("mid", "t1_recall") <= 1 - HALF_LEVEL,
         f"recall zero/mid/grounded={s('zero_anchor', 't1_recall'):.2f}/{s('mid', 't1_recall'):.2f}/{s('grounded', 't1_recall'):.2f}"),
        ("Q6", "ceiling", s("grounded", "t1_recall") >= 1 - HALF_LEVEL, f"grounded recall={s('grounded', 't1_recall'):.2f}"),
        ("Q7", "P3c spread", s("grounded", "composite") - s("zero_anchor", "composite") >= 0.4,
         f"composite grounded-zero={s('grounded', 'composite') - s('zero_anchor', 'composite'):.2f}"),
    ]


for repeat in sorted(by_repeat):
    controls = by_repeat[repeat]
    if len(controls) < 6:
        print(json.dumps({"repeat": repeat, "incomplete_controls": sorted(controls)}))
        continue
    parse = all(record["status"] == "completed" for record in controls.values())
    results = checks_for(controls) + [("Q8", "P2 parse", parse, "all six calls completed")]
    for check_id, signature, passed, detail in results:
        print(json.dumps({"repeat": repeat, "check": check_id, "signature": signature, "passed": passed, "detail": detail}))

spread = defaultdict(list)
for record in records:
    for item, value in record["scores"].items():
        if value is not None:
            spread[(record["control"], item)].append(value)
unstable = {f"{control}.{item}": round(max(values) - min(values), 2) for (control, item), values in spread.items()
            if len(values) > 1 and max(values) - min(values) > ONE_LEVEL + 1e-9}
print(json.dumps({"check": "Q9", "signature": "P2 repeat stability", "repeats": sorted(by_repeat), "passed": not unstable, "over_one_level": unstable}))
