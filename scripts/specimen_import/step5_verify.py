# -*- coding: utf-8 -*-
"""
步骤5：校验导入结果，生成复核清单（CSV + 控制台摘要）。
"""
import os
import io
import json
import csv
import mysql.connector

BASE = os.path.dirname(os.path.abspath(__file__))
DB = dict(host="127.0.0.1", user="root", password="123456", database="new_ethnic_medicine_db")


def main():
    conn = mysql.connector.connect(**DB)
    cur = conn.cursor(dictionary=True)
    for t in ["herbarium_specimen", "plant_species", "specimen_photos", "historical_collector", "collection_record"]:
        cur.execute(f"SELECT COUNT(*) c FROM {t}")
        print(f"{t}: {cur.fetchone()['c']}")

    # 抽样展示新导入记录
    print("\n=== 新导入腊叶标本抽样（最近 8 条）===")
    cur.execute("""
        SELECT h.SpecimenID, h.CollectionDate, h.Location, h.Altitude, h.Habitat, h.Identifier,
               h.MedicinalName, h.SpecimenCount, h.AuditStatus, h.ImagePath,
               p.ChineseName, p.Family, p.LatinName
        FROM herbarium_specimen h JOIN plant_species p ON h.PlantID=p.PlantID
        ORDER BY h.AuditTime DESC LIMIT 8
    """)
    for r in cur.fetchall():
        print(f"  {r['SpecimenID']} | {r['ChineseName']} | {r['Family']} | 日期{r['CollectionDate']} | "
              f"{r['Location']} | {r['Altitude']}m | 鉴定:{r['Identifier']} | 药材:{r['MedicinalName']} | {r['ImagePath']}")

    # 采集人显示测试
    print("\n=== 采集人关联抽样 ===")
    cur.execute("""
        SELECT h.SpecimenID, p.ChineseName, GROUP_CONCAT(c.Name) names
        FROM herbarium_specimen h
        JOIN plant_species p ON h.PlantID=p.PlantID
        LEFT JOIN collection_record cr ON cr.SpecimenID=h.SpecimenID
        LEFT JOIN historical_collector c ON c.CollectorID=cr.CollectorID
        GROUP BY h.SpecimenID
        ORDER BY h.AuditTime DESC LIMIT 6
    """)
    for r in cur.fetchall():
        print(f"  {r['SpecimenID']} | {r['ChineseName']} | 采集人:{r['names']}")

    # 复核清单
    cur.execute("SELECT SpecimenID FROM herbarium_specimen WHERE AuditStatus='Approved'")
    approved = [r['SpecimenID'] for r in cur.fetchall()]
    conn.close()

    records = json.load(io.open(os.path.join(BASE, "records_ocr.json"), encoding="utf-8"))
    review = []
    for rec in records:
        reasons = list(rec.get("flags", []))
        if not rec["ocr"]["code"]:
            reasons.append("无采集号(已用回退ID)")
        if not rec.get("photos"):
            reasons.append("无照片")
        if reasons:
            review.append({
                "序号": rec["seq"], "中文名": rec["chinese_name"], "科": rec["family"],
                "OCR采集号": rec["ocr"]["code"], "照片数": rec["photo_count"],
                "OCR完整度": rec["best_score"], "问题": "; ".join(reasons),
            })

    out_csv = os.path.join(BASE, "复核清单.csv")
    with io.open(out_csv, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["序号", "中文名", "科", "OCR采集号", "照片数", "OCR完整度", "问题"])
        w.writeheader()
        w.writerows(review)
    print(f"\n复核清单: {len(review)} 条 → {out_csv}")
    print(f"数据库已审核通过标本数: {len(approved)}")


if __name__ == "__main__":
    main()
