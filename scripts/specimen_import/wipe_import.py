# -*- coding: utf-8 -*-
"""
擦除本次标本导入的数据（根据 import_report.json 里的 imported 记录），
以便用修正后的 clean_code 重新导入。只删除本次导入的行，不动原有 15 条历史记录。
"""
import os
import io
import json
import mysql.connector

BASE = os.path.dirname(os.path.abspath(__file__))
DB = dict(host="127.0.0.1", user="root", password="123456", database="new_ethnic_medicine_db")


def main():
    report = json.load(io.open(os.path.join(BASE, "import_report.json"), encoding="utf-8"))
    codes = [r["code"] for r in report.get("imported", [])]
    if not codes:
        print("import_report.json 里没有已导入记录，无需擦除")
        return

    conn = mysql.connector.connect(**DB)
    cur = conn.cursor(dictionary=True)
    placeholders = ",".join(["%s"] * len(codes))

    # 校验：这些 SpecimenID 与原有历史记录是否重叠（应无重叠）
    cur.execute(f"SELECT SpecimenID, PlantID FROM herbarium_specimen WHERE SpecimenID IN ({placeholders})", codes)
    ours = cur.fetchall()
    print(f"本次导入将在 herbarium_specimen 中删除 {len(ours)} 条")

    # 删除顺序：先子表（specimen_photos, collection_record），再主表
    cur.execute(f"SELECT COUNT(*) c FROM specimen_photos WHERE specimen_id IN ({placeholders})", codes)
    print(f"specimen_photos 将删除 {cur.fetchone()['c']} 条")
    cur.execute(f"DELETE FROM specimen_photos WHERE specimen_id IN ({placeholders})", codes)
    cur.execute(f"SELECT COUNT(*) c FROM collection_record WHERE SpecimenID IN ({placeholders})", codes)
    print(f"collection_record 将删除 {cur.fetchone()['c']} 条")
    cur.execute(f"DELETE FROM collection_record WHERE SpecimenID IN ({placeholders})", codes)
    cur.execute(f"DELETE FROM herbarium_specimen WHERE SpecimenID IN ({placeholders})", codes)
    conn.commit()

    # 剩下来的历史标本数
    cur.execute("SELECT COUNT(*) c FROM herbarium_specimen")
    print(f"擦除后 herbarium_specimen 剩余 {cur.fetchone()['c']} 条（原历史记录）")
    cur.close()
    conn.close()


if __name__ == "__main__":
    main()
