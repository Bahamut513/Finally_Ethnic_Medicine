from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, current_app
from flask_login import login_required, current_user
from .database import get_db_connection
from .config import Config
from .utils import generate_qrcode_base64
import os
import uuid

# 视频文件扩展名
VIDEO_EXTENSIONS = {'mp4', 'webm', 'ogg', 'mov', 'avi', 'wmv', 'flv', 'mkv'}
# 视频上传目录
VIDEO_FOLDER = 'static/videos'

science_bp = Blueprint('science', __name__)


# 

import json


@science_bp.route('/science/zone')
def science_zone():
    """科普知识聚合页 - 植物百科 + 药材知识 + 视频推荐"""
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/')
    cursor = conn.cursor(dictionary=True)
    try:
        # 获取最新视频（按分类分组，排除标本详情页视频）
        categories = {}
        cursor.execute("SELECT DISTINCT category FROM science_videos WHERE status = 1 AND (zone IS NULL OR zone = '' OR zone IN ('base', 'liuyuan', 'redarmy'))")
        all_cats = cursor.fetchall()

        for cat_row in all_cats:
            cat = cat_row['category']
            cursor.execute("""
                SELECT id, title, description, cover_image, duration, view_count, teacher_name,
                       DATE_FORMAT(create_time, '%Y-%m-%d') as create_time
                FROM science_videos
                WHERE status = 1 AND category = %s AND (zone IS NULL OR zone = '' OR zone IN ('base', 'liuyuan', 'redarmy'))
                ORDER BY view_count DESC
                LIMIT 4
            """, (cat,))
            videos = cursor.fetchall()
            if videos:
                categories[cat] = videos

        # 获取热门视频 TOP 6
        cursor.execute("""
            SELECT id, title, cover_image, duration, view_count, category,
                   DATE_FORMAT(create_time, '%Y-%m-%d') as create_time
            FROM science_videos
            WHERE status = 1 AND (zone IS NULL OR zone = '' OR zone IN ('base', 'liuyuan', 'redarmy'))
            ORDER BY view_count DESC
            LIMIT 6
        """)
        hot_videos = cursor.fetchall()

        # 获取总视频数和总播放量
        cursor.execute("""
            SELECT COUNT(*) as total_videos, COALESCE(SUM(view_count), 0) as total_views
            FROM science_videos WHERE status = 1 AND (zone IS NULL OR zone = '' OR zone IN ('base', 'liuyuan', 'redarmy'))
        """)
        stats = cursor.fetchone()

        # 植物本草知识（合并植物百科 + 药材知识）
        # ImagePath 四级回退：药材(有功效) → 腊叶 → 药材(任意) → 滴胶
        # 都没有则为空，前端显示绿色叶子图标
        cursor.execute("""
            SELECT p.PlantID, p.ChineseName, p.LatinName, p.Family, p.Genus,
                   m.MaterialID, m.MedicineName, m.Efficacy, m.Source,
                   COALESCE(
                     NULLIF(m.ImagePath, ''),
                     (SELECT NULLIF(h.ImagePath, '') FROM herbarium_specimen h
                      WHERE h.PlantID = p.PlantID AND h.AuditStatus = 'Approved'
                        AND h.ImagePath IS NOT NULL AND h.ImagePath != ''
                      LIMIT 1),
                     (SELECT NULLIF(m2.ImagePath, '') FROM material_specimen m2
                      WHERE m2.PlantID = p.PlantID AND m2.AuditStatus = 'Approved'
                        AND m2.ImagePath IS NOT NULL AND m2.ImagePath != ''
                      LIMIT 1),
                     (SELECT NULLIF(r.ImagePath, '') FROM resin_specimen r
                      WHERE r.PlantID = p.PlantID AND r.AuditStatus = 'Approved'
                        AND r.ImagePath IS NOT NULL AND r.ImagePath != ''
                      LIMIT 1)
                   ) as ImagePath,
                   COALESCE(hc.cnt, 0) as herb_count,
                   COALESCE(mc.cnt, 0) as mat_count
            FROM plant_species p
            LEFT JOIN material_specimen m ON p.PlantID = m.PlantID
                AND m.AuditStatus = 'Approved'
                AND m.Efficacy IS NOT NULL AND m.Efficacy != ''
            LEFT JOIN (
                SELECT PlantID, COUNT(*) as cnt FROM herbarium_specimen
                WHERE AuditStatus = 'Approved' GROUP BY PlantID
            ) hc ON p.PlantID = hc.PlantID
            LEFT JOIN (
                SELECT PlantID, COUNT(*) as cnt FROM material_specimen
                WHERE AuditStatus = 'Approved' GROUP BY PlantID
            ) mc ON p.PlantID = mc.PlantID
            LEFT JOIN (
                SELECT PlantID, COUNT(*) as cnt FROM resin_specimen
                WHERE AuditStatus = 'Approved' GROUP BY PlantID
            ) rc ON p.PlantID = rc.PlantID
            WHERE (m.MaterialID IS NOT NULL)
               OR (hc.cnt > 0)
               OR (mc.cnt > 0)
               OR (rc.cnt > 0)
            ORDER BY p.ChineseName, m.MedicineName
        """)
        herb_knowledge = cursor.fetchall()

        return render_template('science_zone.html',
                              categories=categories,
                              hot_videos=hot_videos,
                              stats=stats,
                              herb_knowledge=herb_knowledge)
    finally:
        cursor.close()
        conn.close()


