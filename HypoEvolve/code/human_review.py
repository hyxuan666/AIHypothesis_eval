"""Generate expert packets without scores/provenance; analyze supplied ratings only."""
import argparse
import csv
import json
import math
import random
import statistics
from collections import defaultdict
from pathlib import Path

from .frozen import read_json, scientific_view
from .llm_evaluate import DIMENSIONS, MECHANISM, rubric_text
from .task import digest


def sample_records(records, count=24, seed=20261230):
    rng = random.Random(seed)
    unique, groups = set(), defaultdict(list)
    order = list(records)
    rng.shuffle(order)
    for record in order:
        # Only exact scientific duplicates are collapsed, never text-similarity
        # guesses about whether two mechanisms are biologically equivalent.
        content = scientific_view(record["candidate"])
        content.pop("title", None)  # A cosmetic title change is not an independent hypothesis.
        signature = digest({"task": record["context"], "candidate": content})
        if signature in unique:
            continue
        unique.add(signature)
        j = record.get("judgment") or {}
        score = j.get("mechanism_quality_mean")
        band = "unscored" if score is None else str(min(int(score), 4))
        groups[(record["cohort"], record["task_id"], record["method"], band, j.get("uncertainty"))].append(record)
    # Visit each method/task/condition first; then seek score/uncertainty strata.
    buckets = defaultdict(list)
    for group, items in groups.items():
        buckets[group[:3]].extend(items)
    keys = list(buckets)
    rng.shuffle(keys)
    sampled, bands_seen, families_seen = [], defaultdict(int), defaultdict(int)
    def band(record):
        score = (record.get("judgment") or {}).get("mechanism_quality_mean")
        return "unscored" if score is None else str(min(int(score), 4))
    def family(record):
        c = scientific_view(record["candidate"])
        return c["cancer"], c["drug"], c["primary_target"], tuple(sorted(set(c["targets"])))
    while len(sampled) < count and keys:
        for group in list(keys):
            items = buckets[group]
            items.sort(key=lambda r: (families_seen[family(r)], bands_seen[band(r)],
                                      (r.get("judgment") or {}).get("uncertainty") != "high"))
            chosen = items.pop(0)
            sampled.append(chosen)
            bands_seen[band(chosen)] += 1
            families_seen[family(chosen)] += 1
            if not items:
                keys.remove(group)
            if len(sampled) >= count:
                break
    rng.shuffle(sampled)
    return sampled


def generate_review(records, output, count=24, seed=20261230):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    for name in ("human_blind_review.tsv", "blind_key.json", "human_review_rubric.md", "human_evidence.json"):
        if (output / name).exists():
            raise ValueError("Refusing to overwrite existing human review material: " + name)
    selected = sample_records(records, count, seed)
    rng = random.Random(seed + 1)
    labels = rng.sample(range(100000, 999999), len(selected))
    rows, mapping, packets = [], {}, {}
    for number, record in zip(labels, selected):
        blind = "B" + str(number)
        c, context = scientific_view(record["candidate"]), record["context"]
        packet_id = "P" + digest(context)[:12]
        packets[packet_id] = {"task": context["task"], "records": context["records"]}
        row = {"blind_id": blind, "cancer": c["cancer"], "drug": c["drug"], "primary_target": c["primary_target"],
               "primary_target_status": c["primary_target_status"], "targets": json.dumps(c["targets"], ensure_ascii=False),
               "title": c["title"], "hypothesis": c["hypothesis"], "mechanism": c["mechanism"],
               "rationale": c["rationale"], "prediction": c["prediction"], "support": json.dumps(c["support"], ensure_ascii=False),
               "evidence_packet_id": packet_id}
        for dim in DIMENSIONS:
            row[dim] = ""
            row[dim + "_reason"] = ""
        row["overall_comment"] = ""
        rows.append(row)
        mapping[blind] = {"candidate_id": record["candidate"]["candidate_id"], "task_id": record["task_id"],
                          "method": record["method"], "cohort": record["cohort"], "source_run": str(record["run_dir"]),
                          "judgment": record.get("judgment"), "scientific_content_hash": digest(c)}
    with (output / "human_blind_review.tsv").open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["blind_id"], delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    (output / "human_evidence.json").write_text(json.dumps(packets, ensure_ascii=False, indent=2), encoding="utf-8")
    (output / "blind_key.json").write_text(json.dumps({"schema_version": 1, "seed": seed, "requested_count": count,
        "actual_count": len(rows), "sampling": "method/task/cohort coverage; diversify drug/claimed-target sets, score bands and uncertainty; exact-content deduplication only",
        "key": mapping}, ensure_ascii=False, indent=2), encoding="utf-8")
    (output / "human_review_rubric.md").write_text(rubric_text() + "\n\n请给两位专家分别复制一份空白 TSV，独立填写。"
        "分数栏填0–5整数，理由栏写依据；不能判断时留空并说明原因，不用0代替缺失。"
        "请同时提供 human_evidence.json 中对应证据包。不要向专家提供 blind_key.json 或案例报告。"
        "此表不含方法、选择状态、LLM或数据库分数。样本仅用于探索性一致性分析。\n", encoding="utf-8")
    return len(rows)


