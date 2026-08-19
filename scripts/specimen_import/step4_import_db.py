# -*- coding: utf-8 -*-
"""
步骤4：复制照片进项目 + 导入 MySQL（plant_species + herbarium_specimen + 采集人 + 附加照片）。
管理员身份（EntryUserID=1），AuditStatus=Approved。
输出：import_report.json
"""
import os
import sys
import io
import json
import hashlib
import mysql.connector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ocr_parser as P

BASE = os.path.dirname(os.path.abspath(__file__))
# 项目根 = 本脚本目录的上级上级
PROJECT_ROOT = os.path.abspath(os.path.join(BASE, "..", ".."))
UPLOAD_DIR = os.path.join(PROJECT_ROOT, "static", "uploads")
P1_ROOT = r"D:\Destop\照片1"
P2_ROOT = r"D:\Destop\照片2"

DB = dict(host="127.0.0.1", user="root", password="123456", database="new_ethnic_medicine_db")
ADMIN_USER_ID = 1  # admin 系统管理员


def trunc(v, n):
    """截断 varchar 字段避免超长。"""
    if not v:
        return None
    return str(v)[:n]


def rel_to_abs(rel, root_label):
    """照片相对路径 → 实际文件绝对路径。"""
    root = P1_ROOT if root_label == "照片1" else P2_ROOT
    return os.path.join(root, rel.replace("/", os.sep))


def abs_of(rel, root_label):
    return rel_to_abs(rel, root_label)


def copy_photo(rel, root_label, cache):
    """复制单张照片到 static/uploads（HEIC/PDF 转 jpg），返回存储路径 uploads/xxx。
    cache: {rel: stored_path} 全局去重。"""
    if rel in cache:
        return cache[rel]
    src = rel_to_abs(rel, root_label)
    ext = rel.rsplit(".", 1)[-1].lower()
    digest = hashlib.md5(rel.encode("utf-8")).hexdigest()[:14]
    if ext in ("heic", "heif", "pdf"):
        out_name = f"herb_{digest}.jpg"
        out_abs = os.path.join(UPLOAD_DIR, out_name)
        if not os.path.isfile(out_abs):
            if ext == "pdf":
                import fitz
                doc = fitz.open(src)
                pix = doc[0].get_pixmap(dpi=140)
                pix.pil_save(out_abs, format="JPEG", quality=90)
            else:
                from PIL import Image
                import pillow_heif
                pillow_heif.register_heif_opener()
                Image.open(src).convert("RGB").save(out_abs, "JPEG", quality=90)
        stored = f"uploads/{out_name}"
    else:
        out_name = f"herb_{digest}.{ext if ext in ('png','gif') else 'jpg'}"
        out_abs = os.path.join(UPLOAD_DIR, out_name)
        if not os.path.isfile(out_abs):
            from PIL import Image
            Image.open(src).convert("RGB").save(out_abs, "JPEG", quality=90)
        stored = f"uploads/{out_name}"
    cache[rel] = stored
    return stored


def get_or_create_plant(cur, seq, family, genus, chinese_name, latin_name, authority, counters):
    """按中文名查 plant_species，没有则按拉丁名查，再没有则新建。返回 PlantID。
    counters: {"plant_next": int} 内存自增，避免事务内 SELECT MAX 撞 ID。"""
    if chinese_name:
        cur.execute("SELECT PlantID FROM plant_species WHERE ChineseName=%s", (chinese_name,))
        row = cur.fetchone()
        if row:
            return row[0]
    if latin_name:
        cur.execute("SELECT PlantID FROM plant_species WHERE LatinName=%s", (latin_name,))
        row = cur.fetchone()
        if row:
            return row[0]
    new_pid = f"P-{counters['plant_next']:04d}"
    counters["plant_next"] += 1
    cur.execute(
        "INSERT INTO plant_species (PlantID, ChineseName, LatinName, Family, Genus, LatinNameAuthority) VALUES (%s,%s,%s,%s,%s,%s)",
        (new_pid, chinese_name, latin_name or "", family or "", genus or "", authority or ""))
    return new_pid


