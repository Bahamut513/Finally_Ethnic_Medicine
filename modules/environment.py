from flask import Blueprint, request, jsonify, render_template, make_response
from flask_login import login_required, current_user
from .database import get_db_connection
from datetime import datetime, timedelta
import functools
import requests
import csv
from io import StringIO
import traceback
import os
from dotenv import load_dotenv
import logging
logger = logging.getLogger(__name__)

load_dotenv()

environment_bp = Blueprint('environment', __name__)

# API密钥验证（从环境变量读取，未配置时生成随机密钥防止猜测）
_API_KEY_RAW = os.getenv('ENVIRONMENT_API_KEY')
if _API_KEY_RAW and _API_KEY_RAW != 'your-secret-api-key-2026':
    API_KEY = _API_KEY_RAW
else:
    import secrets
    API_KEY = secrets.token_hex(16)
    logger.warning(f"[WARNING] ENVIRONMENT_API_KEY 未配置，已生成随机密钥: {API_KEY[:8]}...")

# ===== 实时数据缓存（内存，不依赖数据库历史记录） =====
_real_time_data = {
    'temperature': None,
    'humidity': None,
    'device_id': None,
    'record_time': None,      # 传感器上报的时间
    'received_at': None,      # 服务器收到数据的时间（用于判断在线状态）
    'update_count': 0,        # 总接收次数
}

def require_api_key(f):
    """API密钥验证装饰器"""
    @functools.wraps(f)
    def decorated(*args, **kwargs):
        api_key = request.headers.get('X-API-Key')
        if api_key and api_key == API_KEY:
            return f(*args, **kwargs)
        return jsonify({'success': False, 'message': '未授权'}), 401
    return decorated

#

def _calculate_uptime(hours):
    """计算指定小时内的设备在线率（基于5分钟窗口）"""
    try:
        conn = get_db_connection()
        if not conn:
            return 0
        cursor = conn.cursor()
        # 统计指定时段内有多少个5分钟窗口有数据
        # 预期窗口数 = hours * 12（每小时12个5分钟窗口）
        cursor.execute("""
            SELECT COUNT(DISTINCT FLOOR(UNIX_TIMESTAMP(RecordTime) / 300)) as filled_windows
            FROM environment_log
            WHERE RecordTime >= NOW() - INTERVAL %s HOUR
        """, (hours,))
        result = cursor.fetchone()
        cursor.close()
        conn.close()

        filled = result[0] if result and result[0] else 0
        expected = hours * 12  # 每5分钟一个窗口
        if expected == 0:
            return 0
        return min(100.0, filled / expected * 100)
    except Exception as e:
        logger.warning(f"[WARN] 在线率计算失败: {e}")
        return 0

#

# 天气成功结果缓存：wttr.in 偶发不可用时的兜底数据
_weather_cache = {'data': None, 'at': None}

@environment_bp.route('/api/weather/proxy')
def weather_proxy():
    """天气代理接口 — 使用 wttr.in 获取实时天气；失败时回退最近一次成功缓存"""
    try:
        import urllib.request, json as _json
        city = request.args.get('city', 'Chengdu')

        url = f'https://wttr.in/{city}?format=j1&lang=zh'
        resp = urllib.request.urlopen(url, timeout=8)
        data = _json.loads(resp.read())

        cc = data['current_condition'][0]

        # 天气描述取中文
        weather_desc = cc.get('weatherDesc', [{'value': ''}])[0]['value']

        payload = {
            'success': True,
            'temp': cc.get('temp_C', '--'),
            'feels_like': cc.get('FeelsLikeC', '--'),
            'text': weather_desc,
            'humidity': cc.get('humidity', '--'),
            'pressure': cc.get('pressure', '--'),
            'visibility': cc.get('visibility', '--'),
            'wind': cc.get('windspeedKmph', '--'),
            'wind_dir': cc.get('winddir16Point', ''),
            'uv': cc.get('uvIndex', '--'),
            'cloud': cc.get('cloudcover', '--'),
            'city': data.get('nearest_area', [{'areaName': [{'value': city}]}])[0]['areaName'][0]['value']
        }
        _weather_cache['data'] = payload
        _weather_cache['at'] = datetime.now()
        return jsonify(payload)

    except Exception as e:
        logger.info(f"天气代理错误: {e}")
        cached = _weather_cache.get('data')
        if cached and _weather_cache.get('at') and \
                (datetime.now() - _weather_cache['at']).total_seconds() <= 600:
            stale = dict(cached)
            stale['cached'] = True
            return jsonify(stale)
        return jsonify({'success': False, 'message': str(e)}), 500


