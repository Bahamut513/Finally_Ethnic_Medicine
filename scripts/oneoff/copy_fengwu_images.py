# -*- coding: utf-8 -*-
"""
将土特产商品图片从共享的 uploads/redarmy/（沿线风物原图）物理复制为独立文件，
使土特产商品拥有自己的图片文件（不随红军本草侧删除而失效）。

- 目标：self_medicines 中 category='product' 且 image_path 以 uploads/redarmy/ 开头的记录
- 复制为 static/uploads/self_{商品id}.jpg 并更新 image_path
- 幂等：目标文件已存在则跳过复制，但仍确保 image_path 指向目标文件。
用法：python copy_fengwu_images.py
"""
import os
import sys
import io
import shutil
import pymysql

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

DB = dict(host='127.0.0.1', user='root', password='123456',
          database='new_ethnic_medicine_db', charset='utf8mb4')
STATIC = 'static'
UPLOAD_DIR = os.path.join(STATIC, 'uploads')
os.makedirs(UPLOAD_DIR, exist_ok=True)


def main():
    conn = pymysql.connect(**DB)
    cur = conn.cursor(pymysql.cursors.DictCursor)

    cur.execute(
        "SELECT id, name, image_path FROM self_medicines "
        "WHERE category='product' AND image_path LIKE 'uploads/redarmy/%' ORDER BY id")
    rows = cur.fetchall()

    if not rows:
        print("没有需要复制的图片（已全部处理或没有匹配记录）。")
        return

    updated = copied = 0
    for r in rows:
        src = os.path.join(STATIC, r['image_path'])
        if not os.path.exists(src):
            print(f"[FAIL] 源图片不存在: {src}  (商品 id={r['id']} {r['name']})")
            continue
        # 目标文件名：uploads/self_{商品id}.jpg
        target_rel = f"uploads/self_{r['id']}.jpg"
        target = os.path.join(STATIC, target_rel)

        if os.path.exists(target):
            print(f"[SKIP-复制] 目标已存在 {target_rel}")
        else:
            shutil.copy2(src, target)
            copied += 1
            print(f"[COPY] {r['name']}  {r['image_path']} -> {target_rel}")

        # 更新数据库指向独立文件
        if r['image_path'] != target_rel:
            cur.execute("UPDATE self_medicines SET image_path=%s WHERE id=%s",
                        (target_rel, r['id']))
            updated += 1

    conn.commit()
    cur.close()
    conn.close()
    print(f"\n完成：复制 {copied} 个新图片文件，更新 {updated} 条记录的 image_path。")


if __name__ == '__main__':
    main()
