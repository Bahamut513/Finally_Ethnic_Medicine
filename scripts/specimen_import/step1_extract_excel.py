# -*- coding: utf-8 -*-
"""
步骤1：从 植物标本综合表.xlsx 提取 428 条标本记录，并解析照片文件名 → 实际文件路径。
输出：specimens.json
"""
import openpyxl
import os
import json
import io

EXCEL = r"D:\Destop\植物标本综合表.xlsx"
P1_ROOT = r"D:\Destop\照片1"
P2_ROOT = r"D:\Destop\照片2"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "specimens.json")


def resolve_photos(name_list, root):
    """把表格里的文件名（相对路径，可能换行分隔）解析为实际文件路径。"""
    result = []
    if not name_list:
        return result
    for line in str(name_list).splitlines():
        line = line.strip()
        if not line:
            continue
        # 兼容表格里含空格路径
        p = os.path.join(root, line)
        if os.path.isfile(p):
            result.append({"rel": line.replace("\\", "/"), "abs": p, "root": os.path.basename(root)})
        else:
            result.append({"rel": line.replace("\\", "/"), "abs": None, "root": os.path.basename(root), "missing": True})
    return result


def main():
    wb = openpyxl.load_workbook(EXCEL, data_only=True)
    ws = wb["标本总表"]
    records = []
    for r in range(2, ws.max_row + 1):
        seq = ws.cell(r, 1).value
        if seq is None:
            continue
        rec = {
            "row": r,
            "seq": seq,
            "specimen_type": ws.cell(r, 2).value,
            "family": ws.cell(r, 3).value,
            "genus": ws.cell(r, 4).value,
            "chinese_name": ws.cell(r, 5).value,
            "genus_epithet": ws.cell(r, 6).value,   # 属名＋种加词
            "authority": ws.cell(r, 7).value,        # 命名人组合
            "photos1": resolve_photos(ws.cell(r, 9).value, P1_ROOT),
            "photos2": resolve_photos(ws.cell(r, 11).value, P2_ROOT),
            "note": ws.cell(r, 14).value,
        }
        rec["photo_count"] = len(rec["photos1"]) + len(rec["photos2"])
        records.append(rec)

    # 汇总
    all_photos = []
    seen = set()
    for rec in records:
        for ph in rec["photos1"] + rec["photos2"]:
            key = ph["rel"]
            if key not in seen:
                seen.add(key)
                all_photos.append(ph)

    missing = [p for p in all_photos if p.get("missing")]

    with io.open(OUT, "w", encoding="utf-8") as f:
        json.dump({"records": records}, f, ensure_ascii=False, indent=1)

    print(f"记录数: {len(records)}")
    print(f"去重照片总数: {len(all_photos)}")
    print(f"缺失文件数: {len(missing)}")
    if missing:
        for m in missing[:20]:
            print("  MISSING:", m["root"], m["rel"])
    # 标本类型分布
    from collections import Counter
    print("类型分布:", dict(Counter(x["specimen_type"] for x in records)))
    print("输出:", OUT)


if __name__ == "__main__":
    main()