def get_collector_ids(cur, collectors_str, cache, counters):
    """把采集人字符串拆成个人名，逐个 get-or-create historical_collector，返回 CollectorID 列表。"""
    if not collectors_str:
        return []
    ids = []
    for name in [n.strip()[:50] for n in collectors_str.replace("、", ",").replace("，", ",").split(",") if n.strip()]:
        if name in cache:
            ids.append(cache[name])
            continue
        cur.execute("SELECT CollectorID FROM historical_collector WHERE Name=%s LIMIT 1", (name,))
        row = cur.fetchone()
        if row:
            cid = row[0]
        else:
            cid = counters["collector_next"]
            counters["collector_next"] += 1
            cur.execute("INSERT INTO historical_collector (CollectorID, Name) VALUES (%s,%s)", (cid, name))
        cache[name] = cid
        ids.append(cid)
    return ids


def main():
    records = json.load(io.open(os.path.join(BASE, "records_ocr.json"), encoding="utf-8"))
    specimens = json.load(io.open(os.path.join(BASE, "specimens.json"), encoding="utf-8"))

    # rel → root（照片1/照片2）
    rel_root = {}
    for rec in specimens["records"]:
        for ph in rec["photos1"]:
            rel_root[ph["rel"]] = "照片1"
        for ph in rec["photos2"]:
            rel_root.setdefault(ph["rel"], "照片2")

    conn = mysql.connector.connect(**DB)
    cur = conn.cursor()
    cur.execute("SELECT SpecimenID FROM herbarium_specimen")
    used_ids = set(r[0] for r in cur.fetchall())
    cur.execute("SELECT IFNULL(MAX(CAST(SUBSTRING_INDEX(PlantID,'-',-1) AS UNSIGNED)),0)+1 FROM plant_species")
    plant_next = cur.fetchone()[0]
    cur.execute("SELECT IFNULL(MAX(CollectorID),0)+1 FROM historical_collector")
    collector_next = cur.fetchone()[0]
    cur.execute("SELECT IFNULL(MAX(RecordID),0)+1 FROM collection_record")
    record_next = cur.fetchone()[0]
    counters = {"plant_next": int(plant_next), "collector_next": int(collector_next), "record_next": int(record_next)}

    photo_cache = {}
    collector_cache = {}

    # 采集人手工修正：这 5 条照片 OCR 把 采集人 与相邻字段混在一起，无法自动拆分。
    # 依据照片上能辨认的人名填写；无法辨认的留空（复核清单会标记）。
    COLLECTOR_FIXES = {
        86: "刘圆、李学学",
        282: "",          # 照片上无清晰人名
        334: "",          # 照片上无清晰人名
        347: "马小兵、群培",
        348: "刘圆、李学学",
    }

    report = {"imported": [], "skipped_existing": [], "failed": [], "fallback_ids": [], "dup_suffix": [],
              "collector_fixes": []}
    errors = []

    for rec in records:
        seq = rec["seq"]
        if seq in COLLECTOR_FIXES:
            fixed = COLLECTOR_FIXES[seq]
            if rec["ocr"].get("collectors") != fixed:
                report["collector_fixes"].append((seq, rec["chinese_name"], rec["ocr"].get("collectors"), fixed))
            rec["ocr"]["collectors"] = fixed
        chinese = rec["chinese_name"]
        try:
            # 1. SpecimenID（clean_code 去掉 OCR 混入的相邻字段垃圾）
            code = P.clean_code(rec["ocr"].get("code") or "")[:50]
            original_code = code
            if not code:
                code = f"HB-{seq:04d}"
                report["fallback_ids"].append((seq, chinese))
            if code in used_ids:
                n = 2
                while f"{code}-{n}" in used_ids:
                    n += 1
                code = f"{code}-{n}"
                report["dup_suffix"].append((seq, original_code, code))
            used_ids.add(code)

            # 2. plant
            authority = rec["authority"] if rec["authority"] and rec["authority"] != rec["genus_epithet"] else None
            plant_id = get_or_create_plant(cur, seq, rec["family"], rec["genus"],
                                           chinese, rec["genus_epithet"] or "", authority, counters)

            # 3. 照片复制
            best_rel = rec.get("best_rel") or ""
            best_root = rel_root.get(best_rel, "照片1")
            best_stored = copy_photo(best_rel, best_root, photo_cache) if best_rel else None
            image_path = best_stored
            ocr_image_path = best_stored

            # 4. 插入 herbarium_specimen
            ocr = rec["ocr"]
            altitude = ocr.get("altitude") or None
            if isinstance(altitude, str) and "-" in altitude:
                altitude = int(altitude.split("-")[0])
            elif altitude:
                try:
                    altitude = int(float(altitude))
                except Exception:
                    altitude = None
            date = ocr.get("date") or None
            count = ocr.get("count") or None
            cur.execute("""
                INSERT INTO herbarium_specimen
                (SpecimenID, CollectorID, PlantID, CollectionDate, Location, Altitude, Habitat,
                 Identifier, IdentifyDate, EntryUserID, AuditUserID, AuditStatus, AuditTime,
                 MedicinalName, MedicinalPart, SpecimenCount, Usage_Text, Source,
                 ImagePath, OcrImagePath, PhysicalLocation, VideoURL)
                VALUES (%s, NULL, %s, %s, %s, %s, %s, %s, NULL, %s, %s, 'Approved', NOW(),
                        %s, %s, %s, %s, NULL, %s, %s, '暂无', NULL)
            """, (
                code, plant_id, date, trunc(ocr.get("location"), 255), altitude,
                trunc(ocr.get("habitat"), 100), trunc(ocr.get("identifier"), 50),
                ADMIN_USER_ID, ADMIN_USER_ID,
                trunc(ocr.get("medicine_name"), 100), trunc(ocr.get("medicinal_part"), 200),
                count, ocr.get("usage") or None,
                image_path, ocr_image_path,
            ))

            # 5. 采集人
            cids = get_collector_ids(cur, ocr.get("collectors"), collector_cache, counters)
            for cid in cids:
                rid = counters["record_next"]
                counters["record_next"] += 1
                cur.execute("INSERT INTO collection_record (RecordID, SpecimenID, CollectorID) VALUES (%s,%s,%s)",
                            (rid, code, cid))

            # 6. 附加照片 → specimen_photos（除主图外的其余照片）
            other_photos = [p for p in rec.get("photos", []) if p != best_rel]
            for i, rel in enumerate(other_photos[:12]):  # 最多 12 张附加
                root_lbl = rel_root.get(rel, "照片1")
                stored = copy_photo(rel, root_lbl, photo_cache)
                cur.execute("""
                    INSERT INTO specimen_photos (specimen_type, specimen_id, image_path, caption, sort_order, status, entry_user_id, audit_user_id, audit_time)
                    VALUES ('herbarium', %s, %s, %s, %s, 1, %s, %s, NOW())
                """, (code, stored, f"标本照片 {i+2}", i + 2, ADMIN_USER_ID, ADMIN_USER_ID))

            conn.commit()  # 每条独立提交，单条失败不影响其余
            report["imported"].append({"seq": seq, "code": code, "chinese": chinese, "plant": plant_id})
        except Exception as e:
            try:
                conn.rollback()
            except Exception:
                pass
            errors.append({"seq": seq, "chinese": chinese, "error": str(e)[:200]})

    cur.close()
    conn.close()

    report["errors"] = errors
    with io.open(os.path.join(BASE, "import_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)

    print(f"导入成功: {len(report['imported'])}  失败: {len(errors)}")
    print(f"回退ID: {len(report['fallback_ids'])}  加后缀去重: {len(report['dup_suffix'])}")
    if errors:
        print("失败示例:", errors[:5])


if __name__ == "__main__":
    main()