# 

@environment_bp.route('/api/environment/update', methods=['POST'])
@require_api_key
def update_environment():
    """ESP8266上传温湿度数据"""
    try:
        data = request.get_json()
        if not data:
            return jsonify({'success': False, 'message': '请提供JSON数据'}), 400
        
        temperature = data.get('temperature')
        humidity = data.get('humidity')
        device_id = data.get('device_id', 'esp8266-01')
        
        if temperature is None or humidity is None:
            return jsonify({'success': False, 'message': '缺少温度或湿度参数'}), 400
        
        conn = get_db_connection()
        if not conn:
            return jsonify({'success': False, 'message': '数据库连接失败'}), 500
        
        cursor = conn.cursor()
        
        cursor.execute("""
            INSERT INTO environment_log (Temperature, Humidity, DeviceID)
            VALUES (%s, %s, %s)
        """, (temperature, humidity, device_id))
        
        conn.commit()
        cursor.close()
        conn.close()

        # 更新实时缓存
        _real_time_data['temperature'] = temperature
        _real_time_data['humidity'] = humidity
        _real_time_data['device_id'] = device_id
        _real_time_data['record_time'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        _real_time_data['received_at'] = datetime.now()
        _real_time_data['update_count'] += 1

        logger.info(f"[OK] 环境数据已记录: {temperature}C, {humidity}% (设备: {device_id})")
        
        return jsonify({
            'success': True,
            'message': '数据记录成功'
        })
        
    except Exception as e:
        logger.error(f"[ERROR] 环境数据记录失败: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500


@environment_bp.route('/api/environment/latest')
def get_latest_environment():
    """获取最新温湿度数据（基于实时缓存，不依赖数据库历史记录）"""
    try:
        conn = get_db_connection()
        if not conn:
            return jsonify({'success': False, 'message': '数据库连接失败'}), 500

        cursor = conn.cursor(dictionary=True)

        # 判断设备状态（基于实时缓存的接收时间）
        OFFLINE_THRESHOLD_MINUTES = 5  # 超过5分钟无新数据认为传感器不在线

        if _real_time_data['received_at'] is None:
            status = 'offline'   # 从未收到过传感器数据
            latest = None
        else:
            seconds_ago = (datetime.now() - _real_time_data['received_at']).total_seconds()
            mins_ago = int(seconds_ago / 60)

            temp = _real_time_data['temperature']
            hum = _real_time_data['humidity']

            if seconds_ago > OFFLINE_THRESHOLD_MINUTES * 60:
                status = 'offline'   # 数据过期，传感器已断开
            elif temp is None or hum is None:
                status = 'error'     # 数据不完整
            elif temp < -20 or temp > 60 or hum < 0 or hum > 100:
                status = 'error'     # 数值超出合理范围，传感器故障
            else:
                status = 'online'    # 一切正常

            latest = {
                'Temperature': temp,
                'Humidity': hum,
                'RecordTime': _real_time_data['record_time'],
                'minutes_ago': mins_ago,
                'update_count': _real_time_data['update_count']
            }

        # 获取24小时内的统计数据（仍从DB读取，用于统计卡片）
        cursor.execute("""
            SELECT
                COALESCE(AVG(Temperature), 0) as avg_temp,
                COALESCE(MIN(Temperature), 0) as min_temp,
                COALESCE(MAX(Temperature), 0) as max_temp,
                COALESCE(AVG(Humidity), 0) as avg_hum,
                COALESCE(MIN(Humidity), 0) as min_hum,
                COALESCE(MAX(Humidity), 0) as max_hum,
                COUNT(*) as record_count
            FROM environment_log
            WHERE RecordTime >= NOW() - INTERVAL 24 HOUR
        """)
        stats = cursor.fetchone()

        cursor.close()
        conn.close()

        return jsonify({
            'success': True,
            'latest': latest,
            'stats': stats,
            'status': status
        })

    except Exception as e:
        logger.error(f"[ERROR] 获取最新环境数据失败: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500


@environment_bp.route('/api/environment/history')
def get_environment_history():
    """获取历史数据（用于图表）"""
    try:
        hours = request.args.get('hours', 24, type=int)
        
        conn = get_db_connection()
        if not conn:
            return jsonify({'success': False, 'message': '数据库连接失败'}), 500
        
        cursor = conn.cursor(dictionary=True)
        
        # 修复时间格式化
        cursor.execute("""
            SELECT 
                DATE_FORMAT(RecordTime, '%Y-%m-%d %H:00') as time,
                AVG(Temperature) as avg_temp,
                AVG(Humidity) as avg_hum,
                COUNT(*) as sample_count
            FROM (
                SELECT 
                    Temperature, 
                    Humidity,
                    RecordTime
                FROM environment_log 
                WHERE RecordTime >= NOW() - INTERVAL %s HOUR
            ) as t
            GROUP BY DATE_FORMAT(RecordTime, '%Y-%m-%d %H:00')
            ORDER BY time
        """, (hours,))
        
        history = cursor.fetchall()
        
        # 获取最近20条原始记录
        cursor.execute("""
            SELECT 
                Temperature, 
                Humidity,
                DATE_FORMAT(RecordTime, '%Y-%m-%d %H:%i:%s') as RecordTime,
                DeviceID
            FROM environment_log 
            ORDER BY RecordTime DESC 
            LIMIT 20
        """)
        recent = cursor.fetchall()
        
        cursor.close()
        conn.close()
        
        return jsonify({
            'success': True,
            'data': history,
            'recent': recent,
            'total': len(history)
        })
        
    except Exception as e:
        logger.error(f"[ERROR] 获取环境历史数据失败: {e}")
        return jsonify({'success': False, 'message': str(e)}), 500


@environment_bp.route('/api/environment/chart')
def get_environment_chart():
    """获取温湿度趋势图数据（纯历史数据，不依赖实时缓存）

    时间锚点策略：
    - 先查找数据库中最新一条记录的时间
    - 如果最新记录在 period 范围内，以 NOW() 为锚点
    - 如果最新记录已超出 period 范围（传感器长期离线），
      则以最新记录时间为锚点，展示最近 N 小时/天的历史数据
    - 保证即使在无实时数据的情况下也能绘制历史趋势图
    """
    try:
        chart_type = request.args.get('type', 'temp')
        period = request.args.get('period', '24h')

        # 根据 period 确定查询粒度和时间范围
        period_config = {
            '24h': {'hours': 24, 'group_format': '%Y-%m-%d %H:00',   'label': '每小时'},
            '7d':  {'hours': 168, 'group_format': '%Y-%m-%d %H:00',  'label': '每4小时'},
            '30d': {'hours': 720, 'group_format': '%Y-%m-%d',         'label': '每天'},
        }

        config = period_config.get(period, period_config['24h'])
        hours = config['hours']
        group_format = config['group_format']

        conn = get_db_connection()
        if not conn:
            return jsonify({'success': False, 'message': '数据库连接失败'}), 500

        cursor = conn.cursor(dictionary=True)

        # 1. 先查数据库中最新记录时间
        cursor.execute("SELECT MAX(RecordTime) as latest_time FROM environment_log")
        latest_row = cursor.fetchone()
        latest_time = latest_row['latest_time'] if latest_row else None

        # 2. 根据 chart_type 选择字段（白名单查找，防止 SQL 注入）
        _CHART_FIELDS = {'temp': 'AVG(Temperature)', 'humidity': 'AVG(Humidity)'}
        value_field = _CHART_FIELDS.get(chart_type, 'AVG(Humidity)')

        # 3. 决定时间锚点：优先用 NOW()，如果最新数据太久远则用最新记录时间
        data_source_note = ''
        if latest_time is None:
            # 数据库中完全没有记录
            cursor.close()
            conn.close()
            return jsonify({
                'success': True,
                'data': [],
                'period': period,
                'type': chart_type,
                'total': 0,
                'data_source': 'empty'
            })

        seconds_since_latest = (datetime.now() - latest_time).total_seconds()
        period_seconds = hours * 3600

        if seconds_since_latest <= period_seconds:
            # 最新数据在时间范围内，以 NOW 为锚点
            anchor_expr = 'NOW()'
            data_source_note = '实时'
        else:
            # 最新数据已超出范围，以最新记录时间为锚点
            anchor_expr = '%s'
            data_source_note = '历史数据（传感器离线）'

        # 4. 查询聚合数据
        if anchor_expr == 'NOW()':
            cursor.execute(f"""
                SELECT
                    DATE_FORMAT(RecordTime, %s) as time,
                    {value_field} as value,
                    COUNT(*) as sample_count
                FROM environment_log
                WHERE RecordTime >= NOW() - INTERVAL %s HOUR
                GROUP BY DATE_FORMAT(RecordTime, %s)
                ORDER BY time ASC
            """, (group_format, hours, group_format))
        else:
            cursor.execute(f"""
                SELECT
                    DATE_FORMAT(RecordTime, %s) as time,
                    {value_field} as value,
                    COUNT(*) as sample_count
                FROM environment_log
                WHERE RecordTime >= %s - INTERVAL %s HOUR
                GROUP BY DATE_FORMAT(RecordTime, %s)
                ORDER BY time ASC
            """, (group_format, latest_time, hours, group_format))

        rows = cursor.fetchall()
        cursor.close()
        conn.close()

        # 5. 构建数据列表
        data = []
        for row in rows:
            if row['value'] is not None:
                data.append({
                    'time': row['time'],
                    'value': round(float(row['value']), 1),
                    'sample_count': row['sample_count']
                })

        # 6. 7天视图采样：减少数据密度
        if period == '7d' and len(data) > 42:
            step = max(1, len(data) // 42)
            data = data[::step]

        return jsonify({
            'success': True,
            'data': data,
            'period': period,
            'type': chart_type,
            'total': len(data),
            'data_source': data_source_note
        })

    except Exception as e:
        logger.error(f"[ERROR] 获取图表数据失败: {e}")
        traceback.print_exc()
        return jsonify({'success': False, 'message': str(e)}), 500


@environment_bp.route('/api/environment/stats')
def get_environment_stats():
    """获取环境统计信息"""
    try:
        conn = get_db_connection()
        if not conn:
            return jsonify({'success': False, 'message': '数据库连接失败'}), 500
        cursor = conn.cursor(dictionary=True)
        
        # 今日统计
        cursor.execute("""
            SELECT 
                COALESCE(AVG(Temperature), 0) as avg_temp,
                COALESCE(AVG(Humidity), 0) as avg_hum,
                COUNT(*) as count
            FROM environment_log 
            WHERE DATE(RecordTime) = CURDATE()
        """)
        today = cursor.fetchone()
        if today:
            today['avg_temp'] = float(today['avg_temp'])
            today['avg_hum'] = float(today['avg_hum'])
        
        # 昨日统计
        cursor.execute("""
            SELECT 
                COALESCE(AVG(Temperature), 0) as avg_temp,
                COALESCE(AVG(Humidity), 0) as avg_hum
            FROM environment_log 
            WHERE DATE(RecordTime) = CURDATE() - INTERVAL 1 DAY
        """)
        yesterday = cursor.fetchone()
        if yesterday:
            yesterday['avg_temp'] = float(yesterday['avg_temp'])
            yesterday['avg_hum'] = float(yesterday['avg_hum'])
        
        # 本月统计
        cursor.execute("""
            SELECT 
                COUNT(DISTINCT DATE(RecordTime)) as days,
                COUNT(*) as total
            FROM environment_log 
            WHERE MONTH(RecordTime) = MONTH(CURDATE())
            AND YEAR(RecordTime) = YEAR(CURDATE())
        """)
        month = cursor.fetchone()
        
        # 总记录数
        cursor.execute("SELECT COUNT(*) as total FROM environment_log")
        total = cursor.fetchone()
        
        # 最早记录时间
        cursor.execute("SELECT RecordTime FROM environment_log ORDER BY RecordTime ASC LIMIT 1")
        first = cursor.fetchone()
        
        cursor.close()
        conn.close()
        
        runtime = 0
        if first and first['RecordTime']:
            runtime = (datetime.now() - first['RecordTime']).total_seconds()

        # 计算设备在线率（基于实际数据）
        uptime_24h = _calculate_uptime(24)
        uptime_7d = _calculate_uptime(168)

        return jsonify({
            'success': True,
            'today': today,
            'yesterday': yesterday,
            'month': month,
            'total': total['total'] if total else 0,
            'runtime': runtime,
            'uptime_24h': round(uptime_24h, 1),
            'uptime_7d': round(uptime_7d, 1)
        })
        
    except Exception as e:
        logger.error(f"[ERROR] 获取统计失败: {e}")
        return jsonify({'success': False, 'message': str(e)}), 500


@environment_bp.route('/api/environment/export')
def export_environment_data():
    """导出环境数据"""
    try:
        hours = request.args.get('hours', 24, type=int)
        format_type = request.args.get('format', 'csv')
        
        logger.info(f"导出数据: hours={hours}, format={format_type}")
        
        conn = get_db_connection()
        if not conn:
            return jsonify({'success': False, 'message': '数据库连接失败'}), 500
            
        cursor = conn.cursor(dictionary=True)
        
        cursor.execute("""
            SELECT 
                RecordTime,
                Temperature,
                Humidity,
                DeviceID
            FROM environment_log 
            WHERE RecordTime >= NOW() - INTERVAL %s HOUR
            ORDER BY RecordTime DESC
        """, (hours,))
        
        rows = cursor.fetchall()
        cursor.close()
        conn.close()
        
        # 在Python中格式化时间
        data = []
        for row in rows:
            data.append({
                '时间': row['RecordTime'].strftime('%Y-%m-%d %H:%M:%S') if row['RecordTime'] else '',
                '温度': f"{row['Temperature']:.1f}" if row['Temperature'] else '',
                '湿度': f"{row['Humidity']:.1f}" if row['Humidity'] else '',
                '设备编号': row['DeviceID'] or ''
            })
        
        logger.info(f"导出数据条数: {len(data)}")
        
        if format_type == 'csv':
            output = StringIO()
            if data:
                writer = csv.DictWriter(output, fieldnames=['时间', '温度', '湿度', '设备编号'])
                writer.writeheader()
                writer.writerows(data)
            else:
                output.write('时间,温度,湿度,设备编号\n')
            
            response = make_response(output.getvalue())
            response.headers['Content-Type'] = 'text/csv; charset=utf-8'
            response.headers['Content-Disposition'] = f'attachment; filename=environment_{hours}h.csv'
            return response
            
        elif format_type == 'excel':
            output = StringIO()
            if data:
                writer = csv.DictWriter(output, fieldnames=['时间', '温度', '湿度', '设备编号'])
                writer.writeheader()
                writer.writerows(data)
            else:
                output.write('时间,温度,湿度,设备编号\n')
            
            response = make_response(output.getvalue())
            response.headers['Content-Type'] = 'application/vnd.ms-excel; charset=utf-8'
            response.headers['Content-Disposition'] = f'attachment; filename=environment_{hours}h.xls'
            return response
            
        return jsonify({'success': False, 'message': '不支持的格式'}), 400
            
    except Exception as e:
        logger.error(f"[ERROR] 导出失败: {e}")
        traceback.print_exc()
        return jsonify({'success': False, 'message': str(e)}), 500


# 

@environment_bp.route('/environment/history')
def environment_history():
    """环境监控历史页面"""
    return render_template('environment_history.html')