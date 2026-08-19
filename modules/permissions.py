"""RBAC 权限控制 — 集中定义角色/权限装饰器与查询助手

设计原则（3.0 升级）：
- 现有 ~40 处内联 `current_user.role == 'Admin'` / `in ['Teacher','Admin']` 判断保持不变，
  本模块作为 RBAC 叠加层，仅用于新功能（API、地图、统计、收藏、知识图谱等）。
- User.has_role / User.has_permission 优先查 user_role + role_permission 映射，
  映射缺失时回退旧 Role 字段，保证既有权限不失效。
"""

from functools import wraps
from flask import request, jsonify, flash, redirect, url_for, current_app
from flask_login import current_user
from .database import get_db_connection


def get_user_roles(user_id):
    """返回用户角色代码列表；用户无映射时返回 None（调用方回退旧 Role 字段）"""
    conn = get_db_connection()
    if not conn:
        return None
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT r.RoleCode
            FROM user_role ur
            JOIN role r ON ur.RoleID = r.RoleID
            WHERE ur.UserID = %s
        """, (user_id,))
        rows = cursor.fetchall()
        return [row['RoleCode'] for row in rows] if rows else None
    except Exception as e:
        current_app.logger.info(f"[permissions] get_user_roles error: {e}")
        return None
    finally:
        cursor.close()
        conn.close()


def get_user_permissions(user_id):
    """返回用户权限代码列表；用户无映射时返回 None"""
    conn = get_db_connection()
    if not conn:
        return None
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT DISTINCT p.PermissionCode
            FROM user_role ur
            JOIN role_permission rp ON ur.RoleID = rp.RoleID
            JOIN permission p ON rp.PermissionID = p.PermissionID
            WHERE ur.UserID = %s
        """, (user_id,))
        rows = cursor.fetchall()
        return [row['PermissionCode'] for row in rows] if rows else None
    except Exception as e:
        current_app.logger.info(f"[permissions] get_user_permissions error: {e}")
        return None
    finally:
        cursor.close()
        conn.close()


def _deny(msg="无权访问"):
    """拒绝响应：API 路由返回 JSON 403，页面路由 flash + 跳回首页"""
    if request.path.startswith('/api/'):
        return jsonify({'success': False, 'message': msg}), 403
    flash(msg, 'error')
    return redirect(url_for('specimen.index'))


def role_required(*roles):
    """要求当前用户属于任一指定角色"""
    def deco(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if not current_user.is_authenticated:
                return _deny('请先登录后访问。')
            if not any(current_user.has_role(r) for r in roles):
                return _deny('无权访问，需要角色：' + '/'.join(roles))
            return f(*args, **kwargs)
        return wrapper
    return deco


def permission_required(code):
    """要求当前用户拥有指定权限码"""
    def deco(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if not current_user.is_authenticated:
                return _deny('请先登录后访问。')
            if not current_user.has_permission(code):
                return _deny('缺少权限：' + code)
            return f(*args, **kwargs)
        return wrapper
    return deco


# 既有 Admin-only 装饰器，现在统一从这里引用
admin_required = role_required('Admin')
