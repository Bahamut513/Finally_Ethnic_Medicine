# -*- coding: utf-8 -*-
"""
步骤3：把每张照片的 OCR 结果按 Excel 记录聚合，选出字段最全的照片并补全字段。
输出：records_ocr.json（每条记录一个 dict），并生成已解析照片缓存 parsed_photos.json。
"""
import os
import io
import json
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ocr_parser as P

BASE = os.path.dirname(os.path.abspath(__file__))

FIELD_KEYS = ["code", "date", "collectors", "location", "altitude", "habitat",
              "identifier", "medicine_name", "medicinal_part", "count", "usage",
              "family_ocr", "plant_name_ocr", "latin_ocr"]


def main():
    specimens = json.load(io.open(os.path.join(BASE, "specimens.json"), encoding="utf-8"))
    ocr_results = json.load(io.open(os.path.join(BASE, "ocr_results.json"), encoding="utf-8"))

    # 先解析所有照片并缓存
    parsed_cache = {}
    for rel, entry in ocr_results.items():
        parsed_cache[rel] = P.parse_ocr_text(entry.get("text", ""))
    with io.open(os.path.join(BASE, "parsed_photos.json"), "w", encoding="utf-8") as f:
        json.dump(parsed_cache, f, ensure_ascii=False, indent=0)

    records_out = []
    stats = {"with_code": 0, "no_code": 0, "low_quality": 0, "name_mismatch": 0}
    for rec in specimens["records"]:
        photos = rec["photos1"] + rec["photos2"]
        parsed_list = []
        for ph in photos:
            parsed = parsed_cache.get(ph["rel"], {})
            score = P.field_count(parsed)
            if score == 0 and not parsed.get("text"):
                continue
            parsed_list.append({"rel": ph["rel"], "score": score, "data": parsed})

        # 按完整度降序
        parsed_list.sort(key=lambda x: x["score"], reverse=True)

        merged = {k: "" for k in FIELD_KEYS}
        for item in parsed_list:
            for k in FIELD_KEYS:
                if not merged[k] and item["data"].get(k):
                    merged[k] = item["data"][k]

        # 采集人若等于植物中文名（OCR 把植物名混进采集人），剔除
        if merged["collectors"]:
            merged["collectors"] = "、".join(
                n for n in merged["collectors"].split("、") if n != (rec["chinese_name"] or ""))

        best = parsed_list[0] if parsed_list else None
        best_rel = best["rel"] if best else (photos[0]["rel"] if photos else "")

        # 复核标记
        flags = []
        if not merged["code"]:
            stats["no_code"] += 1
            flags.append("无采集号")
        else:
            stats["with_code"] += 1
        if best is None or best["score"] < 6:
            stats["low_quality"] += 1
            flags.append("OCR质量低")
        # OCR 植物名 vs Excel 中文名（去空格后看是否互相包含）
        ocr_name = merged["plant_name_ocr"].replace(" ", "")
        excel_name = (rec["chinese_name"] or "").replace(" ", "")
        if ocr_name and excel_name and ocr_name != excel_name and \
                ocr_name not in excel_name and excel_name not in ocr_name:
            stats["name_mismatch"] += 1
            flags.append(f"OCR名[{ocr_name}]≠Excel名[{excel_name}]")

        records_out.append({
            "seq": rec["seq"], "row": rec["row"],
            "family": rec["family"], "genus": rec["genus"],
            "chinese_name": rec["chinese_name"],
            "genus_epithet": rec["genus_epithet"], "authority": rec["authority"],
            "note": rec["note"],
            "photo_count": rec["photo_count"],
            "photos": [p["rel"] for p in photos],
            "best_rel": best_rel,
            "best_score": best["score"] if best else 0,
            "ocr": merged,
            "flags": flags,
        })

    with io.open(os.path.join(BASE, "records_ocr.json"), "w", encoding="utf-8") as f:
        json.dump(records_out, f, ensure_ascii=False, indent=1)

    print("records:", len(records_out))
    print("stats:", stats)
    # 无采集号示例
    no_code = [r for r in records_out if not r["ocr"]["code"]]
    print("no_code examples:", [(r["seq"], r["chinese_name"], r["best_rel"]) for r in no_code[:8]])


if __name__ == "__main__":
    main()
