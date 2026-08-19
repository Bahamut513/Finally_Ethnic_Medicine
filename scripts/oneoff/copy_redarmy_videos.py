# -*- coding: utf-8 -*-
"""
将「山河本草」专区（science_videos.zone='redarmy'）的视频从共享的
videos/redarmy/（红军本草源视频）物理复制为独立文件，使专区视频拥有自己的
视频文件（不随红军本草侧删除而失效）。

- 目标：science_videos 中 zone='redarmy' 的记录
- 复制为 static/videos/redarmy_zone_{视频id}.mp4 并更新 video_url
- 幂等：目标文件已存在则跳过复制，但仍确保 video_url 指向目标文件。
用法：python copy_redarmy_videos.py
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
VIDEO_DIR = os.path.join(STATIC, 'videos')
os.makedirs(VIDEO_DIR, exist_ok=True)


def main():
    conn = pymysql.connect(**DB)
    cur = conn.cursor(pymysql.cursors.DictCursor)

    cur.execute(
        "SELECT id, title, video_url, cover_image FROM science_videos "
        "WHERE zone='redarmy' ORDER BY id")
    rows = cur.fetchall()

    if not rows:
        print("没有需要复制的视频（已全部处理或没有匹配记录）。")
        return

    updated = copied = 0
    for r in rows:
        src = os.path.join(STATIC, r['video_url'])
        if not os.path.exists(src):
            print(f"[FAIL] 源视频不存在: {src}  (视频 id={r['id']} {r['title']})")
            continue

        # 目标文件名：videos/redarmy_zone_{视频id}.mp4（沿用源文件扩展名）
        ext = os.path.splitext(r['video_url'])[1] or '.mp4'
        target_rel = f"videos/redarmy_zone_{r['id']}{ext}"
        target = os.path.join(STATIC, target_rel)

        if os.path.exists(target):
            print(f"[SKIP-复制] 目标已存在 {target_rel}")
        else:
            shutil.copy2(src, target)
            copied += 1
            print(f"[COPY] {r['title']}  {r['video_url']} -> {target_rel}")

        # 更新数据库指向独立文件
        if r['video_url'] != target_rel:
            cur.execute("UPDATE science_videos SET video_url=%s WHERE id=%s",
                        (target_rel, r['id']))
            updated += 1

    conn.commit()
    cur.close()
    conn.close()
    print(f"\n完成：复制 {copied} 个新视频文件，更新 {updated} 条记录的 video_url。")


if __name__ == '__main__':
    main()
