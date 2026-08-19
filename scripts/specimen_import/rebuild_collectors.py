# -*- coding: utf-8 -*-
"""
重建采集人关联：删除本次导入的 collection_record + 由此产生的孤立采集人，
再按 records_ocr.json（清洗后的采集人）重新关联。原有历史记录的采集人不受影响。
"""
import os
import io
import json
import mysql.connector

BASE = os.path.dirname(os.path.abspath(__file__))
DB = dict(host="127.0.0.1", user="root", password="123456", database="new_ethnic_medicine_db")

# 与 step4 一致：OCR 无法自动拆分的 5 条手工修正
COLLECTOR_FIXES = {
    86: "刘圆、李学学",
    282: "",
    334: "",
    347: "马小兵、群培",
    348: "刘圆、李学学",
}


def main():
    report = json.load(io.open(os.path.join(BASE, "import_report.json"), encoding="utf-8"))
    records = json.load(io.open(os.path.join(BASE, "records_ocr.json"), encoding="utf-8"))
    seq2code = {r["seq"]: r["code"] for r in report.get("imported", [])}
    codes = list(seq2code.values())
    if not codes:
        print("import_report.json 无导入记录")
        return

    conn = mysql.connector.connect(**DB)
    cur = conn.cursor(dictionary=True)
    ph = ",".join(["%s"] * len(codes))

    # 1. 删除本次导入标本的采集人关联
    cur.execute(f"DELETE FROM collection_record WHERE SpecimenID IN ({ph})", codes)
    deleted = cur.rowcount
    # 2. 删除孤立采集人（未被任何标本引用）
    cur.execute("""
        DELETE FROM historical_collector
        WHERE CollectorID NOT IN (SELECT CollectorID FROM collection_record)
    """)
    orphan = cur.rowcount
    # 3. 重建
    collector_cache = {}
    counters = {}
    cur.execute("SELECT IFNULL(MAX(CollectorID),0)+1 FROM historical_collector")
    counters["collector_next"] = int(cur.fetchone()["IFNULL(MAX(CollectorID),0)+1"])
    cur.execute("SELECT IFNULL(MAX(RecordID),0)+1 FROM collection_record")
    counters["record_next"] = int(cur.fetchone()["IFNULL(MAX(RecordID),0)+1"])

    rebuilt = 0
    for rec in records:
        code = seq2code.get(rec["seq"])
        if not code:
            continue
        collectors = COLLECTOR_FIXES.get(rec["seq"], rec["ocr"]["collectors"])
        if not collectors:
            continue
        ids = []
        for name in [n.strip() for n in collectors.replace("、", ",").replace("，", ",").split(",") if n.strip()]:
            if name in collector_cache:
                ids.append(collector_cache[name])
                continue
            cur.execute("SELECT CollectorID FROM historical_collector WHERE Name=%s LIMIT 1", (name,))
            row = cur.fetchone()
            if row:
                cid = row["CollectorID"]
            else:
                cid = counters["collector_next"]
                counters["collector_next"] += 1
                cur.execute("INSERT INTO historical_collector (CollectorID, Name) VALUES (%s,%s)", (cid, name))
            collector_cache[name] = cid
            ids.append(cid)
        for cid in ids:
            rid = counters["record_next"]
            counters["record_next"] += 1
            cur.execute("INSERT INTO collection_record (RecordID, SpecimenID, CollectorID) VALUES (%s,%s,%s)",
                        (rid, code, cid))
        rebuilt += len(ids)

    conn.commit()
    print(f"删除关联 {deleted} 条，删除孤立采集人 {orphan} 个，重建关联 {rebuilt} 条（{len(seq2code)} 标本）")
    cur.close()
    conn.close()


if __name__ == "__main__":
    main()
