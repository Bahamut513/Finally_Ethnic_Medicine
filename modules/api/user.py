"""用户侧 API — 收藏 + 管理员角色分配"""

from flask import Blueprint, request, jsonify, g

from modules.database import get_db_connection
from .auth import api_required, api_user

user_api = Blueprint('api_user', __name__)


def _favorite_name(cur, target_type, target_id):
    """解析收藏对象的显示名称（用于列表展示）"""
    try:
        if target_type == 'plant':
            cur.execute("SELECT ChineseName FROM plant_species WHERE PlantID = %s", (target_id,))
        elif target_type == 'material':
            cur.execute("SELECT MedicineName FROM material_specimen WHERE MaterialID = %s", (target_id,))
        elif target_type == 'herbarium':
            cur.execute("SELECT SpecimenID FROM herbarium_specimen WHERE SpecimenID = %s", (target_id,))
        elif target_type == 'resin':
            cur.execute("SELECT ResinName FROM resin_specimen WHERE ResinID = %s", (target_id,))
        elif target_type == 'video':
            cur.execute("SELECT title FROM science_videos WHERE id = %s", (target_id,))
        else:
            return None
        row = cur.fetchone()
        return row[0] if row else None
    except Exception:
        return None


@user_api.route('/favorites', methods=['GET'])
@api_required
def list_favorites():
    u = g.api_user
    conn = get_db_connection()
    if not conn:
        return jsonify({'success': False, 'message': '数据库不可用'}), 500
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(
            "SELECT FavoriteID, TargetType, TargetID, CreatedAt FROM favorite "
            "WHERE UserID = %s ORDER BY CreatedAt DESC", (u.id,))
        rows = cur.fetchall()
        for r in rows:
            r['name'] = _favorite_name(cur, r['TargetType'], r['TargetID'])
        return jsonify({'success': True, 'results': rows})
    except Exception as e:
        return jsonify({'success': False, 'message': f'查询失败: {e}'}), 500
    finally:
        cur.close()
        conn.close()


@user_api.route('/favorites', methods=['POST'])
@api_required
def add_favorite():
    u = g.api_user
    data = request.get_json(silent=True) or {}
    target_type = (data.get('target_type') or '').strip()
    target_id = (data.get('target_id') or '').strip()
    if not target_type or not target_id:
        return jsonify({'success': False, 'message': '缺少 target_type / target_id'}), 400

    conn = get_db_connection()
    if not conn:
        return jsonify({'success': False, 'message': '数据库不可用'}), 500
    cur = conn.cursor()
    try:
        cur.execute(
            "INSERT IGNORE INTO favorite (UserID, TargetType, TargetID) VALUES (%s, %s, %s)",
            (u.id, target_type, target_id))
        conn.commit()
        return jsonify({'success': True})
    except Exception as e:
        conn.rollback()
        return jsonify({'success': False, 'message': f'收藏失败: {e}'}), 500
    finally:
        cur.close()
        conn.close()


@user_api.route('/favorites', methods=['DELETE'])
@api_required
def delete_favorite():
    u = api_user()
    data = request.get_json(silent=True) or {}
    target_type = (data.get('target_type') or '').strip()
    target_id = (data.get('target_id') or '').strip()
    if not target_type or not target_id:
        return jsonify({'success': False, 'message': '缺少 target_type / target_id'}), 400

    conn = get_db_connection()
    if not conn:
        return jsonify({'success': False, 'message': '数据库不可用'}), 500
    cur = conn.cursor()
    try:
        cur.execute(
            "DELETE FROM favorite WHERE UserID = %s AND TargetType = %s AND TargetID = %s",
            (u.id, target_type, target_id))
        conn.commit()
        return jsonify({'success': True, 'deleted': cur.rowcount})
    except Exception as e:
        conn.rollback()
        return jsonify({'success': False, 'message': f'取消收藏失败: {e}'}), 500
    finally:
        cur.close()
        conn.close()


@user_api.route('/admin/users/<int:uid>/roles', methods=['POST'])
@api_required
def set_user_role(uid):
    """管理员为用户分配角色：同步 sys_user.Role 与 user_role 映射"""
    if not g.api_user.has_role('Admin'):
        return jsonify({'success': False, 'message': '无权访问，需要角色：Admin'}), 403
    data = request.get_json(silent=True) or {}
    role = (data.get('role') or '').strip()
    valid_roles = ('Admin', 'Teacher', 'Student', 'Expert', 'Researcher')
    if role not in valid_roles:
        return jsonify({'success': False, 'message': '无效角色'}), 400

    conn = get_db_connection()
    if not conn:
        return jsonify({'success': False, 'message': '数据库不可用'}), 500
    cur = conn.cursor()
    try:
        cur.execute("SELECT UserID FROM sys_user WHERE UserID = %s", (uid,))
        if not cur.fetchone():
            return jsonify({'success': False, 'message': '用户不存在'}), 404
        cur.execute("UPDATE sys_user SET Role = %s WHERE UserID = %s", (role, uid))
        cur.execute("SELECT RoleID FROM role WHERE RoleCode = %s", (role,))
        row = cur.fetchone()
        if row:
            cur.execute("DELETE FROM user_role WHERE UserID = %s", (uid,))
            cur.execute("INSERT IGNORE INTO user_role (UserID, RoleID) VALUES (%s, %s)", (uid, row[0]))
        conn.commit()
        return jsonify({'success': True})
    except Exception as e:
        conn.rollback()
        return jsonify({'success': False, 'message': f'分配失败: {e}'}), 500
    finally:
        cur.close()
        conn.close()
