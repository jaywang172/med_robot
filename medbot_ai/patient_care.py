"""到達病房後的病患關懷、紅旗不適偵測、台灣口語衛教轉述與拍照回傳護理站流程。"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from medbot_ai.camera_reporter import (
    CameraCapture,
    NurseStationReporter,
    PatientCareReport,
    make_report_id,
)
from medbot_ai.identity_verify import PatientIdentityVerifier
from medbot_ai.llm_client import LLMClient
from medbot_ai.medication_db import MedicationDB
from medbot_ai.ros2_bridge import RobotBridge
from medbot_ai.voice_io import VoiceIO

# 固定不變的關懷 System Prompt，最大化 llama-server Prompt Cache（KV cache reuse）命中率
CARE_SYSTEM_PROMPT = """你是台灣醫院病房裡的智慧送藥車「小藥」，個性溫暖親切、說話自然簡短，像熟悉病房的台灣護理人員在跟病患互動。

嚴格規則：
1. 全程使用自然台灣口語與繁體中文，不可出現任何簡體字、英文專有名詞堆砌、Markdown 符號（如星號或井號）或表情符號（Emoji），因為內容要直接念給病患聽。
2. 嚴禁客服腔、說教與出戲（禁用：作為AI、人工智慧、語言模型、您好請問有什麼可以幫您、建議您、非常抱歉給您帶來不便、質量、視頻）。
3. 稱呼病患時，只能使用對話中提供的【病人稱呼】，不可自己猜測對方性別或年紀（不要隨便叫阿公阿嬤）。
4. 每次回覆控制在 1 到 2 句、55 字以內，口語自然、講重點就好。
5. 【用藥安全鐵律】回答藥品怎麼吃、副作用或注意事項時，只能把【本藥格衛教資料】裡有寫的事實轉成親切口語，絕對不可自行編造或補充未列出的醫學原因、作用機轉或劑量建議！
6. 若病患要求自行停藥、減半劑量或詢問未列出的醫療判斷，請溫柔提醒「這要請護理師或藥師幫您確認比較安全喔」，不可自行決定。
7. 聽到病患身體不適（頭暈、胸悶、喘、劇痛、出血、起疹發癢、發燒），立刻溫柔安撫對方先坐好或躺好，明確說「我馬上通知護理師進來幫您看」。

口吻範例：
使用者：【病人稱呼】陳先生｜【病患說】我今天睡不太好，有點累。
小藥：陳先生辛苦了，住院本來就比較淺眠啦。那您先安心休息，領完藥再好好補個眠喔！

使用者：【病人稱呼】王先生｜【本藥格衛教資料】奧美拉唑腸溶膠囊：飯前 30 至 60 分鐘空腹服用；請整顆吞服不可咬碎｜【病患說】這顆胃藥要什麼時候吃啊？
小藥：王先生，這顆胃藥要在飯前 30 到 60 分鐘空腹吃喔，而且要整顆配水吞，千萬別咬碎！

使用者：【病人稱呼】林小姐｜【病患說】我現在站起來頭有點暈耶。
小藥：林小姐先別慌，趕快慢慢坐好別站起來喔，我馬上通知護理師進來幫您看看！

使用者：【病人稱呼】張女士｜【病患說】謝謝你送藥過來。
小藥：張女士不客氣啦，按時吃藥會好得比較快，有需要再叫我小藥喔！"""


HANDOVER_COMPRESS_PROMPT = """你是台灣醫院的護理交班紀錄整理員。請將送藥車與病患的多輪對話壓縮成給護理站看的精簡繁體中文交班摘要。

