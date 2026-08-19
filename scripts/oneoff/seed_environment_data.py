# -*- coding: utf-8 -*-
"""
向 environment_log 插入模拟温湿度数据，用于在「仓库环境监控」页面绘制趋势图。

- 近 24 小时：每 5 分钟一条（模拟真实传感器上报频率）
- 24h ~ 7 天：每小时一条
- 7 天 ~ 30 天：每小时一条
- 温湿度按昼夜周期 + 缓慢日漂移 + 随机噪声生成，模拟药材仓库环境
- 幂等：先删除本次将要写入的所有时间戳，再插入，可重复运行
用法：python seed_environment_data.py
"""
import sys
import io
import math
import random
import pymysql
from datetime import datetime, timedelta

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

DB = dict(host='127.0.0.1', user='root', password='123456',
          database='new_ethnic_medicine_db', charset='utf8mb4')

DEVICE = 'esp8266-01'
rng = random.Random(20260816)  # 固定种子，可复现


def temp_at(dt, day_index):
    """昼夜温度曲线：白天气温高、夜间低；叠加 30 天缓慢漂移与噪声。"""
    h = dt.hour
    cycle = 4.5 * math.sin(2 * math.pi * (h - 9) / 24)
    drift = 1.5 * math.sin(2 * math.pi * day_index / 30)
    return round(max(16.0, min(26.0, 21 + cycle + drift + rng.uniform(-0.5, 0.5))), 1)


def hum_at(dt, day_index):
    """湿度与温度大致成反比（白天低、夜间高）。"""
    h = dt.hour
    cycle = -8 * math.sin(2 * math.pi * (h - 9) / 24)
    drift = 1.5 * math.cos(2 * math.pi * day_index / 30)
    return round(max(40.0, min(68.0, 55 + cycle + drift + rng.uniform(-2.5, 2.5))), 1)


def main():
    now = datetime.now().replace(second=0, microsecond=0)

    # 1. 构造时间戳序列
    stamps = []
    # 近 24 小时：每 5 分钟
    for i in range(288):
        stamps.append(now - timedelta(minutes=5 * i))
    # 24h ~ 30 天：每小时（30*24=720 小时，去掉前 24 小时已覆盖的）
    for i in range(24, 720):
        stamps.append(now - timedelta(hours=i))
    stamps.sort()

    # 2. 生成记录
    records = []
    for dt in stamps:
        day_index = (now - dt).days
        records.append((temp_at(dt, day_index), hum_at(dt, day_index),
                        dt.strftime('%Y-%m-%d %H:%M:%S'), DEVICE))

    conn = pymysql.connect(**DB)
    cur = conn.cursor()

    # 3. 幂等：删除本次将写入的时间戳（只影响这些时间点）
    time_list = [r[2] for r in records]
    placeholders = ','.join(['%s'] * len(time_list))
    cur.execute(
        f"DELETE FROM environment_log WHERE RecordTime IN ({placeholders})",
        time_list)
    deleted = cur.rowcount
    print(f"[IDEMPOTENT] 删除已存在的同时间戳记录: {deleted} 条")

    # 4. 批量插入
    cur.executemany(
        "INSERT INTO environment_log (Temperature, Humidity, RecordTime, DeviceID) "
        "VALUES (%s, %s, %s, %s)", records)
    conn.commit()

    cur.execute("SELECT COUNT(*), MIN(RecordTime), MAX(RecordTime) FROM environment_log")
    total, mn, mx = cur.fetchone()
    cur.close()
    conn.close()

    print(f"[INSERT] 新增 {len(records)} 条模拟数据")
    print(f"全表：共 {total} 条，时间范围 {mn} ~ {mx}")


if __name__ == '__main__':
    main()
