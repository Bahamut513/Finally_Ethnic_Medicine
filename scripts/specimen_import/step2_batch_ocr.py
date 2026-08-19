# -*- coding: utf-8 -*-
"""
步骤2：批量 OCR 全部去重照片（JPG/HEIC/PDF），结果增量保存 ocr_results.json。
可断点续跑：已处理的照片会跳过。用法：
  python step2_batch_ocr.py [start_index] [end_index] [--force]
"""
import os
import io
import sys
import json
import time
import argparse

from rapidocr_onnxruntime import RapidOCR

BASE = os.path.dirname(os.path.abspath(__file__))
RESULT = os.path.join(BASE, "ocr_results.json")
MAX_DIM = 2500  # OCR 前把最长边缩到此像素，控制耗时（打印表格文字足够清晰）


def _downscale(img):
    """等比缩放，最长边不超过 MAX_DIM。"""
    import numpy as np
    h, w = img.shape[:2]
    if max(h, w) <= MAX_DIM:
        return img
    scale = MAX_DIM / max(h, w)
    import cv2
    return cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)


def load_image_bytes(abs_path):
    """加载图片为 RGB numpy 数组，支持 jpg/png/heic/pdf。"""
    ext = abs_path.rsplit(".", 1)[-1].lower()
    if ext == "pdf":
        import fitz
        doc = fitz.open(abs_path)
        page = doc[0]
        pix = page.get_pixmap(dpi=140)
        import numpy as np
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        img = img[:, :, :3]  # drop alpha if any
        return _downscale(img)
    if ext in ("heic", "heif"):
        from PIL import Image
        import pillow_heif
        pillow_heif.register_heif_opener()
        im = Image.open(abs_path).convert("RGB")
        import numpy as np
        return _downscale(np.array(im))
    # jpg/png/jpeg
    import cv2
    nparr = cv2.imread(abs_path, cv2.IMREAD_COLOR)
    if nparr is None:
        from PIL import Image
        im = Image.open(abs_path).convert("RGB")
        import numpy as np
        return _downscale(np.array(im))
    return _downscale(cv2.cvtColor(nparr, cv2.COLOR_BGR2RGB))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("start", nargs="?", type=int, default=0)
    ap.add_argument("end", nargs="?", type=int, default=None)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    # 收集去重照片
    data = json.load(io.open(os.path.join(BASE, "specimens.json"), encoding="utf-8"))
    photos = {}
    for rec in data["records"]:
        for ph in rec["photos1"] + rec["photos2"]:
            photos.setdefault(ph["rel"], ph)
    photo_list = sorted(photos.values(), key=lambda p: p["rel"])

    end = args.end if args.end is not None else len(photo_list)
    photo_list = photo_list[args.start:end]

    # 已有结果
    results = {}
    if os.path.isfile(RESULT) and not args.force:
        results = json.load(io.open(RESULT, encoding="utf-8"))

    ocr = RapidOCR()
    log = io.open(os.path.join(BASE, "ocr_progress.log"), "a", encoding="utf-8")

    t0 = time.time()
    done = 0
    skipped = 0
    for ph in photo_list:
        rel = ph["rel"]
        if rel in results and not args.force:
            skipped += 1
            continue
        entry = {"rel": rel, "text": "", "lines": [], "elapsed": 0.0, "error": None}
        st = time.time()
        try:
            img = load_image_bytes(ph["abs"])
            if img is None:
                entry["error"] = "load_failed"
            else:
                result, _ = ocr(img)
                if result:
                    lines = []
                    for line in result:
                        box = line[0]
                        txt = line[1]
                        conf = line[2] if len(line) > 2 and isinstance(line[2], (int, float)) else None
                        ys = [p[1] for p in box]
                        xs = [p[0] for p in box]
                        lines.append({
                            "y0": float(min(ys)), "y1": float(max(ys)),
                            "x0": float(min(xs)), "x1": float(max(xs)),
                            "text": txt, "conf": conf,
                        })
                    entry["lines"] = lines
                    entry["text"] = "\n".join(l["text"] for l in lines)
        except Exception as e:
            entry["error"] = str(e)[:300]
        entry["elapsed"] = round(time.time() - st, 2)
        results[rel] = entry
        done += 1
        if done % 20 == 0:
            with io.open(RESULT, "w", encoding="utf-8") as f:
                json.dump(results, f, ensure_ascii=False)
            log.write(f"progress: {done} this-run, total {len(results)}, {round(time.time()-t0)}s\n")
            log.flush()

    with io.open(RESULT, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False)
    log.write(f"FINISHED: processed {done}, skipped {skipped}, total {len(results)}, {round(time.time()-t0)}s\n")
    log.close()
    print(f"done={done} skipped={skipped} total={len(results)} elapsed={round(time.time()-t0)}s")


if __name__ == "__main__":
    main()