def rank_values(values):
    out = [None] * len(values)
    order = sorted(range(len(values)), key=lambda i: values[i])
    index = 0
    while index < len(order):
        end = index + 1
        while end < len(order) and values[order[end]] == values[order[index]]:
            end += 1
        for i in order[index:end]:
            out[i] = (index + end + 1) / 2
        index = end
    return out


def paired_stats(a, b):
    n = len(a)
    if not n:
        return {"n": 0, "spearman": None, "mae": None, "quadratic_weighted_kappa": None}
    ra, rb = rank_values(a), rank_values(b)
    xa, xb = statistics.mean(ra), statistics.mean(rb)
    denominator = math.sqrt(sum((v - xa) ** 2 for v in ra) * sum((v - xb) ** 2 for v in rb))
    rho = sum((x - xa) * (y - xb) for x, y in zip(ra, rb)) / denominator if denominator else None
    observed = sum((x - y) ** 2 for x, y in zip(a, b)) / n
    expected = statistics.mean([x * x for x in a]) + statistics.mean([y * y for y in b]) - 2 * statistics.mean(a) * statistics.mean(b)
    return {"n": n, "spearman": rho, "mae": statistics.mean(abs(x - y) for x, y in zip(a, b)),
            "quadratic_weighted_kappa": 1 - observed / expected if expected > 0 else None}


def read_ratings(path, allowed):
    rows = {}
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            blind = row["blind_id"]
            if blind not in allowed or blind in rows:
                raise ValueError("Unknown/duplicate blind ID in rating file")
            scores = {}
            for dim in DIMENSIONS:
                value = row.get(dim, "").strip()
                if not value:
                    scores[dim] = None
                elif value not in tuple(str(i) for i in range(6)):
                    raise ValueError("Human scores must be integer 0..5 or blank")
                else:
                    scores[dim] = int(value)
            scores["mechanism_quality_mean"] = statistics.mean(scores[d] for d in MECHANISM) if all(scores[d] is not None for d in MECHANISM) else None
            rows[blind] = {"scores": scores, "reasons": {d: row.get(d + "_reason", "") for d in DIMENSIONS}}
    return rows


def analyze_ratings(key_path, rating_files, output):
    key = read_json(key_path)["key"]
    raters = {Path(path).stem: read_ratings(path, key) for path in rating_files}
    if len(raters) != len(rating_files):
        raise ValueError("Use distinct filenames for each expert")
    result = {"status": "awaiting_human_scores", "interpretation": "exploratory; no population-level validation claim",
              "raters": list(raters), "dimensions": {}, "large_disagreements": [], "merged_ratings": raters}
    total = 0
    for dim in (*DIMENSIONS, "mechanism_quality_mean"):
        llm, human, gaps = [], [], []
        for blind, record in key.items():
            scores = [r[blind]["scores"][dim] for r in raters.values() if blind in r and r[blind]["scores"][dim] is not None]
            # Main comparison requires two independent scores, not a fabricated consensus.
            if len(scores) < 2 or not record.get("judgment"):
                continue
            mean = statistics.mean(scores)
            grade = (statistics.mean(record["judgment"]["scores"][d]["score"] for d in MECHANISM)
                     if dim == "mechanism_quality_mean" else record["judgment"]["scores"][dim]["score"])
            llm.append(grade)
            human.append(mean)
            if abs(grade - mean) >= 2:
                gaps.append({"blind_id": blind, "dimension": dim, "llm": grade, "human_mean": mean, "gap": abs(grade - mean)})
        pairs = {}
        names = list(raters)
        for i, first in enumerate(names):
            for second in names[i + 1:]:
                common = [(raters[first][b]["scores"][dim], raters[second][b]["scores"][dim]) for b in key
                          if b in raters[first] and b in raters[second]
                          and raters[first][b]["scores"][dim] is not None and raters[second][b]["scores"][dim] is not None]
                pairs[first + " vs " + second] = paired_stats([x for x, _ in common], [y for _, y in common])
        result["dimensions"][dim] = {"llm_vs_human_mean": paired_stats(llm, human), "inter_rater": pairs}
        total += len(llm)
        result["large_disagreements"].extend(gaps)
    if total:
        result["status"] = "exploratory_analysis"
    result["kappa_note"] = "Quadratic weights on the common 0–5 scale; half-point human averages are retained, not rounded. Undefined constant-score statistics are null."
    Path(output).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--key", type=Path, required=True)
    cli.add_argument("--ratings", type=Path, nargs="*", default=[])
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    analyze_ratings(args.key, args.ratings, args.output)


if __name__ == "__main__":
    main()
