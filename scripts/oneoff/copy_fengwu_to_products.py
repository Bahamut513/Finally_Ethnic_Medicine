# -*- coding: utf-8 -*-
"""
将红军本草「沿线风物 · 文化传承」中的包装特产复制到「土特产·文创」的土特产分类。

- 源：redarmy_fengwu（13 个可销售的包装特产条目）
- 目标：self_medicines category='product'（土特产）
- 幂等：若 category='product' 且同名商品已存在则跳过。
用法：python copy_fengwu_to_products.py
"""
import sys
import io
import pymysql

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

DB = dict(host='127.0.0.1', user='root', password='123456',
          database='new_ethnic_medicine_db', charset='utf8mb4')

# 要复制的条目 ItemID -> 参考价（元）。价格仅占位，可在后台随时调整。
PRICES = {
    5: 28.0,    # 核桃糖
    6: 88.0,    # 藏香猪腊肉
    7: 128.0,   # 松茸
    9: 58.0,    # 青稞酒
    11: 98.0,   # 牦牛肉干
    12: 108.0,  # 高原牦牛肉
    13: 32.0,   # 牦牛酸奶
    14: 35.0,   # 苹果干
    15: 42.0,   # 酥油茶
    16: 25.0,   # 糌粑
    17: 30.0,   # 青稞饼
    18: 39.0,   # 会理石榴
    20: 45.0,   # 泸定红樱桃
}


def main():
    conn = pymysql.connect(**DB)
    cur = conn.cursor(pymysql.cursors.DictCursor)

    ids = tuple(PRICES.keys())
    cur.execute("SELECT * FROM redarmy_fengwu WHERE ItemID IN %s AND IsActive=1 ORDER BY SortOrder, ItemID", (ids,))
    rows = cur.fetchall()
    if len(rows) != len(ids):
        print(f"[WARN] 源表命中 {len(rows)} 条，目标 {len(ids)} 条")

    inserted = skipped = 0
    for r in rows:
        cur.execute("SELECT id FROM self_medicines WHERE category='product' AND name=%s", (r['Name'],))
        if cur.fetchone():
            skipped += 1
            print(f"[SKIP] 已存在 {r['Name']}")
            continue

        place = r['Place'] or ''
        env = r['Env'] or ''
        intro = r['Intro'] or ''
        story = r['Story'] or ''
        craft = r['Craft'] or ''
        craft_detail = r['CraftDetail'] or ''

        # 产品特色：资源介绍 + 长征红色记忆
        functions = intro
        if story:
            functions += f"\n\n【红色记忆 · 长征故事】\n{story}"
        # 产地来源：地点 + 生长环境
        usage_dosage = place
        if env:
            usage_dosage += (f"\n\n{env}" if place else env)

        cur.execute(
            """INSERT INTO self_medicines
               (name, category, price, ingredients, properties, functions,
                specifications, usage_dosage, adverse_reactions, contraindications,
                precautions, image_path, is_available, status, sort_order, entry_user_id)
               VALUES (%s, 'product', %s, '', %s, %s, %s, %s, '', '', %s, %s, 1, 1, %s, NULL)""",
            (r['Name'], PRICES[r['ItemID']], craft, functions, craft_detail,
             usage_dosage, intro or '', r['ImagePath'] or '', r['SortOrder'] or 0))
        inserted += 1
        print(f"[OK] {r['Name']}  ¥{PRICES[r['ItemID']]:.2f}  img={r['ImagePath']}")

    conn.commit()
    cur.close()
    conn.close()
    print(f"\n完成：新增 {inserted} 条，跳过 {skipped} 条。")


if __name__ == '__main__':
    main()
