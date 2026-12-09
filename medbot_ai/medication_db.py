"""送藥車本地結構化藥品衛教資料庫（SQLite，零額外套件，支援匯入 TFDA data.gov.tw/dataset/9122）。

設計原則：
  - 採用精確查表（依藥格編號 / 藥品名稱 / 許可證字號），取代模糊向量檢索，0 額外 Embedding 記憶體、不破壞 LLM Prompt Cache。
  - 支援直接匯入衛福部食藥署「全部藥品許可證資料集」（CSV 或 JSON）。
"""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_SAMPLE_JSON = Path(__file__).resolve().parent.parent / "configs" / "sample_medications.json"
DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "medications.db"

SAFETY_DISCLAIMER = "（提醒：以上為一般用藥衛教資訊，若需調整劑量、停藥或感到明顯不適，請由護理師或藥師確認。）"


class MedicationDB:
    def __init__(self, db_path: Optional[Path] = None, auto_seed_from: Optional[Path] = DEFAULT_SAMPLE_JSON) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()
        if auto_seed_from and auto_seed_from.exists() and self.count_medications() == 0:
            self.seed_from_sample_json(auto_seed_from)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS medications (
                    license_no TEXT PRIMARY KEY,
                    name_zh TEXT NOT NULL,
                    name_en TEXT DEFAULT '',
                    generic_name TEXT DEFAULT '',
                    dosage_form TEXT DEFAULT '',
                    controlled_level TEXT DEFAULT '',
                    indication TEXT DEFAULT '',
                    meal_timing TEXT DEFAULT '',
                    dosage_and_timing TEXT DEFAULT '',
                    crush_or_split_allowed INTEGER DEFAULT 0,
                    precautions TEXT DEFAULT '',
                    side_effects TEXT DEFAULT '',
                    storage_method TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS compartment_assignments (
                    compartment_id INTEGER NOT NULL,
                    room_id TEXT DEFAULT '',
                    patient_name TEXT DEFAULT '',
                    birth_mmdd TEXT DEFAULT '',
                    wristband_qr TEXT DEFAULT '',
                    license_no TEXT NOT NULL,
                    PRIMARY KEY (compartment_id, license_no),
                    FOREIGN KEY (license_no) REFERENCES medications(license_no)
                );

                CREATE INDEX IF NOT EXISTS idx_med_name_zh ON medications(name_zh);
                CREATE INDEX IF NOT EXISTS idx_med_name_en ON medications(name_en);
                CREATE INDEX IF NOT EXISTS idx_med_generic ON medications(generic_name);
                """
            )
            # 相容既有舊資料庫檔案：若缺少新欄位自動補上
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(compartment_assignments)").fetchall()}
            if "birth_mmdd" not in cols:
                conn.execute("ALTER TABLE compartment_assignments ADD COLUMN birth_mmdd TEXT DEFAULT ''")
            if "wristband_qr" not in cols:
                conn.execute("ALTER TABLE compartment_assignments ADD COLUMN wristband_qr TEXT DEFAULT ''")

    def count_medications(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM medications").fetchone()
            return int(row["c"]) if row else 0

    def seed_from_sample_json(self, json_path: Path) -> int:
        data = json.loads(Path(json_path).read_text(encoding="utf-8"))
        meds = data.get("medications", [])
        assignments = data.get("compartment_assignments", {})

        with self._connect() as conn:
            for m in meds:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO medications (
                        license_no, name_zh, name_en, generic_name, dosage_form,
                        controlled_level, indication, meal_timing, dosage_and_timing,
                        crush_or_split_allowed, precautions, side_effects, storage_method
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        m["license_no"],
                        m.get("name_zh", ""),
                        m.get("name_en", ""),
                        m.get("generic_name", ""),
                        m.get("dosage_form", ""),
                        m.get("controlled_level", ""),
                        m.get("indication", ""),
                        m.get("meal_timing", ""),
                        m.get("dosage_and_timing", ""),
                        1 if m.get("crush_or_split_allowed") else 0,
                        m.get("precautions", ""),
                        m.get("side_effects", ""),
                        m.get("storage_method", ""),
                    ),
                )

            conn.execute("DELETE FROM compartment_assignments")
            for comp_str, info in assignments.items():
                cid = int(comp_str)
                for lic in info.get("license_nos", []):
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO compartment_assignments
                        (compartment_id, room_id, patient_name, birth_mmdd, wristband_qr, license_no)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            cid,
                            info.get("room_id", ""),
                            info.get("patient_name", ""),
                            info.get("birth_mmdd", ""),
                            info.get("wristband_qr", ""),
                            lic,
                        ),
                    )
        return len(meds)

    def assign_compartment(
        self,
        compartment_id: int,
        room_id: str,
        patient_name: str,
        license_nos: List[str],
        birth_mmdd: str = "",
        wristband_qr: str = "",
    ) -> None:
        """供護理站派藥表單動態更新指定藥格的病人與藥品對應。"""
        with self._connect() as conn:
            conn.execute("DELETE FROM compartment_assignments WHERE compartment_id = ?", (int(compartment_id),))
            for lic in license_nos:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO compartment_assignments
                    (compartment_id, room_id, patient_name, birth_mmdd, wristband_qr, license_no)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (int(compartment_id), room_id, patient_name, birth_mmdd, wristband_qr, lic),
                )

    def list_all_medications(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM medications ORDER BY license_no LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    def import_tfda_dataset(self, source_path: Path, limit: Optional[int] = None) -> int:
        """匯入衛福部食藥署 TFDA 全部藥品許可證資料集 (https://data.gov.tw/dataset/9122) 的 JSON 或 CSV。

        自動略過「已註銷」藥品，只保留有效藥證。
        """
        path = Path(source_path)
        rows: List[Dict[str, Any]] = []
        if path.suffix.lower() == ".json":
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
            rows = raw if isinstance(raw, list) else raw.get("records", [])
        elif path.suffix.lower() == ".csv":
            with path.open("r", encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
        else:
            raise ValueError(f"僅支援 .json 或 .csv 格式，收到：{path.suffix}")

        imported = 0
        with self._connect() as conn:
            for r in rows:
                if (r.get("註銷狀態") or "").strip():
                    continue
                lic = (r.get("許可證字號") or "").strip()
                name_zh = (r.get("中文品名") or "").strip()
                if not lic or not name_zh:
                    continue
                conn.execute(
                    """
                    INSERT OR REPLACE INTO medications (
                        license_no, name_zh, name_en, generic_name, dosage_form,
                        controlled_level, indication, meal_timing, dosage_and_timing,
                        crush_or_split_allowed, precautions, side_effects, storage_method
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        lic,
                        name_zh,
                        (r.get("英文品名") or "").strip(),
                        (r.get("主成分略述") or "").strip(),
                        (r.get("劑型") or "").strip(),
                        (r.get("管制藥品分類級別") or "").strip(),
                        (r.get("適應症") or "").strip(),
                        "請依藥袋標示與醫囑服用",
                        (r.get("用法用量") or "").strip(),
                        0,
                        "請依醫院藥袋與藥師指導服用。",
                        "",
                        "請依藥袋標示保存",
                    ),
                )
                imported += 1
                if limit is not None and imported >= limit:
                    break
        return imported

    def lookup_by_compartment(self, compartment_id: int) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT m.*, ca.room_id, ca.patient_name, ca.birth_mmdd, ca.wristband_qr, ca.compartment_id
                FROM compartment_assignments ca
                JOIN medications m ON m.license_no = ca.license_no
                WHERE ca.compartment_id = ?
                ORDER BY m.license_no
                """,
                (int(compartment_id),),
            ).fetchall()
            return [dict(r) for r in rows]

    def lookup_by_name(self, query: str, limit: int = 3) -> List[Dict[str, Any]]:
        q = query.strip()
        if not q:
            return []
        like = f"%{q}%"
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM medications
                WHERE name_zh LIKE ? OR name_en LIKE ? OR generic_name LIKE ?
                   OR indication LIKE ? OR license_no = ?
                LIMIT ?
                """,
                (like, like, like, like, q, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    @staticmethod
    def format_patient_guide(records: List[Dict[str, Any]], header: str = "") -> str:
        if not records:
            return "目前藥品衛教庫找不到對應藥品資料，我已記錄，請由護理師或藥師為您說明。"
        parts: List[str] = []
        if header:
            parts.append(header)
        for rec in records:
            split_txt = "可依醫囑剝半" if rec.get("crush_or_split_allowed") else "請整顆吞服，不可咬碎或磨粉"
            ctrl = f"【管制藥品 {rec['controlled_level']} 級】" if rec.get("controlled_level") else ""
            block = (
                f"・{ctrl}{rec['name_zh']}（{rec.get('name_en', '')}）\n"
                f"  用途：{rec.get('indication', '依醫囑')}\n"
                f"  服用時機：{rec.get('meal_timing') or rec.get('dosage_and_timing', '依藥袋標示')}\n"
                f"  劑型提醒：{split_txt}\n"
                f"  注意事項：{rec.get('precautions', '請依藥師指示服用。')}"
            )
            parts.append(block)
        parts.append(SAFETY_DISCLAIMER)
        return "\n".join(parts)


def main() -> int:
    parser = argparse.ArgumentParser(description="送藥車藥品衛教 SQLite 資料庫管理工具")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--import-tfda", type=Path, default=None, help="匯入從 data.gov.tw/dataset/9122 下載的 JSON 或 CSV")
    parser.add_argument("--limit", type=int, default=None, help="匯入筆數上限（測試用）")
    parser.add_argument("--compartment", type=int, default=None, help="查詢指定藥格配藥衛教")
    parser.add_argument("--query", default=None, help="依藥品中英文名或適應症查詢")
    args = parser.parse_args()

    db = MedicationDB(db_path=args.db)
    if args.import_tfda:
        n = db.import_tfda_dataset(args.import_tfda, limit=args.limit)
        print(f"已從 {args.import_tfda} 匯入 {n} 筆有效藥品（目前資料庫共 {db.count_medications()} 筆）。")
    if args.compartment is not None:
        recs = db.lookup_by_compartment(args.compartment)
        print(db.format_patient_guide(recs, header=f"【{args.compartment} 號藥格用藥衛教】"))
    if args.query:
        recs = db.lookup_by_name(args.query)
        print(db.format_patient_guide(recs, header=f"【藥品查詢：{args.query}】"))
    if not any((args.import_tfda, args.compartment is not None, args.query)):
        print(f"藥品資料庫就緒：{args.db}（共 {db.count_medications()} 筆藥品）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
