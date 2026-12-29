"""Summarize paired retrieval runs with fixed, manually reviewed visible evidence."""
import argparse
import json
import math
from pathlib import Path
from statistics import mean


def percentile(values, fraction):
    values = sorted(values)
    index = (len(values) - 1) * fraction
    low, high = math.floor(index), math.ceil(index)
    return round(values[low] + (values[high] - values[low]) * (index - low), 3)


def ids(items, field, *, duplicates=False):
    if not isinstance(items, list) or any(not isinstance(i, str) or not i.strip() for i in items):
        raise ValueError(f"{field} 需要字符串数组")
    if not duplicates and len(items) != len(set(items)):
        raise ValueError(f"{field} 有重复标识")
    return items


def compare(rows, k):
    if not isinstance(rows, list) or k < 1:
        raise ValueError("输入必须是数组，k 必须为正")
    sides = ("before", "after")
    hits = {side: {} for side in sides}
    times = {side: [] for side in sides}
    complete = {side: set() for side in sides}
    seen = set()
    for row in rows:
        qid = ids([row["id"]], "id")[0]
        if qid in seen:
            raise ValueError(f"重复题号 {qid}")
        seen.add(qid)
        gold = set(ids(row["gold"], "gold"))
        claims = set(ids(row["claims"], "claims"))
        if bool(gold) != bool(claims) or row["visible_k"] != k:
            raise ValueError(f"{qid} 检查金标、要点与展示预算")
        for side in sides:
            run = row[side]
            ranked = ids(run["ranked"], "ranked", duplicates=True)
            supported = set(ids(run["supported"], "supported"))
            values = run["latency_ms"]
            if not isinstance(values, list) or not values or any(
                type(t) not in (int, float) or not math.isfinite(t) or t < 0 for t in values
            ):
                raise ValueError(f"{qid} {side} 延迟无效")
            times[side].extend(values)
            if not supported <= claims or (supported and not ranked):
                raise ValueError(f"{qid} {side} 支持标注异常")
            if gold:
                hits[side][qid] = len(gold.intersection(ranked[:k])) / len(gold)
                if claims == supported:
                    complete[side].add(qid)
        if len(row["before"]["latency_ms"]) != len(row["after"]["latency_ms"]):
            raise ValueError(f"{qid} 两版计时次数不一致")
    n = len(hits["before"])
    if not n:
        raise ValueError("缺少可答题")
    result = {"k": k, "answerable": n, "gaps": len(rows) - n}
    for side in sides:
        result[side] = {
            "macro_recall": round(mean(hits[side].values()), 6),
            "fully_supported": len(complete[side]),
            "measurements": len(times[side]),
            "p50_ms": percentile(times[side], 0.5),
            "p95_ms": percentile(times[side], 0.95),
        }
    result["gained_support"] = sorted(complete["after"] - complete["before"])
    result["lost_support"] = sorted(complete["before"] - complete["after"])
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--k", type=int, required=True)
    args = parser.parse_args()
    try:
        result = compare(json.loads(args.input.read_text(encoding="utf-8-sig")), args.k)
    except (OSError, KeyError, ValueError, TypeError, OverflowError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
