# -*- coding: utf-8 -*-
"""
将红军本草模块（redarmy_stories）的长征医药故事视频复制到科普专区新专区
「山河本草——红军征途高原植物宣讲栏目」（science_videos.zone='redarmy'）。

- 每个启用的故事（is_active=1 且有 video_url）生成一张封面缩略图并写入 science_videos。
- 幂等：若 zone='redarmy' 且 video_url 已存在则跳过。
用法：python copy_redarmy_videos_to_zone.py
"""
import os
import sys
import io
import pymysql
import cv2

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

DB = dict(host='127.0.0.1', user='root', password='123456',
          database='new_ethnic_medicine_db', charset='utf8mb4')
STATIC = 'static'
COVER_DIR = os.path.join(STATIC, 'videos', 'covers')
os.makedirs(COVER_DIR, exist_ok=True)


def probe_and_cover(video_path, cover_path):
    """读取视频时长（秒）并抽取一帧存为封面。返回 (duration, cover_relpath) 或 (None, None)。"""
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return None, None
    fps = cap.get(cv2.CAP_PROP_FPS)
    frames = cap.get(cv2.CAP_PROP_FRAME_COUNT)
    duration = int(frames / fps) if fps and frames else 0
    # 优先取中段帧，避免片头黑屏
    target = int(frames * 0.45) if frames > 0 else 0
    cap.set(cv2.CAP_PROP_POS_FRAMES, target)
    ok, frame = cap.read()
    if not ok:
        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        ok, frame = cap.read()
    cap.release()
    if not ok:
        return duration, None
    cv2.imwrite(cover_path, frame, [cv2.IMWRITE_JPEG_QUALITY, 82])
    return duration, os.path.relpath(cover_path, STATIC).replace('\\', '/')


def plant_name_from_title(title):
    """标题如 '飞夺泸定桥·蓝雪花' -> '蓝雪花'；无分隔符返回空串。"""
    if '·' in title:
        suffix = title.split('·')[-1].strip()
        # 过滤明显不是植物名的结尾（如引号内整句）
        if suffix and len(suffix) <= 12:
            return suffix
    return ''


def main():
    conn = pymysql.connect(**DB)
    cur = conn.cursor(pymysql.cursors.DictCursor)

    cur.execute(
        "SELECT * FROM redarmy_stories WHERE is_active = 1 AND video_url != '' "
        "ORDER BY sort_order, id")
    stories = cur.fetchall()

    inserted = skipped = failed = 0
    for s in stories:
        vurl = s['video_url']
        # 幂等检查
        cur.execute(
            "SELECT id FROM science_videos WHERE zone = 'redarmy' AND video_url = %s",
            (vurl,))
        if cur.fetchone():
            skipped += 1
            print(f"[SKIP] 已存在 {s['title']}")
            continue

        video_path = os.path.join(STATIC, vurl)
        if not os.path.exists(video_path):
            print(f"[FAIL] 视频文件不存在: {video_path}")
            failed += 1
            continue

        cover_rel = ''
        duration = 0
        try:
            duration, cover_rel = probe_and_cover(
                video_path,
                os.path.join(COVER_DIR, f"redarmy_cover_{s['id']}.jpg"))
        except Exception as e:
            print(f"[WARN] 封面生成失败 {s['title']}: {e}")

        plant = plant_name_from_title(s['title'])
        cur.execute(
            """INSERT INTO science_videos
               (title, description, video_url, cover_image, duration, category, zone,
                specimen_type, plant_name, tags, teacher_name, view_count, sort_order, status)
               VALUES (%s, %s, %s, %s, %s, 'short', 'redarmy',
                       '', %s, %s, '', 0, %s, 1)""",
            (s['title'], s['content'] or '', vurl, cover_rel or '', duration,
             plant, plant or '', s['sort_order'] or 0))
        inserted += 1
        print(f"[OK] {s['title']}  duration={duration}s  cover={cover_rel or '(fallback)'}  plant={plant or '-'}")

    conn.commit()
    cur.close()
    conn.close()
    print(f"\n完成：新增 {inserted} 条，跳过 {skipped} 条，失败 {failed} 条。"
          f"共 {inserted + skipped + failed} 个启用故事。")


if __name__ == '__main__':
    main()
