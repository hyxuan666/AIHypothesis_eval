"""Case reports from existing journals; no invented evolution or expert scores."""
import argparse
import csv
import json
import re
from collections import Counter
from pathlib import Path

from shared.experiments.costs import usage_summary
from .evaluate import evaluate
from .case_dashboard import write_dashboard
from .frozen import load_frozen, read_json, scientific_view
from .human_review import analyze_ratings, generate_review
from .llm_evaluate import DIMENSIONS
from .target_alignment import TargetMatcher
from .task import digest


def write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=keys)
        writer.writeheader()
        writer.writerows({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v for k, v in r.items()} for r in rows)


def cell(value):
    if isinstance(value, float):
        return f"{value:.4g}"
    return str(value if value is not None else "未完成/不可用").replace("|", "\\|").replace("\n", "<br>")


def lineage(result):
    lines = ["flowchart TD"]
    ids = {cid: f"n{i}" for i, cid in enumerate(result["archive"])}
    for cid, card in result["archive"].items():
        label = cid + " / " + str(card.get("operator", "未记录"))
        lines.append(f'    {ids[cid]}["{label.replace(chr(34), chr(39))}"]')
        for parent in card.get("parents", []):
            if parent in ids:
                lines.append(f"    {ids[parent]} --> {ids[cid]}")
    if result.get("selected") in ids:
        lines.append(f"    style {ids[result['selected']]} fill:#c5f0d1,stroke:#166534,stroke-width:3px")
    if not ids:
        lines.append('    empty["没有有效候选；见失败日志"]')
    return "\n".join(lines)


def event_history(run):
    path = run / "events.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def process_event_table(events):
    lines = ["", "### 实际过程事件", "", "| 日志序号 | 事件 | 内容 |", "|---:|---|---|"]
    for index, event in enumerate(events, 1):
        kind = event["event"]
        if kind in ("request", "response", "review", "candidate", "finished",
                    "evodiverse:request", "evodiverse:response", "evodiverse:card"):
            continue
        lines.append(f"| {index} | {cell(kind)} | {cell(json.dumps(event['data'], ensure_ascii=False))} |")
    return lines


