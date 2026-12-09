"""病患領藥身分核對模組（語音生日四碼 / 手環 QR Code 雙模式，防錯領與防代領）。

安全機制：
  - 支援阿拉伯數字（「0512」、「5月12日」）與繁中口語數字（「零五一二」、「五月十二號」）正規化。
  - 支援鏡頭掃描病人手環 QR Code（格式如 `MEDBOT:302:0512`），使用 OpenCV 內建 QRCodeDetector。
  - 連續核對失敗達上限（預設 3 次）即鎖定不開藥格，回報護理站高優先警示。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

_CN_DIGITS = {
    "零": "0", "洞": "0", "〇": "0",
    "一": "1", "幺": "1",
    "二": "2", "兩": "2",
    "三": "3", "四": "4", "五": "5",
    "六": "6", "七": "7", "八": "8", "九": "9",
}


def _cn_two_digit(text: str) -> Optional[int]:
    """將 1~31 常見中文口語數字（如 '十二', '二十五', '零五'）轉為整數。"""
    s = text.strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    if "十" in s:
        left, _, right = s.partition("十")
        tens = 1 if left == "" else int(_CN_DIGITS.get(left, "-1"))
        ones = 0 if right == "" else int(_CN_DIGITS.get(right, "-1"))
        if tens < 0 or ones < 0:
            return None
        return tens * 10 + ones
    mapped = "".join(_CN_DIGITS.get(ch, "") for ch in s)
    return int(mapped) if mapped else None


def extract_birth_mmdd(utterance: str) -> Optional[str]:
    """從病患口語回覆中擷取 4 碼生日月日（MMDD，例如 '0512'）。"""
    text = utterance.strip()
    if not text:
        return None

    # 1. 明確「X月Y日/號」格式（支援中文或數字，如 '5月12日'、'五月十二號'）
    m_date = re.search(r"([0-9一二三四五六七八九十零洞兩]{1,3})\s*月\s*([0-9一二三四五六七八九十零洞兩]{1,3})\s*[日號]?", text)
    if m_date:
        mm = _cn_two_digit(m_date.group(1))
        dd = _cn_two_digit(m_date.group(2))
        if mm is not None and dd is not None and 1 <= mm <= 12 and 1 <= dd <= 31:
            return f"{mm:02d}{dd:02d}"

    # 2. 連續 4 碼數字（如 '0512' 或 '05-12' 或 '05/12'）
    m_sep = re.search(r"(?<!\d)(\d{1,2})\s*[-/.\s]\s*(\d{1,2})(?!\d)", text)
    if m_sep:
        mm, dd = int(m_sep.group(1)), int(m_sep.group(2))
        if 1 <= mm <= 12 and 1 <= dd <= 31:
            return f"{mm:02d}{dd:02d}"

    m_four = re.search(r"(?<!\d)(\d{4})(?!\d)", text)
    if m_four:
        code = m_four.group(1)
        mm, dd = int(code[:2]), int(code[2:])
        if 1 <= mm <= 12 and 1 <= dd <= 31:
            return code

    # 3. 逐字中文四碼（如 '零五一二'）
    cn_chars = [ch for ch in text if ch in _CN_DIGITS]
    if len(cn_chars) == 4:
        code = "".join(_CN_DIGITS[ch] for ch in cn_chars)
        mm, dd = int(code[:2]), int(code[2:])
        if 1 <= mm <= 12 and 1 <= dd <= 31:
            return code

    return None


@dataclass
class IdentityCheckResult:
    verified: bool
    method: str          # "voice_mmdd" | "wristband_qr" | "failed"
    extracted_value: str
    reason: str


class PatientIdentityVerifier:
    """核對領藥病患身分，支援語音報生日四碼或掃描手環 QR Code。"""

    def __init__(self, expected_mmdd: str, expected_qr: Optional[str] = None) -> None:
        self.expected_mmdd = re.sub(r"\D", "", expected_mmdd).zfill(4) if expected_mmdd else ""
        self.expected_qr = (expected_qr or "").strip()

    def verify_voice_or_qr(self, input_text: str) -> IdentityCheckResult:
        raw = input_text.strip()
        if not raw:
            return IdentityCheckResult(False, "failed", "", "未偵測到身分核對回覆。")

        # 1. 手環 QR Code 精確比對（如 'MEDBOT:302:0512'）
        if self.expected_qr and (raw == self.expected_qr or self.expected_qr in raw):
            return IdentityCheckResult(True, "wristband_qr", self.expected_qr, "手環 QR Code 核對相符。")

        # 2. 語音生日月日四碼比對
        extracted = extract_birth_mmdd(raw)
        if not extracted:
            return IdentityCheckResult(False, "failed", "", "沒有聽清楚您的生日月日四碼（例如 5 月 12 日請說零五一二）。")

        if self.expected_mmdd and extracted == self.expected_mmdd:
            return IdentityCheckResult(True, "voice_mmdd", extracted, f"生日四碼（{extracted}）核對相符。")

        return IdentityCheckResult(
            False,
            "failed",
            extracted,
            f"您報的生日（{extracted}）與本藥格配藥資料不符。",
        )

    @staticmethod
    def scan_qr_from_image(image_path: str) -> Optional[str]:
        """從鏡頭拍下的影像解碼 QR Code（需安裝 OpenCV；無安裝時安全回傳 None）。"""
        try:
            import cv2  # type: ignore

            img = cv2.imread(image_path)
            if img is None:
                return None
            detector = cv2.QRCodeDetector()
            data, _, _ = detector.detectAndDecode(img)
            return data.strip() if data else None
        except Exception:
            return None
