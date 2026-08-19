"""土特产·文创 - 商品管理模块"""
from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, current_app
from flask_login import login_required, current_user
from .database import get_db_connection
from .config import Config
from markupsafe import escape as html_escape
from functools import wraps
from .permissions import admin_required
import os, uuid

self_bp = Blueprint('self_medical', __name__, url_prefix='/self')

# 

@self_bp.route('/developed')
def self_developed():
    """土特产·文创首页"""
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/')
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM self_medicines WHERE status=1 ORDER BY sort_order ASC, id DESC")
    all_medicines = cursor.fetchall()
    cursor.close()
    conn.close()

    products_all = [m for m in all_medicines if m.get('category') == 'product']
    creatives_all = [m for m in all_medicines if m.get('category') == 'creative']
    plants_all = [m for m in all_medicines if m.get('category') == 'plant']
    specimens_all = [m for m in all_medicines if m.get('category') == 'specimen']

    # 四个模块各自分页：每页 8 个，多余的商品翻页查看。
    # 各模块用独立 page 参数，翻页时互不干扰：
    #   土特产 product -> ?page=    文创 creative -> ?cpage=
    #   标本 specimen   -> ?spage=  植物 plant     -> ?plantpage=
    PER_PAGE = 8
    def _paginate(items, param):
        pg = request.args.get(param, 1, type=int)
        if pg < 1:
            pg = 1
        total = max(1, (len(items) + PER_PAGE - 1) // PER_PAGE)
        if pg > total:
            pg = total
        start = (pg - 1) * PER_PAGE
        return items[start:start + PER_PAGE], pg, total

    products, product_page, product_pages = _paginate(products_all, 'page')
    creatives, creative_page, creative_pages = _paginate(creatives_all, 'cpage')
    specimens, specimen_page, specimen_pages = _paginate(specimens_all, 'spage')
    plants, plant_page, plant_pages = _paginate(plants_all, 'plantpage')

    return render_template('self_developed.html',
                          products=products,
                          creatives=creatives,
                          plants=plants,
                          specimens=specimens,
                          product_page=product_page,
                          product_pages=product_pages,
                          creative_page=creative_page,
                          creative_pages=creative_pages,
                          specimen_page=specimen_page,
                          specimen_pages=specimen_pages,
                          plant_page=plant_page,
                          plant_pages=plant_pages)

@self_bp.route('/developed/<int:id>')
def self_detail(id):
    """商品详情"""
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/self/developed')
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SELECT * FROM self_medicines WHERE id=%s", (id,))
        medicine = cursor.fetchone()

        if not medicine:
            return "商品不存在", 404

        # 获取标本库中的植物名称列表（用于成份跳转）
        cursor.execute("""
            SELECT p.ChineseName, p.LatinName, p.LatinNameAuthority FROM plant_species p
            WHERE p.PlantID IN (
                SELECT DISTINCT PlantID FROM herbarium_specimen
                UNION SELECT DISTINCT PlantID FROM material_specimen
            )
        """)
        specimen_plants_list = cursor.fetchall()
        specimen_plants = [r['ChineseName'] for r in specimen_plants_list if r['ChineseName']]

        # 预处理成份中的可点击链接 - 跳转到对应药材标本详情页
        import re as re_mod
        ingredients_html = ''
        if medicine.get('ingredients'):
            parts = re_mod.split(r'[、，,;；]', medicine['ingredients'])
            for part in parts:
                p = part.strip()
                if not p:
                    continue
                matched = False
                try:
                    cur2 = conn.cursor(dictionary=True)
                    try:
                        cur2.execute("""
                            SELECT m.MaterialID, p.ChineseName, p.LatinName
                            FROM material_specimen m
                            JOIN plant_species p ON m.PlantID = p.PlantID
                            WHERE p.ChineseName LIKE %s AND m.AuditStatus='Approved'
                            LIMIT 1
                        """, (f'%{p}%',))
                        mat = cur2.fetchone()
                        if mat:
                            ingredients_html += f'<a href="/detail/material/{html_escape(mat["MaterialID"])}" class="text-teal-600 hover:text-teal-800 underline underline-offset-2 font-medium">{html_escape(p)}</a>、'
                            matched = True
                    finally:
                        cur2.close()
                except Exception as _e:
                    current_app.logger.warning(f"[WARN] 匹配药材标本失败: {_e}")
                    pass

                if not matched:
                    ingredients_html += html_escape(p) + '、'
            if ingredients_html.endswith('、'):
                ingredients_html = ingredients_html[:-1]
        medicine['ingredients_html'] = ingredients_html

        return render_template('self_detail.html', medicine=medicine, specimen_plants=specimen_plants)
    finally:
        cursor.close()
        conn.close()

#

@self_bp.route('/admin')
@login_required
@admin_required
def admin_list():
    """商品管理列表 — 管理员看全部，教师/学生看已上架的+自己提交的待审核"""
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/self/developed')
    cursor = conn.cursor(dictionary=True)
    if current_user.role == 'Admin':
        cursor.execute("""
            SELECT m.*, u.RealName as submitter
            FROM self_medicines m
            LEFT JOIN sys_user u ON m.entry_user_id = u.UserID
            ORDER BY m.id DESC
        """)
    else:
        # 教师/学生：已上架的 + 自己提交的
        cursor.execute("""
            SELECT m.*, u.RealName as submitter
            FROM self_medicines m
            LEFT JOIN sys_user u ON m.entry_user_id = u.UserID
            WHERE m.status = 1 OR (m.status = 0 AND m.entry_user_id = %s)
            ORDER BY m.id DESC
        """, (current_user.id,))
    medicines = cursor.fetchall()
    cursor.close()
    conn.close()
    return render_template('self_admin.html', medicines=medicines)

@self_bp.route('/admin/add', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_add():
    """添加商品 — 所有登录用户均可提交，学生需审核"""
    if request.method == 'GET':
        return render_template('self_edit.html', medicine=None)
    
    name = request.form.get('name', '').strip()
    if not name:
        flash('商品名不能为空', 'error')
        return redirect('/self/admin/add')
    
    # 处理图片上传
    image_path = None
    if 'medicine_image' in request.files:
        file = request.files['medicine_image']
        if file and file.filename:
            ext = file.filename.rsplit('.', 1)[1].lower() if '.' in file.filename else 'jpg'
            if ext in Config.ALLOWED_EXTENSIONS:
                filename = f"self_{uuid.uuid4().hex}.{ext}"
                os.makedirs('static/uploads', exist_ok=True)
                file.save(os.path.join('static/uploads', filename))
                image_path = f"uploads/{filename}"
    
    # 仅管理员直接发布，教师/学生需审核
    is_admin = current_user.role == 'Admin'
    status = 1 if is_admin else 0
    is_available = 1 if request.form.get('is_available') == 'on' else 0
    if not is_admin:
        is_available = 0  # 学生提交默认不在售
    
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/self/developed')
    cursor = conn.cursor()
    category = request.form.get('category', 'product')
    price_val = request.form.get('price', 0, type=float)
    cursor.execute("""
        INSERT INTO self_medicines
        (name, category, price, ingredients, properties, functions, specifications, usage_dosage,
         adverse_reactions, contraindications, precautions, image_path,
         is_available, status, sort_order, entry_user_id)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
    """, (
        name, category, price_val,
        request.form.get('ingredients', '').strip(),
        request.form.get('properties', '').strip(),
        request.form.get('functions', '').strip(),
        request.form.get('specifications', '').strip(),
        request.form.get('usage_dosage', '').strip(),
        request.form.get('adverse_reactions', '').strip(),
        request.form.get('contraindications', '').strip(),
        request.form.get('precautions', '').strip(),
        image_path,
        is_available, status,
        request.form.get('sort_order', 0, type=int),
        current_user.id
    ))
    conn.commit()
    cursor.close()
    conn.close()
    
    if is_admin:
        flash(f'商品「{name}」添加成功', 'success')
        return redirect('/self/admin')
    else:
        flash('商品已提交，等待管理员审核', 'success')
        return redirect('/self/developed')

@self_bp.route('/admin/edit/<int:id>', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_edit(id):
    """编辑商品"""
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/self/developed')
    cursor = conn.cursor(dictionary=True)

    if request.method == 'GET':
        cursor.execute("SELECT * FROM self_medicines WHERE id=%s", (id,))
        medicine = cursor.fetchone()
        cursor.close(); conn.close()
        if not medicine:
            flash('商品不存在', 'error')
            return redirect('/self/admin')
        return render_template('self_edit.html', medicine=medicine)

    # 仅Admin编辑直接上架，Teacher/Student编辑保持原状态
    is_admin = current_user.role == 'Admin'
    
    name = request.form.get('name', '').strip()
    if not name:
        flash('商品名不能为空', 'error')
        return redirect(f'/self/admin/edit/{id}')
    
    # 图片上传
    image_path = None
    if 'medicine_image' in request.files:
        file = request.files['medicine_image']
        if file and file.filename:
            ext = file.filename.rsplit('.', 1)[1].lower() if '.' in file.filename else 'jpg'
            if ext in Config.ALLOWED_EXTENSIONS:
                filename = f"self_{uuid.uuid4().hex}.{ext}"
                os.makedirs('static/uploads', exist_ok=True)
                file.save(os.path.join('static/uploads', filename))
                image_path = f"uploads/{filename}"
    
    status_sql = ", status=1" if is_admin else ""
    sql = f"""UPDATE self_medicines SET
        name=%s, category=%s, price=%s, ingredients=%s, properties=%s, functions=%s,
        specifications=%s, usage_dosage=%s, adverse_reactions=%s,
        contraindications=%s, precautions=%s, is_available=%s, sort_order=%s{status_sql}"""
    params = [
        name, request.form.get('category', 'product'), request.form.get('price', 0, type=float),
        request.form.get('ingredients','').strip(),
        request.form.get('properties','').strip(),
        request.form.get('functions','').strip(),
        request.form.get('specifications','').strip(),
        request.form.get('usage_dosage','').strip(),
        request.form.get('adverse_reactions','').strip(),
        request.form.get('contraindications','').strip(),
        request.form.get('precautions','').strip(),
        1 if request.form.get('is_available') == 'on' else 0,
        request.form.get('sort_order', 0, type=int)
    ]
    if image_path:
        sql += ", image_path=%s"
        params.append(image_path)
    sql += " WHERE id=%s"
    params.append(id)
    
    cursor.execute(sql, tuple(params))
    conn.commit()
    cursor.close(); conn.close()
    flash('商品更新成功', 'success')
    return redirect('/self/admin')

@self_bp.route('/admin/audit/<action>/<int:id>', methods=['POST'])
@login_required
@admin_required
def admin_audit(action, id):
    """审核商品"""
    if current_user.role not in ['Admin', 'Teacher']:
        flash('权限不足', 'error')
        return redirect(url_for('specimen.index'))
    
    if action not in ('approve', 'reject'):
        flash('无效操作', 'error')
        return redirect(url_for('specimen.audit_page'))
    
    new_status = 1 if action == 'approve' else 2
    status_text = '上架' if action == 'approve' else '驳回'
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/self/developed')
    cursor = conn.cursor()
    cursor.execute("UPDATE self_medicines SET status=%s, updated_at=NOW() WHERE id=%s",
                  (new_status, id))
    conn.commit()
    cursor.close(); conn.close()

    from datetime import datetime
    current_app.logger.info(f"[AUDIT] {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | {current_user.RealName}({current_user.id}) | 商品{status_text} | medicine_id={id}")
    flash(f'商品已{status_text}', 'success')
    return redirect(url_for('specimen.audit_page'))


@self_bp.route('/api/self/pending')
def api_pending():
    """获取待审商品（供审核页面调用）"""
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/self/developed')
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT m.id, m.name, u.RealName as submitter, m.created_at
        FROM self_medicines m
        LEFT JOIN sys_user u ON m.entry_user_id = u.UserID
        WHERE m.status = 0
        ORDER BY m.created_at DESC
    """)
    items = cursor.fetchall()
    cursor.close(); conn.close()
    return jsonify(items)


# 

@self_bp.route('/order/<int:medicine_id>', methods=['GET', 'POST'])
def create_order(medicine_id):
    """创建购买订单"""
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/self/developed')
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM self_medicines WHERE id=%s AND status=1 AND is_available=1", (medicine_id,))
    medicine = cursor.fetchone()
    
    if not medicine:
        cursor.close(); conn.close()
        flash('该商品暂不可购买', 'error')
        return redirect('/self/developed')
    
    if request.method == 'GET':
        cursor.close(); conn.close()
        return render_template('self_order.html', medicine=medicine)
    
    # POST - 提交订单
    buyer_name = request.form.get('buyer_name', '').strip()
    if not buyer_name:
        flash('购买人姓名不能为空', 'error')
        return redirect(f'/self/order/{medicine_id}')
    
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/self/developed')
    cur = conn.cursor()
    unit_price = float(medicine.get('price', 0) or 0)
    quantity = request.form.get('quantity', 1, type=int)
    total_price = unit_price * quantity
    cur.execute("""
        INSERT INTO self_orders 
        (medicine_id, medicine_name, unit_price, buyer_name, buyer_phone, buyer_address, 
         quantity, total_price, remark, user_id)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
    """, (
        medicine_id, medicine['name'], unit_price, buyer_name,
        request.form.get('buyer_phone', '').strip(),
        request.form.get('buyer_address', '').strip(),
        quantity, total_price,
        request.form.get('remark', '').strip(),
        current_user.id if current_user.is_authenticated else None
    ))
    conn.commit()
    cur.close(); conn.close()
    
    flash('订单提交成功！管理员将尽快联系您确认。', 'success')
    return redirect('/self/developed')


@self_bp.route('/admin/orders')
@login_required
@admin_required
def admin_orders():
    """订单管理"""
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/self/developed')
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT o.*, u.RealName as submitter 
        FROM self_orders o 
        LEFT JOIN sys_user u ON o.user_id = u.UserID 
        ORDER BY o.created_at DESC
    """)
    orders = cursor.fetchall()
    cursor.close(); conn.close()
    return render_template('self_orders.html', orders=orders)


@self_bp.route('/my/orders')
@login_required
def my_orders():
    """我的订单"""
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/self/developed')
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT * FROM self_orders 
        WHERE user_id = %s 
        ORDER BY created_at DESC
    """, (current_user.id,))
    orders = cursor.fetchall()
    cursor.close(); conn.close()
    return render_template('self_my_orders.html', orders=orders)


@self_bp.route('/my/order/cancel/<int:id>', methods=['POST'])
@login_required
def my_order_cancel(id):
    """取消订单"""
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/self/developed')
    cursor = conn.cursor()
    cursor.execute("UPDATE self_orders SET status='cancelled' WHERE id=%s AND user_id=%s", (id, current_user.id))
    conn.commit()
    cursor.close(); conn.close()
    flash('订单已取消', 'success')
    return redirect('/self/my/orders')


@self_bp.route('/my/order/delete/<int:id>', methods=['POST'])
@login_required
def my_order_delete(id):
    """删除订单"""
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/self/developed')
    cursor = conn.cursor()
    cursor.execute("DELETE FROM self_orders WHERE id=%s AND user_id=%s", (id, current_user.id))
    conn.commit()
    cursor.close(); conn.close()
    flash('订单已删除', 'success')
    return redirect('/self/my/orders')


@self_bp.route('/admin/order/delete/<int:id>', methods=['POST'])
@login_required
@admin_required
def admin_order_delete(id):
    """删除订单"""
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/self/developed')
    cursor = conn.cursor()
    cursor.execute("DELETE FROM self_orders WHERE id=%s", (id,))
    conn.commit()
    cursor.close(); conn.close()
    flash('订单已删除', 'success')
    return redirect('/self/admin/orders')


@self_bp.route('/admin/order/status/<int:id>/<status>', methods=['POST'])
@login_required
@admin_required
def admin_order_status(id, status):
    """更新订单状态"""
    if status not in ('confirmed', 'completed', 'cancelled'):
        return jsonify({'success': False})
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/self/developed')
    cursor = conn.cursor()
    cursor.execute("UPDATE self_orders SET status=%s WHERE id=%s", (status, id))
    conn.commit()
    cursor.close(); conn.close()
    flash('订单状态已更新', 'success')
    return redirect('/self/admin/orders')


@self_bp.route('/admin/delete/<int:id>', methods=['POST'])
@login_required
@admin_required
def admin_delete(id):
    """删除商品 — 管理员删除任意，教师/学生仅能删除自己待审核的"""
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/self/developed')
    cursor = conn.cursor(dictionary=True)
    if current_user.role == 'Admin':
        cursor.execute("DELETE FROM self_medicines WHERE id=%s", (id,))
        conn.commit()
        flash('商品已删除', 'success')
    else:
        # 教师/学生只能删除自己提交的待审核商品
        cursor.execute("SELECT * FROM self_medicines WHERE id=%s AND entry_user_id=%s AND status=0", (id, current_user.id))
        item = cursor.fetchone()
        if item:
            cursor.execute("DELETE FROM self_medicines WHERE id=%s", (id,))
            conn.commit()
            flash('商品已删除', 'success')
        else:
            flash('无法删除：只能删除自己提交的待审核商品', 'error')
    cursor.close(); conn.close()
    return redirect('/self/admin')
