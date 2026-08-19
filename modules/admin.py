from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, current_app
from flask_login import login_required, current_user
from .database import get_db_connection
from .permissions import admin_required

admin_bp = Blueprint('admin', __name__)

# 临时密码存储（管理员重置后可持续查看，直到再次重置）
_temp_passwords = {}  # {user_id: password}

@admin_bp.route('/api/users')
@login_required
@admin_required
def get_users():
    users = query_all_users()
    # 隐藏密码字段
    for u in users:
        u.pop('Password', None)
    return jsonify({"data": users})

@admin_bp.route('/admin/users')
@login_required
@admin_required
def admin_users():
    users = get_all_users_for_admin()
    return render_template('admin_users.html', users=users, temp_passwords=_temp_passwords)

@admin_bp.route('/admin/delete_user/<int:id>', methods=['POST'])
@login_required
@admin_required
def admin_delete_user(id):
    if id == current_user.id:
        flash('不能删除自己！', 'error')
    elif delete_user(id):
        flash('用户已删除。', 'success')
    else:
        flash('删除失败。', 'error')

    return redirect('/admin/users')

@admin_bp.route('/admin/user/<int:id>')
@login_required
@admin_required
def admin_user_detail(id):
    """查看用户详细信息"""
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/admin/users')
    cursor = conn.cursor(dictionary=True)
    try:
        # 用户基本信息
        cursor.execute("SELECT * FROM sys_user WHERE UserID = %s", (id,))
        user = cursor.fetchone()
        if not user:
            return "用户不存在", 404
        
        # 密码脱敏
        if 'Password' in user:
            user['Password'] = '••••••••'
        
        # 获取提交的腊叶标本数量
        cursor.execute("SELECT COUNT(*) as c FROM herbarium_specimen WHERE EntryUserID = %s", (id,))
        herb_count = cursor.fetchone()['c']
        
        # 获取提交的药材标本数量
        cursor.execute("SELECT COUNT(*) as c FROM material_specimen WHERE EntryUserID = %s", (id,))
        mat_count = cursor.fetchone()['c']
        
        # 获取提交的视频数量
        cursor.execute("SELECT COUNT(*) as c FROM science_videos WHERE entry_user_id = %s", (id,))
        video_count = cursor.fetchone()['c']
        
        return render_template('admin_user_detail.html',
                             user=user,
                             herb_count=herb_count,
                             mat_count=mat_count,
                             video_count=video_count)
    finally:
        cursor.close()
        conn.close()


_ROLE_LABELS = {
    'Admin': '管理员', 'Teacher': '教师', 'Student': '学生',
    'Expert': '专家', 'Researcher': '研究员',
}

@admin_bp.route('/admin/user/<int:id>/role', methods=['POST'])
@login_required
@admin_required
def admin_set_role(id):
    """管理员为用户分配角色：同步 sys_user.Role 与 user_role 映射（RBAC 3.0）"""
    role = (request.form.get('role') or '').strip()
    if role not in _ROLE_LABELS:
        flash('无效角色', 'error')
        return redirect(f'/admin/user/{id}')
    if id == current_user.id and role != 'Admin':
        flash('不能移除自己的管理员角色', 'error')
        return redirect(f'/admin/user/{id}')

    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect(f'/admin/user/{id}')
    cur = conn.cursor()
    try:
        cur.execute("SELECT UserID FROM sys_user WHERE UserID = %s", (id,))
        if not cur.fetchone():
            flash('用户不存在', 'error')
            return redirect('/admin/users')
        cur.execute("UPDATE sys_user SET Role = %s WHERE UserID = %s", (role, id))
        cur.execute("SELECT RoleID FROM role WHERE RoleCode = %s", (role,))
        row = cur.fetchone()
        if row:
            cur.execute("DELETE FROM user_role WHERE UserID = %s", (id,))
            cur.execute("INSERT IGNORE INTO user_role (UserID, RoleID) VALUES (%s, %s)", (id, row[0]))
        conn.commit()
        flash(f'角色已更新为「{_ROLE_LABELS.get(role, role)}」', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'角色更新失败: {e}', 'error')
    finally:
        cur.close()
        conn.close()
    return redirect(f'/admin/user/{id}')


@admin_bp.route('/admin/team')
@login_required
@admin_required
def admin_team():
    """团队管理"""
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect(url_for('specimen.index'))
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM team_members ORDER BY sort_order ASC")
    members = cursor.fetchall()
    cursor.close()
    conn.close()
    return render_template('admin_team.html', members=members)


