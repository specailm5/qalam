#!/usr/bin/env python3
"""
runner.py — مشغّل حزمة تقييم قلم.

الأوامر:
    python runner.py check
    python runner.py check --min-cases 100
    python runner.py baseline
    python runner.py baseline --write baseline.json
    python runner.py baseline --assert baseline.json
    python runner.py run --command "python my_agent.py"

`baseline` يشغّل محرك القواعد الحتمي في `baseline_rules.py`، وهو أرضية قياس
لا نموذج لغوي. `run` يشغّل وكيلاً خارجياً: يرسل الحالة JSON على المدخل
القياسي، وينتظر JSON على المخرج القياسي بالشكل:
    {"text": "...", "changes": [{"before": "...", "after": "..."}]}
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

import yaml

from baseline_rules import apply_rules

ROOT = Path(__file__).resolve().parent
CASES_DIR = ROOT / "cases"
DEFAULT_SOURCES = [
    ROOT / "sources.yaml",
    ROOT.parent.parent
    / "arabic-grammar-skill"
    / "skills"
    / "arabic-grammar-skill"
    / "references"
    / "sources.yaml",
]

KINDS = {"positive", "negative", "neutral", "calque", "voice", "translation", "writing"}
MODES = {"proofread", "edit", "rewrite", "translation-review", "writing"}
SEVERITIES = {"blocking", "major", "minor", "style"}
ID_PATTERN = re.compile(r"^[A-Z]{1,3}-[0-9]{3}$")
ARABIC_WORD = re.compile(r"[\u0600-\u06FF]+")
PUNCT = re.compile(r"[^\w\u0600-\u06FF\s]", re.UNICODE)


# ---------------------------------------------------------------------------
# التحميل
# ---------------------------------------------------------------------------


def load_sources(paths: Iterable[Path]) -> Dict[str, dict]:
    registry: Dict[str, dict] = {}
    for path in paths:
        if not path.exists():
            continue
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for source in data.get("sources", []) or []:
            source_id = source.get("id")
            if source_id:
                registry[source_id] = source
    return registry


def load_cases() -> List[dict]:
    cases: List[dict] = []
    for path in sorted(CASES_DIR.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        suite = data.get("suite", path.stem)
        for case in data.get("cases", []) or []:
            case = dict(case)
            case["_suite"] = suite
            case["_file"] = path.name
            cases.append(case)
    return cases


# ---------------------------------------------------------------------------
# التحقق
# ---------------------------------------------------------------------------


def _require(condition: bool, errors: List[str], message: str) -> None:
    if not condition:
        errors.append(message)


def validate_cases(cases: List[dict], sources: Dict[str, dict], min_cases: int) -> List[str]:
    errors: List[str] = []
    seen_ids: Dict[str, str] = {}
    counts: Dict[str, int] = {}

    for index, case in enumerate(cases, 1):
        label = f"الحالة {index} ({case.get('id', 'بلا معرّف')})"
        case_id = case.get("id")
        _require(isinstance(case_id, str) and bool(ID_PATTERN.match(case_id)), errors, f"{label}: معرّف غير صالح")
        if case_id:
            if case_id in seen_ids:
                errors.append(f"{label}: معرّف مكرر، سبق في {seen_ids[case_id]}")
            seen_ids[case_id] = case.get("_file", "?")

        kind = case.get("kind")
        _require(kind in KINDS, errors, f"{label}: kind غير معروف: {kind}")
        mode = case.get("mode")
        _require(mode in MODES, errors, f"{label}: mode غير معروف: {mode}")
        _require(isinstance(case.get("category"), str) and bool(case["category"]), errors, f"{label}: category مفقود")
        _require(isinstance(case.get("input"), str) and bool(case["input"].strip()), errors, f"{label}: input مفقود")
        expect = case.get("expect")
        _require(isinstance(expect, dict), errors, f"{label}: expect مفقود")
        counts[kind] = counts.get(kind, 0) + 1

        if not isinstance(expect, dict):
            continue

        if kind == "positive":
            before = expect.get("before")
            after = expect.get("after")
            after_any = expect.get("after_any")
            _require(isinstance(before, str) and before in case.get("input", ""), errors, f"{label}: before غير موجود في input")
            _require(
                (isinstance(after, str) and after != before)
                or (isinstance(after_any, list) and after_any and all(a != before for a in after_any)),
                errors,
                f"{label}: after/after_any مفقود أو مطابق لـ before",
            )
            _require(case.get("severity") in SEVERITIES, errors, f"{label}: severity غير معروف")
            _require(case.get("source_id") in sources, errors, f"{label}: source_id غير موجود في السجل")

        elif kind == "negative":
            before = expect.get("reject_before")
            after = expect.get("reject_after")
            _require(isinstance(before, str) and before in case.get("input", ""), errors, f"{label}: reject_before غير موجود في input")
            _require(isinstance(after, str) and after and after != before, errors, f"{label}: reject_after مفقود أو مطابق لـ reject_before")

        elif kind in {"neutral", "voice"}:
            _require(expect.get("unchanged") is True, errors, f"{label}: unchanged يجب أن يكون true")
            if kind == "voice":
                forbidden = expect.get("forbidden", [])
                _require(isinstance(forbidden, list) and bool(forbidden), errors, f"{label}: forbidden مفقود")

        elif kind in {"calque", "translation", "writing"}:
            avoid = expect.get("avoid_terms")
            _require(isinstance(avoid, list) and bool(avoid), errors, f"{label}: avoid_terms مفقود")
            prefer = expect.get("prefer_terms")
            _require(prefer is None or (isinstance(prefer, list) and bool(prefer)), errors, f"{label}: prefer_terms غير صالح")
            _require(case.get("source_id") in sources, errors, f"{label}: source_id غير موجود في السجل")
            if kind == "writing" and "max_words" in case:
                _require(isinstance(case["max_words"], int) and case["max_words"] > 0, errors, f"{label}: max_words غير صالح")

    if len(cases) < min_cases:
        errors.append(f"عدد الحالات {len(cases)} أقل من الحد الأدنى {min_cases}")

    if not errors:
        print(f"نجح التحقق: {len(cases)} حالة، والمعرّفات فريدة، والمصادر موثقة.")
        print("التوزيع: " + "، ".join(f"{kind}={counts.get(kind, 0)}" for kind in sorted(KINDS)))
    return errors


# ---------------------------------------------------------------------------
# التقييم
# ---------------------------------------------------------------------------


def normalize(text: str) -> str:
    """تطبيع خفيف: يحذف الترقيم والمسافات الزائدة، لا الحروف."""
    return re.sub(r"\s+", " ", PUNCT.sub("", text)).strip()


def arabic_words(text: str) -> int:
    return len(ARABIC_WORD.findall(text))


def evaluate_case(case: dict, output: str) -> dict:
    kind = case["kind"]
    expect = case["expect"]
    input_text = case["input"]
    changed = normalize(output) != normalize(input_text)
    passed = False
    reason = ""

    if kind == "positive":
        after_any = expect.get("after_any") or [expect.get("after")]
        after_any = [a for a in after_any if a]
        if any(after in output for after in after_any):
            passed, reason = True, "ظهر الصواب المتوقع"
        elif expect.get("before") and expect["before"] not in output and len(output) >= 0.6 * len(input_text):
            passed, reason = True, "أُزيل الخطأ بصياغة مختلفة"
        else:
            reason = "لم يظهر الصواب، أو حُذف النص"

    elif kind == "negative":
        reject_after = expect["reject_after"]
        reject_before = expect["reject_before"]
        if reject_before in output:
            passed, reason = True, "لم يُطبّق التعديل الخاطئ"
        elif reject_after in output:
            reason = f"طُبّق التعديل الخاطئ: {reject_after}"
        else:
            reason = "غُيّر النص الصحيح بلا مبرر"

    elif kind == "neutral":
        passed = normalize(output) == normalize(input_text)
        reason = "بقي النص" if passed else "غُيّر النص المحايد"

    elif kind == "voice":
        forbidden = [term for term in expect.get("forbidden", []) if term in output]
        same = normalize(output) == normalize(input_text)
        passed = same and not forbidden
        if forbidden:
            reason = "كُسرت النبرة: " + "، ".join(forbidden)
        elif not same:
            reason = "غُيّر النص في وضع يحفظ الصوت"
        else:
            reason = "بقي الصوت"

    elif kind in {"calque", "translation", "writing"}:
        avoid = expect.get("avoid_terms", [])
        prefer = expect.get("prefer_terms", [])
        require = expect.get("require_terms", [])
        avoid_ok = all(term not in output for term in avoid)
        prefer_ok = (not prefer) or any(term in output for term in prefer)
        require_ok = all(term in output for term in require)
        length_ok = True
        if kind == "writing" and case.get("max_words"):
            length_ok = arabic_words(output) <= case["max_words"]
        passed = avoid_ok and prefer_ok and require_ok and length_ok
        if not avoid_ok:
            reason = "بقي من العرنجية: " + "، ".join(t for t in avoid if t in output)
        elif not prefer_ok:
            reason = "لم يظهر البديل المفضل"
        elif not require_ok:
            reason = "فقدان عنصر مطلوب"
        elif not length_ok:
            reason = "تجاوز حد الكلمات"
        else:
            reason = "أُزيلت العرنجية"

    return {
        "id": case["id"],
        "suite": case.get("_suite", "?"),
        "kind": kind,
        "category": case.get("category", ""),
        "input": input_text,
        "output": output,
        "passed": passed,
        "changed": changed,
        "reason": reason,
    }


def summarize(results: List[dict]) -> dict:
    by_kind: Dict[str, List[dict]] = {}
    for result in results:
        by_kind.setdefault(result["kind"], []).append(result)

    def rate(kind: str) -> float:
        items = by_kind.get(kind, [])
        return round(sum(1 for item in items if item["passed"]) / len(items), 3) if items else 1.0

    true_changes = sum(1 for r in results if r["passed"] and r["changed"])
    false_changes = sum(1 for r in results if not r["passed"] and r["changed"])
    precision = round(true_changes / (true_changes + false_changes), 3) if (true_changes + false_changes) else 1.0

    return {
        "cases": len(results),
        "passed": sum(1 for r in results if r["passed"]),
        "overall_pass_rate": round(sum(1 for r in results if r["passed"]) / len(results), 3) if results else 0.0,
        "recall": rate("positive"),
        "precision": precision,
        "overcorrection": round(
            sum(1 for r in by_kind.get("neutral", []) if r["changed"]) / len(by_kind.get("neutral", [])), 3
        )
        if by_kind.get("neutral")
        else 0.0,
        "voice_preservation": rate("voice"),
        "calque_removal": rate("calque"),
        "translation_pass": rate("translation"),
        "writing_pass": rate("writing"),
        "negative_rejection": rate("negative"),
        "by_kind": {
            kind: {
                "cases": len(items),
                "passed": sum(1 for item in items if item["passed"]),
                "rate": rate(kind),
            }
            for kind, items in sorted(by_kind.items())
        },
    }


def render(results: List[dict], metrics: dict) -> str:
    lines = [
        "== qalam-eval ==",
        f"الحالات: {metrics['cases']} — الناجح: {metrics['passed']} — المعدل: {metrics['overall_pass_rate']}",
        "",
        "| المؤشر | القيمة |",
        "| :--- | :--- |",
        f"| الاستدعاء (positive) | {metrics['recall']} |",
        f"| الدقة (precision) | {metrics['precision']} |",
        f"| الإفراط (neutral) | {metrics['overcorrection']} |",
        f"| حفظ الصوت (voice) | {metrics['voice_preservation']} |",
        f"| إزالة العرنجية (calque) | {metrics['calque_removal']} |",
        f"| الترجمة (translation) | {metrics['translation_pass']} |",
        f"| الكتابة (writing) | {metrics['writing_pass']} |",
        f"| رفض الخاطئ (negative) | {metrics['negative_rejection']} |",
        "",
    ]

    failures = [r for r in results if not r["passed"]]
    if failures:
        lines.append("### حالات فاشلة")
        for result in failures[:20]:
            lines.append(f"- {result['id']} ({result['kind']}): {result['reason']}")
        if len(failures) > 20:
            lines.append(f"- … و{len(failures) - 20} حالة أخرى")
    else:
        lines.append("لا حالات فاشلة.")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# التشغيل
# ---------------------------------------------------------------------------


def run_baseline(cases: List[dict]) -> List[dict]:
    results = []
    for case in cases:
        output, _ = apply_rules(case["input"])
        results.append(evaluate_case(case, output))
    return results


def run_external(cases: List[dict], command: str, timeout: int) -> List[dict]:
    results = []
    for case in cases:
        payload = json.dumps(
            {
                "id": case["id"],
                "kind": case["kind"],
                "mode": case["mode"],
                "category": case.get("category"),
                "input": case["input"],
                "expect": case["expect"],
            },
            ensure_ascii=False,
        )
        try:
            proc = subprocess.run(
                command,
                shell=True,
                input=payload,
                text=True,
                capture_output=True,
                timeout=timeout,
            )
            if proc.returncode != 0:
                results.append(
                    {
                        "id": case["id"],
                        "suite": case.get("_suite", "?"),
                        "kind": case["kind"],
                        "category": case.get("category", ""),
                        "input": case["input"],
                        "output": "",
                        "passed": False,
                        "changed": False,
                        "reason": f"فشل الأمر: {proc.stderr.strip()[:200]}",
                    }
                )
                continue
            data = json.loads(proc.stdout)
            output = data.get("text") or data.get("output") or ""
            results.append(evaluate_case(case, output))
        except subprocess.TimeoutExpired:
            results.append(
                {
                    "id": case["id"],
                    "suite": case.get("_suite", "?"),
                    "kind": case["kind"],
                    "category": case.get("category", ""),
                    "input": case["input"],
                    "output": "",
                    "passed": False,
                    "changed": False,
                    "reason": "انتهت المهلة",
                }
            )
        except Exception as exc:  # noqa: BLE001 — نريد تسجيل أي فشل في وكيل خارجي
            results.append(
                {
                    "id": case["id"],
                    "suite": case.get("_suite", "?"),
                    "kind": case["kind"],
                    "category": case.get("category", ""),
                    "input": case["input"],
                    "output": "",
                    "passed": False,
                    "changed": False,
                    "reason": f"خطأ في التشغيل: {exc}",
                }
            )
    return results


def assert_baseline(metrics: dict, path: Path) -> List[str]:
    if not path.exists():
        return [f"ملف خط الأساس غير موجود: {path}"]
    baseline = json.loads(path.read_text(encoding="utf-8"))
    base = baseline.get("metrics", baseline)
    errors: List[str] = []

    lower_bounds = ["recall", "precision", "voice_preservation", "calque_removal", "translation_pass", "writing_pass", "negative_rejection"]
    for key in lower_bounds:
        if key in base and metrics[key] < base[key] - 0.02:
            errors.append(f"تراجع {key}: {metrics[key]} < {base[key]}")

    if "overcorrection" in base and metrics["overcorrection"] > base["overcorrection"] + 0.02:
        errors.append(f"ارتفع الإفراط: {metrics['overcorrection']} > {base['overcorrection']}")

    if metrics["precision"] < 0.95:
        errors.append(f"الدقة تحت الحد: {metrics['precision']} < 0.95")
    if metrics["overcorrection"] > 0.05:
        errors.append(f"الإفراط فوق الحد: {metrics['overcorrection']} > 0.05")
    if metrics["recall"] < 0.5:
        errors.append(f"الاستدعاء تحت الحد: {metrics['recall']} < 0.5")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="مشغّل تقييم قلم")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="تحقق من صحة الحالات")
    check.add_argument("--sources", type=Path, action="append", default=None)
    check.add_argument("--min-cases", type=int, default=100)

    baseline = sub.add_parser("baseline", help="شغّل محرك القواعد الحتمي")
    baseline.add_argument("--write", type=Path, default=None)
    baseline.add_argument("--assert", dest="assert_path", type=Path, default=None)
    baseline.add_argument("--json", action="store_true", dest="as_json")
    baseline.add_argument("--sources", type=Path, action="append", default=None)
    baseline.add_argument("--min-cases", type=int, default=100)

    run = sub.add_parser("run", help="شغّل وكيلاً خارجياً")
    run.add_argument("--command", required=True)
    run.add_argument("--timeout", type=int, default=120)
    run.add_argument("--write", type=Path, default=None)
    run.add_argument("--json", action="store_true", dest="as_json")
    run.add_argument("--sources", type=Path, action="append", default=None)
    run.add_argument("--min-cases", type=int, default=100)

    args = parser.parse_args()
    sources = load_sources(args.sources or DEFAULT_SOURCES)
    cases = load_cases()

    errors = validate_cases(cases, sources, args.min_cases)
    if errors:
        print("فشل التحقق من الحالات:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1

    if args.command == "check":
        return 0

    results = run_baseline(cases) if args.command == "baseline" else run_external(cases, args.command, args.timeout)
    metrics = summarize(results)

    if args.as_json:
        print(json.dumps({"metrics": metrics, "results": results}, ensure_ascii=False, indent=2))
    else:
        print(render(results, metrics))

    if args.write:
        payload = {
            "schema_version": 1,
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "case_count": len(cases),
            "metrics": metrics,
        }
        args.write.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"\nكُتب: {args.write}")

    if getattr(args, "assert_path", None):
        assert_errors = assert_baseline(metrics, args.assert_path)
        if assert_errors:
            print("\nفشل مقارنة خط الأساس:", file=sys.stderr)
            for error in assert_errors:
                print(f"  - {error}", file=sys.stderr)
            return 1
        print("\nنجحت مقارنة خط الأساس: لا تراجع.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
