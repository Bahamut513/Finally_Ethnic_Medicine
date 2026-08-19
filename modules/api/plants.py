"""植物 API — 列表 + 详情（含植物知识、标本计数）"""

from flask import Blueprint, request, jsonify

from modules.database import get_db_connection

plants_api = Blueprint('api_plants', __name__)


@plants_api.route('/plants', methods=['GET'])
def list_plants():
    keyword = (request.args.get('keyword') or '').strip()
    page = max(int(request.args.get('page', 1) or 1), 1)
    per_page = min(max(int(request.args.get('per_page', 12) or 12), 1), 50)
    offset = (page - 1) * per_page

    conn = get_db_connection()
    if not conn:
        return jsonify({'success': False, 'message': '数据库不可用'}), 500
    cur = conn.cursor(dictionary=True)
    try:
        where, params = '', []
        if keyword:
            where = "WHERE ChineseName LIKE %s OR LatinName LIKE %s"
            kw = f"%{keyword}%"
            params = [kw, kw]
        cur.execute(f"SELECT COUNT(*) AS c FROM plant_species {where}", params)
        total = cur.fetchone()['c']
        cur.execute(
            f"SELECT PlantID, ChineseName, LatinName, LatinNameAuthority, Family, Genus, VideoUrl "
            f"FROM plant_species {where} ORDER BY ChineseName LIMIT %s OFFSET %s",
            params + [per_page, offset])
        rows = cur.fetchall()
        return jsonify({'success': True, 'total': total, 'page': page,
                        'per_page': per_page, 'results': rows})
    except Exception as e:
        return jsonify({'success': False, 'message': f'查询失败: {e}'}), 500
    finally:
        cur.close()
        conn.close()


@plants_api.route('/plants/<plant_id>', methods=['GET'])
def plant_detail(plant_id):
    conn = get_db_connection()
    if not conn:
        return jsonify({'success': False, 'message': '数据库不可用'}), 500
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT * FROM plant_species WHERE PlantID = %s", (plant_id,))
        plant = cur.fetchone()
        if not plant:
            return jsonify({'success': False, 'message': '植物不存在'}), 404

        # 植物知识
        cur.execute("SELECT * FROM plant_knowledge WHERE plant_id = %s", (plant_id,))
        plant['knowledge'] = cur.fetchone()

        # 关联标本计数
        cur.execute("SELECT COUNT(*) AS c FROM herbarium_specimen WHERE PlantID=%s AND AuditStatus='Approved'", (plant_id,))
        plant['herbarium_count'] = cur.fetchone()['c']
        cur.execute("SELECT COUNT(*) AS c FROM material_specimen WHERE PlantID=%s AND AuditStatus='Approved'", (plant_id,))
        plant['material_count'] = cur.fetchone()['c']
        cur.execute("SELECT COUNT(*) AS c FROM resin_specimen WHERE PlantID=%s AND AuditStatus='Approved'", (plant_id,))
        plant['resin_count'] = cur.fetchone()['c']

        return jsonify({'success': True, 'result': plant})
    except Exception as e:
        return jsonify({'success': False, 'message': f'查询失败: {e}'}), 500
    finally:
        cur.close()
        conn.close()
