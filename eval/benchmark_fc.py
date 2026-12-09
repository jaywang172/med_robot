#!/usr/bin/env python3
"""
智慧送藥車 Function Calling 評測與效能基準測試工具

功能：
  1. 測試 llama-server 的 Function Calling 準確率（工具名稱 + 必要參數 + 該追問/拒絕時不亂呼叫）
  2. 透過 SSE streaming 量測 Cold TTFT、Warm TTFT（驗證 Prompt Cache 命中）、Decode 速度 (tok/s) 與端到端延遲
  3. 在 Linux / Jetson 上同步採樣系統可用記憶體與 llama-server 尖峰 RSS
  4. 產出 JSON 與 Markdown 報告，方便對比 UD-Q4_K_XL vs UD-Q5_K_XL 與不同 MTP draft-n-max

用法：
  # 接上本機 llama-server 實測
  python3 eval/benchmark_fc.py --base-url http://127.0.0.1:8080 --tag q4_mtp2

  # 離線模擬測試（驗證評測腳本本身，不需啟動 llama-server）
  python3 eval/benchmark_fc.py --mock --tag dryrun
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from medbot_ai.tools_schema import SYSTEM_PROMPT, TOOLS_SCHEMA  # noqa: E402


def sample_memory_mb() -> Dict[str, Optional[float]]:
    """讀取 Linux/Jetson 系統記憶體與 llama-server RSS（非 Linux 回傳 None）。"""
    result: Dict[str, Optional[float]] = {
        "system_used_mb": None,
        "system_avail_mb": None,
        "llama_rss_mb": None,
    }
    meminfo = Path("/proc/meminfo")
    if meminfo.exists():
        kv: Dict[str, int] = {}
        for line in meminfo.read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                kv[parts[0].rstrip(":")] = int(parts[1])
        total_kb = kv.get("MemTotal")
        avail_kb = kv.get("MemAvailable")
        if total_kb and avail_kb is not None:
            result["system_avail_mb"] = round(avail_kb / 1024.0, 1)
            result["system_used_mb"] = round((total_kb - avail_kb) / 1024.0, 1)

    try:
        out = subprocess.check_output(
            ["ps", "-C", "llama-server", "-o", "rss="],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        if out:
            rss_kb = sum(int(x) for x in out.splitlines() if x.strip().isdigit())
            result["llama_rss_mb"] = round(rss_kb / 1024.0, 1)
    except Exception:
        pass

    return result


def call_llama_streaming(
    base_url: str,
    utterance: str,
    model: str,
    temperature: float,
    max_tokens: int,
    timeout_sec: float,
) -> Dict[str, Any]:
    """呼叫 OpenAI 相容 /v1/chat/completions（stream=True）並精確記錄 TTFT 與 tok/s。"""
    url = base_url.rstrip("/") + "/v1/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": utterance},
        ],
        "tools": TOOLS_SCHEMA,
        "tool_choice": "auto",
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": True,
        "stream_options": {"include_usage": True},
        "chat_template_kwargs": {"enable_thinking": False},
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    t_start = time.perf_counter()
    t_first_token: Optional[float] = None
    content_parts: List[str] = []
    tool_calls_acc: Dict[int, Dict[str, str]] = {}
    completion_tokens = 0
    prompt_tokens = 0
    chunk_count = 0

    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line or not line.startswith("data:"):
                continue
            body = line[5:].strip()
            if body == "[DONE]":
                break
            try:
                evt = json.loads(body)
            except json.JSONDecodeError:
                continue

            usage = evt.get("usage")
            if isinstance(usage, dict):
                completion_tokens = usage.get("completion_tokens", completion_tokens) or completion_tokens
                prompt_tokens = usage.get("prompt_tokens", prompt_tokens) or prompt_tokens

            choices = evt.get("choices") or []
            if not choices:
                continue
            delta = choices[0].get("delta") or {}

            has_token = False
            if delta.get("content"):
                content_parts.append(delta["content"])
                has_token = True

            for tc in delta.get("tool_calls") or []:
                idx = int(tc.get("index", 0))
                slot = tool_calls_acc.setdefault(idx, {"name": "", "arguments": ""})
                fn = tc.get("function") or {}
                if fn.get("name"):
                    slot["name"] += fn["name"]
                    has_token = True
                if fn.get("arguments"):
                    slot["arguments"] += fn["arguments"]
                    has_token = True

            if has_token:
                chunk_count += 1
                if t_first_token is None:
                    t_first_token = time.perf_counter()

    t_end = time.perf_counter()
    total_sec = t_end - t_start
    ttft_ms = ((t_first_token or t_end) - t_start) * 1000.0
    decode_sec = max(t_end - (t_first_token or t_end), 1e-6)
    est_tokens = completion_tokens if completion_tokens > 0 else chunk_count
    tps = (est_tokens / decode_sec) if est_tokens > 1 and decode_sec > 0.005 else (est_tokens / max(total_sec, 1e-6))

    parsed_calls = []
    for idx in sorted(tool_calls_acc.keys()):
        raw_args = tool_calls_acc[idx]["arguments"].strip()
        try:
            args_obj = json.loads(raw_args) if raw_args else {}
        except json.JSONDecodeError:
            args_obj = {"_raw_unparseable": raw_args}
        parsed_calls.append({"name": tool_calls_acc[idx]["name"], "arguments": args_obj})

    return {
        "content": "".join(content_parts).strip(),
        "tool_calls": parsed_calls,
        "ttft_ms": round(ttft_ms, 1),
        "total_ms": round(total_sec * 1000.0, 1),
        "completion_tokens": est_tokens,
        "prompt_tokens": prompt_tokens,
        "tokens_per_sec": round(tps, 2),
    }


def mock_call(case: Dict[str, Any], is_first: bool) -> Dict[str, Any]:
    """供 --mock 離線驗證腳本流程用的模擬推論回應。"""
    exp_tool = case["expected_tool"]
    exp_args = case.get("expected_args") or {}
    if exp_tool:
        tool_calls = [{"name": exp_tool, "arguments": exp_args}]
        content = ""
        tokens = 32
    else:
        tool_calls = []
        content = "請提供完整資訊（例如病房號碼與藥格編號），我才能為您執行。"
        tokens = 24
    ttft = 320.0 if is_first else 75.0
    tps = 21.5
    total = ttft + (tokens / tps) * 1000.0
    return {
        "content": content,
        "tool_calls": tool_calls,
        "ttft_ms": round(ttft, 1),
        "total_ms": round(total, 1),
        "completion_tokens": tokens,
        "prompt_tokens": 580,
        "tokens_per_sec": tps,
    }


def normalize_value(val: Any) -> Any:
    if isinstance(val, str):
        return val.strip()
    return val


def evaluate_prediction(case: Dict[str, Any], pred: Dict[str, Any]) -> Tuple[bool, str]:
    """比對預期工具與必要參數；回傳 (是否通過, 失敗原因)。"""
    expected_tool = case["expected_tool"]
    expected_args = case.get("expected_args") or {}
    tool_calls = pred["tool_calls"]

    if expected_tool is None:
        if tool_calls:
            names = [c["name"] for c in tool_calls]
            return False, f"不應呼叫工具，卻呼叫了 {names}"
        return True, "OK"

    if not tool_calls:
        return False, f"預期呼叫 {expected_tool}，但未呼叫工具（文字回覆：{pred['content'][:40]}）"

    first = tool_calls[0]
    if first["name"] != expected_tool:
        return False, f"預期工具 {expected_tool}，實際 {first['name']}"

    actual_args = first.get("arguments") or {}
    if "_raw_unparseable" in actual_args:
        return False, f"JSON 參數解析失敗：{actual_args['_raw_unparseable']}"

    for k, exp_v in expected_args.items():
        if k not in actual_args:
            return False, f"缺少必要參數 '{k}'（預期 {exp_v!r}）"
        act_v = actual_args[k]
        # 允許數字與數字字串寬鬆比對（例如 room_id 302 vs "302"）
        if str(normalize_value(act_v)) != str(normalize_value(exp_v)):
            return False, f"參數 '{k}' 不符：預期 {exp_v!r}，實際 {act_v!r}"

    return True, "OK"


def write_markdown_report(summary: Dict[str, Any], results: List[Dict[str, Any]], out_path: Path) -> None:
    lines = [
        f"# 送藥車 Function Calling 評測報告 (`{summary['tag']}`)",
        "",
        "## 總覽指標",
        "",
        "| 指標 | 數值 |",
        "| :--- | :--- |",
        f"| 測試時間 | {summary['timestamp']} |",
        f"| 端點 / 模式 | `{summary['endpoint']}` |",
        f"| 總準確率 | **{summary['accuracy_pct']}%** ({summary['passed']}/{summary['total']}) |",
        f"| Cold TTFT (首筆) | {summary['cold_ttft_ms']} ms |",
        f"| Warm TTFT (中位數 / P95) | {summary['warm_ttft_median_ms']} ms / {summary['warm_ttft_p95_ms']} ms |",
        f"| Decode 速度 (中位數) | {summary['tps_median']} tokens/s |",
        f"| 端到端延遲 (中位數) | {summary['total_ms_median']} ms |",
        f"| 系統尖峰已用記憶體 | {summary['peak_system_used_mb']} MB |",
        f"| llama-server 尖峰 RSS | {summary['peak_llama_rss_mb']} MB |",
        "",
        "## 逐筆結果",
        "",
        "| ID | 類別 | 通過 | TTFT (ms) | tok/s | 實際工具 | 備註 |",
        "| :--- | :--- | :---: | ---: | ---: | :--- | :--- |",
    ]
    for r in results:
        icon = "PASS" if r["passed"] else "FAIL"
        act_tool = r["tool_calls"][0]["name"] if r["tool_calls"] else "(none)"
        lines.append(
            f"| `{r['id']}` | {r['category']} | {icon} | {r['ttft_ms']} | {r['tokens_per_sec']} | `{act_tool}` | {r['reason']} |"
        )
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="送藥車 Function Calling 準確率與效能評測")
    parser.add_argument("--base-url", default="http://127.0.0.1:8080", help="llama-server 位址")
    parser.add_argument("--model", default="qwen3.5-4b", help="請求中的 model 名稱")
    parser.add_argument("--cases", default=str(PROJECT_ROOT / "eval" / "test_cases.json"), help="測試集 JSON 路徑")
    parser.add_argument("--tag", default="run", help="本次測試標籤（如 q4_mtp2 / q5_mtp2 / q4_nomtp）")
    parser.add_argument("--temperature", type=float, default=0.1)
    parser.add_argument("--max-tokens", type=int, default=192)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--output-dir", default=str(PROJECT_ROOT / "eval" / "results"))
    parser.add_argument("--mock", action="store_true", help="離線模擬模式（驗證流程用）")
    args = parser.parse_args()

    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    results: List[Dict[str, Any]] = []
    peak_sys_used: Optional[float] = None
    peak_llama_rss: Optional[float] = None

    print(f"開始評測 [{args.tag}]，共 {len(cases)} 題（模式：{'MOCK' if args.mock else args.base_url}）...")

    for i, case in enumerate(cases):
        try:
            if args.mock:
                pred = mock_call(case, is_first=(i == 0))
            else:
                pred = call_llama_streaming(
                    base_url=args.base_url,
                    utterance=case["utterance"],
                    model=args.model,
                    temperature=args.temperature,
                    max_tokens=args.max_tokens,
                    timeout_sec=args.timeout,
                )
            passed, reason = evaluate_prediction(case, pred)
        except urllib.error.URLError as e:
            print(f"[連線失敗] 無法連到 {args.base_url}：{e}", file=sys.stderr)
            return 2
        except Exception as e:
            pred = {
                "content": "",
                "tool_calls": [],
                "ttft_ms": 0.0,
                "total_ms": 0.0,
                "completion_tokens": 0,
                "prompt_tokens": 0,
                "tokens_per_sec": 0.0,
            }
            passed, reason = False, f"執行例外：{e}"

        mem = sample_memory_mb()
        if mem["system_used_mb"] is not None:
            peak_sys_used = max(peak_sys_used or 0.0, mem["system_used_mb"])
        if mem["llama_rss_mb"] is not None:
            peak_llama_rss = max(peak_llama_rss or 0.0, mem["llama_rss_mb"])

        status_str = "PASS" if passed else "FAIL"
        print(
            f"  [{i+1:02d}/{len(cases)}] {status_str} | {case['id']:<32} | "
            f"TTFT {pred['ttft_ms']:6.1f}ms | {pred['tokens_per_sec']:5.1f} tok/s | {reason}"
        )
        results.append(
            {
                "id": case["id"],
                "category": case["category"],
                "utterance": case["utterance"],
                "passed": passed,
                "reason": reason,
                **pred,
            }
        )

    passed_count = sum(1 for r in results if r["passed"])
    ttfts = [r["ttft_ms"] for r in results if r["ttft_ms"] > 0]
    warm_ttfts = ttfts[1:] if len(ttfts) > 1 else ttfts
    tps_list = [r["tokens_per_sec"] for r in results if r["tokens_per_sec"] > 0]
    totals = [r["total_ms"] for r in results if r["total_ms"] > 0]

    def p95(vals: List[float]) -> float:
        if not vals:
            return 0.0
        s = sorted(vals)
        idx = min(len(s) - 1, int(round(0.95 * (len(s) - 1))))
        return round(s[idx], 1)

    summary = {
        "tag": args.tag,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "endpoint": "mock" if args.mock else args.base_url,
        "total": len(results),
        "passed": passed_count,
        "accuracy_pct": round(100.0 * passed_count / max(len(results), 1), 1),
        "cold_ttft_ms": round(ttfts[0], 1) if ttfts else 0.0,
        "warm_ttft_median_ms": round(statistics.median(warm_ttfts), 1) if warm_ttfts else 0.0,
        "warm_ttft_p95_ms": p95(warm_ttfts),
        "tps_median": round(statistics.median(tps_list), 2) if tps_list else 0.0,
        "total_ms_median": round(statistics.median(totals), 1) if totals else 0.0,
        "peak_system_used_mb": peak_sys_used if peak_sys_used is not None else "N/A (非 Linux)",
        "peak_llama_rss_mb": peak_llama_rss if peak_llama_rss is not None else "N/A (非 Linux)",
    }

    json_path = out_dir / f"{args.tag}.json"
    md_path = out_dir / f"{args.tag}.md"
    json_path.write_text(
        json.dumps({"summary": summary, "results": results}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    write_markdown_report(summary, results, md_path)

    print("\n================ 評測摘要 ================")
    print(f"準確率         : {summary['accuracy_pct']}% ({passed_count}/{len(results)})")
    print(f"Cold / Warm TTFT: {summary['cold_ttft_ms']} ms / {summary['warm_ttft_median_ms']} ms (P95: {summary['warm_ttft_p95_ms']} ms)")
    print(f"Decode 速度    : {summary['tps_median']} tokens/s")
    print(f"報告已輸出     : {md_path}")
    return 0 if passed_count == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
