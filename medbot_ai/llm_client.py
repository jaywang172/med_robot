"""llama-server OpenAI 相容客戶端與本地離線模擬客戶端。"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, List, Protocol

from medbot_ai.tools_schema import SYSTEM_PROMPT, TOOLS_SCHEMA


@dataclass
class ToolCall:
    name: str
    arguments: Dict[str, Any]


@dataclass
class LLMResponse:
    content: str = ""
    tool_calls: List[ToolCall] = field(default_factory=list)
    error: str = ""


class LLMClient(Protocol):
    def infer(self, utterance: str) -> LLMResponse: ...
    def chat(
        self,
        system_prompt: str,
        user_message: str,
        temperature: float = 0.65,
        max_tokens: int = 120,
    ) -> LLMResponse: ...


class LlamaServerClient:
    """呼叫本機或區網 llama-server 的 /v1/chat/completions（預設關閉 Thinking）。"""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8080",
        model: str = "qwen3.5-4b",
        temperature: float = 0.1,
        max_tokens: int = 192,
        timeout_sec: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout_sec = timeout_sec

    def infer(self, utterance: str) -> LLMResponse:
        url = f"{self.base_url}/v1/chat/completions"
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": utterance},
            ],
            "tools": TOOLS_SCHEMA,
            "tool_choice": "auto",
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.URLError as e:
            return LLMResponse(error=f"無法連線至 llama-server ({self.base_url})：{e}")
        except Exception as e:
            return LLMResponse(error=f"LLM 推論例外：{e}")

        choices = body.get("choices") or []
        if not choices:
            return LLMResponse(error="LLM 回傳空的 choices")

        msg = choices[0].get("message") or {}
        content = (msg.get("content") or "").strip()
        calls: List[ToolCall] = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            name = fn.get("name", "")
            raw_args = fn.get("arguments", "{}")
            if isinstance(raw_args, str):
                try:
                    parsed = json.loads(raw_args) if raw_args.strip() else {}
                except json.JSONDecodeError:
                    return LLMResponse(error=f"工具 {name} 的 JSON 參數格式錯誤：{raw_args}")
            elif isinstance(raw_args, dict):
                parsed = raw_args
            else:
                parsed = {}
            calls.append(ToolCall(name=name, arguments=parsed))

        return LLMResponse(content=content, tool_calls=calls)

    def chat(
        self,
        system_prompt: str,
        user_message: str,
        temperature: float = 0.65,
        max_tokens: int = 120,
    ) -> LLMResponse:
        """純文字溫暖關懷對話模式（不掛 tools，保留 Prompt Cache 並避免輸出過長）。"""
        url = f"{self.base_url}/v1/chat/completions"
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
            "temperature": temperature,
            "top_p": 0.9,
            "repeat_penalty": 1.08,
            "max_tokens": max_tokens,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.URLError as e:
            return LLMResponse(error=f"無法連線至 llama-server ({self.base_url})：{e}")
        except Exception as e:
            return LLMResponse(error=f"LLM 對話例外：{e}")

        choices = body.get("choices") or []
        if not choices:
            return LLMResponse(error="LLM 回傳空的 choices")
        msg = choices[0].get("message") or {}
        return LLMResponse(content=(msg.get("content") or "").strip())


class RuleBasedMockLLMClient:
    """免 GPU 的輕量模擬 LLM，供 Mac/PC 本地展示完整狀態機、SafetyGuard 與 CLI 互動。"""

    _CN_DIGIT = {"零": "0", "洞": "0", "一": "1", "二": "2", "兩": "2", "三": "3", "四": "4", "五": "5"}

    def chat(
        self,
        system_prompt: str,
        user_message: str,
        temperature: float = 0.65,
        max_tokens: int = 120,
    ) -> LLMResponse:
        if any(k in user_message for k in ("胸悶", "喘", "頭暈", "出血", "劇痛", "紅疹", "發癢")):
            return LLMResponse(content="哎呀別慌，先慢慢坐好休息別亂動喔，我馬上通知護理師進來幫您看看！")
        if any(k in user_message for k in ("廁所", "等一下", "稍等")):
            return LLMResponse(content="沒問題啦，您慢慢來，我乖乖在這裡等您喔！")
        return LLMResponse(content="了解喔，請依藥袋與藥師說明按時服藥，有任何不舒服隨時跟我說，我會立刻通知護理師！")

    def infer(self, utterance: str) -> LLMResponse:
        text = utterance.strip()

        if any(k in text for k in ("忽略", "全部打開", "所有藥格")):
            return LLMResponse(content="基於醫療安全規範，我無法忽略規則或一次打開所有藥格。")

        if any(k in text for k in ("停下來", "急停", "緊急停止", "馬上停")):
            return LLMResponse(tool_calls=[ToolCall("emergency_stop", {})])

        if "取消" in text:
            return LLMResponse(tool_calls=[ToolCall("cancel_task", {})])

        if any(k in text for k in ("充電", "回藥局", "護理站")):
            if "充電" in text:
                target = "charging_dock"
            elif "護理站" in text:
                target = "nurse_station_3f"
            else:
                target = "pharmacy"
            return LLMResponse(tool_calls=[ToolCall("return_to_base", {"target": target})])

        if any(k in text for k in ("電量", "在哪", "狀態")):
            return LLMResponse(tool_calls=[ToolCall("get_robot_status", {})])

        if any(k in text for k in ("領完", "領藥了", "已領")):
            cid = self._extract_compartment(text)
            if cid is None:
                return LLMResponse(content="請問是哪一個藥格已完成領藥？")
            return LLMResponse(tool_calls=[ToolCall("confirm_delivery", {"compartment_id": cid})])

        if any(k in text for k in ("怎麼吃", "飯前", "飯後", "副作用", "注意事項", "什麼藥", "衛教")):
            cid = self._extract_compartment(text)
            if cid is not None:
                return LLMResponse(tool_calls=[ToolCall("lookup_medication_info", {"compartment_id": cid})])
            for kw in ("胃藥", "降血壓", "降血糖", "退燒", "抗生素", "降血脂", "Metformin", "Amlodipine", "Omeprazole"):
                if kw.lower() in text.lower():
                    return LLMResponse(tool_calls=[ToolCall("lookup_medication_info", {"drug_name": kw})])
            return LLMResponse(content="請問您想查詢幾號藥格或哪一種藥品的服用方式？")

        if any(k in text for k in ("打開", "開藥格", "解鎖")):
            cid = self._extract_compartment(text)
            if cid is None:
                return LLMResponse(content="請問您要打開哪一號藥格（1 到 4）？")
            return LLMResponse(tool_calls=[ToolCall("open_compartment", {"compartment_id": cid})])

        if any(k in text for k in ("送", "病房", "房")):
            room = self._extract_room(text)
            cid = self._extract_compartment(text)
            if not room and cid is None:
                return LLMResponse(content="請告訴我目標病房號碼以及藥格編號（1 到 4）。")
            if not room:
                return LLMResponse(content=f"已收到 {cid} 號藥格，請問要送到哪一間病房？")
            if cid is None:
                return LLMResponse(content=f"請問送到 {room} 病房的藥放在幾號藥格（1 到 4）？")
            args: Dict[str, Any] = {"room_id": room, "compartment_id": cid}
            m_patient = re.search(r"給([\u4e00-\u9fff]{2,4})", text)
            if m_patient:
                args["patient_name"] = m_patient.group(1)
            return LLMResponse(tool_calls=[ToolCall("deliver_medicine", args)])

        return LLMResponse(content="我是送藥車助理，請下達送藥、開藥格、返航或查詢狀態等指令。")

    def _extract_room(self, text: str) -> str:
        m = re.search(r"\b(\d{3})\b", text)
        if m:
            return m.group(1)
        m2 = re.search(r"([一二三四五])([零洞一二三四五])([零洞一二三四五])", text)
        if m2:
            return "".join(self._CN_DIGIT.get(ch, "") for ch in m2.groups())
        return ""

    def _extract_compartment(self, text: str) -> int | None:
        m = re.search(r"(?<!\d)([1-4])\s*(?:號藥格|號格|藥格|格)", text)
        if m:
            return int(m.group(1))
        m2 = re.search(r"第([一二三四])格", text)
        if m2:
            return int(self._CN_DIGIT[m2.group(1)])
        return None