def build_reports(manifest_path, *, human_count=24, generate_human=True):
    manifest_path = Path(manifest_path)
    manifest = read_json(manifest_path)
    root = manifest_path.parent
    reports, evaluation_dir = root / "reports", root / "evaluation"
    reports.mkdir(exist_ok=True)
    evaluation_dir.mkdir(exist_ok=True)
    candidate_rows, method_rows, cost_rows, align_rows, review_records, failures = [], [], [], [], [], []
    cases, graphs, dashboard = [], [], []
    matcher_cache = {}
    for entry in manifest["runs"]:
        run, analysis = Path(entry["run_dir"]), Path(entry["analysis_dir"])
        if not (run / "result.json").exists():
            continue
        result, inputs = read_json(run / "result.json"), read_json(run / "inputs.json")
        cohort, method, task = entry["cohort"], result["method"], result["task_id"]
        tag = f"{cohort}/{task}/{method}"
        base = {"cohort": cohort, "task_id": task, "method": method, "search_model": inputs.get("model"),
                "execution_mode": result["execution_mode"], "status": result["status"]}
        search_cost = usage_summary(result["calls"], elapsed_seconds=result["elapsed_seconds"], successful_candidates=len(result["archive"]))
        cost_rows.append({**base, "phase": "search", "elapsed_basis": "per_run_wall_seconds", **search_cost})
        events = event_history(run)
        counts = Counter(e["event"] for e in events)
        invalid_attempts, duplicate_attempts = 0, 0
        for event in events:
            data = event["data"]
            if event["event"].endswith(":attempt") and data.get("status") in ("invalid", "duplicate"):
                invalid_attempts += data["status"] == "invalid"
                duplicate_attempts += data["status"] == "duplicate"
                failures.append({**base, "kind": "search_attempt_" + data["status"],
                                 "slot": data.get("slot"), "error": data.get("error"), "duplicate_of": data.get("duplicate_of")})
            if event["event"] == "protocol_violation":
                failures.append({**base, "kind": "output_protocol_violation", "call_id": data.get("call_id"), "error": data.get("error")})
        # Some historical EvoDiverse cards omitted operator; recover it only
        # from their actual attempt event, never from method expectations.
        lineage_result = {**result, "archive": {cid: dict(card) for cid, card in result["archive"].items()}}
        for event in events:
            if event["event"] == "evodiverse:attempt":
                data = event["data"]
                if data.get("candidate_id") in lineage_result["archive"]:
                    lineage_result["archive"][data["candidate_id"]].setdefault("operator", data.get("operator"))
        graph = lineage(lineage_result)
        graph_name = f"{cohort}_{task}_{method}.mmd"
        (reports / graph_name).write_text(graph, encoding="utf-8")
        prefix = "g" + str(len(graphs)) + "_"
        body = re.sub(r"\bn(\d+)\b", lambda m: prefix + m.group(), graph.split("\n", 1)[1])
        graphs.append(f'    subgraph {prefix}case["{tag}"]\n{body}\n    end\n')
        block = [f"## {tag}", "", f"状态：{result['status']}；模型：{inputs.get('model')}；有效候选：{len(result['archive'])}。",
                 f"首选：{result.get('selected')}；运行错误：{result.get('error') or '无'}。", "", "```mermaid", graph, "```", "",
                 "事件计数：" + json.dumps(dict(counts), ensure_ascii=False), ""]
        summary = {**base, "valid_candidates": len(result["archive"]), "selected": result.get("selected"),
                   "run_dir": str(run), "api_calls": len(result["calls"]), "total_tokens": search_cost["total_tokens"],
                   "elapsed_seconds": result["elapsed_seconds"], "invalid_search_attempts": invalid_attempts,
                   "duplicate_search_attempts": duplicate_attempts}
        if result["status"] != "complete":
            failures.append({**base, "kind": "run_failure", "error": result.get("error"), "source": str(run)})
            block.append("运行未完成：已有候选保留，但不评价为完整冻结候选池，也不报告 Pool Best。")
            partial = []
            for cid, card in result["archive"].items():
                idea = card["idea"]
                item = {"candidate_id": cid, "drug": idea.get("choice"), "hypothesis": idea.get("idea"),
                        "mechanism": idea.get("mechanism"), "prediction": idea.get("prediction"),
                        "rationale": idea.get("rationale"), "primary_target": idea.get("primary_target", "UNSPECIFIED"),
                        "primary_target_status": idea.get("primary_target_status", "legacy_missing_primary_target"),
                        "targets": idea.get("targets", []), "parents": card.get("parents", []), "operator": card.get("operator"),
                        "support": idea.get("support", []), "selected": cid == result.get("selected"), "judgment": None}
                partial.append(item)
                block.extend(["", f"未完成运行中的 {cid}：{item['drug']}", "", item["mechanism"] or "机制未明确", "",
                              item["prediction"] or "预测未明确"])
            dashboard.append({**base, "selected": result.get("selected"), "error": result.get("error"),
                              "candidates": partial, "records": inputs["evidence"]["records"], "cost": search_cost})
            block.extend(process_event_table(events))
            cases.extend(block)
            method_rows.append(summary)
            continue
        source = load_frozen(run, allow_fixture=result["execution_mode"] == "fixture")
        llm_path = analysis / "llm_evaluation_summary.json"
        llm = read_json(llm_path) if llm_path.exists() else None
        judgments_path = analysis / "llm_judgments.jsonl"
        judgments = {j["candidate_id"]: j for j in [json.loads(line) for line in judgments_path.read_text(encoding="utf-8").splitlines()]} if judgments_path.exists() else {}
        if llm:
            # Never display cached scores after a source changed.
            if llm["manifest"]["source"] != source["provenance"]:
                raise ValueError("LLM evaluation provenance changed: " + tag)
            cost_rows.append({**base, "phase": "posthoc_evaluation", "elapsed_basis": "sum_of_request_wall_seconds", **llm["usage"]})
            summary.update({k: llm[k] for k in ("coverage", "pool_complete", "selected_mechanism_quality", "pool_best_mechanism_quality",
                                              "mechanism_selection_loss", "selected_conditional_scientific_value", "pool_best_conditional_scientific_value")})
            for dim in DIMENSIONS:
                for field, value in llm["dimensions"][dim].items():
                    summary[dim + "_" + field] = value
            first = (result.get("method_details") or {}).get("direct_selected")
            first_judgment = judgments.get(first, {})
            if first_judgment.get("status") == "complete":
                first_quality = first_judgment["judgment"]["mechanism_quality_mean"]
                summary["same_pool_direct_candidate_id"] = first
                summary["same_pool_direct_mechanism_quality"] = first_quality
                selected_quality = llm["selected_mechanism_quality"]
                summary["same_pool_ranking_mechanism_gain"] = selected_quality - first_quality if selected_quality is not None else None
        db = evaluate(run, Path(entry["scores"]), allow_fixture=result["execution_mode"] == "fixture")
        analysis.mkdir(parents=True, exist_ok=True)
        (analysis / "database_evaluation.json").write_text(json.dumps(db, ensure_ascii=False, indent=2), encoding="utf-8")
        for metric, values in db["metrics"].items():
            for name in ("selected", "pool_best", "selection_loss", "scorable_candidates"):
                summary[metric + "_" + name] = values[name]
        crosswalk = entry["crosswalk"]
        if crosswalk not in matcher_cache:
            matcher_cache[crosswalk] = TargetMatcher(crosswalk, manifest.get("hgnc"))
        matcher = matcher_cache[crosswalk]
        target_sets, mechanisms, duplicates = set(), set(), {}
        display_candidates = []
        block.extend(["| 候选 ID | 药物 | 主要靶点 | 机制 | 预测 | 机制分 | 成立后价值 | 最终选中 |",
                      "|---|---|---|---|---|---:|---:|---|"])
        for candidate in source["candidates"]:
            cid = candidate["candidate_id"]
            view = scientific_view(candidate)
            record = judgments.get(cid)
            judgment = record.get("judgment") if record and record["status"] == "complete" else None
            display_candidates.append({**view, "candidate_id": cid, "parents": candidate.get("parents", []),
                                       "operator": candidate.get("operator") or lineage_result["archive"][cid].get("operator"),
                                       "selected": cid == result["selected"], "judgment": judgment,
                                       "database_scores": db["candidate_scores"][cid]})
            row = {**base, "candidate_id": cid, "candidate_schema_version": view["candidate_schema_version"],
                   "drug_id": candidate["drug_id"], "drug": view["drug"], "primary_target": view["primary_target"],
                   "primary_target_status": view["primary_target_status"], "targets": view["targets"],
                   "mechanism": view["mechanism"], "prediction": view["prediction"], "rationale": view["rationale"],
                   "support": view["support"], "selected": cid == result["selected"],
                   "llm_status": record["status"] if record else "not_evaluated", "uncertainty": judgment.get("uncertainty") if judgment else None,
                   "mechanism_quality_mean": judgment["mechanism_quality_mean"] if judgment else None,
                   **db["candidate_scores"][cid]}
            if judgment:
                row["overall_comment"] = judgment["overall_comment"]
                for dim in DIMENSIONS:
                    row[dim] = judgment["scores"][dim]["score"]
                    row[dim + "_reason"] = judgment["scores"][dim]["reason"]
                    row[dim + "_evidence_refs"] = judgment["scores"][dim]["evidence_refs"]
                    row[dim + "_missing_links"] = judgment["scores"][dim]["missing_links"]
                weak = [d for d in DIMENSIONS[:5] if judgment["scores"][d]["score"] <= 1]
                if weak:
                    failures.append({**base, "candidate_id": cid, "kind": "llm_flagged_weak_mechanism", "dimensions": weak,
                                     "note": "Evaluator judgment, not experimentally proven failure"})
            if record and record["status"] != "complete":
                failures.append({**base, "candidate_id": cid, "kind": "evaluation_failure", "error": record.get("error")})
            if view["primary_target"] == "UNSPECIFIED":
                failures.append({**base, "candidate_id": cid, "kind": view["primary_target_status"]})
            signature = digest({k: value for k, value in view.items() if k != "title"})
            if signature in duplicates:
                failures.append({**base, "candidate_id": cid, "kind": "exact_scientific_duplicate", "duplicate_of": duplicates[signature]})
            duplicates[signature] = cid
            target_sets.add(tuple(sorted(set(view["targets"]))))
            mechanisms.add(view["mechanism"])
            alignment = matcher.candidate(candidate)
            align_rows.append({**base, **alignment})
            display_candidates[-1]["target_alignment"] = alignment
            row.update(target_alignment_category=alignment["category"], primary_set_ambiguous=alignment["primary_set_ambiguous"])
            if alignment["primary_set_ambiguous"]:
                failures.append({**base, "candidate_id": cid, "kind": "ambiguous_joint_primary_target_list",
                                 "note": alignment["ambiguity_note"]})
            candidate_rows.append(row)
            review_records.append({**base, "candidate": candidate, "context": source["context"], "judgment": judgment, "run_dir": run})
            block.append("| " + " | ".join(cell(v) for v in (cid, view["drug"], view["primary_target"] + " (" + view["primary_target_status"] + ")",
                view["mechanism"], view["prediction"], row["mechanism_quality_mean"], row.get("conditional_scientific_value"), row["selected"])) + " |")
        summary.update(distinct_claimed_target_sets=len(target_sets), distinct_exact_mechanism_texts=len(mechanisms),
                       exact_scientific_duplicate_count=len(source["candidates"]) - len(duplicates))
        block.extend(["", "候选差异：" + str(len(target_sets)) + " 组模型声称靶点集合；机制与通路差异以表中原文核对。"
                      "不同文本数量不能视为不同生物机制数量；当前没有经过验证的机制多样性综合分。"])
        block.extend(process_event_table(events))
        block.extend(["", "日志中没有明确淘汰事件时，不把未选中直接称为被淘汰。谱系只取真实父代边。",
                      "旧协议的机制文本来自原 result.archive；旧池哈希未覆盖这些字段，已另存来源文件哈希。" if source["provenance"]["legacy_hash_limitation"] else "新版候选科学内容已经纳入冻结池哈希。", ""])
        if llm and llm.get("mechanism_selection_loss", 0):
            failures.append({**base, "kind": "mechanism_selection_loss", "loss": llm["mechanism_selection_loss"]})
        cases.extend(block)
        method_rows.append(summary)
        dashboard.append({**base, "selected": result["selected"], "candidates": display_candidates,
                          "records": source["context"]["records"], "summary": llm,
                          "database_summary": db["metrics"], "cost": search_cost})
    for name, rows in (("candidate_scores.csv", candidate_rows), ("target_alignment.csv", align_rows),
                       ("method_summary.csv", method_rows), ("cost_summary.csv", cost_rows), ("failure_cases.csv", failures)):
        write_csv(evaluation_dir / name, rows)
    (reports / "case_study.md").write_text("# 开发案例：真实候选和事件\n\n旧 v1/gpt-6-luna 与新 v2/gpt-5.6-luna 分开报告。"
        "两题都是开发题，不构成正式 Benchmark 排名。Fixture 不进入本报告的真实质量结论。\n\n" + "\n".join(cases), encoding="utf-8")
    (reports / "candidate_lineage.mmd").write_text("flowchart TD\n" + "\n".join(graphs), encoding="utf-8")
    write_dashboard(reports / "case_dashboard.html", dashboard)
    comparison = ["# 小规模开发试跑", "", "Pool Best 仅在全部有效候选完成 LLM 评价后报告。数据库分和机制分含义不同。",
                  "没有价格表，USD unavailable。不同数据和模型条件不合并做方法排名。", "",
                  "| 条件 | 题目 | 方法 | 状态 | 候选数 | LLM覆盖率 | Selected | Pool Best | Loss |",
                  "|---|---|---|---|---:|---:|---:|---:|---:|"]
    for row in method_rows:
        comparison.append("| " + " | ".join(cell(row.get(k)) for k in ("cohort", "task_id", "method", "status", "valid_candidates", "coverage", "selected_mechanism_quality", "pool_best_mechanism_quality", "mechanism_selection_loss")) + " |")
    comparison.extend(["", "靶点匹配是分类与覆盖率，不是额外药效分。数据库多靶点最大值口径保留，可能偏向靶点较多药物。",
                       "机制低分及引文支持不足来自独立评价器的判断，仍须逐条阅读理由、引文和原文核对。没有专家分数时不报告人机一致性。"])
    (reports / "pilot_comparison.md").write_text("\n".join(comparison), encoding="utf-8")
    human = root / "human_review"
    if generate_human and not (human / "blind_key.json").exists() and review_records:
        generate_review(review_records, human, human_count)
        analyze_ratings(human / "blind_key.json", [], human / "agreement_pending.json")
    return {"runs": len(method_rows), "candidates": len(candidate_rows), "audit_entries": len(failures),
            "failed_runs": sum(r["status"] != "complete" for r in method_rows), "costs": cost_rows}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("manifest", type=Path)
    cli.add_argument("--human-count", type=int, default=24)
    cli.add_argument("--skip-human", action="store_true", help="Intermediate reports; sample experts only after evaluation")
    args = cli.parse_args()
    result = build_reports(args.manifest, human_count=args.human_count, generate_human=not args.skip_human)
    print(json.dumps({k: v for k, v in result.items() if k != "costs"}))


if __name__ == "__main__":
    main()
