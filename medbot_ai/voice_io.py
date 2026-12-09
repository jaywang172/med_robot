"""送藥車本機離線語音層（STT: SenseVoice int8 / TTS: Matcha 或 VITS via sherpa-onnx）。

設計原則：
  - STT 與 TTS 皆在 CPU 執行（provider="cpu"），避免跟 llama-server 搶 Jetson 8GB GPU 緩衝空間。
  - 採用延遲載入（lazy import sherpa_onnx），無安裝音訊套件的開發機也可直接用 MockVoiceIO 測試。
"""

from __future__ import annotations

import array
import math
import shutil
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Optional, Protocol


class VoiceIO(Protocol):
    def speak(self, text: str) -> None: ...
    def listen(self, prompt_hint: str = "") -> str: ...


class MockVoiceIO:
    """本地開發與單元測試用的模擬語音介面。"""

    def __init__(self, scripted_replies: Optional[list[str]] = None) -> None:
        self.spoken: list[str] = []
        self._replies = list(scripted_replies or [])

    def speak(self, text: str) -> None:
        self.spoken.append(text)

    def listen(self, prompt_hint: str = "") -> str:
        if self._replies:
            return self._replies.pop(0)
        return input(f"[模擬病患語音 {prompt_hint}] > ").strip()


class SherpaOnnxVoiceIO:
    """Jetson 本機離線 STT (SenseVoice int8, 228MB) + TTS (Matcha/VITS, ~120MB) + VAD 自動斷句與防回音。

    特點：
      - 半雙工防回音鎖（_audio_lock + 播報後 350ms 尾音冷卻），TTS 播報期間絕不收音。
      - 支援 VAD 自動偵測人聲起訖（有 Silero VAD ONNX 時優先用 Silero，否則用輕量 RMS 能量 VAD），
        講完停頓 0.7 秒自動送辨識，無需固定死等 5 秒。
    """

    def __init__(
        self,
        stt_dir: Path,
        tts_dir: Path,
        tts_type: str = "matcha",  # "matcha" | "vits"
        vad_model_path: Optional[Path] = None,
        num_threads: int = 2,
        max_record_seconds: int = 10,
        silence_stop_sec: float = 0.7,
        echo_cooldown_sec: float = 0.35,
        energy_threshold: float = 450.0,
        alsa_device: str = "default",
    ) -> None:
        self.stt_dir = Path(stt_dir)
        self.tts_dir = Path(tts_dir)
        self.tts_type = tts_type
        self.vad_model_path = Path(vad_model_path) if vad_model_path else (self.stt_dir.parent / "silero_vad.onnx")
        self.num_threads = num_threads
        self.max_record_seconds = max_record_seconds
        self.silence_stop_sec = silence_stop_sec
        self.echo_cooldown_sec = echo_cooldown_sec
        self.energy_threshold = energy_threshold
        self.alsa_device = alsa_device
        self._audio_lock = threading.Lock()
        self._last_speak_end = 0.0
        self._recognizer = None
        self._tts = None
        self._vad = None

    def _ensure_vad(self):
        if self._vad is not None or not self.vad_model_path.exists():
            return self._vad
        try:
            import sherpa_onnx  # type: ignore

            cfg = sherpa_onnx.VadModelConfig()
            cfg.silero_vad.model = str(self.vad_model_path)
            cfg.silero_vad.min_silence_duration = self.silence_stop_sec
            cfg.silero_vad.min_speech_duration = 0.25
            cfg.sample_rate = 16000
            self._vad = sherpa_onnx.VoiceActivityDetector(cfg, buffer_size_in_seconds=self.max_record_seconds)
        except Exception:
            self._vad = None
        return self._vad

    def _ensure_stt(self):
        if self._recognizer is not None:
            return self._recognizer
        try:
            import sherpa_onnx  # type: ignore
        except ImportError as exc:
            raise RuntimeError("請先安裝 sherpa-onnx：`pip install sherpa-onnx soundfile`") from exc

        model_path = self.stt_dir / "model.int8.onnx"
        tokens_path = self.stt_dir / "tokens.txt"
        self._recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(model_path),
            tokens=str(tokens_path),
            num_threads=self.num_threads,
            use_itn=True,
            provider="cpu",
        )
        return self._recognizer

    def _ensure_tts(self):
        if self._tts is not None:
            return self._tts
        try:
            import sherpa_onnx  # type: ignore
        except ImportError as exc:
            raise RuntimeError("請先安裝 sherpa-onnx：`pip install sherpa-onnx soundfile`") from exc

        if self.tts_type == "matcha":
            tts_config = sherpa_onnx.OfflineTtsConfig(
                model=sherpa_onnx.OfflineTtsModelConfig(
                    matcha=sherpa_onnx.OfflineTtsMatchaModelConfig(
                        acoustic_model=str(self.tts_dir / "model-steps-3.onnx"),
                        vocoder=str(self.tts_dir / "vocos-22khz-univ.onnx"),
                        lexicon=str(self.tts_dir / "lexicon.txt"),
                        tokens=str(self.tts_dir / "tokens.txt"),
                        dict_dir=str(self.tts_dir / "dict"),
                    ),
                    num_threads=self.num_threads,
                    provider="cpu",
                ),
                rule_fsts=",".join(
                    str(p)
                    for p in (
                        self.tts_dir / "phone.fst",
                        self.tts_dir / "date.fst",
                        self.tts_dir / "number.fst",
                    )
                    if p.exists()
                ),
            )
        else:
            tts_config = sherpa_onnx.OfflineTtsConfig(
                model=sherpa_onnx.OfflineTtsModelConfig(
                    vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                        model=str(self.tts_dir / "model.onnx"),
                        lexicon=str(self.tts_dir / "lexicon.txt"),
                        tokens=str(self.tts_dir / "tokens.txt"),
                        dict_dir=str(self.tts_dir / "dict"),
                    ),
                    num_threads=self.num_threads,
                    provider="cpu",
                )
            )
        self._tts = sherpa_onnx.OfflineTts(tts_config)
        return self._tts

    @staticmethod
    def _write_pcm16_wav(out_path: Path, samples: list[float], sample_rate: int) -> None:
        pcm = array.array("h", (max(-32768, min(32767, int(s * 32767.0))) for s in samples))
        with wave.open(str(out_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(int(sample_rate))
            wf.writeframes(pcm.tobytes())

    @staticmethod
    def _read_pcm16_wav(wav_path: Path) -> tuple[list[float], int]:
        with wave.open(str(wav_path), "rb") as wf:
            nch = wf.getnchannels()
            sr = wf.getframerate()
            raw = wf.readframes(wf.getnframes())
        pcm = array.array("h")
        pcm.frombytes(raw)
        if nch > 1:
            pcm = pcm[::nch]
        return [s / 32768.0 for s in pcm], sr

    def speak(self, text: str) -> None:
        """文字轉語音並透過 aplay 播放（持半雙工鎖避免錄到自己聲音，純標準函式庫寫 WAV）。"""
        print(f"[TTS 播報] {text}")
        if not self.tts_dir.exists():
            return

        with self._audio_lock:
            tts = self._ensure_tts()
            audio = tts.generate(text, sid=0, speed=1.0)
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=True) as tmp:
                self._write_pcm16_wav(Path(tmp.name), audio.samples, audio.sample_rate)
                if shutil.which("aplay"):
                    subprocess.run(["aplay", "-q", "-D", self.alsa_device, tmp.name], check=False)
            self._last_speak_end = time.monotonic()

    @staticmethod
    def _chunk_rms(pcm_bytes: bytes) -> float:
        samples = array.array("h")
        samples.frombytes(pcm_bytes)
        if not samples:
            return 0.0
        mean_sq = sum(s * s for s in samples) / len(samples)
        return math.sqrt(mean_sq)

    def _record_until_silence(self, out_wav: Path) -> bool:
        """串流錄音：偵測人聲開始，停頓 silence_stop_sec 後自動截斷（防回音冷卻）。"""
        since_speak = time.monotonic() - self._last_speak_end
        if since_speak < self.echo_cooldown_sec:
            time.sleep(self.echo_cooldown_sec - since_speak)

        sample_rate = 16000
        chunk_ms = 100
        chunk_frames = int(sample_rate * chunk_ms / 1000)
        chunk_bytes = chunk_frames * 2  # 16-bit mono

        proc = subprocess.Popen(
            [
                "arecord",
                "-q",
                "-D",
                self.alsa_device,
                "-f",
                "S16_LE",
                "-r",
                str(sample_rate),
                "-c",
                "1",
                "-t",
                "raw",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )

        vad = self._ensure_vad()
        if vad is not None:
            vad.reset()

        collected = bytearray()
        speech_started = False
        silence_chunks = 0
        max_chunks = int(self.max_record_seconds * 1000 / chunk_ms)
        stop_silence_chunks = max(1, int(self.silence_stop_sec * 1000 / chunk_ms))

        try:
            assert proc.stdout is not None
            for _ in range(max_chunks):
                buf = proc.stdout.read(chunk_bytes)
                if not buf or len(buf) < chunk_bytes:
                    break

                is_speech = False
                if vad is not None:
                    arr = array.array("h")
                    arr.frombytes(buf)
                    floats = [s / 32768.0 for s in arr]
                    vad.accept_waveform(floats)
                    is_speech = vad.is_speech_detected()
                else:
                    is_speech = self._chunk_rms(buf) >= self.energy_threshold

                if is_speech:
                    speech_started = True
                    silence_chunks = 0
                    collected.extend(buf)
                elif speech_started:
                    collected.extend(buf)
                    silence_chunks += 1
                    if silence_chunks >= stop_silence_chunks:
                        break
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                proc.kill()

        if not collected:
            return False

        with wave.open(str(out_wav), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(bytes(collected))
        return True

    def transcribe_wav(self, wav_path: Path) -> str:
        """將 16kHz 單聲道 WAV 檔轉成繁/簡中文文字（純標準函式庫讀 WAV）。"""
        samples, sample_rate = self._read_pcm16_wav(wav_path)
        rec = self._ensure_stt()
        stream = rec.create_stream()
        stream.accept_waveform(sample_rate, samples)
        rec.decode_stream(stream)
        return stream.result.text.strip()

    def listen(self, prompt_hint: str = "") -> str:
        """以半雙工鎖＋VAD 自動斷句錄音，並交給 SenseVoice int8 辨識。"""
        if not shutil.which("arecord"):
            raise RuntimeError("找不到 arecord，請安裝 alsa-utils 或改用 MockVoiceIO。")
        with self._audio_lock:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=True) as tmp:
                wav_path = Path(tmp.name)
                if not self._record_until_silence(wav_path):
                    return ""
                return self.transcribe_wav(wav_path)
