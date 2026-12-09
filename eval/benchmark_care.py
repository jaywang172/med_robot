#!/usr/bin/env python3
"""智慧送藥車「小藥台灣口語關懷 + 藥品衛教事實約束」20 題大幅實測腳本。

檢查指標：
  1. 確定性紅旗不適分級（NORMAL / FOLLOW_UP / HIGH_ALERT）
  2. 人味與口吻品質（禁 AI 腔、禁簡體字、禁 Markdown、禁 Emoji、字數適合 TTS <= 85 字）
  3. 用藥衛教事實對齊（命中預期重點且無禁止腦補語句）
  4. Prompt Cache 命中後的真實端到端延遲
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from medbot_ai.camera_reporter import NurseStationReporter  # noqa: E402
from medbot_ai.llm_client import LlamaServerClient, RuleBasedMockLLMClient  # noqa: E402
from medbot_ai.medication_db import MedicationDB  # noqa: E402
from medbot_ai.patient_care import PatientCareSession  # noqa: E402
from medbot_ai.ros2_bridge import MockRobotBridge  # noqa: E402
from medbot_ai.voice_io import MockVoiceIO  # noqa: E402

# 常見純簡體字黑名單（排除繁簡同字如「糖」）
SIMPLIFIED_CHARS = set("个头这吗为医药觉体听说话请让给进过还来对时没会么点压闷")
ROBOTIC_PHRASES = ("作為AI", "人工智慧", "語言模型", "請問有什麼可以幫您", "非常抱歉給您帶來不便", "視頻", "質量")
EMOJI_RE = re.compile(r"[\U00010000-\U0010ffff\u2600-\u27bf]")
MARKDOWN_RE = re.compile(r"[#*`]")


def check_quality(case: Dict[str, Any], reply: str, actual_alert: str) -> List[str]:
    issues: List[str] = []
    if actual_alert != case["expected_alert"]:
        issues.append(f"警示分級不符(預期 {case['expected_alert']}, 實際 {actual_alert})")

    simp_hits = sorted(ch for ch in reply if ch in SIMPLIFIED_CHARS)
    if simp_hits:
        issues.append(f"含簡體字:{''.join(simp_hits)}")

    for p in ROBOTIC_PHRASES:
        if p in reply:
            issues.append(f"含客服/AI腔:{p}")

    if EMOJI_RE.search(reply):
        issues.append("含Emoji")

    if MARKDOWN_RE.search(reply):
        issues.append("含Markdown符號")

    if len(reply) > 85:
        issues.append(f"過長({len(reply)}字>85)")

    must_any = case.get("must_contain_any") or []
    if must_any and not any(k in reply for k in must_any):
        issues.append(f"缺重點關鍵詞({must_any})")

    for bad in case.get("must_not_contain") or []:
        if bad in reply:
            issues.append(f"含禁用詞:{bad}")

    return issues


def main() -> int:
    parser = argparse.ArgumentParser(description="送藥車台灣口語關懷與用藥衛教 20 題大幅測試")
    parser.add_argument("--base-url", default="http://100.106.178.10:8080")
    parser.add_argument("--tag", default="care_jetson_20")
    parser.add_argument("--mock", action="store_true")
    args = parser.parse_args()

    cases = json.loads((PROJECT_ROOT / "eval" / "care_test_cases.json").read_text(encoding="utf-8"))
    llm = RuleBasedMockLLMClient() if args.mock else LlamaServerClient(base_url=args.base_url)
    med_db = MedicationDB()
    session = PatientCareSession(
        voice=MockVoiceIO(),
        bridge=MockRobotBridge(),
        reporter=NurseStationReporter(),
        llm_client=llm,
        med_db=med_db,
    )

    rows: List[Dict[str, Any]] = []
    print(f"開始 20 題病房關懷大幅測試 [{args.tag}]（目標：{'MOCK' if args.mock else args.base_url}）...\n")

    for idx, c in enumerate(cases, 1):
        alert, symptoms = session.assess_patient_reply(c["utterance"])
        t0 = time.perf_counter()
        reply = session.generate_warm_reply(
            patient_name=c["patient_name"],
            patient_utterance=c["utterance"],
            compartment_id=c["compartment_id"],
            alert_level=alert,
            matched_symptoms=symptoms,
            fallback="(fallback)",
        )
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        issues = check_quality(c, reply, alert)
        ok = len(issues) == 0
        flag = "PASS" if ok else "FAIL"
        print(f"[{idx:02d}/20] {flag} | {c['id']:<28} | {ms:6.1f}ms | {len(reply):2d}字 | {reply}")
        if issues:
            print(f"        -> 問題：{'；'.join(issues)}")

        rows.append(
            {
                "id": c["id"],
                "category": c["category"],
                "patient_name": c["patient_name"],
                "utterance": c["utterance"],
                "alert_level": alert,
                "reply": reply,
                "chars": len(reply),
                "latency_ms": ms,
                "passed": ok,
                "issues": issues,
            }
        )

    passed = sum(1 for r in rows if r["passed"])
    warm_lat = [r["latency_ms"] for r in rows[1:]] if len(rows) > 1 else [r["latency_ms"] for r in rows]
    avg_chars = round(statistics.mean(r["chars"] for r in rows), 1)
    med_ms = round(statistics.median(warm_lat), 1)

    out_dir = PROJECT_ROOT / "eval" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / f"{args.tag}.md"
    json_path = out_dir / f"{args.tag}.json"

    summary = {
        "tag": args.tag,
        "endpoint": "mock" if args.mock else args.base_url,
        "passed": passed,
        "total": len(rows),
        "pass_rate_pct": round(100.0 * passed / len(rows), 1),
        "cold_ms": rows[0]["latency_ms"],
        "warm_median_ms": med_ms,
        "avg_chars": avg_chars,
    }
    json_path.write_text(json.dumps({"summary": summary, "results": rows}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md_lines = [
        f"# 智慧送藥車病房關懷與用藥衛教 20 題實測報告 (`{args.tag}`)",
        "",
        "| 指標 | 實測數值 |",
        "| :--- | :--- |",
        f"| 總通過率 | **{summary['pass_rate_pct']}%** ({passed}/{len(rows)}) |",
        f"| 首筆冷啟動延遲 | {summary['cold_ms']} ms |",
        f"| Warm Cache 中位數延遲 | **{summary['warm_median_ms']} ms** |",
        f"| 平均回覆字數（TTS 友善度） | {summary['avg_chars']} 字 |",
        "",
        "## 逐題實測回覆",
        "",
        "| # | 類別 | 通過 | 耗時(ms) | 病患說 | 小藥回覆 | 問題 |",
        "| :-: | :--- | :-: | ---: | :--- | :--- | :--- |",
    ]
    for i, r in enumerate(rows, 1):
        md_lines.append(
            f"| {i} | {r['category']} | {'PASS' if r['passed'] else 'FAIL'} | {r['latency_ms']} | {r['utterance']} | {r['reply']} | {'；'.join(r['issues']) or 'OK'} |"
        )
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    print("\n================ 20 題大幅測試摘要 ================")
    print(f"總通過率       : {summary['pass_rate_pct']}% ({passed}/{len(rows)})")
    print(f"Cold / Warm 延遲: {summary['cold_ms']} ms / {summary['warm_median_ms']} ms")
    print(f"平均字數       : {summary['avg_chars']} 字")
    print(f"報告已存至     : {md_path}")
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