@science_bp.route('/science')
def science_list():
    """科普视频列表页 — 两个专区各自独立翻页（每页 9 个 = 3 行 × 3 列）"""
    per_page = 9
    # 三个专区各自独立页码；兼容旧链接 ?page=N（所有专区同时翻到第 N 页）
    base_page = request.args.get('base_page', None, type=int)
    liuyuan_page = request.args.get('liuyuan_page', None, type=int)
    redarmy_page = request.args.get('redarmy_page', None, type=int)
    if base_page is None and liuyuan_page is None and redarmy_page is None:
        base_page = request.args.get('page', 1, type=int)
        liuyuan_page = request.args.get('page', 1, type=int)
        redarmy_page = request.args.get('page', 1, type=int)
    base_page = base_page or 1
    liuyuan_page = liuyuan_page or 1
    redarmy_page = redarmy_page or 1
    category = request.args.get('category', '')
    keyword = request.args.get('keyword', '')

    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/science')
    cursor = conn.cursor(dictionary=True)

    # 过滤 LIKE 通配符防止用户绕过关键词筛选
    keyword = keyword.replace('%', r'\%').replace('_', r'\_')

    # 总统计（仅科普视频，排除标本详情页视频 zone='specimen'）
    cursor.execute("SELECT COALESCE(SUM(view_count), 0) as total_views FROM science_videos WHERE status = 1 AND (zone IS NULL OR zone = '' OR zone IN ('base', 'liuyuan', 'redarmy'))")
    total_views = cursor.fetchone()['total_views']
    cursor.execute("SELECT COUNT(*) as total FROM science_videos WHERE status = 1 AND (zone IS NULL OR zone = '' OR zone IN ('base', 'liuyuan', 'redarmy'))")
    total = cursor.fetchone()['total']

    def _kw_clause(params):
        """关键词筛选子句（无关键词时返回空）"""
        if not keyword:
            return '', params
        return " AND (title LIKE %s OR description LIKE %s OR tags LIKE %s)", params + [f"%{keyword}%"] * 3

    def _zone_query(zone_cond, page):
        """查询某个专区当前页视频，返回 (videos, total, total_pages, page)"""
        count_sql = "SELECT COUNT(*) as cnt FROM science_videos WHERE status = 1 AND " + zone_cond
        count_params = []
        kc, count_params = _kw_clause(count_params)
        count_sql += kc
        cursor.execute(count_sql, count_params)
        zone_total = cursor.fetchone()['cnt']
        zone_total_pages = max((zone_total + per_page - 1) // per_page, 1)
        page = min(page, zone_total_pages)

        sql = "SELECT * FROM science_videos WHERE status = 1 AND " + zone_cond
        params = []
        kc, params = _kw_clause(params)
        sql += kc + " ORDER BY sort_order ASC, create_time DESC LIMIT %s OFFSET %s"
        params += [per_page, (page - 1) * per_page]
        cursor.execute(sql, params)
        return cursor.fetchall(), zone_total, zone_total_pages, page

    # 专区一：基地科普（含旧版未分类视频，zone 为 NULL 或空）
    base_videos, base_total, base_total_pages, base_page = _zone_query(
        "(zone = 'base' OR zone IS NULL OR zone = '')", base_page)

    # 专区二：刘圆专区
    liuyuan_videos, liuyuan_total, liuyuan_total_pages, liuyuan_page = _zone_query(
        "zone = 'liuyuan'", liuyuan_page)

    # 专区三：山河本草——红军征途高原植物宣讲栏目（长征医药故事）
    redarmy_videos, redarmy_total, redarmy_total_pages, redarmy_page = _zone_query(
        "zone = 'redarmy'", redarmy_page)

    cursor.close()
    conn.close()

    return render_template('science_list.html',
                          base_videos=base_videos,
                          liuyuan_videos=liuyuan_videos,
                          redarmy_videos=redarmy_videos,
                          total=total,
                          total_views=total_views,
                          base_total=base_total,
                          liuyuan_total=liuyuan_total,
                          redarmy_total=redarmy_total,
                          per_page=per_page,
                          base_page=base_page,
                          liuyuan_page=liuyuan_page,
                          redarmy_page=redarmy_page,
                          base_total_pages=base_total_pages,
                          liuyuan_total_pages=liuyuan_total_pages,
                          redarmy_total_pages=redarmy_total_pages,
                          current_category=category,
                          keyword=keyword)


@science_bp.route('/science/<int:id>')
def science_detail(id):
    """视频播放页"""
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/science')
    cursor = conn.cursor(dictionary=True)
    
    cursor.execute("SELECT * FROM science_videos WHERE id = %s AND status = 1", (id,))
    video = cursor.fetchone()
    
    if not video:
        cursor.close()
        conn.close()
        return "视频不存在", 404
    
    cursor.execute("UPDATE science_videos SET view_count = view_count + 1 WHERE id = %s", (id,))
    conn.commit()
    
    cursor.execute("""
        SELECT id, title, cover_image, duration, view_count 
        FROM science_videos 
        WHERE category = %s AND id != %s AND status = 1
        ORDER BY view_count DESC LIMIT 6
    """, (video['category'], id))
    related = cursor.fetchall()
    
    cursor.close()
    conn.close()
    
    return render_template('science_detail.html', video=video, related=related)


@science_bp.route('/science/plant/<plant_id>')
def science_plant_detail(plant_id):
    """植物详情页 — 展示植物信息及关联标本"""
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/science')
    cursor = conn.cursor(dictionary=True)
    try:
        # 获取植物信息
        cursor.execute("""
            SELECT p.*,
                   COALESCE((SELECT COUNT(*) FROM herbarium_specimen h WHERE h.PlantID = p.PlantID AND h.AuditStatus = 'Approved'), 0) as herb_count,
                   COALESCE((SELECT COUNT(*) FROM material_specimen m WHERE m.PlantID = p.PlantID AND m.AuditStatus = 'Approved'), 0) as mat_count
            FROM plant_species p
            WHERE p.PlantID = %s
        """, (plant_id,))
        plant = cursor.fetchone()
        
        if not plant:
            # 由 finally 统一关闭 cursor/conn，避免二次 close 污染连接池
            return "植物不存在", 404
        
        # 获取关联的腊叶标本
        cursor.execute("""
            SELECT h.SpecimenID, h.ImagePath, h.CollectionDate, h.Location,
                   p.ChineseName, p.LatinName, p.LatinNameAuthority
            FROM herbarium_specimen h
            JOIN plant_species p ON h.PlantID = p.PlantID
            WHERE h.PlantID = %s AND h.AuditStatus = 'Approved'
            ORDER BY h.CollectionDate DESC
        """, (plant_id,))
        herbarium_specimens = cursor.fetchall()
        
        # 获取关联的药材标本
        cursor.execute("""
            SELECT m.MaterialID, m.MedicineName, m.Efficacy, m.ImagePath, m.Source
            FROM material_specimen m
            WHERE m.PlantID = %s AND m.AuditStatus = 'Approved'
            ORDER BY m.MedicineName
        """, (plant_id,))
        material_specimens = cursor.fetchall()
        
        # 获取关联的滴胶标本
        cursor.execute("""
            SELECT r.ResinID, r.ResinName, r.Efficacy, r.ImagePath, r.Source
            FROM resin_specimen r
            WHERE r.PlantID = %s AND r.AuditStatus = 'Approved'
            ORDER BY r.ResinName
        """, (plant_id,))
        resin_specimens = cursor.fetchall()

        # 获取关联的科普视频
        cursor.execute("""
            SELECT id, title, cover_image, duration, view_count, category
            FROM science_videos
            WHERE (title LIKE %s OR tags LIKE %s OR plant_name LIKE %s) AND status = 1
            ORDER BY view_count DESC
            LIMIT 4
        """, (f'%{plant["ChineseName"]}%', f'%{plant["ChineseName"]}%', f'%{plant["ChineseName"]}%'))
        related_videos = cursor.fetchall()
        
        # 获取爬取的植物知识
        cursor.execute("SELECT * FROM plant_knowledge WHERE plant_id = %s", (plant_id,))
        knowledge = cursor.fetchone()

        # 二维码（数字化标签）
        logo_path = os.path.join(current_app.root_path, 'static', 'xuexiaolog.jpg')
        qr_code = generate_qrcode_base64(request.url, logo_path=logo_path)

        # 主图：优先取第一张关联标本图（植物本身无图片字段）
        hero_img = ''
        for s in list(herbarium_specimens) + list(material_specimens) + list(resin_specimens):
            if s.get('ImagePath'):
                hero_img = s['ImagePath']
                break

        # 标本图集：合并三类标本图片
        gallery = []
        for h in herbarium_specimens:
            if h.get('ImagePath'):
                gallery.append({'src': h['ImagePath'], 'caption': h.get('SpecimenID') or '标本'})
        for m in material_specimens:
            if m.get('ImagePath'):
                gallery.append({'src': m['ImagePath'], 'caption': m.get('MedicineName') or m.get('MaterialID') or '标本'})
        for r in resin_specimens:
            if r.get('ImagePath'):
                gallery.append({'src': r['ImagePath'], 'caption': r.get('ResinName') or r.get('ResinID') or '标本'})

        return render_template('plant_detail.html',
                              plant=plant,
                              herbarium_specimens=herbarium_specimens,
                              material_specimens=material_specimens,
                              resin_specimens=resin_specimens,
                              related_videos=related_videos,
                              knowledge=knowledge,
                              qr_code=qr_code,
                              hero_img=hero_img,
                              gallery=gallery)
    finally:
        cursor.close()
        conn.close()


@science_bp.route('/science/plant/<plant_id>/edit', methods=['GET', 'POST'])
@login_required
def science_plant_edit(plant_id):
    """编辑植物信息"""
    if current_user.role not in ('Teacher', 'Admin'):
        flash('权限不足：仅教师/管理员可编辑植物信息', 'error')
        return redirect('/science/plant/%s' % plant_id)
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/science')
    cursor = conn.cursor(dictionary=True)
    
    if request.method == 'GET':
        cursor.execute("SELECT * FROM plant_species WHERE PlantID = %s", (plant_id,))
        plant = cursor.fetchone()
        if not plant:
            cursor.close()
            conn.close()
            flash('植物不存在', 'error')
            return redirect('/science/zone')
        
        # 获取关联的药材及其功效
        cursor.execute("""
            SELECT MaterialID, MedicineName, Efficacy
            FROM material_specimen
            WHERE PlantID = %s AND AuditStatus = 'Approved'
            ORDER BY MedicineName
        """, (plant_id,))
        materials = cursor.fetchall()
        
        cursor.close()
        conn.close()
        return render_template('plant_edit.html', plant=plant, materials=materials)
    
    # POST: 更新植物信息
    chinese_name = request.form.get('chinese_name', '').strip()
    latin_name = request.form.get('latin_name', '').strip()
    latin_name_authority = request.form.get('latin_name_authority', '').strip()
    family = request.form.get('family', '').strip()
    genus = request.form.get('genus', '').strip()

    if not chinese_name:
        flash('植物中文名不能为空', 'error')
        return redirect(f'/science/plant/{plant_id}/edit')

    cursor.execute("""
        UPDATE plant_species
        SET ChineseName = %s, LatinName = %s, LatinNameAuthority = %s, Family = %s, Genus = %s
        WHERE PlantID = %s
    """, (chinese_name, latin_name, latin_name_authority, family, genus, plant_id))
    
    # 更新关联药材的编号和功效
    material_ids = request.form.getlist('material_id[]')
    material_ids_old = request.form.getlist('material_id_old[]')
    efficacies = request.form.getlist('efficacy[]')
    for mid, mid_old, eff in zip(material_ids, material_ids_old, efficacies):
        if mid != mid_old:
            # 药材编号已修改：先插入新记录，再删除旧记录，避免禁用外键约束
            eff_val = eff.strip()
            cursor.execute("""
                INSERT INTO material_specimen (MaterialID, PlantID, MedicineName, Category, Efficacy,
                    Source, QRCode_Link, EntryUserID, AuditUserID, AuditStatus, AuditTime,
                    ImagePath, OcrImagePath, PhysicalLocation)
                SELECT %s, PlantID, MedicineName, Category, %s,
                    Source, QRCode_Link, EntryUserID, AuditUserID, AuditStatus, AuditTime,
                    ImagePath, OcrImagePath, PhysicalLocation
                FROM material_specimen
                WHERE MaterialID = %s AND PlantID = %s
            """, (mid, eff_val, mid_old, plant_id))
            cursor.execute("DELETE FROM material_specimen WHERE MaterialID = %s AND PlantID = %s", (mid_old, plant_id))
        else:
            cursor.execute("""
                UPDATE material_specimen
                SET Efficacy = %s
                WHERE MaterialID = %s AND PlantID = %s
            """, (eff.strip(), mid, plant_id))
    
    conn.commit()
    cursor.close()
    conn.close()
    
    flash('植物信息及功效更新成功', 'success')
    return redirect(url_for('science.science_plant_detail', plant_id=plant_id))


# 

@science_bp.route('/admin/videos')
@login_required
def admin_videos():
    """科普视频管理列表（所有登录用户可访问）"""
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/science')
    cursor = conn.cursor(dictionary=True)
    # 科普专区视频：zone为base/liuyuan/redarmy/空
    cursor.execute("""
        SELECT v.id, v.title, v.category, v.specimen_type, v.plant_name, v.view_count, v.status, v.zone,
               DATE_FORMAT(v.create_time, '%Y-%m-%d') as create_time,
               u.RealName as submitter_name
        FROM science_videos v
        LEFT JOIN sys_user u ON v.entry_user_id = u.UserID
        WHERE v.zone IS NULL OR v.zone = '' OR v.zone IN ('base', 'liuyuan', 'redarmy')
        ORDER BY v.create_time DESC
    """)
    videos = cursor.fetchall()
    cursor.close()
    conn.close()

    return render_template('admin_video_list.html', videos=videos, list_type='science')


@science_bp.route('/admin/video/add', methods=['GET', 'POST'])
@login_required
def admin_video_add():
    """添加视频 — 所有登录用户均可上传，学生上传需审核"""
    if request.method == 'GET':
        prefills = {}
        if request.args.get('plant_name'):
            prefills['plant_name'] = request.args.get('plant_name')
        return render_template('admin_video_edit.html', video=None, prefills=prefills)
    
    title = request.form.get('title', '').strip()
    description = request.form.get('description', '').strip()
    video_url = request.form.get('video_url', '').strip()
    cover_image = request.form.get('cover_image', '').strip()
    duration = request.form.get('duration', 0, type=int)
    category = request.form.get('category', 'short')
    zone = request.form.get('zone', 'base').strip()
    specimen_type = ''
    plant_name = request.form.get('plant_name', '').strip()
    tags = request.form.get('tags', '').strip()
    teacher_name = request.form.get('teacher_name', '').strip()
    sort_order = request.form.get('sort_order', 0, type=int)
    # 仅管理员直接发布，教师/学生需审核（status=0）
    is_admin = current_user.role == 'Admin'
    if is_admin:
        status = 1 if request.form.get('status') == 'on' else 0
    else:
        status = 0  # 教师/学生上传默认待审核
    
    #
    if 'video_file' in request.files:
        video_file = request.files['video_file']
        if video_file and video_file.filename:
            ext = video_file.filename.rsplit('.', 1)[1].lower() if '.' in video_file.filename else ''
            if ext in VIDEO_EXTENSIONS:
                category_dir = category if category in ['short', 'featured', 'live'] else 'others'
                save_dir = os.path.join(VIDEO_FOLDER, category_dir)
                os.makedirs(save_dir, exist_ok=True)
                filename = f"video_{uuid.uuid4().hex}.{ext}"
                video_file.save(os.path.join(save_dir, filename))
                video_url = os.path.join('videos', category_dir, filename).replace('\\', '/')
    
    # 
    if 'cover_file' in request.files:
        cover_file = request.files['cover_file']
        if cover_file and cover_file.filename:
            ext = cover_file.filename.rsplit('.', 1)[1].lower() if '.' in cover_file.filename else ''
            if ext in Config.ALLOWED_EXTENSIONS:
                save_dir = os.path.join(VIDEO_FOLDER, 'covers')
                os.makedirs(save_dir, exist_ok=True)
                filename = f"cover_{uuid.uuid4().hex}.{ext}"
                cover_file.save(os.path.join(save_dir, filename))
                cover_image = os.path.join('videos', 'covers', filename).replace('\\', '/')
    
    # 封面必传
    if not cover_image:
        flash('封面图片为必填项，请上传封面图片', 'error')
        return redirect('/admin/video/add')

    # 视频文件和链接二选一
    has_video_file = 'video_file' in request.files and request.files['video_file'] and request.files['video_file'].filename
    if not has_video_file and not video_url:
        flash('请上传视频文件或填写跳转链接（二选一）', 'error')
        return redirect('/admin/video/add')
    if not video_url:
        video_url = ''  # 只有文件没有链接时，video_url 可为空

    if not title:
        flash('视频标题不能为空', 'error')
        return redirect('/admin/video/add')

    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/science')
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO science_videos
        (title, description, video_url, cover_image, duration, category, zone, specimen_type, plant_name, tags, teacher_name, sort_order, status, entry_user_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """, (title, description, video_url, cover_image, duration, category, zone, specimen_type, plant_name, tags, teacher_name, sort_order, status, current_user.id))
    
    conn.commit()
    cursor.close()
    conn.close()
    
    if is_admin:
        flash('视频添加成功', 'success')
        return redirect('/admin/videos')
    else:
        flash('视频已提交，等待管理员审核', 'success')
        return redirect('/science')


@science_bp.route('/admin/video/edit/<int:id>', methods=['GET', 'POST'])
@login_required
def admin_video_edit(id):
    """编辑视频 — 仅教师和管理员可编辑"""
    if current_user.role not in ['Teacher', 'Admin']:
        flash('无权操作，仅教师和管理员可编辑视频', 'error')
        return redirect('/admin/videos')
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/science')
    cursor = conn.cursor(dictionary=True)
    
    if request.method == 'GET':
        cursor.execute("SELECT * FROM science_videos WHERE id = %s", (id,))
        video = cursor.fetchone()
        cursor.close()
        conn.close()
        
        if not video:
            flash('视频不存在', 'error')
            return redirect('/admin/videos')
        
        return render_template('admin_video_edit.html', video=video)
    
    title = request.form.get('title', '').strip()
    description = request.form.get('description', '').strip()
    video_url = request.form.get('video_url', '').strip()
    cover_image = (request.form.get('cover_image') or '').strip()
    plant_name = request.form.get('plant_name', '').strip()
    sort_order = request.form.get('sort_order', 0, type=int)

    # 读取原视频完整信息：未提交的字段一律保留原值
    cursor.execute("SELECT * FROM science_videos WHERE id = %s", (id,))
    existing = cursor.fetchone() or {}
    existing_zone = existing.get('zone')
    if not cover_image:
        cover_image = existing.get('cover_image') or ''  # 未提交封面时保留原封面

    def _form_or_existing(name, existing_val):
        """表单已提交（含空值）则取表单值，否则保留原值（编辑时不改变原有信息）"""
        return (request.form[name] if name in request.form else (existing_val or '')).strip()

    duration = request.form.get('duration', existing.get('duration') or 0, type=int)
    category = request.form.get('category', existing.get('category') or 'short')
    zone = request.form.get('zone', existing_zone if existing_zone in ('base', 'liuyuan', 'redarmy') else 'base')
    tags = _form_or_existing('tags', existing.get('tags'))
    teacher_name = _form_or_existing('teacher_name', existing.get('teacher_name'))
    specimen_type = existing.get('specimen_type') or ''

    # 处理视频文件上传
    if 'video_file' in request.files:
        video_file = request.files['video_file']
        if video_file and video_file.filename:
            ext = video_file.filename.rsplit('.', 1)[-1].lower() if '.' in video_file.filename else 'mp4'
            if ext in VIDEO_EXTENSIONS:
                category_dir = category if category in ['short', 'featured', 'live'] else 'others'
                save_dir = os.path.join(VIDEO_FOLDER, category_dir)
                os.makedirs(save_dir, exist_ok=True)
                filename = f"video_{uuid.uuid4().hex}.{ext}"
                video_file.save(os.path.join(save_dir, filename))
                video_url = os.path.join('videos', category_dir, filename).replace('\\', '/')

    # 处理封面上传：重新上传则替换，否则保留原封面
    if 'cover_file' in request.files:
        cover_file = request.files['cover_file']
        if cover_file and cover_file.filename:
            ext = cover_file.filename.rsplit('.', 1)[-1].lower() if '.' in cover_file.filename else ''
            if ext in Config.ALLOWED_EXTENSIONS:
                save_dir = os.path.join(VIDEO_FOLDER, 'covers')
                os.makedirs(save_dir, exist_ok=True)
                filename = f"cover_{uuid.uuid4().hex}.{ext}"
                cover_file.save(os.path.join(save_dir, filename))
                cover_image = os.path.join('videos', 'covers', filename).replace('\\', '/')

    status = 1 if request.form.get('status') == 'on' else 0

    cursor.execute("""
        UPDATE science_videos SET
            title = %s, description = %s, video_url = %s, cover_image = %s,
            duration = %s, category = %s, zone = %s, specimen_type = %s, plant_name = %s,
            tags = %s, teacher_name = %s,
            sort_order = %s, status = %s
        WHERE id = %s
    """, (title, description, video_url, cover_image, duration, category, zone, specimen_type, plant_name, tags, teacher_name, sort_order, status, id))

    conn.commit()
    cursor.close()
    conn.close()

    flash('视频更新成功', 'success')
    return redirect('/admin/videos')


@science_bp.route('/admin/video/delete/<int:id>', methods=['POST'])
@login_required
def admin_video_delete(id):
    """删除视频 — 仅教师和管理员可删除"""
    if current_user.role not in ['Teacher', 'Admin']:
        return jsonify({'success': False, 'message': '无权操作'}), 403
    conn = get_db_connection()
    if not conn:
        return jsonify({'success': False, 'message': '系统繁忙'}), 500
    cursor = conn.cursor()
    cursor.execute("DELETE FROM science_videos WHERE id = %s", (id,))
    conn.commit()
    cursor.close()
    conn.close()
    
    return jsonify({'success': True})


@science_bp.route('/science/video/audit/<action>/<int:video_id>', methods=['POST'])
@login_required
def science_video_audit(action, video_id):
    """审核视频 — 管理员/教师批准或驳回"""
    if current_user.role not in ['Admin', 'Teacher']:
        flash('权限不足', 'error')
        return redirect(url_for('specimen.index'))
    
    if action not in ('approve', 'reject'):
        flash('无效操作', 'error')
        return redirect(url_for('specimen.audit_page'))
    
    from .models import update_video_audit_status
    from datetime import datetime
    if update_video_audit_status(video_id, action, current_user.id):
        status_text = '已发布' if action == 'approve' else '已驳回'
        current_app.logger.info(f"[AUDIT] {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | {current_user.RealName}({current_user.id}) | 视频{status_text} | video_id={video_id}")
        flash(f'视频审核成功：{status_text}', 'success')
    else:
        flash('审核操作失败，请重试', 'error')

    return redirect(url_for('specimen.audit_page'))