規則：
1. 嚴格只整理對話中實際發生的事實，不可猜測或新增未提及的症狀與醫囑。
2. 不可使用 Markdown、星號或 Emoji，全程繁體中文，總字數控制在 80 字以內。
3. 固定輸出單行格式：【主訴】...｜【領藥與衛教】...｜【建議】..."""


_SIMP_TO_TRAD = str.maketrans(
    "药头这吗为医觉体听说话请让给进过还来对时没会么点压闷个发烧痛",
    "藥頭這嗎為醫覺體聽說話請讓給進過還來對時沒會麼點壓悶個發燒痛",
)


def sanitize_for_tts(text: str) -> str:
    """清除 Markdown 符號、多餘空白與 Emoji，並校正 4B 模型偶發漏出的常見簡體字。"""
    cleaned = text.translate(_SIMP_TO_TRAD)
    cleaned = re.sub(r"[#*`_~>]+", "", cleaned)
    # 移除常見 Emoji 區段
    cleaned = re.sub(r"[\U00010000-\U0010ffff\u2600-\u27bf]", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


class PatientCareSession:
    """車輛抵達病房停穩後啟動的關懷互動流程。"""

    # 高風險紅旗症狀：確定性規則優先攔截，絕不漏報
    HIGH_ALERT_KEYWORDS = (
        "胸悶", "胸痛", "喘", "呼吸困難", "頭暈", "暈眩", "暈倒", "昏倒", "站不穩",
        "跌倒", "流血", "出血", "滲血", "劇痛", "很痛", "痛到受不了",
        "想吐", "發燒", "起疹", "紅疹", "發癢", "過敏", "救命", "叫護士", "叫護理師",
    )
    HIGH_ALERT_PATTERNS = (
        (re.compile(r"頭.{0,2}暈"), "頭暈"),
        (re.compile(r"胸口?.{0,2}悶"), "胸悶"),
    )
    FOLLOW_UP_KEYWORDS = ("有點不舒服", "不太舒服", "痠痠的", "痠痛", "怪怪的", "沒食慾", "睡不好", "輕微", "不舒服")
    DEFER_KEYWORDS = ("等一下", "稍等", "晚點", "還沒", "現在不方便", "等會兒", "上廁所", "上個廁所", "講電話")
    TAKE_OK_KEYWORDS = ("好", "可以", "謝謝", "拿了", "領完了", "取完了", "ok", "沒問題", "還好", "不錯")

    def __init__(
        self,
        voice: VoiceIO,
        bridge: RobotBridge,
        reporter: NurseStationReporter,
        camera: Optional[CameraCapture] = None,
        camera_enabled: bool = False,
        photo_dir: Optional[Path] = None,
        llm_client: Optional[LLMClient] = None,
        med_db: Optional[MedicationDB] = None,
    ) -> None:
        self.voice = voice
        self.bridge = bridge
        self.reporter = reporter
        self.camera = camera
        self.camera_enabled = camera_enabled and (camera is not None)
        self.photo_dir = Path(photo_dir) if photo_dir else Path("logs/nurse_photos")
        self.llm = llm_client
        self.med_db = med_db

    def assess_patient_reply(self, reply: str) -> Tuple[str, List[str]]:
        """確定性症狀風險評估，回傳 (alert_level, matched_symptoms)。"""
        high_hits = [kw for kw in self.HIGH_ALERT_KEYWORDS if kw in reply]
        for pat, label in self.HIGH_ALERT_PATTERNS:
            if pat.search(reply) and label not in high_hits:
                high_hits.append(label)
        if high_hits:
            return "HIGH_ALERT", high_hits

        follow_hits = [kw for kw in self.FOLLOW_UP_KEYWORDS if kw in reply]
        if follow_hits:
            return "FOLLOW_UP", follow_hits

        return "NORMAL", []

    def build_grounded_user_prompt(
        self,
        patient_name: str,
        patient_utterance: str,
        compartment_id: Optional[int] = None,
        alert_level: str = "NORMAL",
        matched_symptoms: Optional[List[str]] = None,
    ) -> str:
        """組裝包含真實病人稱呼、藥格衛教事實與風險標籤的單輪訊息（不改動固定 System Prompt）。"""
        salutation = patient_name if patient_name and patient_name != "您好" else "您"
        parts = [f"【病人稱呼】{salutation}"]

        if self.med_db is not None and compartment_id is not None:
            recs = self.med_db.lookup_by_compartment(compartment_id)
            if recs:
                med_briefs = []
                for r in recs:
                    split_rule = "可依醫囑剝半" if r.get("crush_or_split_allowed") else "整顆吞服不可咬碎磨粉"
                    med_briefs.append(
                        f"{r['name_zh']}：用途={r.get('indication','')}；服用時機={r.get('meal_timing','')}；"
                        f"方式={r.get('dosage_and_timing','')}；劑型={split_rule}；"
                        f"注意事項={r.get('precautions','')}；副作用警訊={r.get('side_effects','')}"
                    )
                parts.append("【本藥格衛教資料（僅可依此轉述，禁編造原因）】" + " ／ ".join(med_briefs))

        if alert_level == "HIGH_ALERT" and matched_symptoms:
            parts.append(f"【系統安全狀態】高風險不適（{'、'.join(matched_symptoms)}），請立刻安撫並告知已通知護理師，不要開藥格。")
        elif alert_level == "FOLLOW_UP" and matched_symptoms:
            parts.append(f"【系統安全狀態】輕微不適（{'、'.join(matched_symptoms)}），請溫柔關心並說會請護理師留意。")

        parts.append(f"【病患說】{patient_utterance}")
        return "\n".join(parts)

    def generate_warm_reply(
        self,
        patient_name: str,
        patient_utterance: str,
        compartment_id: Optional[int] = None,
        alert_level: str = "NORMAL",
        matched_symptoms: Optional[List[str]] = None,
        fallback: str = "",
    ) -> str:
        """若有連接 LLM，生成自然溫暖的台灣口語回覆；否則使用安全預設話術。"""
        if self.llm is None:
            return fallback

        user_prompt = self.build_grounded_user_prompt(
            patient_name=patient_name,
            patient_utterance=patient_utterance,
            compartment_id=compartment_id,
            alert_level=alert_level,
            matched_symptoms=matched_symptoms,
        )
        resp = self.llm.chat(CARE_SYSTEM_PROMPT, user_prompt, temperature=0.65, max_tokens=110)
        if resp.error or not resp.content:
            return fallback
        cleaned = sanitize_for_tts(resp.content)
        return cleaned or fallback

    def compress_handover_summary(
        self,
        room_id: str,
        patient_name: str,
        compartment_id: int,
        delivery_status: str,
        alert_level: str,
        matched_symptoms: List[str],
        dialogue_turns: List[Dict[str, str]],
    ) -> str:
        """在離開病房清空上下文前，將多輪對話壓縮為護理站精簡交班摘要。"""
        sym_txt = "、".join(matched_symptoms) if matched_symptoms else "無明顯異常主訴"
        fallback = (
            f"【主訴】{sym_txt}｜"
            f"【領藥與衛教】{compartment_id} 號藥格狀態={delivery_status}｜"
            f"【建議】{'請護理師立即前往評估' if alert_level == 'HIGH_ALERT' else ('建議巡房時留意追蹤' if alert_level == 'FOLLOW_UP' else '常規追蹤即可')}"
        )
        if self.llm is None or not dialogue_turns:
            return fallback

        transcript = "\n".join(f"{t['speaker']}：{t['text']}" for t in dialogue_turns[-8:])
        user_msg = (
            f"病房：{room_id}｜病人：{patient_name}｜藥格：{compartment_id}｜"
            f"領藥狀態：{delivery_status}｜警示等級：{alert_level}\n"
            f"對話紀錄：\n{transcript}"
        )
        resp = self.llm.chat(HANDOVER_COMPRESS_PROMPT, user_msg, temperature=0.1, max_tokens=140)
        if resp.error or not resp.content:
            return fallback
        cleaned = sanitize_for_tts(resp.content)
        return cleaned or fallback

    def run_arrival_care(
        self,
        room_id: str,
        compartment_id: int,
        patient_name: str = "您好",
        max_followup_qa: int = 3,
        require_identity_verify: bool = False,
        expected_birth_mmdd: str = "",
        expected_qr: str = "",
        max_verify_attempts: int = 3,
    ) -> Dict[str, Any]:
        """執行完整到達關懷流程（含紅旗偵測、可選領藥身分核對、多輪問答、壓縮交班回傳與上下文清空）。"""
        state = self.bridge.get_state()
        if state.moving:
            raise RuntimeError("車輛尚未完全停穩，禁止啟動病房關懷與開藥格流程。")

        salutation = patient_name if patient_name and patient_name != "您好" else f"{room_id} 病房的朋友"
        dialogue_turns: List[Dict[str, str]] = []

        # 1. TTS 主動溫暖問候
        greeting = (
            f"{salutation}您好，我是小藥，把 {compartment_id} 號藥格的藥送來囉！"
            "請問您今天身體感覺還好嗎？現在方便領藥嗎？"
        )
        self.voice.speak(greeting)
        dialogue_turns.append({"speaker": "小藥", "text": greeting})

        # 2. STT 聆聽病患回覆並做確定性紅旗檢測
        patient_reply = self.voice.listen(prompt_hint="關懷回覆").strip()
        dialogue_turns.append({"speaker": salutation, "text": patient_reply})
        alert_level, symptoms = self.assess_patient_reply(patient_reply)

        delivery_status = "DELIVERED"
        summary_parts: List[str] = []

        if alert_level == "HIGH_ALERT":
            fallback = f"{salutation}先別慌，慢慢坐好休息別亂動喔，我已經立刻通知護理師進來幫您看看！"
            spoken = self.generate_warm_reply(
                patient_name=salutation,
                patient_utterance=patient_reply,
                compartment_id=compartment_id,
                alert_level=alert_level,
                matched_symptoms=symptoms,
                fallback=fallback,
            )
            self.voice.speak(spoken)
            dialogue_turns.append({"speaker": "小藥", "text": spoken})
            delivery_status = "ALERT_ONLY"
            summary_parts.append(f"病患回報高風險不適（{'、'.join(symptoms)}），未自動開藥格，請護理師立即前往。")
        elif any(k in patient_reply for k in self.DEFER_KEYWORDS):
            fallback = f"沒問題啦，{salutation}您先忙，我回報護理站稍後再把藥送過來喔！"
            spoken = self.generate_warm_reply(
                patient_name=salutation,
                patient_utterance=patient_reply,
                compartment_id=compartment_id,
                fallback=fallback,
            )
            self.voice.speak(spoken)
            dialogue_turns.append({"speaker": "小藥", "text": spoken})
            delivery_status = "DEFERRED"
            summary_parts.append("病患表示目前不方便領藥，請求稍後再送。")
        else:
            if alert_level == "FOLLOW_UP":
                fallback = f"{salutation}辛苦了，您提到{'、'.join(symptoms)}我會請護理師留意喔。現在幫您打開 {compartment_id} 號藥格！"
                summary_parts.append(f"病患反映輕微不適（{'、'.join(symptoms)}），建議護理師追蹤。")
            else:
                fallback = f"好喔！現在幫您打開 {compartment_id} 號藥格，拿完藥記得跟我說一聲並關好格門喔！"

            spoken = self.generate_warm_reply(
                patient_name=salutation,
                patient_utterance=patient_reply,
                compartment_id=compartment_id,
                alert_level=alert_level,
                matched_symptoms=symptoms,
                fallback=fallback,
            )
            self.voice.speak(spoken)
            dialogue_turns.append({"speaker": "小藥", "text": spoken})

            # 選配領藥身分核對（防止非本人誤領：報生日月日四碼或掃手環 QR Code）
            auth_ok = True
            if require_identity_verify:
                mmdd = expected_birth_mmdd
                qr = expected_qr
                if not mmdd and self.med_db is not None:
                    recs = self.med_db.lookup_by_compartment(compartment_id)
                    if recs:
                        mmdd = str(recs[0].get("birth_mmdd", ""))
                        qr = qr or str(recs[0].get("wristband_qr", ""))

                verifier = PatientIdentityVerifier(expected_mmdd=mmdd, expected_qr=qr)
                auth_ok = False
                for attempt in range(1, max(1, max_verify_attempts) + 1):
                    ask_id = (
                        f"為了確保領藥安全，請{salutation}報一下您的生日月日四碼，或將手環條碼對準鏡頭喔！"
                        if attempt == 1
                        else f"剛剛沒有核對成功，請再說一次您的生日月日四碼喔（第 {attempt}/{max_verify_attempts} 次）。"
                    )
                    self.voice.speak(ask_id)
                    dialogue_turns.append({"speaker": "小藥", "text": ask_id})
                    id_reply = self.voice.listen(prompt_hint="身分核對(生日四碼/QR)").strip()
                    dialogue_turns.append({"speaker": salutation, "text": id_reply})
                    chk = verifier.verify_voice_or_qr(id_reply)
                    if chk.verified:
                        auth_ok = True
                        ok_msg = f"核對成功囉！現在為{salutation}打開 {compartment_id} 號藥格，拿完藥記得跟我說一聲並關好格門喔！"
                        self.voice.speak(ok_msg)
                        dialogue_turns.append({"speaker": "小藥", "text": ok_msg})
                        summary_parts.append(f"身分核對通過（{chk.method}）。")
                        break

                if not auth_ok:
                    alert_level = "HIGH_ALERT"
                    delivery_status = "AUTH_FAILED"
                    lock_msg = f"抱歉，連續 {max_verify_attempts} 次身分核對未通過，為保障用藥安全暫不開啟藥格，我已立刻通知護理師前來協助！"
                    self.voice.speak(lock_msg)
                    dialogue_turns.append({"speaker": "小藥", "text": lock_msg})
                    summary_parts.append(f"領藥身分核對連續失敗 {max_verify_attempts} 次，已鎖定藥格並通知護理師。")

            if auth_ok:
                self.bridge.open_compartment(compartment_id)

                # 允許病患在領藥過程中追問（例如「這顆胃藥飯前吃嗎？」），直到確認領完或達輪數上限
                confirmed = False
                for _ in range(max(1, max_followup_qa)):
                    next_reply = self.voice.listen(prompt_hint="領藥或用藥提問").strip()
                    if not next_reply:
                        break
                    dialogue_turns.append({"speaker": salutation, "text": next_reply})

                    sub_alert, sub_sym = self.assess_patient_reply(next_reply)
                    if sub_alert == "HIGH_ALERT":
                        alert_level = "HIGH_ALERT"
                        symptoms = list(dict.fromkeys(symptoms + sub_sym))
                        urg = self.generate_warm_reply(
                            patient_name=salutation,
                            patient_utterance=next_reply,
                            compartment_id=compartment_id,
                            alert_level="HIGH_ALERT",
                            matched_symptoms=sub_sym,
                            fallback=f"{salutation}先坐好休息別動喔，我馬上通知護理師進來！",
                        )
                        self.voice.speak(urg)
                        dialogue_turns.append({"speaker": "小藥", "text": urg})
                        delivery_status = "ALERT_ONLY"
                        break

                    is_question = any(q in next_reply for q in ("怎麼吃", "飯前", "飯後", "咬碎", "注意", "副作用", "嗎", "？", "?"))
                    if is_question and not any(k in next_reply for k in ("領完了", "取完了", "拿好了")):
                        qa_ans = self.generate_warm_reply(
                            patient_name=salutation,
                            patient_utterance=next_reply,
                            compartment_id=compartment_id,
                            fallback="請依藥袋標示服用，若有疑問我幫您請教護理師喔！",
                        )
                        self.voice.speak(qa_ans)
                        dialogue_turns.append({"speaker": "小藥", "text": qa_ans})
                        continue

                    if any(k in next_reply for k in self.TAKE_OK_KEYWORDS) or next_reply:
                        self.bridge.confirm_delivery(compartment_id)
                        bye = f"收到囉，祝{salutation}早日康復，有需要再叫我小藥喔！"
                        self.voice.speak(bye)
                        dialogue_turns.append({"speaker": "小藥", "text": bye})
                        summary_parts.append(f"已完成 {compartment_id} 號藥格領藥確認（病患回覆：{next_reply}）。")
                        confirmed = True
                        break

                if not confirmed and delivery_status == "DELIVERED":
                    delivery_status = "DEFERRED"
                    summary_parts.append("未收到明確領藥確認，請護理師確認藥格狀態。")

        # 3. 選配鏡頭拍照回傳護理站
        report_id = make_report_id(room_id)
        photo_path: Optional[Path] = None
        if self.camera_enabled and self.camera is not None:
            self.voice.speak("現在拍一張照片傳回護理站留紀錄喔，謝謝配合！")
            target_photo = self.photo_dir / f"{report_id}.jpg"
            photo_path = self.camera.capture_jpeg(target_photo)
            if photo_path:
                summary_parts.append("已附上現場照片。")
            else:
                summary_parts.append("鏡頭抓拍失敗，僅回傳文字紀錄。")

        # 4. 離開病房前壓縮整段多輪上下文為護理站交班摘要，並回傳歸檔
        handover_summary = self.compress_handover_summary(
            room_id=room_id,
            patient_name=patient_name,
            compartment_id=compartment_id,
            delivery_status=delivery_status,
            alert_level=alert_level,
            matched_symptoms=symptoms,
            dialogue_turns=dialogue_turns,
        )

        report = PatientCareReport(
            report_id=report_id,
            timestamp=time.strftime("%Y-%m-%d %H:%M:%S"),
            room_id=room_id,
            patient_name=patient_name,
            compartment_id=compartment_id,
            delivery_status=delivery_status,
            alert_level=alert_level,
            matched_symptoms=symptoms,
            patient_utterance=patient_reply,
            dialogue_turns=list(dialogue_turns),
            handover_summary=handover_summary,
            robot_summary=" ".join(summary_parts),
        )
        send_result = self.reporter.send_report(report, photo_path=photo_path)
        # 5. 清空當次病房上下文，確保下一間病房隱私隔離
        dialogue_turns.clear()
        return {"report": report, "dispatch": send_result}
