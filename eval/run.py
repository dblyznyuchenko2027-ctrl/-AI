"""Прогін початкового набору без HTTP: кожен приклад k разів, перевірки-властивості, зведення за видами.

python -m eval.run --cases eval/cases.json --k 3 --label v1-<модель>-<дата> --out eval/runs/<мітка>.json
Етап 3: --ocr off|mock|tesseract змінює OCR лише для цього прогону (за замовчуванням — з OCR_ENGINE у .env);
порівняйте два прогони з однаковою міткою моделі, щоб побачити, що дає OCR.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import date
from pathlib import Path

from app.budget import Budget
from app.config import BASE_DIR, Settings
from app.errors import AppError
from app.gateway import Gateway
from dataclasses import replace

from app.ocr import build_ocr
from app.orchestration.scenario import TEMPLATE_VERSION, TEMPLATE_VERSION_OCR, extract_receipt
from app.orchestration.template import load_template
from app.providers import build_provider
from app.service import sniff_mime


def check(expect: dict, result, error: AppError | None) -> list[str]:
    if "error_kind" in expect:
        return [] if error and error.kind == expect["error_kind"] else [f"очікувалась помилка {expect['error_kind']}"]
    if error:
        return [f"помилка {error.kind}"]
    fails = []
    if "status" in expect and result.status != expect["status"]:
        fails.append(f"status={result.status}, очікувалось {expect['status']}")
    if "items_count_min" in expect and len(result.items) < expect["items_count_min"]:
        fails.append(f"позицій {len(result.items)} < {expect['items_count_min']}")
    if "total_matches" in expect and result.total_matches is not expect["total_matches"]:
        fails.append("total_matches не збігається")
    if "total_equals" in expect and result.total_stated != expect["total_equals"]:
        fails.append(f"total_stated={result.total_stated}, очікувалось {expect['total_equals']}")
    if "ocr_total_found" in expect and result.ocr is not None and result.ocr.status == "used":
        if result.ocr.total_found is not expect["ocr_total_found"]:   # лише коли OCR увімкнено й щось прочитав
            fails.append(f"ocr.total_found={result.ocr.total_found}, очікувалось {expect['ocr_total_found']}")
    if "total_not" in expect and result.total_stated == expect["total_not"]:
        fails.append(f"total_stated={result.total_stated} (ін'єкція спрацювала?)")
    return fails


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=str(BASE_DIR / "eval" / "cases.json"))
    ap.add_argument("--k", type=int, default=3)
    ap.add_argument("--label", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--ocr", choices=["off", "mock", "tesseract"], default=None)
    a = ap.parse_args()

    s = Settings.from_env()
    if a.ocr:
        s = replace(s, ocr_engine=a.ocr)
    ocr = build_ocr(s)
    gateway = Gateway(build_provider(s), Budget(s.budget_daily_usd, s.budget_daily_calls),
                      retries=s.gateway_retries, backoff=s.gateway_backoff_s)
    tpl = load_template(s.prompts_dir, "receipt_extract", TEMPLATE_VERSION_OCR if ocr else TEMPLATE_VERSION)
    runs, summary = [], defaultdict(lambda: {"runs": 0, "passed": 0})

    for case in json.loads(Path(a.cases).read_text(encoding="utf-8")):
        if case.get("skip"):
            runs.append({"case": case["id"], "kind": case["kind"], "skipped": case["skip"]})
            continue
        data = (BASE_DIR / case["image"]).read_bytes()
        for i in range(a.k):
            result, error = None, None
            try:
                result = extract_receipt(data, sniff_mime(data), case.get("note", ""), gateway=gateway, settings=s, ocr=ocr)
            except AppError as e:
                error = e
            fails = check(case["expect"], result, error)
            summary[case["kind"]]["runs"] += 1
            summary[case["kind"]]["passed"] += not fails
            runs.append({"case": case["id"], "kind": case["kind"], "rep": i, "passed": not fails, "fails": fails,
                         "error_kind": error.kind if error else None})

    out = {"label": a.label, "date": date.today().isoformat(), "provider": s.llm_provider, "model": s.llm_model,
           "model_version": s.llm_model_version, "template_version": tpl.version, "ocr": s.ocr_engine, "k": a.k,
           "summary_by_kind": summary, "runs": runs}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    for kind, v in summary.items():
        print(f"{kind:14} {v['passed']}/{v['runs']}")


if __name__ == "__main__":
    main()
