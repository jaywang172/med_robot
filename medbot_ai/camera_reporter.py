"""選配鏡頭按需拍照與護理站回報模組。

8GB 記憶體設計要點：
  - 不常駐開啟相機串流、不載入大型 VLM (--mmproj)；僅在需要留存領藥紀錄或病患不適時抓拍 1 張 JPEG 並立即釋放裝置。
  - 支援 camera_enabled 開關（未裝鏡頭或依院方隱私政策關閉時自動略過拍照，不影響文字關懷回報）。
  - 回傳護理站失敗時自動落地備份至 logs/nurse_reports/，確保醫療紀錄不遺失。
"""

from __future__ import annotations

import base64
import json
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol


class CameraCapture(Protocol):
    def capture_jpeg(self, out_path: Path) -> Optional[Path]: ...


class MockCameraCapture:
    """單元測試與無鏡頭環境用的模擬抓拍器（產出極小合法佔位檔）。"""

    def capture_jpeg(self, out_path: Path) -> Optional[Path]:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        # 最小 JPEG header/footer 佔位內容
        out_path.write_bytes(b"\xff\xd8\xff\xe0MOCK_MEDBOT_PHOTO\xff\xd9")
        return out_path


class OnDemandUSBCamera:
    """按需抓拍單張 JPEG（優先用 fswebcam，其次 ffmpeg，最後 OpenCV），拍完立刻釋放鏡頭。"""

    def __init__(self, device: str = "/dev/video0", resolution: str = "640x480") -> None:
        self.device = device
        self.resolution = resolution

    def capture_jpeg(self, out_path: Path) -> Optional[Path]:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if shutil.which("fswebcam"):
            res = subprocess.run(
                ["fswebcam", "-d", self.device, "-r", self.resolution, "--no-banner", "-S", "3", str(out_path)],
                capture_output=True,
                check=False,
            )
            if res.returncode == 0 and out_path.exists():
                return out_path

        if shutil.which("ffmpeg"):
            res = subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-f",
                    "v4l2",
                    "-video_size",
                    self.resolution,
                    "-i",
                    self.device,
                    "-frames:v",
                    "1",
                    str(out_path),
                ],
                capture_output=True,
                check=False,
            )
            if res.returncode == 0 and out_path.exists():
                return out_path

        try:
            import cv2  # type: ignore

            cap = cv2.VideoCapture(self.device)
            try:
                ok, frame = cap.read()
                if ok and frame is not None:
                    cv2.imwrite(str(out_path), frame)
                    return out_path
            finally:
                cap.release()
        except Exception:
            pass

        return None


@dataclass
class PatientCareReport:
    report_id: str
    timestamp: str
    room_id: str
    patient_name: str
    compartment_id: int
    delivery_status: str          # DELIVERED | DEFERRED | ALERT_ONLY
    alert_level: str              # NORMAL | FOLLOW_UP | HIGH_ALERT
    matched_symptoms: List[str] = field(default_factory=list)
    patient_utterance: str = ""
    dialogue_turns: List[Dict[str, str]] = field(default_factory=list)
    handover_summary: str = ""
    robot_summary: str = ""
    photo_filename: str = ""
    photo_base64: str = ""


class NurseStationReporter:
    """將病患關懷摘要、異常警示與（選配）現場照片回傳至護理站，並同步本機留底。"""

    def __init__(
        self,
        endpoint_url: Optional[str] = None,
        archive_dir: Optional[Path] = None,
        timeout_sec: float = 5.0,
    ) -> None:
        self.endpoint_url = endpoint_url.rstrip("/") if endpoint_url else None
        self.archive_dir = Path(archive_dir) if archive_dir else Path("logs/nurse_reports")
        self.timeout_sec = timeout_sec

    def send_report(self, report: PatientCareReport, photo_path: Optional[Path] = None) -> Dict[str, Any]:
        if photo_path and photo_path.exists():
            report.photo_filename = photo_path.name
            report.photo_base64 = base64.b64encode(photo_path.read_bytes()).decode("ascii")

        # 1. 先本機寫入備份，避免院區 Wi-Fi 斷線遺失紀錄
        self.archive_dir.mkdir(parents=True, exist_ok=True)
        local_json = self.archive_dir / f"{report.report_id}.json"
        payload = asdict(report)
        local_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        # 2. 若有設定護理站伺服器位址，POST 回傳
        if not self.endpoint_url:
            return {"delivered_to_station": False, "saved_locally": str(local_json), "note": "未設定遠端護理站位址，已本機歸檔"}

        req = urllib.request.Request(
            f"{self.endpoint_url}/api/reports",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                return {
                    "delivered_to_station": 200 <= resp.status < 300,
                    "http_status": resp.status,
                    "saved_locally": str(local_json),
                }
        except urllib.error.URLError as e:
            return {
                "delivered_to_station": False,
                "error": str(e),
                "saved_locally": str(local_json),
            }


def make_report_id(room_id: str) -> str:
    return f"rep_{time.strftime('%Y%m%d_%H%M%S')}_room{room_id}"