@admin_bp.route('/admin/team/add', methods=['POST'])
@login_required
@admin_required
def admin_team_add():
    """添加团队成员"""
    name = request.form.get('name', '').strip()
    if not name:
        flash('成员姓名不能为空', 'error')
        return redirect('/admin/team')
    
    # 处理头像上传
    avatar_path = None
    if 'avatar' in request.files:
        file = request.files['avatar']
        if file and file.filename:
            import uuid, os
            from .config import Config
            ext = file.filename.rsplit('.', 1)[1].lower() if '.' in file.filename else 'jpg'
            if ext in Config.ALLOWED_EXTENSIONS:
                filename = f"team_{uuid.uuid4().hex}.{ext}"
                os.makedirs('static/uploads', exist_ok=True)
                file.save(os.path.join('static/uploads', filename))
                avatar_path = f"uploads/{filename}"
    
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/admin/team')
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO team_members (name, role, title, bio, sort_order, avatar)
        VALUES (%s, %s, %s, %s, %s, %s)
    """, (
        name,
        request.form.get('role', '').strip(),
        request.form.get('title', '').strip(),
        request.form.get('bio', '').strip(),
        request.form.get('sort_order', 0, type=int),
        avatar_path
    ))
    conn.commit()
    cursor.close()
    conn.close()

    flash(f'成员「{name}」添加成功', 'success')
    return redirect('/admin/team')


@admin_bp.route('/admin/team/edit/<int:id>', methods=['POST'])
@login_required
@admin_required
def admin_team_edit(id):
    """编辑团队成员"""
    name = request.form.get('name', '').strip()
    if not name:
        flash('成员姓名不能为空', 'error')
        return redirect('/admin/team')
    
    # 处理头像上传
    avatar_path = None
    if 'avatar' in request.files:
        file = request.files['avatar']
        if file and file.filename:
            import uuid, os
            from .config import Config
            ext = file.filename.rsplit('.', 1)[1].lower() if '.' in file.filename else 'jpg'
            if ext in Config.ALLOWED_EXTENSIONS:
                filename = f"team_{uuid.uuid4().hex}.{ext}"
                os.makedirs('static/uploads', exist_ok=True)
                file.save(os.path.join('static/uploads', filename))
                avatar_path = f"uploads/{filename}"
    
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/admin/team')
    cursor = conn.cursor()
    if avatar_path:
        cursor.execute("""
            UPDATE team_members SET
                name = %s, role = %s, title = %s, bio = %s, sort_order = %s, avatar = %s
            WHERE id = %s
        """, (
            name, request.form.get('role', '').strip(),
            request.form.get('title', '').strip(),
            request.form.get('bio', '').strip(),
            request.form.get('sort_order', 0, type=int),
            avatar_path, id
        ))
    else:
        cursor.execute("""
            UPDATE team_members SET
                name = %s, role = %s, title = %s, bio = %s, sort_order = %s
            WHERE id = %s
        """, (
            name, request.form.get('role', '').strip(),
            request.form.get('title', '').strip(),
            request.form.get('bio', '').strip(),
            request.form.get('sort_order', 0, type=int),
            id
        ))
    conn.commit()
    cursor.close()
    conn.close()
    
    flash('成员信息更新成功', 'success')
    return redirect('/admin/team')


@admin_bp.route('/admin/team/delete/<int:id>', methods=['POST'])
@login_required
@admin_required
def admin_team_delete(id):
    """删除团队成员"""
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/admin/team')
    cursor = conn.cursor()
    cursor.execute("DELETE FROM team_members WHERE id = %s", (id,))
    conn.commit()
    cursor.close()
    conn.close()

    flash('成员已删除', 'success')
    return redirect('/admin/team')


@admin_bp.route('/admin/reset_pwd/<int:id>', methods=['POST'])
@login_required
@admin_required
def admin_reset_pwd(id):
    new_password = reset_user_password(id)
    if new_password:
        _temp_passwords[id] = new_password  # 持久存储，管理员可反复查看
        flash(f'密码已重置。新密码为：{new_password}', 'success')
    else:
        flash('重置失败。', 'error')

    return redirect('/admin/users')

# 
def query_all_users():
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM sys_user")
        result = cursor.fetchall()
        cursor.close()
        conn.close()
        return result
    return []

def get_all_users_for_admin():
    conn = get_db_connection()
    if not conn: 
        return []
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SELECT UserID, Username, RealName, Role FROM sys_user ORDER BY UserID DESC")
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()

def delete_user(user_id):
    conn = get_db_connection()
    if not conn:
        return False
    cursor = conn.cursor()
    try:
        cursor.execute("DELETE FROM sys_user WHERE UserID = %s", (user_id,))
        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"删除用户失败: {e}")
        return False
    finally:
        cursor.close()
        conn.close()

def reset_user_password(user_id):
    """重置用户密码为随机强密码，返回新密码供管理员告知用户"""
    import secrets
    import string
    from werkzeug.security import generate_password_hash
    alphabet = string.ascii_letters + string.digits
    new_password = ''.join(secrets.choice(alphabet) for _ in range(12))
    conn = get_db_connection()
    if not conn:
        return None
    cursor = conn.cursor()
    try:
        hashed = generate_password_hash(new_password)
        cursor.execute("UPDATE sys_user SET Password = %s WHERE UserID = %s", (hashed, user_id))
        conn.commit()
        return new_password
    except Exception as e:
        current_app.logger.error(f"重置密码失败: {e}")
        return None
    finally:
        cursor.close()


@admin_bp.route('/admin/dashboard')
@login_required
@admin_required
def admin_dashboard():
    """数据统计中心（3.2）"""
    from .models import get_dashboard_stats, get_specimen_type_counts, get_submission_trend
    stats = get_dashboard_stats()
    stats['specimen_types'] = get_specimen_type_counts()
    stats['submission_trend'] = get_submission_trend(6)
    return render_template('admin_dashboard.html', stats=stats)