from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, abort
from flask_login import login_required, current_user
from .permissions import role_required
from .models import (
    get_or_create_plant, insert_herbarium, insert_material, insert_resin,
    get_herbarium_detail, get_material_detail, get_resin_detail,
    get_all_herbarium, get_all_materials, get_all_resins,
    get_dashboard_stats, delete_specimen,
    get_user_submissions, update_herbarium, update_material, update_resin,
    update_rejected_resin, update_rejected_material, update_rejected_herbarium,
    get_plant_intro,
    insert_specimen_photo, insert_specimen_video,
    get_specimen_photos, get_specimen_videos,
    get_pending_specimen_media, audit_specimen_media,
    insert_redarmy_media, get_redarmy_media, get_pending_redarmy_media,
    audit_redarmy_media, get_pending_redarmy_plant_photos, audit_redarmy_plant_photo, get_redarmy_specimen_photos,
    insert_student_banner, get_pending_banners, audit_banner, get_student_banners
)
from .utils import allowed_file, generate_qrcode_base64
from .config import Config
from .database import get_db_connection
from flask import current_app
import os
import uuid
import hashlib
specimen_bp = Blueprint('specimen', __name__)

# 静态目录根（用于资源卡图与植物照片的内容去重）
_STATIC_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'static'))
# 图片 MD5 缓存：{abs_path: (size, mtime, md5)}，图片文件基本不变，避免每次请求都读盘
_IMAGE_MD5_CACHE = {}


def _image_md5(rel_path):
    """计算 static 下图片文件的 MD5（内容去重用）；文件缺失/读取失败返回 None。"""
    if not rel_path:
        return None
    try:
        full = os.path.join(_STATIC_ROOT, rel_path.replace('\\', '/'))
        try:
            st = os.stat(full)
        except OSError:
            return None
        key = (st.st_size, int(st.st_mtime))
        cached = _IMAGE_MD5_CACHE.get(full)
        if cached and cached[0] == key:
            return cached[1]
        h = hashlib.md5()
        with open(full, 'rb') as f:
            for chunk in iter(lambda: f.read(65536), b''):
                h.update(chunk)
        digest = h.hexdigest()
        _IMAGE_MD5_CACHE[full] = (key, digest)
        return digest
    except Exception:
        return None



def parse_epc_voice(epc):
    """从24位EPC提取文件夹和MP3编号（第19-20位文件夹，第21-22位MP3）"""
    if not epc or len(epc) < 22:
        return None, None
    try:
        folder_hex = epc[18:20]
        mp3_hex = epc[20:22]
        folder = int(folder_hex, 16)
        mp3_num = int(mp3_hex, 16)
        if folder < 1 or folder > 99:
            folder = 1
        if mp3_num < 1 or mp3_num > 255:
            mp3_num = 1
        return folder, mp3_num
    except (ValueError, IndexError):
        return None, None


@specimen_bp.route('/api/find-specimen')
def api_find_specimen():
    """根据植物名称查找标本"""
    name = request.args.get('name', '').strip()
    if not name:
        return jsonify({'found': False})
    from .database import get_db_connection
    conn = get_db_connection()
    if not conn:
        return jsonify({'found': False})
    cursor = conn.cursor(dictionary=True)
    try:
        # 先查药材标本
        cursor.execute("""
            SELECT m.MaterialID, p.ChineseName FROM material_specimen m
            JOIN plant_species p ON m.PlantID = p.PlantID
            WHERE p.ChineseName LIKE %s AND m.AuditStatus = 'Approved'
            LIMIT 1
        """, (f'%{name}%',))
        result = cursor.fetchone()
        if result:
            return jsonify({'found': True, 'type': 'material', 'id': result['MaterialID']})
        # 再查腊叶标本
        cursor.execute("""
            SELECT h.SpecimenID, p.ChineseName FROM herbarium_specimen h
            JOIN plant_species p ON h.PlantID = p.PlantID
            WHERE p.ChineseName LIKE %s AND h.AuditStatus = 'Approved'
            LIMIT 1
        """, (f'%{name}%',))
        result = cursor.fetchone()
        if result:
            return jsonify({'found': True, 'type': 'herbarium', 'id': result['SpecimenID']})
        # 再查滴胶标本
        cursor.execute("""
            SELECT r.ResinID, p.ChineseName FROM resin_specimen r
            JOIN plant_species p ON r.PlantID = p.PlantID
            WHERE p.ChineseName LIKE %s AND r.AuditStatus = 'Approved'
            LIMIT 1
        """, (f'%{name}%',))
        result = cursor.fetchone()
        if result:
            return jsonify({'found': True, 'type': 'resin', 'id': result['ResinID']})
        return jsonify({'found': False})
    except Exception as e:
        return jsonify({'found': False})
    finally:
        cursor.close()
        conn.close()


@specimen_bp.route('/api/featured')
def api_featured():
    """获取随机精选馆藏（JSON）— 优化：单次 UNION 查询替代 3 次独立查询"""
    from .models import get_featured_for_homepage
    featured = get_featured_for_homepage(limit=24)
    items = []
    for item in featured:
        items.append({
            'type': item['type'],
            'id': item['id'],
            'name': item.get('name', '标本'),
            'image': item.get('ImagePath', ''),
            'latin': item.get('LatinName', ''),
            'latin_authority': item.get('LatinNameAuthority', ''),
        })
    return jsonify({'items': items})


# ==================== RFID 跳转 ====================
@specimen_bp.route('/api/rfid/<collector_id>')
def api_rfid_lookup(collector_id):
    """RFID扫码：跳转详情页 + 发送MQTT播报指令"""
    from .database import get_db_connection
    
    # ========== 1. 解析 EPC 发送 MQTT ==========
    folder, mp3_num = parse_epc_voice(collector_id)
    if folder and mp3_num:
        try:
            from paho.mqtt import publish
            publish.single(
                "specimen/play",
                f"{folder},{mp3_num}",
                hostname="47.108.52.80",
                port=1883,
                qos=1
            )
            current_app.logger.info(f"[OK] RFID播报指令已发送: {folder},{mp3_num}")
        except Exception as e:
            current_app.logger.error(f"[ERROR] MQTT发送失败: {e}")
    
    # ========== 2. 查询数据库返回跳转 ==========
    conn = get_db_connection()
    if not conn:
        return jsonify({'found': False})
    cursor = conn.cursor(dictionary=True)
    try:
        # 先查腊叶标本
        cursor.execute("SELECT SpecimenID, 'herbarium' as type FROM herbarium_specimen WHERE CollectorID = %s LIMIT 1", (collector_id,))
        result = cursor.fetchone()
        if result:
            return jsonify({'found': True, 'type': result['type'], 'id': result['SpecimenID']})
        
        # 再查药材标本
        cursor.execute("SELECT MaterialID, 'material' as type FROM material_specimen WHERE CollectorID = %s LIMIT 1", (collector_id,))
        result = cursor.fetchone()
        if result:
            return jsonify({'found': True, 'type': result['type'], 'id': result['MaterialID']})

        # 再查滴胶标本
        cursor.execute("SELECT ResinID, 'resin' as type FROM resin_specimen WHERE CollectorID = %s LIMIT 1", (collector_id,))
        result = cursor.fetchone()
        if result:
            return jsonify({'found': True, 'type': result['type'], 'id': result['ResinID']})

        return jsonify({'found': False})
    finally:
        cursor.close()
        conn.close()


# ==================== 首页 ====================
@specimen_bp.route('/')
def index():
    from .models import get_featured_for_homepage, get_homepage_videos

    # 精选资源：1 次查询替代原来 3 次查询
    featured_items = get_featured_for_homepage(limit=30)

    # 统计数据：6 次轻量 COUNT 查询（合并代价大于收益，保持不变）
    stats = get_dashboard_stats()

    # 科普视频：1 次 DB 会话替代原来 3-4 次查询
    video_data, video_stats = get_homepage_videos()
    base_videos = video_data['base']
    liuyuan_videos = video_data['liuyuan']
    redarmy_videos = video_data['redarmy']
    videos = base_videos + liuyuan_videos + redarmy_videos

    # 轮播图：1 次查询
    banners = []
    try:
        from .database import get_db_connection
        conn2 = get_db_connection()
        if conn2:
            c2 = conn2.cursor(dictionary=True)
            c2.execute("SELECT image_path, title FROM banners WHERE is_active=1 ORDER BY sort_order ASC")
            banners = c2.fetchall()
            c2.close(); conn2.close()
    except Exception as e:
        current_app.logger.warning(f"[WARN] 轮播图加载失败: {e}")
        banners = []

    # 首页门户卡：热门搜索药材（3.0）
    hot_herbs = []
    try:
        from .models import get_hot_search_terms
        hot_herbs = get_hot_search_terms(4)
    except Exception as e:
        current_app.logger.warning(f"[WARN] 热门药材加载失败: {e}")
        hot_herbs = []

    # 红军本草：首页富卡片数据（生长环境 + 与大模块「红色本草资源」卡片同源的照片/地点/事件/简介）
    redarmy_envs = {}
    redarmy_photos = {}
    redarmy_resource_map = {}
    try:
        extra = _get_redarmy_extra()
        for disp, info in extra.items():
            if info.get('env'):
                redarmy_envs[disp] = info['env']
        # 数据源与大模块 redarmy.html 完全一致：redarmy_resource 表（后台 /admin/redarmy/resource 可编辑）。
        # 匹配规则：取展示名「地点·本草」最后一段与资源 Name 精确匹配，失败再按包含匹配（容错字形变体）。
        resources = get_redarmy_resources() or []
        for disp in extra:
            short = disp.split('·')[-1].replace(' ', '')
            res = next((r for r in resources if (r.get('name') or '').strip() == short), None)
            if res is None:
                res = next((r for r in resources if short and short in (r.get('name') or '')), None)
            if res:
                if res.get('img'):
                    redarmy_photos[disp] = res['img']
                redarmy_resource_map[disp] = res
    except Exception as e:
        current_app.logger.warning(f"[WARN] 红军本草首页卡片数据加载失败: {e}")
        redarmy_envs = {}
        redarmy_photos = {}
        redarmy_resource_map = {}

    # 红军本草首页卡片与独立详情页共用同一份数据源：
    # 静态路线资料提供基础信息，redarmy_stories 保存后台编辑后的覆盖值。
    redarmy_plants = _get_redarmy_home_cards()

    # 与大模块资源卡片同步：地点/事件/简介优先取 redarmy_resource（后台编辑后首页立即同步）
    for card in redarmy_plants:
        res = redarmy_resource_map.get(card.get('_base_name') or card.get('plant'))
        if not res:
            continue
        for field in ('place', 'event', 'desc'):
            if res.get(field):
                card[field] = res[field]

    return render_template('index.html',
                          featured_items=featured_items,
                          stats=stats,
                          base_videos=base_videos,
                          liuyuan_videos=liuyuan_videos,
                          redarmy_videos=redarmy_videos,
                          videos=videos,
                          video_stats=video_stats,
                          banners=banners,
                          hot_herbs=hot_herbs,
                          redarmy_envs=redarmy_envs,
                          redarmy_photos=redarmy_photos,
                          redarmy_plants=redarmy_plants)


@specimen_bp.route('/api/random-specimens')
def api_random_specimens():
    """随机精选（每10秒刷新）— 优化：单次 UNION 查询替代 3 次独立查询"""
    from .models import get_featured_for_homepage
    featured = get_featured_for_homepage(limit=24)
    result = []
    for item in featured:
        result.append({
            'id': item['id'],
            'type': item['type'],
            'name': item.get('name', ''),
            'latin': item.get('LatinName', ''),
            'latin_authority': item.get('LatinNameAuthority', ''),
            'image': item.get('ImagePath', '')
        })
    resp = jsonify({'items': result})
    resp.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    return resp


# ==================== 标本库 ====================
@specimen_bp.route('/collections')
def collections():
    family_filter = request.args.get('family', 'all')
    location_filter = request.args.get('location', 'all')
    
    herb_page = request.args.get('page', 1, type=int) or 1

    options = get_filter_options()
    herbarium_list, herbarium_total = get_all_herbarium(family_filter, location_filter, page=herb_page, per_page=50)
    material_list = get_all_materials()
    resin_list = get_all_resins()

    herb_total_pages = max(1, -(-herbarium_total // 50))
    herb_page = max(1, min(herb_page, herb_total_pages))

    return render_template('collections.html',
                          herbarium_list=herbarium_list,
                          herbarium_total=herbarium_total,
                          herb_page=herb_page,
                          herb_total_pages=herb_total_pages,
                          material_list=material_list,
                          resin_list=resin_list,
                          options=options,
                          curr_fam=family_filter,
                          curr_loc=location_filter)


# ==================== 详情页 ====================
# 科名 -> (门, 门拉丁, 纲, 纲拉丁, 目, 目拉丁) 常见分类映射（按科名子串匹配）
_FAMILY_TAXONOMY = {
    '毛茛科': ('被子植物门', 'Magnoliophyta', '双子叶植物纲', 'Magnoliopsida', '毛茛目', 'Ranunculales'),
    'Ranunculaceae': ('被子植物门', 'Magnoliophyta', '双子叶植物纲', 'Magnoliopsida', '毛茛目', 'Ranunculales'),
    '罂粟科': ('被子植物门', 'Magnoliophyta', '双子叶植物纲', 'Magnoliopsida', '毛茛目', 'Ranunculales'),
    '蓼科': ('被子植物门', 'Magnoliophyta', '双子叶植物纲', 'Magnoliopsida', '石竹目', 'Caryophyllales'),
    '商陆科': ('被子植物门', 'Magnoliophyta', '双子叶植物纲', 'Magnoliopsida', '石竹目', 'Caryophyllales'),
    '菊科': ('被子植物门', 'Magnoliophyta', '双子叶植物纲', 'Magnoliopsida', '菊目', 'Asterales'),
    '千里光属': ('被子植物门', 'Magnoliophyta', '双子叶植物纲', 'Magnoliopsida', '菊目', 'Asterales'),
    '香青属': ('被子植物门', 'Magnoliophyta', '双子叶植物纲', 'Magnoliopsida', '菊目', 'Asterales'),
    '百合科': ('被子植物门', 'Magnoliophyta', '单子叶植物纲', 'Liliopsida', '百合目', 'Liliales'),
    '锦葵科': ('被子植物门', 'Magnoliophyta', '双子叶植物纲', 'Magnoliopsida', '锦葵目', 'Malvales'),
    '景天科': ('被子植物门', 'Magnoliophyta', '双子叶植物纲', 'Magnoliopsida', '虎耳草目', 'Saxifragales'),
    '紫葳科': ('被子植物门', 'Magnoliophyta', '双子叶植物纲', 'Magnoliopsida', '唇形目', 'Lamiales'),
    '金丝桃科': ('被子植物门', 'Magnoliophyta', '双子叶植物纲', 'Magnoliopsida', '金虎尾目', 'Malpighiales'),
    '禾本科': ('被子植物门', 'Magnoliophyta', '单子叶植物纲', 'Liliopsida', '禾本目', 'Poales'),
    'Rosaceae': ('被子植物门', 'Magnoliophyta', '双子叶植物纲', 'Magnoliopsida', '蔷薇目', 'Rosales'),
    'Araceae': ('被子植物门', 'Magnoliophyta', '单子叶植物纲', 'Liliopsida', '泽泻目', 'Alismatales'),
    'Dipsacaceae': ('被子植物门', 'Magnoliophyta', '双子叶植物纲', 'Magnoliopsida', '川续断目', 'Dipsacales'),
    '_Valerianaceae_': ('被子植物门', 'Magnoliophyta', '双子叶植物纲', 'Magnoliopsida', '川续断目', 'Dipsacales'),
    'Onagraceae': ('被子植物门', 'Magnoliophyta', '双子叶植物纲', 'Magnoliopsida', '桃金娘目', 'Myrtales'),
}

# 科名 -> 科拉丁学名（按子串匹配，用于分类卡的「科」行显示双名）
_FAMILY_CN_LATIN = {
    '毛茛科': 'Ranunculaceae', 'Ranunculaceae': 'Ranunculaceae',
    '蓼科': 'Polygonaceae', '蓼科(大黄属)': 'Polygonaceae',
    '菊科': 'Asteraceae', '千里光属': 'Asteraceae', '香青属': 'Asteraceae',
    '百合科': 'Liliaceae', '锦葵科': 'Malvaceae', '景天科': 'Crassulaceae',
    '紫葳科': 'Bignoniaceae', '金丝桃科': 'Hypericaceae', '禾本科': 'Poaceae',
    '罂粟科': 'Papaveraceae', '商陆科': 'Phytolaccaceae',
    'Rosaceae': 'Rosaceae', 'Araceae': 'Araceae', 'Dipsacaceae': 'Dipsacaceae',
    '_Valerianaceae_': 'Valerianaceae', 'Onagraceae': 'Onagraceae',
}


def _plant_classification(family, genus, name, latin):
    """返回 界门纲目科属种 分类列表 [(层, 中文, 拉丁), ...]，缺失项显示待完善"""
    kingdom = ('植物界', 'Plantae')
    phylum = ('待完善', '')
    clazz = ('待完善', '')
    order = ('待完善', '')
    if family:
        fl = family.lower()
        for key, (ph, ph_l, cl, cl_l, od, od_l) in _FAMILY_TAXONOMY.items():
            if key.lower() in fl:
                phylum = (ph, ph_l)
                clazz = (cl, cl_l)
                order = (od, od_l)
                break
    fam_latin = ''
    if family:
        for k, v in _FAMILY_CN_LATIN.items():
            if k.lower() in family.lower():
                fam_latin = v
                break
        if not fam_latin and not any('一' <= ch <= '鿿' for ch in family):
            fam_latin = family  # 该科名本身即为拉丁名
    return [
        ('界', kingdom[0], kingdom[1]),
        ('门', phylum[0], phylum[1]),
        ('纲', clazz[0], clazz[1]),
        ('目', order[0], order[1]),
        ('科', family or '待完善', fam_latin),
        ('属', genus or '待完善', ''),
        ('种', name or '待完善', latin or ''),
    ]


def _get_related_specimens(family, plant_id, current_type, current_id, limit=4):
    """跨三类表推荐同科/同植物的已审核有图标本，排除自身并按 (type,id) 去重"""
    conn = None
    try:
        conn = get_db_connection()
        if not conn:
            return []
        cur = conn.cursor(dictionary=True)
        rows = []
        # 腊叶标本
        cur.execute("""
            SELECT 'herbarium' AS stype, t.SpecimenID AS sid, p.ChineseName AS name,
                   t.ImagePath AS img
            FROM herbarium_specimen t
            JOIN plant_species p ON t.PlantID = p.PlantID
            WHERE t.AuditStatus = 'Approved'
              AND t.ImagePath IS NOT NULL AND t.ImagePath != ''
              AND (p.Family LIKE %s OR t.PlantID = %s)
              AND NOT (t.SpecimenID = %s)
            ORDER BY t.AuditTime DESC
            LIMIT %s
        """, (f'%{family}%' if family else '%', plant_id, current_id, limit))
        rows += cur.fetchall()
        # 药材标本
        cur.execute("""
            SELECT 'material' AS stype, t.MaterialID AS sid, p.ChineseName AS name,
                   t.ImagePath AS img
            FROM material_specimen t
            JOIN plant_species p ON t.PlantID = p.PlantID
            WHERE t.AuditStatus = 'Approved'
              AND t.ImagePath IS NOT NULL AND t.ImagePath != ''
              AND (p.Family LIKE %s OR t.PlantID = %s)
              AND NOT (t.MaterialID = %s)
            ORDER BY t.AuditTime DESC
            LIMIT %s
        """, (f'%{family}%' if family else '%', plant_id, current_id, limit))
        rows += cur.fetchall()
        # 滴胶标本
        cur.execute("""
            SELECT 'resin' AS stype, t.ResinID AS sid, p.ChineseName AS name,
                   t.ImagePath AS img
            FROM resin_specimen t
            JOIN plant_species p ON t.PlantID = p.PlantID
            WHERE t.AuditStatus = 'Approved'
              AND t.ImagePath IS NOT NULL AND t.ImagePath != ''
              AND (p.Family LIKE %s OR t.PlantID = %s)
              AND NOT (t.ResinID = %s)
            ORDER BY t.AuditTime DESC
            LIMIT %s
        """, (f'%{family}%' if family else '%', plant_id, current_id, limit))
        rows += cur.fetchall()

        # 兜底：同科/同植物无结果时，推荐最近入库的有图标本（任意科）
        if not rows:
            for stype, sid_col, tbl in (('herbarium', 'SpecimenID', 'herbarium_specimen'),
                                        ('material', 'MaterialID', 'material_specimen'),
                                        ('resin', 'ResinID', 'resin_specimen')):
                cur.execute(f"""
                    SELECT '{stype}' AS stype, t.{sid_col} AS sid, p.ChineseName AS name,
                           t.ImagePath AS img
                    FROM {tbl} t
                    JOIN plant_species p ON t.PlantID = p.PlantID
                    WHERE t.AuditStatus = 'Approved'
                      AND t.ImagePath IS NOT NULL AND t.ImagePath != ''
                      AND NOT (t.{sid_col} = %s)
                    ORDER BY t.AuditTime DESC
                    LIMIT %s
                """, (current_id, limit))
                rows += cur.fetchall()

        cur.close()
        conn.close()

        seen = set()
        result = []
        for r in rows:
            key = (r['stype'], r['sid'])
            if key in seen:
                continue
            seen.add(key)
            if r.get('sid') is None:
                continue
            result.append(r)
            if len(result) >= limit:
                break
        return result
    except Exception as e:
        current_app.logger.error(f"获取相关标本失败: {e}")
        if conn:
            try:
                conn.close()
            except Exception:
                pass
        return []


def _compose_herb_story(item, plant_name, family):
    """由标本数据组合出 2~3 句本草故事叙述，缺字段自动跳过"""
    parts = []
    if plant_name:
        parts.append(f"《{plant_name}》")
        fam_text = f"属于{family}" if family else "为高原常见药用植物"
        parts.append(f"{fam_text}，是高原民族医药中常用的一味本草。")
    usage = item.get('Usage_Text') or item.get('Efficacy') or ''
    if usage:
        parts.append(f"据记载，其性味功效为「{usage}」，在当地民间沿用已久。")
    location = item.get('Location') or item.get('Source') or ''
    date = item.get('CollectionDate') or ''
    if location:
        parts.append(f"本标本采集自{location}{('，采集时间' + str(date)) if date else ''}，经整理鉴定后入藏红军本草馆标本库。")
    elif date:
        parts.append(f"本标本于{date}采集，经整理鉴定后入藏红军本草馆标本库。")
    if not parts:
        parts.append("标本数据完善中，本草故事整理后呈现。")
    return ''.join(parts)


# ==================== 详情页 ====================
@specimen_bp.route('/detail/<type>/<id>')
def detail(type, id):
    item = None
    if type == 'herbarium':
        item = get_herbarium_detail(id)
        if item:
            item['type_label'] = '腊叶标本'
            item['name'] = item['ChineseName']
            item['id'] = item['SpecimenID']
    elif type == 'material':
        item = get_material_detail(id)
        if item:
            item['type_label'] = '药材标本'
            item['name'] = item['MedicineName']
            item['id'] = item['MaterialID']
    elif type == 'resin':
        item = get_resin_detail(id)
        if item:
            item['type_label'] = '滴胶标本'
            item['name'] = item['ResinName']
            item['id'] = item['ResinID']
    
    if not item:
        return "未找到该标本信息", 404

    # 时间字段统一转字符串，供模板切片显示日期
    for _tkey in ('AuditTime', 'IdentifyDate', 'CollectionDate'):
        _val = item.get(_tkey)
        if _val is not None:
            _fmt = '%Y-%m-%d' if _tkey == 'CollectionDate' else '%Y-%m-%d %H:%M:%S'
            item[_tkey] = _val.strftime(_fmt) if hasattr(_val, 'strftime') else str(_val)

    plant_name = item.get('ChineseName') or item.get('PlantName') or item.get('name', '')
    family = item.get('Family') or ''
    latin_name = item.get('LatinName') or ''
    plant_id = item.get('PlantID') or ''

    plant_intro = None
    try:
        plant_intro = get_plant_intro(plant_name, family, latin_name)
    except Exception as e:
        current_app.logger.error(f"获取附加数据失败: {e}")

    # 关联视频：按关联植物名匹配，科普视频也会展示在对应植物的标本详情页
    related_videos = []
    try:
        vconn = get_db_connection()
        if vconn:
            vcur = vconn.cursor(dictionary=True)
            vcur.execute("""
                SELECT id, title, cover_image, duration, video_url, view_count
                FROM science_videos
                WHERE plant_name = %s AND status = 1
                ORDER BY create_time DESC
            """, (plant_name,))
            related_videos = vcur.fetchall()
            vcur.close()
            vconn.close()
    except Exception as e:
        current_app.logger.error(f"获取关联视频失败: {e}")

    # 获取标本附件照片和视频
    photos = get_specimen_photos(type, id)
    specimen_videos = get_specimen_videos(type, id)

    # 高清影像集：主图 + OCR原图 + 已审核附加照片
    gallery = []
    if item.get('ImagePath'):
        gallery.append({'src': item['ImagePath'], 'caption': '标本主图'})
    if item.get('OcrImagePath'):
        gallery.append({'src': item['OcrImagePath'], 'caption': 'OCR识别原图'})
    for ph in photos:
        src = ph.get('image_path') or ''
        if src:
            gallery.append({'src': src, 'caption': ph.get('caption') or '标本照片'})

    # 科学分类（界门纲目科属种）
    classification = _plant_classification(family, item.get('Genus') or '', plant_name, latin_name)

    # 相关标本推荐（同科/同植物）
    related_specimens = _get_related_specimens(family, plant_id, type, id, limit=4)

    # 本草故事
    herb_story = _compose_herb_story(item, plant_name, family)

    logo_path = os.path.join(current_app.root_path, 'static', 'xuexiaolog.jpg')
    qr_code = generate_qrcode_base64(request.url, logo_path=logo_path)
    return render_template('detail.html', item=item, qr_code=qr_code,
                          plant_intro=plant_intro, related_videos=related_videos,
                          photos=photos, specimen_videos=specimen_videos,
                          type=type, gallery=gallery,
                          classification=classification,
                          related_specimens=related_specimens,
                          herb_story=herb_story,
                          plant_link_name=plant_name)


# ==================== 录入页面 ====================
@specimen_bp.route('/entry')
@login_required
def entry_page():
    return render_template('entry.html')


@specimen_bp.route('/entry/herbarium', methods=['POST'])
@login_required
def entry_herbarium():
    from flask import current_app
    from .models import get_herbarium_detail, update_rejected_herbarium
    
    # 1. 处理标本展示图片（必填）
    image_path = None
    if 'specimen_image' in request.files:
        file = request.files['specimen_image']
        if file and allowed_file(file.filename, Config.ALLOWED_EXTENSIONS):
            ext = file.filename.rsplit('.', 1)[1].lower()
            filename = f"herb_{uuid.uuid4().hex}.{ext}"
            file.save(os.path.join(current_app.config['UPLOAD_FOLDER'], filename))
            image_path = f"uploads/{filename}"
    
    if not image_path:
        flash('请上传标本展示图片', 'error')
        return redirect('/entry')
    
    # 2. 处理OCR图片（可选）
    ocr_image_path = None
    if 'herbarium_ocr_image' in request.files:
        file = request.files['herbarium_ocr_image']
        if file and allowed_file(file.filename, Config.ALLOWED_EXTENSIONS):
            ext = file.filename.rsplit('.', 1)[1].lower()
            filename = f"ocr_herb_{uuid.uuid4().hex}.{ext}"
            file.save(os.path.join(current_app.config['UPLOAD_FOLDER'], filename))
            ocr_image_path = f"uploads/{filename}"
    
    # 3. 检查采集号
    specimen_id = request.form.get('specimen_id')
    if not specimen_id:
        flash('采集号不能为空', 'error')
        return redirect('/entry')
    
    # 4. 检查是否已存在
    existing = get_herbarium_detail(specimen_id)
    if existing:
        if existing.get('AuditStatus') == 'Rejected':
            flash(f'正在重新提交驳回的标本：{specimen_id}', 'info')
        else:
            flash(f'采集号 "{specimen_id}" 已存在且状态为 {existing.get("AuditStatus")}，不能重复提交', 'error')
            return redirect('/entry')

    # 5. 处理植物关联
    plant_id = get_or_create_plant(
        request.form.get('chinese_name'),
        request.form.get('latin_name'),
        request.form.get('family'),
        genus=request.form.get('genus'),
        latin_name_authority=request.form.get('latin_name_authority')
    )

    if not plant_id:
        flash('系统未收录该植物！请填写完整的”拉丁学名”和”科名”以创建新条目。', 'error')
        return redirect('/entry')

    # 6. 预处理表单数据
    collection_date = request.form.get('date')
    if collection_date == '':
        collection_date = None
    if collection_date:
        try:
            from datetime import datetime
            parsed = datetime.strptime(collection_date, '%Y-%m-%d')
            if parsed > datetime.now():
                flash('采集日期不能晚于今天', 'error')
                return redirect('/entry')
        except ValueError:
            flash('采集日期格式不正确', 'error')
            return redirect('/entry')
        
    identify_date = request.form.get('identify_date')
    if identify_date == '':
        identify_date = None
    if identify_date:
        try:
            from datetime import datetime
            parsed = datetime.strptime(identify_date, '%Y-%m-%d')
            if parsed > datetime.now():
                flash('鉴定日期不能晚于今天', 'error')
                return redirect('/entry')
        except ValueError:
            flash('鉴定日期格式不正确', 'error')
            return redirect('/entry')
    
    if collection_date and identify_date and identify_date < collection_date:
        flash('鉴定日期不能早于采集日期', 'error')
        return redirect('/entry')
    
    altitude = request.form.get('altitude')
    if altitude == '':
        altitude = 0
    else:
        try:
            altitude = int(altitude)
            if altitude < 0 or altitude > 9000:
                flash('海拔高度应在0-9000米范围内', 'error')
                return redirect('/entry')
        except ValueError:
            flash('海拔高度必须是数字', 'error')
            return redirect('/entry')
    
    count = request.form.get('count')
    if count == '':
        count = 1
    else:
        try:
            count = int(count)
            if count < 1 or count > 9999:
                flash('标本份数应在1-9999之间', 'error')
                return redirect('/entry')
        except ValueError:
            flash('标本份数必须是数字', 'error')
            return redirect('/entry')
    
    chinese_name = request.form.get('chinese_name', '').strip()
    location = request.form.get('location', '').strip()
    medicinal_name = request.form.get('medicinal_name', '').strip()
    habitat = request.form.get('habitat', '').strip()
    identifier = request.form.get('identifier', '').strip()
    
    if not chinese_name:
        flash('植物中文名不能为空', 'error')
        return redirect('/entry')
    
    if len(chinese_name) > 100:
        flash('植物中文名不能超过100个字符', 'error')
        return redirect('/entry')
    
    if not location:
        flash('采集地点不能为空', 'error')
        return redirect('/entry')
    
    if len(location) > 255:
        flash('采集地点不能超过255个字符', 'error')
        return redirect('/entry')
    
    if not medicinal_name:
        flash('药用名称不能为空', 'error')
        return redirect('/entry')
    
    if len(medicinal_name) > 100:
        flash('药用名称不能超过100个字符', 'error')
        return redirect('/entry')
    
    if habitat and len(habitat) > 100:
        flash('生境描述不能超过100个字符', 'error')
        return redirect('/entry')
    
    if identifier and len(identifier) > 50:
        flash('鉴定人不能超过50个字符', 'error')
        return redirect('/entry')
    
    source = request.form.get('source', '').strip()
    if not source:
        flash('来源不能为空', 'error')
        return redirect('/entry')

    data = {
        'specimen_id': specimen_id,
        'collector_id': request.form.get('collector_id', '').strip(),
        'plant_id': plant_id,
        'collectors': request.form.get('collectors'),
        'date': collection_date,
        'location': request.form.get('location'),
        'altitude': altitude,
        'habitat': request.form.get('habitat'),
        'identifier': request.form.get('identifier'),
        'identify_date': identify_date,
        'image_path': image_path,
        'ocr_image_path': ocr_image_path,
        'medicinal_name': request.form.get('medicinal_name'),
        'medicinal_part': ','.join(request.form.getlist('part')),
        'count': count,
        'usage': request.form.get('usage'),
        'source': source,
        'physical_location': request.form.get('physical_location', '暂无'),
        'video_url': request.form.get('video_url', '').strip() or None
    }

    if existing and existing.get('AuditStatus') == 'Rejected':
        if update_rejected_herbarium(specimen_id, data, current_user.id):
            flash('驳回标本更新成功！等待重新审核。', 'success')
        else:
            flash('更新失败，请检查数据是否正确', 'error')
    else:
        if insert_herbarium(data, current_user.id):
            flash('腊叶标本录入成功！等待审核。', 'success')
        else:
            flash('录入失败，请检查数据是否正确', 'error')

    return redirect('/entry')


@specimen_bp.route('/entry/material', methods=['POST'])
@login_required
def entry_material():
    from flask import current_app
    from .models import get_material_detail, update_rejected_material
    
    image_path = None
    if 'material_image' in request.files:
        file = request.files['material_image']
        if file and allowed_file(file.filename, Config.ALLOWED_EXTENSIONS):
            ext = file.filename.rsplit('.', 1)[1].lower()
            filename = f"mat_{uuid.uuid4().hex}.{ext}"
            file.save(os.path.join(current_app.config['UPLOAD_FOLDER'], filename))
            image_path = f"uploads/{filename}"
    
    if not image_path:
        flash('请上传标本展示图片', 'error')
        return redirect('/entry')
    
    ocr_image_path = None
    if 'material_ocr_image' in request.files:
        file = request.files['material_ocr_image']
        if file and allowed_file(file.filename, Config.ALLOWED_EXTENSIONS):
            ext = file.filename.rsplit('.', 1)[1].lower()
            filename = f"ocr_mat_{uuid.uuid4().hex}.{ext}"
            file.save(os.path.join(current_app.config['UPLOAD_FOLDER'], filename))
            ocr_image_path = f"uploads/{filename}"
    
    material_id = request.form.get('material_id')
    if not material_id:
        flash('药材编号不能为空', 'error')
        return redirect('/entry')
    
    existing = get_material_detail(material_id)
    if existing:
        if existing.get('AuditStatus') == 'Rejected':
            flash(f'正在重新提交驳回的药材：{material_id}', 'info')
        else:
            flash(f'药材编号 "{material_id}" 已存在且状态为 {existing.get("AuditStatus")}，不能重复提交', 'error')
            return redirect('/entry')

    plant_id = get_or_create_plant(
        request.form.get('chinese_name'),
        request.form.get('latin_name'),
        request.form.get('family'),
        genus=request.form.get('genus'),
        latin_name_authority=request.form.get('latin_name_authority')
    )

    if not plant_id:
        flash('请补充完整的植物拉丁名和科名。', 'error')
        return redirect('/entry')

    medicine_name = request.form.get('medicine_name', '').strip()
    efficacy = request.form.get('efficacy', '').strip()
    category = request.form.get('category', '').strip()
    source = request.form.get('source', '').strip()
    
    if not medicine_name:
        flash('药材名称不能为空', 'error')
        return redirect('/entry')
    
    if len(medicine_name) > 100:
        flash('药材名称不能超过100个字符', 'error')
        return redirect('/entry')
    
    if not category:
        flash('药材分类不能为空', 'error')
        return redirect('/entry')
    
    if efficacy and len(efficacy) > 500:
        flash('功效描述不能超过500个字符', 'error')
        return redirect('/entry')
    
    if not source:
        flash('来源不能为空', 'error')
        return redirect('/entry')

    data = {
        'material_id': material_id,
        'collector_id': request.form.get('collector_id', '').strip(),
        'plant_id': plant_id,
        'medicine_name': medicine_name,
        'category': category,
        'efficacy': efficacy,
        'source': source,
        'image_path': image_path,
        'ocr_image_path': ocr_image_path,
        'physical_location': request.form.get('physical_location', '暂无'),
        'video_url': request.form.get('video_url', '').strip() or None
    }

    if existing and existing.get('AuditStatus') == 'Rejected':
        if update_rejected_material(material_id, data, current_user.id):
            flash('驳回药材更新成功！等待重新审核。', 'success')
        else:
            flash('更新失败，请检查数据是否正确', 'error')
    else:
        if insert_material(data, current_user.id):
            flash('药材标本录入成功！等待审核。', 'success')
        else:
            flash('录入失败，药材编号可能重复。', 'error')

    return redirect('/entry')


@specimen_bp.route('/entry/resin', methods=['POST'])
@login_required
def entry_resin():
    from flask import current_app
    from .models import get_resin_detail

    image_path = None
    if 'resin_image' in request.files:
        file = request.files['resin_image']
        if file and allowed_file(file.filename, Config.ALLOWED_EXTENSIONS):
            ext = file.filename.rsplit('.', 1)[1].lower()
            filename = f"resin_{uuid.uuid4().hex}.{ext}"
            file.save(os.path.join(current_app.config['UPLOAD_FOLDER'], filename))
            image_path = f"uploads/{filename}"

    if not image_path:
        flash('请上传标本展示图片', 'error')
        return redirect('/entry')

    ocr_image_path = None
    if 'resin_ocr_image' in request.files:
        file = request.files['resin_ocr_image']
        if file and allowed_file(file.filename, Config.ALLOWED_EXTENSIONS):
            ext = file.filename.rsplit('.', 1)[1].lower()
            filename = f"ocr_resin_{uuid.uuid4().hex}.{ext}"
            file.save(os.path.join(current_app.config['UPLOAD_FOLDER'], filename))
            ocr_image_path = f"uploads/{filename}"

    resin_id = request.form.get('resin_id', '').strip()
    if not resin_id:
        from .database import get_db_connection
        conn = get_db_connection()
        if conn:
            cursor = conn.cursor()
            try:
                cursor.execute("SELECT MAX(ResinID) as max_id FROM resin_specimen")
                row = cursor.fetchone()
                if row and row[0]:
                    import re
                    num_match = re.search(r'\d+', row[0])
                    if num_match:
                        next_num = int(num_match.group()) + 1
                    else:
                        next_num = 1
                else:
                    next_num = 1
                resin_id = f"RESIN-{next_num:05d}"
            finally:
                cursor.close()
                conn.close()
        else:
            resin_id = f"RESIN-{uuid.uuid4().hex[:6].upper()}"

    existing = get_resin_detail(resin_id)
    if existing:
        if existing.get('AuditStatus') == 'Rejected':
            flash(f'正在重新提交驳回的滴胶标本：{resin_id}', 'info')
        else:
            flash(f'滴胶编号 "{resin_id}" 已存在且状态为 {existing.get("AuditStatus")}，不能重复提交', 'error')
            return redirect('/entry')

    plant_id = get_or_create_plant(
        request.form.get('chinese_name'),
        request.form.get('latin_name'),
        request.form.get('family'),
        request.form.get('genus'),
        latin_name_authority=request.form.get('latin_name_authority')
    )

    if not plant_id:
        flash('请补充完整的植物拉丁名和科名。', 'error')
        return redirect('/entry')

    resin_name = request.form.get('resin_name', '').strip()
    efficacy = request.form.get('efficacy', '').strip()
    category = request.form.get('category', '').strip()

    if not resin_name:
        flash('滴胶标本名称不能为空', 'error')
        return redirect('/entry')

    if len(resin_name) > 100:
        flash('滴胶标本名称不能超过100个字符', 'error')
        return redirect('/entry')

    habitat = request.form.get('habitat', '').strip()
    altitude_raw = request.form.get('altitude', '').strip()

    if not habitat:
        flash('生境不能为空', 'error')
        return redirect('/entry')

    if not altitude_raw:
        flash('海拔不能为空', 'error')
        return redirect('/entry')

    altitude = altitude_raw
    import re
    if not re.match(r'^\d+$', altitude) and not re.match(r'^\d+\s*[-~]\s*\d+$', altitude):
        flash('海拔格式不正确，请输入数字（如 2933）或范围（如 1000-2000）', 'error')
        return redirect('/entry')

    source = request.form.get('source', '').strip()
    if not source:
        flash('来源不能为空', 'error')
        return redirect('/entry')

    if efficacy and len(efficacy) > 500:
        flash('功效描述不能超过500个字符', 'error')
        return redirect('/entry')

    medicinal_name = request.form.get('medicinal_name', '').strip()
    identifier = request.form.get('identifier', '').strip()
    identify_date = request.form.get('identify_date', '').strip()
    medicinal_part = ','.join(request.form.getlist('part'))
    count = request.form.get('count', '1').strip()
    usage = request.form.get('usage', '').strip()
    if count == '':
        count = 1
    else:
        try:
            count = int(count)
            if count < 1:
                count = 1
        except ValueError:
            count = 1

    data = {
        'resin_id': resin_id,
        'collector_id': request.form.get('collector_id', '').strip(),
        'plant_id': plant_id,
        'resin_name': resin_name,
        'medicinal_name': medicinal_name,
        'category': category,
        'habitat': habitat,
        'altitude': altitude,
        'identifier': identifier,
        'identify_date': identify_date or None,
        'medicinal_part': medicinal_part,
        'count': count,
        'usage': usage,
        'efficacy': efficacy,
        'source': source,
        'image_path': image_path,
        'ocr_image_path': ocr_image_path,
        'physical_location': request.form.get('physical_location', '暂无'),
        'video_url': request.form.get('video_url', '').strip() or None
    }

    if existing and existing.get('AuditStatus') == 'Rejected':
        from .models import update_rejected_resin
        if update_rejected_resin(resin_id, data, current_user.id):
            flash('驳回滴胶标本更新成功！等待重新审核。', 'success')
        else:
            flash('更新失败，请检查数据是否正确', 'error')
    else:
        if insert_resin(data, current_user.id):
            flash('滴胶标本录入成功！等待审核。', 'success')
        else:
            flash('录入失败，滴胶编号可能重复。', 'error')

    return redirect('/entry')


# ==================== 搜索 ====================
@specimen_bp.route('/search')
def search():
    keyword = request.args.get('q', '').strip()
    if not keyword:
        return redirect(url_for('specimen.index'))
    
    from .models import advanced_search_specimens, get_search_filters
    
    params = {
        'keyword': keyword,
        'type': 'all',
        'sort_by': 'date',
        'sort_order': 'desc'
    }
    
    results = advanced_search_specimens(params)
    filters = get_search_filters()
    
    return render_template('search_result.html', 
                          keyword=keyword, 
                          results=results,
                          filters=filters)


@specimen_bp.route('/api/check-id/<type>/<id>')
def check_id(type, id):
    from .models import get_herbarium_detail, get_material_detail, get_resin_detail
    
    if type == 'herbarium':
        existing = get_herbarium_detail(id)
    elif type == 'material':
        existing = get_material_detail(id)
    elif type == 'resin':
        existing = get_resin_detail(id)
    else:
        existing = None
    
    if existing:
        return jsonify({
            'exists': True,
            'status': existing.get('AuditStatus')
        })
    else:
        return jsonify({
            'exists': False,
            'status': None
        })


@specimen_bp.route('/api/preview/<type>/<id>')
@login_required
def preview_specimen(type, id):
    if current_user.role not in ['Teacher', 'Admin']:
        return jsonify({'success': False, 'message': '权限不足'}), 403
    
    from .models import get_herbarium_detail, get_material_detail, get_resin_detail
    
    if type == 'herbarium':
        item = get_herbarium_detail(id)
        if item:
            data = {
                'success': True,
                'data': {
                    'Type': 'herbarium',
                    'TypeLabel': '腊叶标本',
                    'ID': item.get('SpecimenID'),
                    'Name': item.get('ChineseName'),
                    'Submitter': item.get('EntryUser'),
                    'SubmitTime': item.get('CollectionDate'),
                    'SpecimenImage': item.get('ImagePath'),
                    'OcrImage': item.get('OcrImagePath'),
                    'Details': f"""
                        拉丁名：{item.get('LatinName', '无')}<br>
                        科属：{item.get('Family', '无')}<br>
                        采集人：{item.get('Collectors', '无')}<br>
                        采集地点：{item.get('Location', '无')}<br>
                        海拔：{item.get('Altitude', '无')}米<br>
                        生境：{item.get('Habitat', '无')}<br>
                        用途：{item.get('Usage_Text', '无')}
                    """
                }
            }
            return jsonify(data)
    elif type == 'material':
        item = get_material_detail(id)
        if item:
            data = {
                'success': True,
                'data': {
                    'Type': 'material',
                    'TypeLabel': '药材标本',
                    'ID': item.get('MaterialID'),
                    'Name': item.get('MedicineName'),
                    'Submitter': item.get('EntryUser'),
                    'SubmitTime': item.get('AuditTime'),
                    'SpecimenImage': item.get('ImagePath'),
                    'OcrImage': item.get('OcrImagePath'),
                    'Details': f"""
                        来源植物：{item.get('PlantName', '无')}<br>
                        拉丁名：{item.get('LatinName', '无')}<br>
                        科属：{item.get('Family', '无')}<br>
                        分类：{item.get('Category', '无')}<br>
                        功效：{item.get('Efficacy', '无')}<br>
                        来源：{item.get('Source', '无')}
                    """
                }
            }
            return jsonify(data)
    elif type == 'resin':
        item = get_resin_detail(id)
        if item:
            data = {
                'success': True,
                'data': {
                    'Type': 'resin',
                    'TypeLabel': '滴胶标本',
                    'ID': item.get('ResinID'),
                    'Name': item.get('ResinName'),
                    'Submitter': item.get('EntryUser'),
                    'SubmitTime': item.get('AuditTime'),
                    'SpecimenImage': item.get('ImagePath'),
                    'OcrImage': item.get('OcrImagePath'),
                    'Details': f"""
                        来源植物：{item.get('PlantName', '无')}<br>
                        拉丁名：{item.get('LatinName', '无')}<br>
                        科属：{item.get('Family', '无')}<br>
                        分类：{item.get('Category', '无')}<br>
                        功效：{item.get('Efficacy', '无')}<br>
                        来源：{item.get('Source', '无')}
                    """
                }
            }
            return jsonify(data)
    
    return jsonify({'success': False, 'message': '未找到数据'})


# ==================== 高级搜索 ====================
@specimen_bp.route('/search/advanced')
def advanced_search_page():
    from .models import get_search_filters, get_hot_search_terms
    
    filters = get_search_filters()
    hot_terms = get_hot_search_terms(10)
    
    return render_template('advanced_search.html', 
                          filters=filters,
                          hot_terms=hot_terms)


@specimen_bp.route('/api/search')
def api_search():
    from .models import advanced_search_specimens
    
    params = {
        'keyword': request.args.get('q', ''),
        'type': request.args.get('type', 'all'),
        'family': request.args.get('family', 'all'),
        'location': request.args.get('location', 'all'),
        'category': request.args.get('category', 'all'),
        'altitude_min': request.args.get('altitude_min', type=int),
        'altitude_max': request.args.get('altitude_max', type=int),
        'year_from': request.args.get('year_from', type=int),
        'year_to': request.args.get('year_to', type=int),
        'status': request.args.get('status', 'all'),
        'sort_by': request.args.get('sort_by', 'date'),
        'sort_order': request.args.get('sort_order', 'desc')
    }
    
    results = advanced_search_specimens(params)
    
    return jsonify({
        'success': True,
        'total': len(results),
        'results': results
    })


@specimen_bp.route('/search/history')
@login_required
def search_history():
    from .models import get_search_history
    
    history = get_search_history(current_user.id, 20)
    return jsonify({'success': True, 'history': history})


@specimen_bp.route('/search/hot')
def hot_search():
    from .models import get_hot_search_terms
    
    hot_terms = get_hot_search_terms(10)
    return jsonify({'success': True, 'hot_terms': hot_terms})


# ==================== 个人中心 ====================
@specimen_bp.route('/dashboard')
@login_required
def dashboard():
    my_items = get_user_submissions(current_user.id)
    return render_template('dashboard.html', items=my_items)


@specimen_bp.route('/profile')
@login_required
def profile():
    from .models import get_user_profile
    profile = get_user_profile(current_user.id)
    return render_template('profile.html', profile=profile)


@specimen_bp.route('/profile/edit', methods=['GET', 'POST'])
@login_required
def edit_profile():
    from .models import get_user_profile, update_user_profile
    
    if request.method == 'GET':
        profile = get_user_profile(current_user.id)
        return render_template('edit_profile.html', profile=profile)
    
    data = {
        'Bio': request.form.get('bio'),
        'Gender': request.form.get('gender'),
        'Phone': request.form.get('phone'),
        'Email': request.form.get('email'),
        'Theme': request.form.get('theme', 'auto')
    }
    
    if update_user_profile(current_user.id, data):
        flash('个人资料更新成功！', 'success')
    else:
        flash('更新失败，请重试', 'error')
    
    return redirect(url_for('specimen.profile'))


@specimen_bp.route('/profile/avatar', methods=['POST'])
@login_required
def upload_avatar():
    from .models import update_user_avatar
    from .utils import allowed_file
    from .config import Config
    import uuid
    import os
    
    if 'avatar' not in request.files:
        flash('请选择图片文件', 'error')
        return redirect(url_for('specimen.profile'))
    
    file = request.files['avatar']
    if file.filename == '':
        flash('请选择图片文件', 'error')
        return redirect(url_for('specimen.profile'))
    
    if file and allowed_file(file.filename, Config.ALLOWED_EXTENSIONS):
        ext = file.filename.rsplit('.', 1)[1].lower()
        filename = f"avatar_{current_user.id}_{uuid.uuid4().hex}.{ext}"
        
        avatar_dir = os.path.join('static', 'avatars')
        os.makedirs(avatar_dir, exist_ok=True)
        
        file_path = os.path.join(avatar_dir, filename)
        file.save(file_path)
        
        avatar_url = f"/static/avatars/{filename}"
        if update_user_avatar(current_user.id, avatar_url):
            flash('头像上传成功！', 'success')
        else:
            flash('头像保存失败', 'error')
    else:
        flash('不支持的文件格式，请上传 JPG、PNG 或 GIF', 'error')
    
    return redirect(url_for('specimen.profile'))


# ==================== 删除功能 ====================
@specimen_bp.route('/delete/<type>/<id>', methods=['POST'])
@login_required
def delete_item(type, id):
    if type == 'herbarium':
        item = get_herbarium_detail(id)
    elif type == 'material':
        item = get_material_detail(id)
    elif type == 'resin':
        item = get_resin_detail(id)
    else:
        item = None
    
    if not item:
        flash('未找到该记录', 'error')
        return redirect(url_for('specimen.dashboard'))

    is_admin_or_teacher = current_user.role in ['Teacher', 'Admin']
    is_my_data = str(item.get('EntryUserID')) == str(current_user.id)
    is_not_approved = item.get('AuditStatus') != 'Approved'

    if is_admin_or_teacher or (is_my_data and is_not_approved):
        if delete_specimen(type, id):
            flash('删除成功', 'success')
        else:
            flash('删除失败，请重试', 'error')
    else:
        flash('权限不足：您不能删除此记录（已通过审核的数据无法删除）', 'error')

    return redirect(request.referrer or url_for('specimen.dashboard'))


# ==================== 编辑功能 ====================
@specimen_bp.route('/edit/<type>/<id>', methods=['GET', 'POST'])
@login_required
def edit_item(type, id):
    if type == 'herbarium':
        item = get_herbarium_detail(id)
    elif type == 'material':
        item = get_material_detail(id)
    elif type == 'resin':
        item = get_resin_detail(id)
    else:
        item = None

    if not item:
        if request.method == 'GET':
            return "数据不存在", 404
        flash('未找到该记录', 'error')
        return redirect(url_for('specimen.dashboard'))

    # 权限校验：教师/管理员可编辑任意标本；学生只能编辑自己的待审核数据
    is_admin_or_teacher = current_user.role in ('Teacher', 'Admin')
    is_my_data = str(item.get('EntryUserID')) == str(current_user.id)
    is_not_approved = item.get('AuditStatus') != 'Approved'
    if not (is_admin_or_teacher or (is_my_data and is_not_approved)):
        flash('权限不足：您不能编辑此记录（已通过审核的数据仅教师/管理员可修改）', 'error')
        return redirect(request.referrer or url_for('specimen.dashboard'))

    if request.method == 'GET':
        conn = get_db_connection()
        plants = []
        if conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute("SELECT PlantID, ChineseName, LatinName FROM plant_species ORDER BY ChineseName")
            plants = cursor.fetchall()
            cursor.close(); conn.close()
        specimen_videos = get_specimen_videos(type, id, include_pending=True)
        return render_template('edit.html', type=type, item=item, plants=plants, specimen_videos=specimen_videos)

    image_path = None
    file_key = 'specimen_image' if type == 'herbarium' else ('resin_image' if type == 'resin' else 'material_image')
    if file_key in request.files:
        file = request.files[file_key]
        if file and allowed_file(file.filename, Config.ALLOWED_EXTENSIONS):
            filename = f"update_{uuid.uuid4().hex}.jpg"
            file.save(os.path.join(Config.UPLOAD_FOLDER, filename))
            image_path = f"uploads/{filename}"

    latin_name = request.form.get('latin_name', '').strip()
    latin_name_authority = request.form.get('latin_name_authority', '').strip()
    chinese_name = request.form.get('chinese_name', '').strip()
    family = request.form.get('family', '').strip()
    genus = request.form.get('genus', '').strip()
    plant_id = request.form.get('plant_id', '').strip()
    if plant_id:
        conn = get_db_connection()
        if conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE plant_species SET ChineseName=%s, LatinName=%s, LatinNameAuthority=%s, Family=%s, Genus=%s WHERE PlantID=%s", (chinese_name, latin_name, latin_name_authority, family, genus, plant_id))
            if type == 'herbarium': cursor.execute("UPDATE herbarium_specimen SET PlantID=%s WHERE SpecimenID=%s", (plant_id, id))
            elif type == 'resin': cursor.execute("UPDATE resin_specimen SET PlantID=%s WHERE ResinID=%s", (plant_id, id))
            else: cursor.execute("UPDATE material_specimen SET PlantID=%s WHERE MaterialID=%s", (plant_id, id))
            conn.commit()
            cursor.close(); conn.close()

    if type == 'herbarium':
        data = {
            'collector_id': request.form.get('collector_id', '').strip(),
            'collectors': request.form.get('collectors', '').strip(),
            'date': request.form.get('date'),
            'location': request.form.get('location'),
            'altitude': request.form.get('altitude') or 0,
            'habitat': request.form.get('habitat'),
            'identifier': request.form.get('identifier'),
            'identify_date': request.form.get('identify_date') or None,
            'medicinal_name': request.form.get('medicinal_name'),
            'medicinal_part': request.form.get('medicinal_part'),
            'count': request.form.get('count'),
            'usage': request.form.get('usage'),
            'image_path': image_path,
            'physical_location': request.form.get('physical_location', '暂无'),
            'video_url': request.form.get('video_url', '').strip() or None,
        }
        update_herbarium(id, data)
    elif type == 'resin':
        data = {
            'collector_id': request.form.get('collector_id', '').strip(),
            'resin_name': request.form.get('resin_name'),
            'category': request.form.get('category'),
            'efficacy': request.form.get('efficacy'),
            'source': request.form.get('source'),
            'medicinal_name': request.form.get('medicinal_name', '').strip(),
            'medicinal_part': request.form.get('medicinal_part', '').strip(),
            'count': request.form.get('count') or 1,
            'usage': request.form.get('usage', '').strip(),
            'habitat': request.form.get('habitat', '').strip(),
            'altitude': request.form.get('altitude', '').strip(),
            'identifier': request.form.get('identifier', '').strip(),
            'identify_date': request.form.get('identify_date', '').strip() or None,
            'image_path': image_path,
            'physical_location': request.form.get('physical_location', '暂无'),
            'video_url': request.form.get('video_url', '').strip() or None,
        }
        update_resin(id, data)
    else:
        data = {
            'collector_id': request.form.get('collector_id', '').strip(),
            'medicine_name': request.form.get('medicine_name'),
            'medicinal_name': request.form.get('medicinal_name', '').strip(),
            'medicinal_part': request.form.get('medicinal_part', '').strip(),
            'count': request.form.get('count') or 1,
            'category': request.form.get('category'),
            'efficacy': request.form.get('efficacy'),
            'source': request.form.get('source'),
            'usage': request.form.get('usage'),
            'image_path': image_path,
            'physical_location': request.form.get('physical_location', '暂无'),
            'video_url': request.form.get('video_url', '').strip() or None,
        }
        update_material(id, data)

    flash('修改成功！数据已更新并重置为待审核状态。', 'success')
    return redirect(url_for('specimen.detail', type=type, id=id))


# ==================== 审核页面 ====================
@specimen_bp.route('/audit')
@login_required
def audit_page():
    if current_user.role not in ['Teacher', 'Admin']:
        flash('权限不足：只有教师可以访问审核页面。', 'error')
        return redirect(url_for('specimen.index'))

    from .models import get_pending_items, get_pending_videos, get_pending_products
    pending_list = get_pending_items()
    pending_videos = get_pending_videos()
    pending_photos, pending_specimen_videos = get_pending_specimen_media()
    pending_banners = get_pending_banners()
    pending_redarmy_media = get_pending_redarmy_media()
    pending_redarmy_plant_photos = get_pending_redarmy_plant_photos()
    pending_products = get_pending_products()
    return render_template('audit.html', items=pending_list, pending_videos=pending_videos,
                          pending_photos=pending_photos, pending_specimen_videos=pending_specimen_videos,
                          pending_banners=pending_banners, pending_redarmy_media=pending_redarmy_media,
                          pending_redarmy_plant_photos=pending_redarmy_plant_photos,
                          pending_products=pending_products)


@specimen_bp.route('/audit/<action>/<type>/<id>', methods=['POST'])
@login_required
def audit_action(action, type, id):
    if current_user.role not in ['Teacher', 'Admin']:
        return jsonify({"status": "error", "msg": "权限不足"})
    
    status = 'Approved' if action == 'approve' else 'Rejected'
    status_text = '通过' if action == 'approve' else '驳回'

    from .models import update_audit_status
    from datetime import datetime
    if update_audit_status(type, id, status, current_user.id):
        current_app.logger.info(f"[AUDIT] {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | {current_user.RealName}({current_user.id}) | {status_text} | {type}/{id}")
        flash(f'操作成功：已{status_text}该条目。', 'success')
    else:
        flash('操作失败，请重试。', 'error')

    return redirect(url_for('specimen.audit_page'))


# ==================== 长征红色文化 ====================
def _get_redarmy_plants():
    """返回红军长征代表植物硬编码字典"""
    return {
        # 巧渡金沙江
        '磨盘草/牛角瓜': {'name':'皎平渡·磨盘草/牛角瓜','place':'皎平渡','event':'巧渡金沙江','icon':'🚢','effect':'磨盘草清热利湿，牛角瓜祛痰定喘','subtitle':'河谷双药并蒂生','dish':'🐟 金沙江江鱼鲜','desc':'1935年5月3日，红军在皎平渡巧渡金沙江，摆脱数十万追兵。金沙江河谷的石斛，见证了这一战略转移的关键时刻——以柔克刚，绝处逢生。','detail':'皎平渡位于云南禄劝，金沙江河谷地带，气候干热。1935年5月红军在此巧渡金沙江。磨盘草(Abutilon indicum)和牛角瓜(Calotropis gigantea)是金沙江河谷的代表性药用植物，见证了这一战略转移的关键时刻。'},
        '金沙江石斛': {'name':'皎平渡·金沙江石斛','place':'皎平渡','event':'巧渡金沙江','icon':'🚢','effect':'滋阴清热，益胃生津','subtitle':'河谷双药并蒂生','dish':'🐟 金沙江江鱼鲜','desc':'1935年5月3日，红军在皎平渡巧渡金沙江，摆脱数十万追兵。金沙江河谷的石斛，见证了这一战略转移的关键时刻——以柔克刚，绝处逢生。','detail':'皎平渡位于云南禄劝，金沙江河谷地带，气候干热。1935年5月红军在此巧渡金沙江。'},
        # 会理会议
        '一把伞南星': {'name':'会理·一把伞南星','place':'会理','event':'会理会议','icon':'🏛️','effect':'燥湿化痰，祛风定惊，散结消肿','subtitle':'会理会议旧址 · 林间奇药撑天伞','dish':'🍖 石榴·黑山羊汤锅','desc':'1935年5月12日，红军在会理召开政治局扩大会议。会理石榴鲜红如革命火种，石榴皮涩肠止泻之效恰似红军在困境中克艰奋进的韧性。','detail':'一把伞南星(Arisaema erubescens)为天南星科植物，产于凉山州会理地区。1935年5月红军在会理召开政治局扩大会议，这种形如伞盖的植物恰似为红军将士遮风挡雨。'},
        '石榴皮': {'name':'会理·石榴皮','place':'会理','event':'会理会议','icon':'🏛️','effect':'涩肠止泻，止血驱虫','subtitle':'会理石榴映丹心','dish':'🍖 石榴·黑山羊汤锅','desc':'1935年5月12日，红军在会理召开政治局扩大会议。会理石榴鲜红如革命火种，石榴皮涩肠止泻之效恰似红军在困境中克艰奋进的韧性。','detail':'会理石榴为四川省会理县特产，中国国家地理标志产品。红军在会理期间曾以石榴充饥解渴。'},
        # 彝海结盟
        '两头毛': {'name':'彝海结盟·两头毛','place':'彝海','event':'彝海结盟','icon':'🤝','effect':'活血止痛，清热利湿','subtitle':'两角弯弯系军民','dish':'🥘 坨坨肉·苦荞粑粑','desc':'1935年5月22日，刘伯承与彝族首领小叶丹歃血结盟。两头毛双角果荚恰似结盟时相握的两双手——一株植物，见证民族团结的千古佳话。','detail':'两头毛(Incarvillea arguta)为紫葳科角蒿属植物，产于凉山州冕宁县彝海。1935年5月刘伯承与彝族首领小叶丹在此歃血结盟，植物的双角果恰似结盟的两双手紧紧相握。'},
        '两头毛': {'name':'彝海结盟·两头毛','place':'彝海','event':'彝海结盟','icon':'🤝','effect':'活血止痛，清热利湿','subtitle':'两角弯弯系军民','dish':'🥘 坨坨肉·苦荞粑粑','desc':'1935年5月22日，刘伯承与彝族首领小叶丹歃血结盟。两头毛双角果荚恰似结盟时相握的两双手——一株植物，见证民族团结的千古佳话。','detail':'两头毛(Incarvillea arguta)为紫葳科角蒿属植物，产于凉山州冕宁县彝海。'},
        # 强渡大渡河
        '展毛翠雀花': {'name':'强渡大渡河·展毛翠雀花','place':'安顺场','event':'强渡大渡河','icon':'⚔️','effect':'祛风除湿，止痛','subtitle':'大渡桥横铁索寒 · 翠雀展翅护征途','dish':'🍢 大渡河鱼·石棉烧烤','desc':'1935年5月25日，红军在安顺场强渡大渡河。翠雀花如蓝色火焰般在河岸绽放。','detail':'展毛翠雀花(Delphinium kamaonense var. glabrescens)为毛茛科翠雀属植物，产于雅安石棉县大渡河畔。1935年5月红军在此强渡大渡河，翠雀花如蓝色火焰般在河岸绽放。'},
        '大渡河黄精': {'name':'大渡河·黄精','place':'安顺场','event':'强渡大渡河','icon':'⚔️','effect':'补气养阴，健脾润肺','subtitle':'黄精补气续征途','dish':'🍢 大渡河鱼·石棉烧烤','desc':'1935年5月25日，红军在安顺场强渡大渡河。黄精补气养阴之效，正如红军将士急需的能量补充——强渡之后，继续踏上漫漫征途。','detail':'黄精为百合科植物，产于大渡河流域。红军强渡大渡河后急需补充体力，黄精作为益气养阴之良药，帮助将士恢复体力。'},
        # 飞夺泸定桥
        '蓝雪花': {'name':'飞夺泸定桥·蓝雪花','place':'泸定桥','event':'飞夺泸定桥','icon':'🌉','effect':'清热解毒，活血通经','subtitle':'六月蓝雪映赤心','dish':'🍬 红樱桃·核桃糖','desc':'1935年5月29日，22名勇士飞夺泸定桥。每年6月泸定桥畔蓝雪花如约盛放，湛蓝花瓣恰似红军不畏生死、踏索夺桥的坚定信念。','detail':'蓝雪花(Ceratostigma plumbaginoides)为白花丹科蓝雪花属植物。1935年5月29日红军飞夺泸定桥，而每年6月泸定桥畔蓝雪花盛开，蓝色的花瓣恰似当年红军不畏生死的坚定信念。'},
        # 翻越雪山
        '水母雪兔子': {'name':'翻越夹金山·水母雪兔子','place':'夹金山','event':'翻越雪山','icon':'🏔️','effect':'活血通经，清热凉血','subtitle':'雪域绒花见证坚韧','dish':'🥛 藏香猪腊肉·牦牛酸奶','desc':'1935年6月，红军翻越海拔4114米的夹金山。水母雪兔子在极端高寒中傲然绽放，正如红军不屈不挠的生命力。','detail':'水母雪兔子(Saussurea medusa)为菊科风毛菊属植物，生长在海拔4000米以上的流石滩。1935年6月红军翻越夹金山，这种在极端环境中顽强生存的植物，正是红军坚韧不拔精神的写照。'},
        '红毛五加': {'name':'夹金山·红毛五加','place':'夹金山','event':'翻越雪山','icon':'🏔️','effect':'祛风除湿，强筋壮骨','subtitle':'雪域绒花见证坚韧','dish':'🥛 藏香猪腊肉·牦牛酸奶','desc':'1935年6月，红军翻越海拔4114米的夹金山。红毛五加强筋壮骨之效正是雪山行军最需要的支撑——雪域绒花，见证超人的意志。','detail':'红毛五加为五加科植物，分布于海拔2000-4000米的高山地区。红军翻越夹金山时，红毛五加的祛风除湿之效帮助将士克服严寒瘴气。'},
        # 两军会师
        '宝兴百合': {'name':'懋功会师·宝兴百合','place':'懋功（小金）','event':'两军会师','icon':'🤝','effect':'养阴润肺，清心安神','subtitle':'百合花开映初心','dish':'🍎 松茸·苹果干','desc':'1935年6月，中央红军与红四方面军在懋功会师。洁白纯净的百合花正如革命队伍的纯洁初心。','detail':'宝兴百合(Lilium duchartrei)为百合科百合属植物。1935年6月中央红军与红四方面军在懋功（今小金县）会师，洁白纯净的百合花正如革命队伍的纯洁初心。'},
        '小金贝母': {'name':'懋功·小金贝母','place':'懋功（小金）','event':'两军会师','icon':'🤝','effect':'清热润肺，化痰止咳','subtitle':'贝母润肺庆会师','dish':'🍎 松茸·苹果干','desc':'1935年6月，中央红军与红四方面军在懋功会师。小金贝母润肺化痰，如胜利的喜悦沁人心脾——两支铁流汇聚成不可战胜的力量。','detail':'小金贝母为百合科植物，产于阿坝州小金县。红军懋功会师后，贝母润肺化痰之效帮助将士们缓解长途行军的呼吸道不适。'},
        # 两河口会议
        '刺续断': {'name':'两河口·刺续断','place':'两河口','event':'两河口会议','icon':'📋','effect':'续筋接骨，活血止痛','subtitle':'两河口会议定方向 · 续断之药连筋骨','dish':'🍄 高山野生菌汤锅','desc':'1935年6月26日，两河口会议确定北上方针。刺续断"续断"之药寓意着革命力量的接续传承。','detail':'刺续断(Morina nepalensis)为川续断科刺续断属植物。1935年6月红军在两河口召开政治局会议确定了北上方针，这种"续断"之药寓意着革命力量的接续传承。'},
        '甘松': {'name':'两河口·甘松','place':'两河口','event':'两河口会议','icon':'📋','effect':'理气止痛，开郁醒脾，祛风除湿','subtitle':'理气开郁定方向','dish':'🍄 高山野生菌汤锅','desc':'1935年6月26日，两河口会议确定北上方针。甘松理气开郁之功，正如会议拨开迷雾、为革命指明正确的方向。','detail':'甘松(Nardostachys jatamansi)为败酱科甘松属植物，甘孜藏区道地药材，是产业价值极大的濒危药用植物。如今科研团队在此开展保护与种植研究，用科技力量助力乡村振兴，让红色土地上的本草继续守护人民健康。'},
        # 土司官寨
        '多雄蕊商陆': {'name':'卓克基·多雄蕊商陆','place':'卓克基','event':'土司官寨','icon':'🏰','effect':'逐水消肿，通利二便','subtitle':'消肿通利解征疲','dish':'☕ 青稞酒·酥油茶','desc':'1935年7月，红军经过马尔康卓克基土司官寨。多雄蕊商陆逐水消肿，为长途跋涉的红军将士解除征途疲惫。','detail':'多雄蕊商陆(Phytolacca polyandra)为商陆科商陆属植物。1935年7月红军经过马尔康卓克基土司官寨，长途行军导致士兵水肿，当地藏民以此药相赠。'},
        '藏黄连': {'name':'卓克基·藏黄连','place':'卓克基','event':'土司官寨','icon':'🏰','effect':'清热燥湿，泻火解毒','subtitle':'清热燥湿解征疲','dish':'☕ 青稞酒·酥油茶','desc':'1935年7月，红军经过马尔康卓克基土司官寨。藏黄连清热燥湿，为长途跋涉的红军将士解除征途疲惫。','detail':'藏黄连为毛茛科植物，产于川西高原。红军经过卓克基时，藏民以藏黄连等藏药相助。'},
        # 毛儿盖会议
        '驴蹄草': {'name':'毛儿盖·驴蹄草','place':'毛儿盖','event':'毛儿盖会议','icon':'⛺','effect':'清热解毒，活血调经','subtitle':'高原湿地金花黄','dish':'🍖 藏羊肉手抓·糌粑','desc':'1935年8月20日，红军在毛儿盖会议重申北上方针。金黄色的驴蹄草在高原湿地中熠熠生辉。','detail':'驴蹄草(Caltha palustris)为毛茛科驴蹄草属植物，生长于高原湿地。1935年8月红军在松潘毛儿盖召开毛儿盖会议，金黄色的花朵在高原湿地中熠熠生辉。'},
        '毛儿盖大黄': {'name':'毛儿盖·大黄','place':'毛儿盖','event':'毛儿盖会议','icon':'⛺','effect':'泻下攻积，清热泻火','subtitle':'泻火通便渡难关','dish':'🍖 藏羊肉手抓·糌粑','desc':'1935年8月20日，红军在毛儿盖会议重申北上方针。大黄泻火通便之效，助将士克服高原行军的身体难关。','detail':'大黄为蓼科植物，产于川西高原。红军毛儿盖会议期间，大黄帮助将士缓解高原行军常见的便秘问题。'},
        # 过松潘草地
        '金露梅': {'name':'松潘草地·金露梅','place':'松潘草地','event':'过松潘草地','icon':'🌿','effect':'清暑热，益脑清心，健胃消食','subtitle':'生命之花香清心','dish':'🥓 牦牛肉干·青稞饼','desc':'1935年8月，红军穿越松潘草地。金露梅的清香曾帮助红军将士缓解高原不适、保持清醒头脑，是真正的"生命之花"。','detail':'金露梅(Potentilla fruticosa)为蔷薇科委陵菜属植物。1935年8月红军穿越松潘草地，金露梅的清香曾帮助红军将士缓解高原不适、保持清醒头脑，是真正的"生命之花"。'},
        '松潘羌活': {'name':'松潘·羌活','place':'松潘草地','event':'过松潘草地','icon':'🌿','effect':'解表散寒，祛风胜湿','subtitle':'羌活祛风胜湿','dish':'🥓 牦牛肉干·青稞饼','desc':'1935年8月，红军穿越松潘草地。羌活祛风胜湿，为草地行军中的将士抵御风寒湿邪——一株本草，守护无数生命。','detail':'羌活为伞形科植物，产于松潘草地。红军穿越草地时，羌活帮助将士抵御高原风寒湿邪。'},
        # 巴西会议
        '柳兰': {'name':'巴西·柳兰','place':'巴西','event':'巴西会议','icon':'🚩','effect':'活血祛瘀，止痛','subtitle':'柳兰花开迎新程','dish':'🥩 巴西高原牦牛肉','desc':'1935年9月，巴西会议成为长征转折点。柳兰在高原上如火如荼地绽放，象征着革命事业的新生。','detail':'柳兰(Chamerion angustifolium)为柳叶菜科柳兰属植物。1935年9月红军在若尔盖巴西召开紧急会议，柳兰在高原上如火如荼地绽放，象征着革命事业的新生。'},
        '巴西草原黄芪': {'name':'巴西草原·黄芪','place':'巴西','event':'巴西会议','icon':'🚩','effect':'补气固表，利尿消肿','subtitle':'补气固表迎新程','dish':'🥩 巴西高原牦牛肉','desc':'1935年9月，巴西会议成为长征转折点。黄芪补气固表，如同革命事业注入新的力量——走出草地，迎来新生。','detail':'黄芪为豆科植物，产于若尔盖草原。巴西会议后红军走出草地，黄芪补气固表之效为将士提供最后的力量补充。'},
        # 穿越沼泽
        '康定蕨麻': {'name':'红原·康定蕨麻','place':'红原','event':'穿越沼泽','icon':'🏇','effect':'补气血，健脾胃，生津止渴','subtitle':'蕨麻补气续征程','dish':'🧈 高原酸奶·手撕牦牛肉','desc':'1935年8月，红军穿越红原日干乔沼泽。康定蕨麻以块根入药，这种能补气血、健脾胃的藏药，帮助疲惫的将士们恢复了体力。','detail':'康定蕨麻(Potentilla anserina)为蔷薇科委陵菜属植物，以块根入药。红军走过阿坝红原大草原，这种能补气血、健脾胃的藏药，帮助疲惫的将士们恢复了体力。'},
        '红原雪莲': {'name':'红原·雪莲','place':'红原','event':'穿越沼泽','icon':'🏇','effect':'温肾壮阳，调经止血','subtitle':'雪莲绽放沼泽地','dish':'🧈 高原酸奶·手撕牦牛肉','desc':'1935年8月，红军穿越红原日干乔沼泽。红原雪莲在极端高寒中傲然绽放，正如红军不屈不挠的生命力——沼泽尽头，便是曙光。','detail':'雪莲为菊科植物，生长于海拔4000米以上的高山流石滩。红军穿越红原沼泽时，雪莲的生命力正是红军精神的写照。'},
        # 甘孜会师
        '甘孜杜鹃': {'name':'甘孜·杜鹃','place':'甘孜','event':'甘孜会师','icon':'🏁','effect':'止咳平喘，祛风除湿','subtitle':'杜鹃花开映会师','dish':'🍵 青稞糌粑·酥油茶','desc':'1936年7月，红二、四方面军在甘孜胜利会师。甘孜杜鹃如火如荼绽放，象征革命力量的汇聚——长征精神，代代相传。','detail':'甘孜杜鹃为杜鹃花科植物，产于甘孜藏区。1936年7月红二、四方面军在甘孜会师，杜鹃花象征着革命力量汇聚的壮丽景象。'},
    }


def _get_redarmy_extra():
    """长征本草扩展资料：学名 / 生长环境（key 为展示名 display name）"""
    return {
        '皎平渡·磨盘草/牛角瓜': {'sci': 'Abutilon indicum · Calotropis gigantea', 'env': '金沙江河谷，干热气候，海拔约820m'},
        '皎平渡·金沙江石斛': {'sci': 'Dendrobium nobile', 'env': '金沙江河谷石壁、树干附生，海拔约820m'},
        '会理·一把伞南星': {'sci': 'Arisaema erubescens', 'env': '凉山会理林下阴湿处'},
        '会理·石榴皮': {'sci': 'Punica granatum', 'env': '会理河谷低山，光热充足，海拔约1800m'},
        '彝海结盟·两头毛': {'sci': 'Incarvillea arguta', 'env': '凉山冕宁彝海高山灌丛、石质坡地，海拔约2300m'},
        '彝海结盟·两头毛': {'sci': 'Incarvillea arguta', 'env': '凉山冕宁彝海高山灌丛、石质坡地，海拔约2300m'},
        '强渡大渡河·展毛翠雀花': {'sci': 'Delphinium kamaonense var. glabrescens', 'env': '雅安石棉大渡河畔高山草甸'},
        '大渡河·黄精': {'sci': 'Polygonatum sibiricum', 'env': '大渡河流域林下、山坡阴湿处'},
        '飞夺泸定桥·蓝雪花': {'sci': 'Ceratostigma plumbaginoides', 'env': '泸定桥畔河谷灌丛、石缝，海拔约1320m'},
        '翻越夹金山·水母雪兔子': {'sci': 'Saussurea medusa', 'env': '海拔4000m以上高山流石滩，极端高寒'},
        '夹金山·红毛五加': {'sci': 'Acanthopanax giraldii', 'env': '海拔2000-4000m高山针阔混交林'},
        '懋功会师·宝兴百合': {'sci': 'Lilium duchartrei', 'env': '高山草甸、林缘，光照充足'},
        '懋功·小金贝母': {'sci': 'Fritillaria unibracteata', 'env': '阿坝小金海拔3000m以上高山草地'},
        '两河口·刺续断': {'sci': 'Morina nepalensis', 'env': '两河口高山草甸、灌丛'},
        '两河口·甘松': {'sci': 'Nardostachys jatamansi', 'env': '甘孜藏区海拔3200m以上高山草甸，濒危道地药材'},
        '卓克基·多雄蕊商陆': {'sci': 'Phytolacca polyandra', 'env': '马尔康卓克基林缘、村旁湿润地'},
        '卓克基·藏黄连': {'sci': 'Coptis teeta', 'env': '川西高原林下阴湿处，海拔约2700m'},
        '毛儿盖·驴蹄草': {'sci': 'Caltha palustris', 'env': '高原湿地、溪流边，喜阴湿'},
        '毛儿盖·大黄': {'sci': 'Rheum officinale', 'env': '川西高原山坡草地，海拔约3280m'},
        '松潘草地·金露梅': {'sci': 'Potentilla fruticosa', 'env': '松潘草地灌丛、草甸，海拔约2850m'},
        '松潘·羌活': {'sci': 'Notopterygium incisum', 'env': '松潘草地高山灌丛、草甸'},
        '巴西·柳兰': {'sci': 'Chamerion angustifolium', 'env': '若尔盖巴西高原草甸，海拔约3500m'},
        '巴西草原·黄芪': {'sci': 'Astragalus membranaceus', 'env': '若尔盖草原，光照充足，海拔约3500m'},
        '红原·康定蕨麻': {'sci': 'Potentilla anserina', 'env': '红原大草原湿地、草甸'},
        '红原·雪莲': {'sci': 'Saussurea involucrata', 'env': '海拔4000m以上高山流石滩，极端高寒'},
        '甘孜·杜鹃': {'sci': 'Rhododendron', 'env': '甘孜藏区高山灌丛，海拔约3400m'},
    }


def _redarmy_note_parts(note):
    """解析红军本草编辑信息。

    兼容旧版 3 段 note：功效 | 特色菜 | 地点。
    新版为 7 段：功效 | 特色菜 | 地点 | 长征事件 | 卡片副标题 | 生长环境 | 植物键。
    不改数据库结构，用现有 note 字段承载新增的可编辑字段。
    """
    parts = [x.strip() for x in (note or '').split('|')]
    keys = ('effect', 'dish', 'place', 'event', 'subtitle', 'env', 'plant_key', 'icon_emoji', 'sci')
    return {k: (parts[i] if i < len(parts) else '') for i, k in enumerate(keys)}


def _redarmy_story_for_plant(cursor, plant_key, display_name=None):
    """按稳定 plant_key / 展示名找到对应的可编辑红军本草记录。"""
    candidates = []
    if plant_key:
        candidates.append(f'%{plant_key}%')
    if display_name and display_name != plant_key:
        candidates.append(f'%{display_name}%')
    if not candidates:
        return None
    if len(candidates) == 1:
        cursor.execute(
            "SELECT * FROM redarmy_stories WHERE title LIKE %s ORDER BY id DESC LIMIT 1",
            (candidates[0],))
    else:
        cursor.execute(
            "SELECT * FROM redarmy_stories WHERE (title LIKE %s OR title LIKE %s) ORDER BY id DESC LIMIT 1",
            (candidates[0], candidates[1]))
    return cursor.fetchone()


def _get_redarmy_home_cards():
    """首页红军本草卡片数据。

    首页不再维护另一套 hard-code 文案；与 /redarmy/plant/ 使用相同的基础植物字典，
    再读取 redarmy_stories 中后台编辑后的覆盖值。这样详情页修改后首页立即同步。
    """
    plants = _get_redarmy_plants()
    # 保持首页原有的 14 个卡片及路线顺序，不改变信息架构。
    ordered_keys = [
        '金沙江石斛', '石榴皮', '两头毛', '大渡河黄精', '蓝雪花',
        '红毛五加', '小金贝母', '甘松', '藏黄连', '毛儿盖大黄',
        '松潘羌活', '巴西草原黄芪', '红原雪莲', '甘孜杜鹃'
    ]
    cards = []
    conn = None
    try:
        from .database import get_db_connection
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True) if conn else None
        for key in ordered_keys:
            base = plants.get(key)
            if not base:
                # 兼容旧字典中两头毛/两头毛等别名
                base = plants.get('两头毛') if key == '两头毛' else None
            if not base:
                continue
            card = dict(base)
            card['_plant_key'] = key
            card['_base_name'] = card.get('name', key)
            card['plant'] = card.get('name', key)
            extra = _get_redarmy_extra().get(card.get('name', ''), {})
            card['env'] = extra.get('env', '')
            if cursor:
                story = _redarmy_story_for_plant(cursor, key, card.get('name'))
                if story:
                    parts = _redarmy_note_parts(story.get('note'))
                    card['db_id'] = story.get('id')
                    if story.get('title'):
                        card['plant'] = story['title']
                    if story.get('content'):
                        card['desc'] = story['content']
                    for field in ('effect', 'dish', 'place', 'event', 'subtitle', 'env', 'sci'):
                        if parts.get(field):
                            card[field] = parts[field]
                    card['icon'] = parts.get('icon_emoji') or card.get('icon', '🌿')
                    # 兼容旧数据：icon_class 不影响首页 emoji；新表单会把 emoji 写进 note 前的独立字段不可用，
                    # 因此这里优先保留基础 emoji，避免破坏现有视觉。
            cards.append(card)
        if cursor:
            cursor.close()
    except Exception as e:
        current_app.logger.warning(f'[WARN] 红军本草首页/详情数据同步失败: {e}')
        # 数据库不可用时仍显示原有基础卡片，保证首页不空白。
        cards = []
        for key in ordered_keys:
            base = plants.get(key) or (plants.get('两头毛') if key == '两头毛' else None)
            if base:
                card = dict(base)
                card['_plant_key'] = key
                card['_base_name'] = card.get('name', key)
                card['plant'] = card.get('name', key)
                card['env'] = _get_redarmy_extra().get(card.get('name', ''), {}).get('env', '')
                cards.append(card)
    finally:
        if conn:
            conn.close()
    return cards


@specimen_bp.route('/redarmy/plant/')
def redarmy_plant_detail():
    """红军长征代表植物详情页"""
    name = request.args.get('name', '')
    plants = _get_redarmy_plants()
    # 别名映射
    aliases = {
        '金沙江石斛': '磨盘草/牛角瓜',  # index 中的名字映射到 dict key
        '两头毛': '两头毛',
    }
    lookup = name
    if name in aliases:
        lookup = aliases[name]
    plant = plants.get(lookup) or plants.get(name)
    if not plant:
        # 尝试通过 display name 匹配（如 URL ?name=两河口·甘松）
        # 容错字形变体：库内统一按「毛儿盖」匹配，兼容同音不同写法。
        name_candidates = {name, name.replace('尔', '儿')}
        for p in plants.values():
            if p['name'] in name_candidates:
                plant = p
                lookup = p['name']
                break
    if not plant:
        # 首页卡片允许后台修改展示名称；如果用户从首页点击新名称，先从数据库反查稳定 plant_key。
        try:
            from .database import get_db_connection
            tconn = get_db_connection()
            if tconn:
                tcur = tconn.cursor(dictionary=True)
                # 与上方一致：按「毛儿盖」归一后容错匹配。
                c2 = name.replace('尔', '儿')
                tcur.execute("SELECT note, title FROM redarmy_stories WHERE title=%s OR title=%s OR title LIKE %s OR title LIKE %s ORDER BY id DESC LIMIT 1",
                             (name, c2, f'%{name}%', f'%{c2}%'))
                tstory = tcur.fetchone()
                tcur.close(); tconn.close()
                if tstory:
                    tkey = _redarmy_note_parts(tstory.get('note')).get('plant_key', '')
                    plant = plants.get(tkey) or plants.get(tkey.replace('兩', '两'))
                    if plant:
                        lookup = plant['name']
        except Exception as e:
            current_app.logger.warning(f'[WARN] 反查红军本草编辑名称失败: {e}')
    if not plant:
        return '植物信息未找到', 404

    # 合并学名 / 生长环境扩展资料（3.0 本草故事详情）
    extra = _get_redarmy_extra().get(plant.get('name', ''), {})
    plant['sci'] = extra.get('sci', '')
    plant['env'] = extra.get('env', '')

    # 查询数据库中的红军本草编辑记录。首页与详情页共用这一覆盖层。
    story = None
    specimens = []
    try:
        from .database import get_db_connection
        sconn = get_db_connection()
        if sconn:
            scur = sconn.cursor(dictionary=True)
            story = _redarmy_story_for_plant(scur, lookup, plant.get('name'))
            if story:
                plant['db_id'] = story['id']
                plant['story_video_url'] = story.get('video_url', '')
                if story.get('title'):
                    plant['name'] = story['title']
                if story.get('content'):
                    plant['detail'] = story['content']
                if story.get('note'):
                    plant['note_raw'] = story['note']
                    parts = _redarmy_note_parts(story['note'])
                    for field in ('effect', 'dish', 'place', 'event', 'subtitle', 'env'):
                        if parts.get(field):
                            plant[field] = parts[field]
                    if parts.get('icon_emoji'):
                        plant['icon'] = parts['icon_emoji']
                    if parts.get('sci'):
                        plant['sci'] = parts['sci']
                # 以稳定 plant_key 保留原始路线映射，允许管理员修改展示名称。
                plant['plant_key'] = _redarmy_note_parts(story.get('note')).get('plant_key') or lookup

            # 查植物照片
            plant_photos = []
            if story:
                scur.execute("SELECT id, image_path, status FROM redarmy_plant_photos WHERE story_id=%s AND status=1 ORDER BY id DESC", (story['id'],))
                plant_photos = scur.fetchall()

            # 合并资源卡片图片（/admin/redarmy/resources 上传，按植物名匹配），与植物照片一起展示
            try:
                scur.execute("SELECT Name, ImagePath FROM redarmy_resource WHERE IsActive=1")
                display = plant.get('name') or ''
                seen_paths = {p['image_path'] for p in plant_photos}
                # 已有植物照片的内容指纹：资源卡图若与照片为同一张图（内容相同）则不再重复展示
                existing_hashes = {h for h in (_image_md5(p['image_path']) for p in plant_photos) if h}

                # 名称匹配时忽略「·」间隔点：资源名「巴西草原黄芪」应能匹配显示名「巴西草原·黄芪」
                def _norm_res_name(s):
                    return (s or '').replace('·', '').replace('•', '').replace('·', '').strip()
                _disp_norm = _norm_res_name(display)

                for res in scur.fetchall():
                    rname = (res.get('Name') or '').strip()
                    img = (res.get('ImagePath') or '').strip()
                    if not rname or not img or img in seen_paths:
                        continue
                    _rname_norm = _norm_res_name(rname)
                    if rname == display or rname in display or display in rname \
                            or (_rname_norm and (_rname_norm == _disp_norm
                                                 or _rname_norm in _disp_norm
                                                 or _disp_norm in _rname_norm)):
                        # 与已有植物照片内容相同的资源卡图（同一张图存两份）跳过，避免详情页同图重复
                        if _image_md5(img) in existing_hashes:
                            continue
                        plant_photos.append({'id': None, 'image_path': img, 'status': 1})
                        seen_paths.add(img)
            except Exception as e:
                current_app.logger.error(f"[redarmy] 查询资源图片失败: {e}")

            scur.close()
            sconn.close()
    except Exception as e:
        current_app.logger.error(f"查询红色故事/标本失败: {e}")
        plant_photos = []

    # 查询红军本草详情页的标本照片/视频（本页上传，含审核）
    try:
        plant_media = get_redarmy_media(lookup)
        if not plant_media:
            plant_media = get_redarmy_media(plant.get('name', ''))
    except Exception as e:
        current_app.logger.error(f"查询红军本草媒体失败: {e}")
        plant_media = []

    # 需求4：标本库中有标本照片则直接获取（按名称匹配已通过标本）
    try:
        specimen_photos = get_redarmy_specimen_photos(lookup, plant.get('name', ''))
    except Exception as e:
        current_app.logger.error(f"查询标本库照片失败: {e}")
        specimen_photos = []

    return render_template('redarmy_plant.html', plant=plant, story=story, specimens=specimens,
                           plant_photos=plant_photos, plant_media=plant_media, specimen_photos=specimen_photos)


_REDARMY_CAT_TEXT = {'medicinal': '药用植物', 'food': '食养资源', 'story': '红色故事'}

_FENGWU_CAT_TEXT = {'food': '地方美食', 'special': '山野特产', 'culture': '非遗文创'}

# 沿线风物 · 文化传承（地域文化资源卡，数据驱动，可增改）
_FENGWU_ITEMS = [
    {
        'key': 'jiao_ping_du', 'name': '金沙江江鱼鲜', 'place': '皎平渡', 'cat': 'food',
        'memory': '巧渡金沙江', 'img': '/static/uploads/herb_5aa9e14abb8a489e98eaf5ae817f6341.png', 'product_id': 14,
        'craft': '金沙江野生江鱼，江水活水炖煮，佐河谷花椒与山葱提鲜',
        'intro': '皎平渡位于云南禄劝与四川会理交界，金沙江河谷地带。1935年5月红军在此巧渡金沙江，江鱼是船工与红军同食的河谷风物。',
        'env': '金沙江河谷干热少雨，昼夜温差大，江水湍急，孕育肉质紧实的野生江鱼。',
        'story': '1935年5月3日至9日，中央红军在皎平渡依靠7条木船、36名船工昼夜抢渡，一举摆脱数十万追兵。江鱼炖汤，是渡江间隙军民相依最朴素的记忆。',
        'craft_detail': '当地渔家捕鱼后以江水洗净，整鱼入锅，佐山椒、野葱清炖，汤白味鲜；亦取鱼尾盐腌晾干，随军可携。',
        'culture': '一江之渡，是战略转折；一碗江鱼，是军民同心。金沙江江鱼鲜承载着"渡"与"存"的生存智慧与红色记忆。',
    },
    {
        'key': 'huili', 'name': '石榴·黑山羊汤锅', 'place': '会理', 'cat': 'food',
        'memory': '会理会议', 'img': '/static/uploads/herb_cdde295980aa408b9debd45fe1d07f04.jpg', 'product_id': 15,
        'craft': '会理黑山羊慢炖数小时，汤色清亮；石榴籽入酱碟，酸香解腻',
        'intro': '会理古称会川，川滇锁钥之地。1935年5月12日红军在此召开会理会议。会理石榴与黑山羊汤锅，是这片土地最地道的烟火。',
        'env': '会理日照充足、昼夜温差大，金沙江干热河谷气候成就了石榴的甜蜜与黑山羊的紧实。',
        'story': '会理会议进一步确立了北上方针，红军在会理短暂休整。当地群众以黑山羊、石榴招待红军，一锅羊肉暖了转战千里的将士。',
        'craft_detail': '黑山羊现宰现炖，配当归、山药清补；石榴籽打汁入蘸水，酸香甜辣俱全，是最具会理性格的吃法。',
        'culture': '石榴象征红火，羊肉象征温暖。会理人的待客之道里，藏着长征路上的军民鱼水情。',
    },
    {
        'key': 'yihai', 'name': '彝家坨坨肉', 'place': '彝海 · 冕宁', 'cat': 'culture',
        'memory': '彝海结盟', 'img': '/static/uploads/herb_1d26d78916fd4a3db74b84be4bae625a.png', 'product_id': 16,
        'craft': '彝族传统"坨坨肉"：大块带骨猪肉清水煮透，蘸木姜子盐碟',
        'intro': '彝海位于冕宁，1935年5月22日刘伯承与彝族首领小叶丹在此歃血结盟。彝家坨坨肉与苦荞粑粑，是结盟宴上的主角。',
        'env': '彝海为高原湖泊，四周群山环抱，苦荞在贫瘠高地顽强生长，成就彝人的主食记忆。',
        'story': '彝海结盟使红军顺利通过彝区，"彝海三杯酒"传为千古佳话。坨坨肉、苦荞粑粑见证了两个民族一诺千金的情谊。',
        'craft_detail': '坨坨肉沿袭彝族传统烹制：大块五花肉清水煮至七分熟，配花椒、木姜子盐碟蘸食；苦荞磨面揉团蒸烙，微苦回甘。',
        'culture': '坨坨肉是彝族待客的最高礼遇，苦荞粑粑是高寒山地的生存馈赠。一餐之间，是民族相融、信念相托的红色记忆。',
    },
    {
        'key': 'anshunchang', 'name': '大渡河鱼·河滩烧烤', 'place': '安顺场', 'cat': 'food',
        'memory': '强渡大渡河', 'img': '/static/uploads/herb_c2a5d15156284407818e7af0027fb420.jpg', 'product_id': 17,
        'craft': '大渡河野生河鱼现捞现烤，河滩卵石为炉，炭火逼出油脂',
        'intro': '安顺场在四川石棉，大渡河畔。1935年5月25日红军十七勇士强渡大渡河，大渡河鱼与河滩烧烤是渡口人家的日常。',
        'env': '大渡河水流湍急、山高谷深，河谷气候温润，鱼类肥美。',
        'story': '强渡大渡河是长征中惊心动魄的一战。勇士登岸处，河鲜与河滩烧烤是当地百姓犒劳红军的方式，也是渡口生息的延续。',
        'craft_detail': '河鱼以盐腌制，置于烧热的河滩卵石上炙烤，油脂滴落吱吱作响；配以石棉特有的板烧技法，最大限度保留原味。',
        'culture': '一条大渡河，隔开生死也见证勇毅。河滩烧烤的烟火气里，是渡口人家对红军勇士最朴素的敬意。',
    },
    {
        'key': 'ludingqiao', 'name': '红樱桃·核桃糖', 'place': '泸定桥', 'cat': 'special',
        'memory': '飞夺泸定桥', 'img': '/static/uploads/herb_8b5c9ce69a174068b2b291a52d9ce911.jpg', 'product_id': 18,
        'craft': '泸定红樱桃鲜食或熬酱；核桃文火炒香，麦芽糖裹制琥珀核桃糖',
        'intro': '泸定桥横跨大渡河，1935年5月29日红军飞夺泸定桥。泸定红樱桃、核桃糖是峡谷两岸的山野馈赠。',
        'env': '泸定河谷日照充足，樱桃皮薄汁甜；山核桃生于坡地，壳薄仁满。',
        'story': '飞夺泸定桥的壮举让"大渡桥横铁索寒"传颂至今。桥头人家以樱桃、核桃待客，甜了每一个南来北往的行人。',
        'craft_detail': '樱桃当日采摘即食，熬煮成酱保留酸甜；核桃仁炒香后入糖浆翻裹，冷后成糖，脆甜不粘牙，是走亲访友的佳礼。',
        'culture': '铁索之寒与樱桃之甜，构成了泸定独特的气质——在最险的桥头，也最懂得珍惜生活的甜。',
    },
    {
        'key': 'jiajinshan', 'name': '藏香猪腊肉·牦牛酸奶', 'place': '夹金山', 'cat': 'special',
        'memory': '翻越雪山', 'img': '/static/uploads/herb_51faf651d931481e8030149ea494fd46.jpg', 'product_id': 19,
        'craft': '藏香猪散养于高原，腊肉经柏枝熏制；牦牛奶自然发酵成浓稠酸奶',
        'intro': '夹金山海拔4000余米，是红军翻越的第一座大雪山。藏香猪、牦牛酸奶是高原牧场的珍馐。',
        'env': '高寒缺氧、雪线之上，藏香猪与牦牛在极端环境中生长，肉质紧实、营养丰富。',
        'story': '翻越夹金山，"翻过夹金，会师小金"。红军以糌粑、牦牛酸奶补充体力，藏乡人家的腊肉香飘雪山脚下。',
        'craft_detail': '藏香猪以高原野草饲喂，取腿肉盐腌、柏枝熏制，切片透亮；牦牛奶自然凝结，佐以青稞粉食用。',
        'culture': '极寒之地的富饶，来自人与自然的相互成全。夹金山的腊肉与酸奶，是雪线之上最温暖的能量。',
    },
    {
        'key': 'maogong', 'name': '松茸·苹果干', 'place': '懋功（小金）', 'cat': 'special',
        'memory': '两军会师', 'img': '/static/uploads/herb_613a7bf7724b47b7a5b324852f5e5473.jpg', 'product_id': 20,
        'craft': '小金松茸清晨采挖、炭火烤食；高原苹果切片自然风干',
        'intro': '懋功（今小金）地处高原，1935年6月红一、四方面军在此会师。松茸与苹果干是雪域小城的山野至味。',
        'env': '海拔2300余米，日照强烈、昼夜温差大，孕育清香肥厚的松茸与糖心苹果。',
        'story': '懋功会师使两支主力汇聚、士气大振。会师当日，百姓以松茸、苹果相庆，雪山脚下锣鼓喧天。',
        'craft_detail': '松茸以炭火轻烤、蘸盐食用最见本味；苹果切片悬挂风干，低温慢干保留脆甜，泡水即食皆宜。',
        'culture': '会师是长征的转折点，松茸与苹果则是这座小城最慷慨的迎宾礼——高寒之地也有丰饶的喜悦。',
    },
    {
        'key': 'lianghekou', 'name': '野生菌汤锅', 'place': '两河口', 'cat': 'food',
        'memory': '两河口会议', 'img': '/static/uploads/herb_ce461fd855c545a2bc52d89b5f93d346.png', 'product_id': 21,
        'craft': '高原野生菌（青杠菌、松乳菇等）清水炖汤，不添荤腥，汤鲜味醇',
        'intro': '两河口地处小金河谷，1935年6月26日中央在此召开两河口会议，确定北上方针。野生菌汤锅是高原人最朴素的盛宴。',
        'env': '高原林下湿润清凉，孕育数十种可食野生菌，天然纯净。',
        'story': '两河口会议为红军指明了北上建立川陕甘根据地的方向。菌汤鲜香，是山野对风尘仆仆的行军者最温柔的犒劳。',
        'craft_detail': '清晨采菌，去杂洗净，冷水入锅慢火清炖，仅以盐调味；菌香四溢、汤色金黄，是最地道的"山珍一锅鲜"。',
        'culture': '一锅菌汤，百种山珍。两河口的汤锅里，煮的是高原的慷慨与红军的方向。',
    },
    {
        'key': 'zhuokeji', 'name': '青稞酒·酥油茶', 'place': '卓克基', 'cat': 'culture',
        'memory': '土司官寨', 'img': '/static/uploads/herb_699c1fae97e04732a6b3326c93a839c6.jpg', 'product_id': 22,
        'craft': '青稞发酵蒸馏成酒；砖茶熬煮兑酥油打制，咸香暖胃',
        'intro': '卓克基土司官寨是嘉绒藏族建筑瑰宝，1935年7月红军在此休整。青稞酒与酥油茶是藏家待客的千年礼俗。',
        'env': '嘉绒藏区河谷高原，青稞耐寒生长，牦牛奶乳香醇厚。',
        'story': '毛泽东在官寨居住期间，对藏式建筑赞不绝口；藏族群众以青稞酒、酥油茶款待红军，一碗茶里是民族交融的暖意。',
        'craft_detail': '青稞蒸熟发酵、蒸馏取酒，微甜醇和；酥油茶取砖茶久熬，兑入酥油与盐，以茶筒"打"出乳白浓浆。',
        'culture': '青稞酒与酥油茶是嘉绒藏族饮食文化的活态非遗。土司官寨的茶香酒香里，是藏族同胞对红军的深情。',
    },
    {
        'key': 'maoergai', 'name': '藏羊手抓·糌粑', 'place': '毛儿盖', 'cat': 'food',
        'memory': '毛儿盖会议', 'img': '/static/uploads/herb_a02ec737679e45a18d7b8b211ec11ac8.jpg', 'product_id': 23,
        'craft': '藏羊清炖手抓；青稞炒熟磨粉，拌酥油茶捏团成糌粑',
        'intro': '毛儿盖在松潘草地边缘，1935年8月20日红军在此召开毛儿盖会议。藏羊手抓与糌粑是草地前的最后一顿"正餐"。',
        'env': '高原牧场水草丰美，藏羊逐草而牧、肉质鲜美；青稞耐寒，是高原主食。',
        'story': '毛儿盖会议决定穿越草地北上。出征前，群众以藏羊肉、糌粑为红军饯行——这一餐，撑起了最艰苦的草地行军。',
        'craft_detail': '藏羊肉清水加盐炖煮，配椒盐手抓食用；糌粑以炒青稞磨粉，兑酥油茶在碗中捏合成团，携行方便、耐饥。',
        'culture': '一碗糌粑一壶茶，是高原人的生存哲学。毛儿盖的一餐一饭，化作红军走出草地的力量。',
    },
    {
        'key': 'songpan', 'name': '牦牛肉干·青稞饼', 'place': '松潘', 'cat': 'special',
        'memory': '过草地', 'img': '/static/uploads/herb_b754dd553c134f4492a8d52c89db9d93.jpg', 'product_id': 24,
        'craft': '牦牛后腿肉切条，花椒盐卤后风干；青稞饼烙制，耐储易携',
        'intro': '松潘为"川西门户"，1935年8月红军由松潘草地进入沼泽地带。牦牛肉干与青稞饼，是走出草地的"行军粮"。',
        'env': '松潘高地辽阔，牦牛群逐草而居；青稞、小麦在高原成熟，磨粉制饼。',
        'story': '过草地是长征中最艰难的历程。牦牛肉干、青稞饼是红军随身携带的口粮，也凝结着高原百姓的无私支持。',
        'craft_detail': '牦牛肉切条，花椒、盐腌制，阴凉通风处风干，耐嚼咸香；青稞饼以青稞面烙制，外脆内韧、久放不坏。',
        'culture': '一块肉干、一张青稞饼，就是"干粮即生命"的写照。松潘的风物里，藏着红军走出死亡草地的坚韧。',
    },
    {
        'key': 'baxi', 'name': '高原牦牛肉', 'place': '巴西', 'cat': 'special',
        'memory': '巴西会议', 'img': '/static/uploads/redarmy/herb_62fcc4b2e3864e51872f3e66cfd83bc2.jpg', 'product_id': 25,
        'craft': '高原牦牛散养，肉色鲜红、肌理细密，适宜生涮或酱卤',
        'intro': '巴西位于若尔盖高地，1935年9月红军召开巴西会议，纠正错误、坚持北上。高原牦牛肉是这片草原的馈赠。',
        'env': '若尔盖高原海拔约3500米，牦牛耐寒粗放、逐水草而牧，肉味纯粹。',
        'story': '巴西会议使红军坚持了北上抗日的正确路线。草原牧民以牦牛肉相赠，成为红军翻山越岭的能量来源。',
        'craft_detail': '牦牛肉取背柳、腿肉，或切片涮煮，或配香料酱卤；肉质紧实、低脂高蛋白，是高原之巅的顶级食材。',
        'culture': '巴西草原的牦牛，是高原民族几千年的伙伴。一片牛肉背后，是草原的辽阔与红军的坚持。',
    },
]


def _default_redarmy_resources():
    """内置默认卡片（数据库表未初始化时回退，保证页面始终有内容）"""
    return [
        {'name': '金沙江石斛', 'sci': 'Dendrobium nobile', 'place': '皎平渡', 'cat': 'medicinal', 'cat_text': '药用植物', 'event': '巧渡金沙江', 'img': '/static/uploads/herb_5aa9e14abb8a489e98eaf5ae817f6341.png', 'link': '皎平渡·金沙江石斛', 'desc': '金沙江河谷的"仙草"，滋阴清热、益胃生津，见证红军巧渡金沙江的战略转折。'},
        {'name': '蓝雪花', 'sci': 'Ceratostigma plumbaginoides', 'place': '泸定桥', 'cat': 'medicinal', 'cat_text': '药用植物', 'event': '飞夺泸定桥', 'img': '/static/uploads/herb_8b5c9ce69a174068b2b291a52d9ce911.jpg', 'link': '飞夺泸定桥·蓝雪花', 'desc': '6月蓝雪如约盛放，清热解毒、活血通经，湛蓝花瓣恰似红军踏索夺桥的坚定信念。'},
        {'name': '红毛五加', 'sci': 'Acanthopanax giraldii', 'place': '夹金山 · 4114m', 'cat': 'medicinal', 'cat_text': '药用植物', 'event': '翻越雪山', 'img': '/static/uploads/herb_51faf651d931481e8030149ea494fd46.jpg', 'link': '夹金山·红毛五加', 'desc': '祛风除湿、强筋壮骨，正是雪山行军最需要的支撑——雪域绒花见证超人的意志。'},
        {'name': '藏黄连', 'sci': 'Coptis teeta', 'place': '卓克基', 'cat': 'medicinal', 'cat_text': '药用植物', 'event': '土司官寨', 'img': '/static/uploads/herb_699c1fae97e04732a6b3326c93a839c6.jpg', 'link': '卓克基·藏黄连', 'desc': '清热燥湿、泻火解毒，红军过土司官寨时，当地藏民以藏黄连等藏药相助。'},
        {'name': '毛儿盖大黄', 'sci': 'Rheum officinale', 'place': '毛儿盖', 'cat': 'medicinal', 'cat_text': '药用植物', 'event': '毛儿盖会议', 'img': '/static/uploads/herb_a02ec737679e45a18d7b8b211ec11ac8.jpg', 'link': '毛儿盖·大黄', 'desc': '泻下攻积、清热泻火，助红军将士克服高原行军的身体难关。'},
        {'name': '松潘羌活', 'sci': 'Notopterygium incisum', 'place': '松潘草地', 'cat': 'medicinal', 'cat_text': '药用植物', 'event': '过松潘草地', 'img': '/static/uploads/herb_b754dd553c134f4492a8d52c89db9d93.jpg', 'link': '松潘·羌活', 'desc': '解表散寒、祛风胜湿，为草地行军中的将士抵御风寒湿邪——一株本草守护生命。'},
        {'name': '巴西草原黄芪', 'sci': 'Astragalus membranaceus', 'place': '巴西', 'cat': 'medicinal', 'cat_text': '药用植物', 'event': '巴西会议', 'img': '/static/uploads/redarmy/herb_62fcc4b2e3864e51872f3e66cfd83bc2.jpg', 'link': '巴西草原·黄芪', 'desc': '补气固表、利尿消肿，如同革命事业注入新的力量——走出草地，迎来新生。'},
        {'name': '石榴皮', 'sci': 'Punica granatum', 'place': '会理', 'cat': 'food', 'cat_text': '食养资源', 'event': '会理会议', 'img': '/static/uploads/herb_cdde295980aa408b9debd45fe1d07f04.jpg', 'link': '会理·石榴皮', 'desc': '会理石榴鲜红如革命火种，涩肠止泻、止血驱虫，红军曾以石榴充饥解渴。'},
        {'name': '大渡河黄精', 'sci': 'Polygonatum sibiricum', 'place': '安顺场', 'cat': 'food', 'cat_text': '食养资源', 'event': '强渡大渡河', 'img': '/static/uploads/herb_c2a5d15156284407818e7af0027fb420.jpg', 'link': '大渡河·黄精', 'desc': '补气养阴、健脾润肺，正是强渡大渡河后红军将士急需的能量补充。'},
        {'name': '小金贝母', 'sci': 'Fritillaria unibracteata', 'place': '懋功（小金）', 'cat': 'food', 'cat_text': '食养资源', 'event': '两军会师', 'img': '/static/uploads/herb_613a7bf7724b47b7a5b324852f5e5473.jpg', 'link': '懋功·小金贝母', 'desc': '清热润肺、化痰止咳，如胜利的喜悦沁人心脾——两支铁流汇聚成不可战胜的力量。'},
        {'name': '甘孜杜鹃', 'sci': 'Rhododendron', 'place': '甘孜', 'cat': 'food', 'cat_text': '食养资源', 'event': '甘孜会师', 'img': '/static/uploads/herb_b98ebcf910384e6cb3c58d6cd5c6e079.jpg', 'link': '甘孜·杜鹃', 'desc': '止咳平喘、祛风除湿，杜鹃如火绽放象征革命力量汇聚——长征精神代代相传。'},
        {'name': '两头毛', 'sci': 'Incarvillea arguta', 'place': '彝海 · 冕宁', 'cat': 'story', 'cat_text': '红色故事', 'event': '彝海结盟', 'img': '/static/uploads/herb_1d26d78916fd4a3db74b84be4bae625a.png', 'link': '彝海结盟·两头毛', 'desc': '双角果荚恰似结盟时相握的两双手——一株植物见证民族团结的千古佳话。'},
        {'name': '甘松', 'sci': 'Nardostachys jatamansi', 'place': '两河口', 'cat': 'story', 'cat_text': '红色故事', 'event': '两河口会议', 'img': '/static/uploads/herb_ce461fd855c545a2bc52d89b5f93d346.png', 'link': '两河口·甘松', 'desc': '理气止痛、开郁醒脾，正如会议拨开迷雾、为革命指明正确的方向。'},
        {'name': '红原雪莲', 'sci': 'Saussurea involucrata', 'place': '红原', 'cat': 'story', 'cat_text': '红色故事', 'event': '穿越沼泽', 'img': '/static/uploads/herb_1b222ea331134f84a225dfa4ae0e6d9a.jpg', 'link': '红原·雪莲', 'desc': '温肾壮阳、调经止血，在极端高寒中傲然绽放——沼泽尽头，便是曙光。'},
    ]


def _static_url(path):
    """把上传的相对路径规范化为带 /static/ 前缀的绝对路径（http 外链 / 绝对路径原样返回）。"""
    if not path:
        return ''
    path = path.strip()
    if path.startswith('http') or path.startswith('/'):
        return path
    return '/static/' + path.lstrip('/')


def _card_image(path):
    """小卡片只显示后台上传的图片；建表时种子化的默认标本图(/static/uploads/herb_*)一律不显示。"""
    img = _static_url(path)
    if not img or img.startswith('/static/uploads/herb_'):
        return ''
    return img


def get_redarmy_resources():
    """查询红色本草资源卡片（启用态，按排序）。表缺失/查询失败返回 None，调用方回退默认"""
    from .database import get_db_connection
    conn = get_db_connection()
    if not conn:
        return None
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SELECT * FROM redarmy_resource WHERE IsActive=1 ORDER BY SortOrder ASC, ResourceID ASC")
        rows = cursor.fetchall()
        return [{
            'name': r['Name'], 'sci': r['SciName'] or '', 'place': r['Place'] or '',
            'cat': r['Category'], 'cat_text': _REDARMY_CAT_TEXT.get(r['Category'], '药用植物'),
            'event': r['Event'] or '', 'img': _card_image(r.get('ImagePath')),
            'link': r['LinkName'] or r['Name'], 'desc': r['Description'] or '',
        } for r in rows]
    except Exception as e:
        current_app.logger.info(f'[specimen] get_redarmy_resources error: {e}')
        return None
    finally:
        cursor.close()
        conn.close()


def _default_redarmy_nodes():
    """内置默认长征地点（数据库表未初始化时回退，与地图原硬编码一致）"""
    return [
        {'place': '皎平渡', 'lat': 26.3, 'lng': 102.2, 'dateEvent': '1935-05-03', 'story': '巧渡金沙江', 'icon': 'fa-ship', 'herbName': '金沙江石斛', 'herbEffect': '滋阴清热、益胃生津', 'plantImg': '/static/uploads/herb_5aa9e14abb8a489e98eaf5ae817f6341.png', 'elevation': 820},
        {'place': '会理', 'lat': 26.65, 'lng': 102.25, 'dateEvent': '1935-05-12', 'story': '会理会议', 'icon': 'fa-landmark', 'herbName': '石榴皮', 'herbEffect': '涩肠止泻、止血驱虫', 'plantImg': '/static/uploads/herb_cdde295980aa408b9debd45fe1d07f04.jpg', 'elevation': 1800},
        {'place': '彝海', 'lat': 28.8, 'lng': 102.2, 'dateEvent': '1935-05-22', 'story': '彝海结盟', 'icon': 'fa-handshake', 'herbName': '两头毛', 'herbEffect': '解酒醒神、清热解毒', 'plantImg': '/static/uploads/herb_1d26d78916fd4a3db74b84be4bae625a.png', 'elevation': 2300},
        {'place': '安顺场', 'lat': 29.4, 'lng': 102.3, 'dateEvent': '1935-05-25', 'story': '强渡大渡河', 'icon': 'fa-water', 'herbName': '大渡河黄精', 'herbEffect': '补气养阴、健脾润肺', 'plantImg': '/static/uploads/herb_c2a5d15156284407818e7af0027fb420.jpg', 'elevation': 900},
        {'place': '泸定桥', 'lat': 29.91, 'lng': 102.23, 'dateEvent': '1935-05-29', 'story': '飞夺泸定桥', 'icon': 'fa-bridge', 'herbName': '蓝雪花', 'herbEffect': '清热解毒、活血通经', 'plantImg': '/static/uploads/herb_8b5c9ce69a174068b2b291a52d9ce911.jpg', 'elevation': 1320},
        {'place': '夹金山', 'lat': 30.75, 'lng': 102.55, 'dateEvent': '1935-06-12', 'story': '翻越雪山', 'icon': 'fa-snowflake', 'herbName': '红毛五加', 'herbEffect': '祛风除湿、强筋壮骨', 'plantImg': '/static/uploads/herb_51faf651d931481e8030149ea494fd46.jpg', 'elevation': 4114},
        {'place': '懋功(小金)', 'lat': 30.99, 'lng': 102.27, 'dateEvent': '1935-06-12', 'story': '两军会师', 'icon': 'fa-handshake', 'herbName': '小金贝母', 'herbEffect': '清热润肺、化痰止咳', 'plantImg': '/static/uploads/herb_613a7bf7724b47b7a5b324852f5e5473.jpg', 'elevation': 2367},
        {'place': '两河口', 'lat': 31.1, 'lng': 102.5, 'dateEvent': '1935-06-26', 'story': '两河口会议', 'icon': 'fa-file-signature', 'herbName': '甘松', 'herbEffect': '理气止痛、开郁醒脾', 'plantImg': '/static/uploads/herb_ce461fd855c545a2bc52d89b5f93d346.png', 'elevation': 3100},
        {'place': '卓克基', 'lat': 31.65, 'lng': 102.48, 'dateEvent': '1935-07-01', 'story': '土司官寨', 'icon': 'fa-castle', 'herbName': '藏黄连', 'herbEffect': '清热燥湿、泻火解毒', 'plantImg': '/static/uploads/herb_699c1fae97e04732a6b3326c93a839c6.jpg', 'elevation': 2700},
        {'place': '毛儿盖', 'lat': 32.35, 'lng': 102.65, 'dateEvent': '1935-08-20', 'story': '毛儿盖会议', 'icon': 'fa-file-signature', 'herbName': '毛儿盖大黄', 'herbEffect': '泻下攻积、清热泻火', 'plantImg': '/static/uploads/herb_a02ec737679e45a18d7b8b211ec11ac8.jpg', 'elevation': 3280},
        {'place': '松潘', 'lat': 32.64, 'lng': 103.59, 'dateEvent': '1935-08-15', 'story': '过草地', 'icon': 'fa-leaf', 'herbName': '松潘羌活', 'herbEffect': '解表散寒、祛风胜湿', 'plantImg': '/static/uploads/herb_b754dd553c134f4492a8d52c89db9d93.jpg', 'elevation': 2850},
        {'place': '巴西', 'lat': 33.15, 'lng': 103.8, 'dateEvent': '1935-09-02', 'story': '巴西会议', 'icon': 'fa-flag', 'herbName': '巴西草原黄芪', 'herbEffect': '补气固表、利尿消肿', 'plantImg': '/static/uploads/redarmy/herb_62fcc4b2e3864e51872f3e66cfd83bc2.jpg', 'elevation': 3500},
        {'place': '红原', 'lat': 32.8, 'lng': 102.55, 'dateEvent': '1935-08-20', 'story': '穿越沼泽', 'icon': 'fa-hiking', 'herbName': '红原雪莲', 'herbEffect': '温肾壮阳、调经止血', 'plantImg': '/static/uploads/herb_1b222ea331134f84a225dfa4ae0e6d9a.jpg', 'elevation': 3500},
        {'place': '甘孜', 'lat': 31.62, 'lng': 99.99, 'dateEvent': '1936-07-01', 'story': '甘孜会师', 'icon': 'fa-trophy', 'herbName': '甘孜杜鹃', 'herbEffect': '止咳平喘、祛风除湿', 'plantImg': '/static/uploads/herb_b98ebcf910384e6cb3c58d6cd5c6e079.jpg', 'elevation': 3400},
    ]


def get_redarmy_nodes():
    """查询长征路线地点（启用态，按排序）。表缺失/查询失败返回 None，调用方回退默认"""
    from .database import get_db_connection
    conn = get_db_connection()
    if not conn:
        return None
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SELECT * FROM redarmy_node WHERE IsActive=1 ORDER BY SortOrder ASC, NodeID ASC")
        rows = cursor.fetchall()
        return [{
            'place': r['Place'], 'lat': float(r['Lat']), 'lng': float(r['Lng']),
            'dateEvent': r['DateEvent'] or '', 'story': r['Story'] or '',
            'icon': r['Icon'] or 'fa-map-marker-alt', 'herbName': r['HerbName'] or '',
            'herbEffect': r['HerbEffect'] or '', 'plantImg': r['PlantImg'] or '',
            'elevation': r['Elevation'] or 0,
        } for r in rows]
    except Exception as e:
        current_app.logger.info(f'[specimen] get_redarmy_nodes error: {e}')
        return None
    finally:
        cursor.close()
        conn.close()


def get_redarmy_fengwu():
    """查询沿线风物卡片（启用态，按排序）。表缺失/查询失败返回 None，调用方回退默认"""
    from .database import get_db_connection
    conn = get_db_connection()
    if not conn:
        return None
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SELECT * FROM redarmy_fengwu WHERE IsActive=1 ORDER BY SortOrder ASC, ItemID ASC")
        rows = cursor.fetchall()
        return [{
            'key': r['ItemKey'], 'name': r['Name'], 'place': r['Place'] or '',
            'cat': r['Category'], 'cat_text': _FENGWU_CAT_TEXT.get(r['Category'], '地方美食'),
            'memory': r['Memory'] or '', 'img': _card_image(r.get('ImagePath')),
            'craft': r['Craft'] or '',
            'intro': r['Intro'] or '', 'env': r['Env'] or '', 'story': r['Story'] or '',
            'craft_detail': r['CraftDetail'] or '', 'culture': r['Culture'] or '',
        } for r in rows]
    except Exception as e:
        current_app.logger.info(f'[specimen] get_redarmy_fengwu error: {e}')
        return None
    finally:
        cursor.close()
        conn.close()


@specimen_bp.route('/about/redarmy')
def redarmy():
    """红军长征栏目"""
    from .database import get_db_connection
    conn = get_db_connection()
    stories = []
    if conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("SELECT * FROM redarmy_stories WHERE is_active=1 ORDER BY sort_order ASC")
            stories = cursor.fetchall()
        finally:
            cursor.close()
            conn.close()
    resources = get_redarmy_resources()
    if resources is None:
        resources = _default_redarmy_resources()
    nodes = get_redarmy_nodes()
    if nodes is None:
        nodes = _default_redarmy_nodes()
    fengwu = get_redarmy_fengwu()
    if fengwu is None:
        fengwu = _FENGWU_ITEMS
    return render_template('redarmy.html', stories=stories, resources=resources, nodes=nodes, fengwu=fengwu)


@specimen_bp.route('/redarmy/fengwu/<key>')
def redarmy_fengwu(key):
    """沿线风物 · 地域文化详情页"""
    fengwu = get_redarmy_fengwu()
    if fengwu is None:
        fengwu = _FENGWU_ITEMS
    item = next((i for i in fengwu if i['key'] == key), None)
    if not item:
        abort(404)
    return render_template('redarmy_fengwu.html', item=item, cat_text=_FENGWU_CAT_TEXT.get(item['cat'], '地方美食'))


def _save_plant_photos(conn, story_id, user):
    """保存上传的植物照片"""
    if 'plant_photos' not in request.files:
        return
    files = request.files.getlist('plant_photos')
    status = 1 if user.role == 'Admin' else 0  # 仅管理员上传直接通过，教师/学生需审核
    import os as _os
    _os.makedirs('static/uploads/redarmy', exist_ok=True)
    cur = conn.cursor()
    for file in files:
        if file and file.filename:
            ext = file.filename.rsplit('.', 1)[-1].lower()
            if ext in Config.ALLOWED_EXTENSIONS:
                fname = f'redarmy_photo_{uuid.uuid4().hex[:8]}.{ext}'
                file.save(_os.path.join('static/uploads/redarmy', fname))
                cur.execute("INSERT INTO redarmy_plant_photos (story_id, image_path, status, entry_user_id) VALUES (%s,%s,%s,%s)",
                           (story_id, f'uploads/redarmy/{fname}', status, user.id))
    conn.commit()
    cur.close()


def get_plant_photos_for_story(story_id):
    from .database import get_db_connection
    pconn = get_db_connection()
    if not pconn:
        return []
    pcur = pconn.cursor(dictionary=True)
    pcur.execute("SELECT id, image_path, status FROM redarmy_plant_photos WHERE story_id=%s ORDER BY id DESC", (story_id,))
    photos = pcur.fetchall()
    pcur.close()
    pconn.close()
    return photos


@specimen_bp.route('/admin/redarmy/photo/<int:photo_id>/delete', methods=['POST'])
@login_required
@role_required('Teacher', 'Admin')
def admin_redarmy_photo_delete(photo_id):
    """删除红军本草植物照片（数据库记录 + 物理文件）"""
    from .database import get_db_connection
    back = request.form.get('next') or request.referrer or '/admin/redarmy/stories'
    if not back.startswith('/'):
        back = '/admin/redarmy/stories'
    conn = get_db_connection()
    if not conn:
        flash('数据库连接失败', 'error')
        return redirect(back)
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT image_path FROM redarmy_plant_photos WHERE id=%s", (photo_id,))
    photo = cur.fetchone()
    if not photo:
        cur.close(); conn.close()
        flash('照片不存在', 'error')
        return redirect(back)
    cur.execute("DELETE FROM redarmy_plant_photos WHERE id=%s", (photo_id,))
    conn.commit()
    cur.close()
    conn.close()
    if photo.get('image_path'):
        fp = os.path.join('static', photo['image_path'])
        try:
            if os.path.exists(fp):
                os.remove(fp)
        except Exception as e:
            current_app.logger.error(f'[redarmy] 删除照片文件失败: {e}')
    flash('照片已删除', 'success')
    return redirect(back)



@specimen_bp.route('/admin/redarmy/stories')
@login_required
@role_required('Teacher', 'Admin')
def admin_redarmy_stories():
    """长征医药故事管理列表"""
    from .database import get_db_connection
    conn = get_db_connection()
    stories = []
    if conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("SELECT * FROM redarmy_stories ORDER BY sort_order ASC")
            stories = cursor.fetchall()
        finally:
            cursor.close()
            conn.close()
    return render_template('admin_redarmy_stories.html', stories=stories)


@specimen_bp.route('/admin/redarmy/story/add', methods=['GET', 'POST'])
@login_required
@role_required('Teacher', 'Admin')
def admin_redarmy_story_add():
    if request.method == 'GET':
        return render_template('admin_redarmy_story_edit.html', story=None, page_type='story')
    from .database import get_db_connection
    title = request.form.get('title', '').strip()
    content = request.form.get('content', '').strip()
    # 故事表单直接提供 note；避免用不存在的 effect/specialty/location 拼成 " |  | " 空串
    note = request.form.get('note', '').strip()
    icon_class = request.form.get('icon_class', '').strip() or 'fa-leaf'
    icon_bg = request.form.get('icon_bg', '').strip() or 'red'
    try:
        sort_order = int(request.form.get('sort_order', 0) or 0)
    except (TypeError, ValueError):
        sort_order = 0
    video_url = ''
    if 'video_file' in request.files:
        file = request.files['video_file']
        if file and file.filename:
            os.makedirs('static/videos/redarmy', exist_ok=True)
            ext = file.filename.rsplit('.', 1)[-1].lower()
            filename = f'redarmy_{uuid.uuid4().hex[:8]}.{ext}'
            file.save(os.path.join('static/videos/redarmy', filename))
            video_url = f'videos/redarmy/{filename}'
    if not title or not content:
        flash('标题和内容不能为空', 'error')
        return redirect('/admin/redarmy/story/add')
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor()
        cursor.execute("""INSERT INTO redarmy_stories (title, content, note, video_url, icon_class, icon_bg, sort_order, is_active)
                          VALUES (%s, %s, %s, %s, %s, %s, %s, 1)""",
                      (title, content, note, video_url, icon_class, icon_bg, sort_order))
        story_id = cursor.lastrowid
        conn.commit()
        _save_plant_photos(conn, story_id, current_user)
        cursor.close()
        conn.close()
        flash('添加成功', 'success')
        import urllib.parse
        return redirect('/redarmy/plant/?name=' + urllib.parse.quote(title))
    else:
        flash('数据库连接失败', 'error')
    return redirect('/admin/redarmy/stories')


@specimen_bp.route('/admin/redarmy/story/<int:id>', methods=['GET', 'POST'])
@login_required
@role_required('Teacher', 'Admin')
def admin_redarmy_story_edit(id):
    from .database import get_db_connection
    conn = get_db_connection()
    if not conn:
        flash('数据库连接失败', 'error')
        return redirect('/admin/redarmy/stories')
    if request.method == 'GET':
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM redarmy_stories WHERE id=%s", (id,))
        story = cursor.fetchone()
        plant_photos = get_plant_photos_for_story(id) if story else []
        cursor.close()
        conn.close()
        if not story:
            flash('不存在', 'error')
            return redirect('/admin/redarmy/stories')
        return render_template('admin_redarmy_story_edit.html', story=story, page_type='story', plant_photos=plant_photos)
    title = request.form.get('title', '').strip()
    content = request.form.get('content', '').strip()
    # 故事表单直接提供 note；避免用不存在的 effect/specialty/location 拼成 " |  | " 空串
    note = request.form.get('note', '').strip()
    icon_class = request.form.get('icon_class', '').strip() or 'fa-leaf'
    icon_bg = request.form.get('icon_bg', '').strip() or 'red'
    try:
        sort_order = int(request.form.get('sort_order', 0) or 0)
    except (TypeError, ValueError):
        sort_order = 0
    is_active = 1 if request.form.get('is_active') else 0
    video_url = request.form.get('video_url', '').strip()
    if 'video_file' in request.files:
        file = request.files['video_file']
        if file and file.filename:
            os.makedirs('static/videos/redarmy', exist_ok=True)
            ext = file.filename.rsplit('.', 1)[-1].lower()
            filename = f'redarmy_{uuid.uuid4().hex[:8]}.{ext}'
            file.save(os.path.join('static/videos/redarmy', filename))
            video_url = f'videos/redarmy/{filename}'
    if not title or not content:
        flash('标题和内容不能为空', 'error')
        return redirect(f'/admin/redarmy/story/{id}')
    cursor = conn.cursor()
    cursor.execute("""UPDATE redarmy_stories
                      SET title=%s, content=%s, note=%s, video_url=%s, icon_class=%s, icon_bg=%s, sort_order=%s, is_active=%s
                      WHERE id=%s""",
                  (title, content, note, video_url, icon_class, icon_bg, sort_order, is_active, id))
    conn.commit()
    _save_plant_photos(conn, id, current_user)
    cursor.close()
    conn.close()
    flash('修改成功', 'success')
    return redirect('/admin/redarmy/stories')


@specimen_bp.route('/admin/redarmy/story/<int:id>/delete', methods=['POST'])
@login_required
@role_required('Teacher', 'Admin')
def admin_redarmy_story_delete(id):
    """删除长征医药故事"""
    from .database import get_db_connection
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM redarmy_stories WHERE id=%s", (id,))
        conn.commit()
        cursor.close()
        conn.close()
        flash('故事已删除', 'success')
    return redirect('/admin/redarmy/stories')


@specimen_bp.route('/admin/redarmy/resources')
@login_required
@role_required('Teacher', 'Admin')
def admin_redarmy_resources():
    """红色本草资源卡片管理列表"""
    from .database import get_db_connection
    conn = get_db_connection()
    resources = []
    if conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("SELECT * FROM redarmy_resource ORDER BY SortOrder ASC, ResourceID ASC")
            resources = cursor.fetchall()
        finally:
            cursor.close()
            conn.close()
    return render_template('admin_redarmy_resources.html', resources=resources)


@specimen_bp.route('/admin/redarmy/resource/add', methods=['GET', 'POST'])
@login_required
@role_required('Teacher', 'Admin')
def admin_redarmy_resource_add():
    if request.method == 'GET':
        return render_template('admin_redarmy_resource_edit.html', resource=None)
    from .database import get_db_connection
    name = request.form.get('name', '').strip()
    if not name:
        flash('资源名称不能为空', 'error')
        return redirect('/admin/redarmy/resource/add')
    sci = request.form.get('sci', '').strip()
    place = request.form.get('place', '').strip()
    category = request.form.get('category', 'medicinal')
    if category not in ('medicinal', 'food', 'story'):
        category = 'medicinal'
    event = request.form.get('event', '').strip()
    link = request.form.get('link', '').strip() or name
    desc = request.form.get('description', '').strip()
    sort_order = request.form.get('sort_order', 0, type=int)
    is_active = 1 if request.form.get('is_active') else 0
    image_path = request.form.get('image_path', '').strip()
    if 'image_file' in request.files:
        file = request.files['image_file']
        if file and file.filename and allowed_file(file.filename, Config.ALLOWED_EXTENSIONS):
            os.makedirs('static/uploads/redarmy', exist_ok=True)
            ext = file.filename.rsplit('.', 1)[-1].lower()
            fname = f'herb_{uuid.uuid4().hex}.{ext}'
            file.save(os.path.join('static/uploads/redarmy', fname))
            image_path = f'uploads/redarmy/{fname}'
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor()
        try:
            cursor.execute(
                "INSERT INTO redarmy_resource (Name, SciName, Place, Category, Event, ImagePath, LinkName, Description, SortOrder, IsActive) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (name, sci, place, category, event, image_path, link, desc, sort_order, is_active))
            conn.commit()
            flash('卡片添加成功', 'success')
        except Exception as e:
            current_app.logger.info(f'[admin] resource add error: {e}')
            flash(f'添加失败（名称可能已存在）：{e}', 'error')
        finally:
            cursor.close()
            conn.close()
    else:
        flash('数据库连接失败', 'error')
    return redirect('/admin/redarmy/resources')


@specimen_bp.route('/admin/redarmy/resource/<int:id>', methods=['GET', 'POST'])
@login_required
@role_required('Teacher', 'Admin')
def admin_redarmy_resource_edit(id):
    from .database import get_db_connection
    conn = get_db_connection()
    if not conn:
        flash('数据库连接失败', 'error')
        return redirect('/admin/redarmy/resources')
    if request.method == 'GET':
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM redarmy_resource WHERE ResourceID=%s", (id,))
        resource = cursor.fetchone()
        cursor.close()
        conn.close()
        if not resource:
            flash('记录不存在', 'error')
            return redirect('/admin/redarmy/resources')
        return render_template('admin_redarmy_resource_edit.html', resource=resource)
    name = request.form.get('name', '').strip()
    if not name:
        flash('资源名称不能为空', 'error')
        return redirect(f'/admin/redarmy/resource/{id}')
    sci = request.form.get('sci', '').strip()
    place = request.form.get('place', '').strip()
    category = request.form.get('category', 'medicinal')
    if category not in ('medicinal', 'food', 'story'):
        category = 'medicinal'
    event = request.form.get('event', '').strip()
    link = request.form.get('link', '').strip() or name
    desc = request.form.get('description', '').strip()
    sort_order = request.form.get('sort_order', 0, type=int)
    is_active = 1 if request.form.get('is_active') else 0
    image_path = request.form.get('image_path', '').strip()
    if 'image_file' in request.files:
        file = request.files['image_file']
        if file and file.filename and allowed_file(file.filename, Config.ALLOWED_EXTENSIONS):
            os.makedirs('static/uploads/redarmy', exist_ok=True)
            ext = file.filename.rsplit('.', 1)[-1].lower()
            fname = f'herb_{uuid.uuid4().hex}.{ext}'
            file.save(os.path.join('static/uploads/redarmy', fname))
            image_path = f'uploads/redarmy/{fname}'
    cursor = conn.cursor()
    try:
        cursor.execute(
            "UPDATE redarmy_resource SET Name=%s, SciName=%s, Place=%s, Category=%s, Event=%s, ImagePath=%s, LinkName=%s, Description=%s, SortOrder=%s, IsActive=%s WHERE ResourceID=%s",
            (name, sci, place, category, event, image_path, link, desc, sort_order, is_active, id))
        conn.commit()
        flash('卡片修改成功', 'success')
    except Exception as e:
        current_app.logger.info(f'[admin] resource edit error: {e}')
        flash(f'修改失败：{e}', 'error')
    finally:
        cursor.close()
        conn.close()
    return redirect('/admin/redarmy/resources')


@specimen_bp.route('/admin/redarmy/resource/<int:id>/delete', methods=['POST'])
@login_required
@role_required('Teacher', 'Admin')
def admin_redarmy_resource_delete(id):
    from .database import get_db_connection
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor()
        try:
            cursor.execute("DELETE FROM redarmy_resource WHERE ResourceID=%s", (id,))
            conn.commit()
            flash('卡片已删除', 'success')
        except Exception as e:
            current_app.logger.info(f'[admin] resource delete error: {e}')
            flash(f'删除失败：{e}', 'error')
        finally:
            cursor.close()
            conn.close()
    return redirect('/admin/redarmy/resources')


@specimen_bp.route('/admin/redarmy/nodes')
@login_required
@role_required('Teacher', 'Admin')
def admin_redarmy_nodes():
    """长征路线地点管理列表"""
    from .database import get_db_connection
    conn = get_db_connection()
    nodes = []
    if conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("SELECT * FROM redarmy_node ORDER BY SortOrder ASC, NodeID ASC")
            nodes = cursor.fetchall()
        finally:
            cursor.close()
            conn.close()
    return render_template('admin_redarmy_nodes.html', nodes=nodes)


@specimen_bp.route('/admin/redarmy/node/add', methods=['GET', 'POST'])
@login_required
@role_required('Teacher', 'Admin')
def admin_redarmy_node_add():
    if request.method == 'GET':
        return render_template('admin_redarmy_node_edit.html', node=None)
    from .database import get_db_connection
    place = request.form.get('place', '').strip()
    if not place:
        flash('地点名称不能为空', 'error')
        return redirect('/admin/redarmy/node/add')
    try:
        lat = float(request.form.get('lat', ''))
        lng = float(request.form.get('lng', ''))
    except ValueError:
        flash('经纬度必须是数字', 'error')
        return redirect('/admin/redarmy/node/add')
    date_event = request.form.get('date_event', '').strip()
    story = request.form.get('story', '').strip()
    icon = request.form.get('icon', 'fa-map-marker-alt').strip() or 'fa-map-marker-alt'
    herb_name = request.form.get('herb_name', '').strip()
    herb_effect = request.form.get('herb_effect', '').strip()
    elevation = request.form.get('elevation', 0, type=int)
    sort_order = request.form.get('sort_order', 0, type=int)
    is_active = 1 if request.form.get('is_active') else 0
    plant_img = request.form.get('plant_img', '').strip()
    if 'image_file' in request.files:
        file = request.files['image_file']
        if file and file.filename and allowed_file(file.filename, Config.ALLOWED_EXTENSIONS):
            os.makedirs('static/uploads/redarmy', exist_ok=True)
            ext = file.filename.rsplit('.', 1)[-1].lower()
            fname = f'node_{uuid.uuid4().hex}.{ext}'
            file.save(os.path.join('static/uploads/redarmy', fname))
            plant_img = f'uploads/redarmy/{fname}'
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor()
        try:
            cursor.execute(
                "INSERT INTO redarmy_node (Place, Lat, Lng, DateEvent, Story, Icon, HerbName, HerbEffect, PlantImg, Elevation, SortOrder, IsActive) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (place, lat, lng, date_event, story, icon, herb_name, herb_effect, plant_img, elevation, sort_order, is_active))
            conn.commit()
            flash('地点添加成功', 'success')
        except Exception as e:
            current_app.logger.info(f'[admin] node add error: {e}')
            flash(f'添加失败（地点可能已存在）：{e}', 'error')
        finally:
            cursor.close()
            conn.close()
    else:
        flash('数据库连接失败', 'error')
    return redirect('/admin/redarmy/nodes')


@specimen_bp.route('/admin/redarmy/node/<int:id>', methods=['GET', 'POST'])
@login_required
@role_required('Teacher', 'Admin')
def admin_redarmy_node_edit(id):
    from .database import get_db_connection
    conn = get_db_connection()
    if not conn:
        flash('数据库连接失败', 'error')
        return redirect('/admin/redarmy/nodes')
    if request.method == 'GET':
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM redarmy_node WHERE NodeID=%s", (id,))
        node = cursor.fetchone()
        cursor.close()
        conn.close()
        if not node:
            flash('记录不存在', 'error')
            return redirect('/admin/redarmy/nodes')
        return render_template('admin_redarmy_node_edit.html', node=node)
    place = request.form.get('place', '').strip()
    if not place:
        flash('地点名称不能为空', 'error')
        return redirect(f'/admin/redarmy/node/{id}')
    try:
        lat = float(request.form.get('lat', ''))
        lng = float(request.form.get('lng', ''))
    except ValueError:
        flash('经纬度必须是数字', 'error')
        return redirect(f'/admin/redarmy/node/{id}')
    date_event = request.form.get('date_event', '').strip()
    story = request.form.get('story', '').strip()
    icon = request.form.get('icon', 'fa-map-marker-alt').strip() or 'fa-map-marker-alt'
    herb_name = request.form.get('herb_name', '').strip()
    herb_effect = request.form.get('herb_effect', '').strip()
    elevation = request.form.get('elevation', 0, type=int)
    sort_order = request.form.get('sort_order', 0, type=int)
    is_active = 1 if request.form.get('is_active') else 0
    plant_img = request.form.get('plant_img', '').strip()
    if 'image_file' in request.files:
        file = request.files['image_file']
        if file and file.filename and allowed_file(file.filename, Config.ALLOWED_EXTENSIONS):
            os.makedirs('static/uploads/redarmy', exist_ok=True)
            ext = file.filename.rsplit('.', 1)[-1].lower()
            fname = f'node_{uuid.uuid4().hex}.{ext}'
            file.save(os.path.join('static/uploads/redarmy', fname))
            plant_img = f'uploads/redarmy/{fname}'
    cursor = conn.cursor()
    try:
        cursor.execute(
            "UPDATE redarmy_node SET Place=%s, Lat=%s, Lng=%s, DateEvent=%s, Story=%s, Icon=%s, HerbName=%s, HerbEffect=%s, PlantImg=%s, Elevation=%s, SortOrder=%s, IsActive=%s WHERE NodeID=%s",
            (place, lat, lng, date_event, story, icon, herb_name, herb_effect, plant_img, elevation, sort_order, is_active, id))
        conn.commit()
        flash('地点修改成功', 'success')
    except Exception as e:
        current_app.logger.info(f'[admin] node edit error: {e}')
        flash(f'修改失败：{e}', 'error')
    finally:
        cursor.close()
        conn.close()
    return redirect('/admin/redarmy/nodes')


@specimen_bp.route('/admin/redarmy/node/<int:id>/delete', methods=['POST'])
@login_required
@role_required('Teacher', 'Admin')
def admin_redarmy_node_delete(id):
    from .database import get_db_connection
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor()
        try:
            cursor.execute("DELETE FROM redarmy_node WHERE NodeID=%s", (id,))
            conn.commit()
            flash('地点已删除', 'success')
        except Exception as e:
            current_app.logger.info(f'[admin] node delete error: {e}')
            flash(f'删除失败：{e}', 'error')
        finally:
            cursor.close()
            conn.close()
    return redirect('/admin/redarmy/nodes')


@specimen_bp.route('/admin/redarmy/fengwu')
@login_required
@role_required('Teacher', 'Admin')
def admin_redarmy_fengwu_list():
    """沿线风物 · 文化传承管理列表"""
    from .database import get_db_connection
    conn = get_db_connection()
    items = []
    if conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("SELECT * FROM redarmy_fengwu ORDER BY SortOrder ASC, ItemID ASC")
            items = cursor.fetchall()
        finally:
            cursor.close()
            conn.close()
    return render_template('admin_redarmy_fengwu.html', items=items)


@specimen_bp.route('/admin/redarmy/fengwu/add', methods=['GET', 'POST'])
@login_required
@role_required('Teacher', 'Admin')
def admin_redarmy_fengwu_add():
    if request.method == 'GET':
        return render_template('admin_redarmy_fengwu_edit.html', item=None)
    from .database import get_db_connection
    name = request.form.get('name', '').strip()
    if not name:
        flash('名称不能为空', 'error')
        return redirect('/admin/redarmy/fengwu/add')
    item_key = request.form.get('item_key', '').strip()
    if not item_key:
        item_key = 'fw_' + uuid.uuid4().hex[:8]
    place = request.form.get('place', '').strip()
    category = request.form.get('category', 'food')
    if category not in ('food', 'special', 'culture'):
        category = 'food'
    memory = request.form.get('memory', '').strip()
    craft = request.form.get('craft', '').strip()
    intro = request.form.get('intro', '').strip()
    env = request.form.get('env', '').strip()
    story = request.form.get('story', '').strip()
    craft_detail = request.form.get('craft_detail', '').strip()
    culture = request.form.get('culture', '').strip()
    sort_order = request.form.get('sort_order', 0, type=int)
    is_active = 1 if request.form.get('is_active') else 0
    image_path = request.form.get('image_path', '').strip()
    if 'image_file' in request.files:
        file = request.files['image_file']
        if file and file.filename and allowed_file(file.filename, Config.ALLOWED_EXTENSIONS):
            os.makedirs('static/uploads/redarmy', exist_ok=True)
            ext = file.filename.rsplit('.', 1)[-1].lower()
            fname = f'fengwu_{uuid.uuid4().hex}.{ext}'
            file.save(os.path.join('static/uploads/redarmy', fname))
            image_path = f'uploads/redarmy/{fname}'
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor()
        try:
            cursor.execute(
                "INSERT INTO redarmy_fengwu (ItemKey, Name, Place, Category, Memory, ImagePath, Craft, Intro, Env, Story, CraftDetail, Culture, SortOrder, IsActive) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (item_key, name, place, category, memory, image_path, craft, intro, env, story, craft_detail, culture, sort_order, is_active))
            conn.commit()
            flash('风物条目添加成功', 'success')
        except Exception as e:
            current_app.logger.info(f'[admin] fengwu add error: {e}')
            flash(f'添加失败（键名可能已存在）：{e}', 'error')
        finally:
            cursor.close()
            conn.close()
    else:
        flash('数据库连接失败', 'error')
    return redirect('/admin/redarmy/fengwu')


@specimen_bp.route('/admin/redarmy/fengwu/<int:id>', methods=['GET', 'POST'])
@login_required
@role_required('Teacher', 'Admin')
def admin_redarmy_fengwu_edit(id):
    from .database import get_db_connection
    conn = get_db_connection()
    if not conn:
        flash('数据库连接失败', 'error')
        return redirect('/admin/redarmy/fengwu')
    if request.method == 'GET':
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM redarmy_fengwu WHERE ItemID=%s", (id,))
        item = cursor.fetchone()
        cursor.close()
        conn.close()
        if not item:
            flash('记录不存在', 'error')
            return redirect('/admin/redarmy/fengwu')
        return render_template('admin_redarmy_fengwu_edit.html', item=item)
    name = request.form.get('name', '').strip()
    if not name:
        flash('名称不能为空', 'error')
        return redirect(f'/admin/redarmy/fengwu/{id}')
    item_key = request.form.get('item_key', '').strip()
    if not item_key:
        item_key = 'fw_' + uuid.uuid4().hex[:8]
    place = request.form.get('place', '').strip()
    category = request.form.get('category', 'food')
    if category not in ('food', 'special', 'culture'):
        category = 'food'
    memory = request.form.get('memory', '').strip()
    craft = request.form.get('craft', '').strip()
    intro = request.form.get('intro', '').strip()
    env = request.form.get('env', '').strip()
    story = request.form.get('story', '').strip()
    craft_detail = request.form.get('craft_detail', '').strip()
    culture = request.form.get('culture', '').strip()
    sort_order = request.form.get('sort_order', 0, type=int)
    is_active = 1 if request.form.get('is_active') else 0
    image_path = request.form.get('image_path', '').strip()
    if 'image_file' in request.files:
        file = request.files['image_file']
        if file and file.filename and allowed_file(file.filename, Config.ALLOWED_EXTENSIONS):
            os.makedirs('static/uploads/redarmy', exist_ok=True)
            ext = file.filename.rsplit('.', 1)[-1].lower()
            fname = f'fengwu_{uuid.uuid4().hex}.{ext}'
            file.save(os.path.join('static/uploads/redarmy', fname))
            image_path = f'uploads/redarmy/{fname}'
    cursor = conn.cursor()
    try:
        cursor.execute(
            "UPDATE redarmy_fengwu SET ItemKey=%s, Name=%s, Place=%s, Category=%s, Memory=%s, ImagePath=%s, Craft=%s, Intro=%s, Env=%s, Story=%s, CraftDetail=%s, Culture=%s, SortOrder=%s, IsActive=%s WHERE ItemID=%s",
            (item_key, name, place, category, memory, image_path, craft, intro, env, story, craft_detail, culture, sort_order, is_active, id))
        conn.commit()
        flash('风物条目修改成功', 'success')
    except Exception as e:
        current_app.logger.info(f'[admin] fengwu edit error: {e}')
        flash(f'修改失败：{e}', 'error')
    finally:
        cursor.close()
        conn.close()
    return redirect('/admin/redarmy/fengwu')


@specimen_bp.route('/admin/redarmy/fengwu/<int:id>/delete', methods=['POST'])
@login_required
@role_required('Teacher', 'Admin')
def admin_redarmy_fengwu_delete(id):
    from .database import get_db_connection
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor()
        try:
            cursor.execute("DELETE FROM redarmy_fengwu WHERE ItemID=%s", (id,))
            conn.commit()
            flash('风物条目已删除', 'success')
        except Exception as e:
            current_app.logger.info(f'[admin] fengwu delete error: {e}')
            flash(f'删除失败：{e}', 'error')
        finally:
            cursor.close()
            conn.close()
    return redirect('/admin/redarmy/fengwu')


@specimen_bp.route('/admin/redarmy/plant/add', methods=['GET', 'POST'])
@login_required
@role_required('Teacher', 'Admin')
def admin_redarmy_plant_add():
    """植物详情页的信息编辑 — 新增（与 story add 界面相同，路由分开）"""
    if request.method == 'GET':
        name_param = request.args.get('name', '')
        plant_info = None
        if name_param:
            plant_key = name_param.split('·')[-1] if '·' in name_param else name_param
            plant_info = _get_redarmy_plants().get(plant_key)
            if plant_info:
                plant_info = dict(plant_info)
                plant_info.update(_get_redarmy_extra().get(plant_info.get('name', ''), {}))
        return render_template('admin_redarmy_story_edit.html', story=None, page_type='plant', plant_info=plant_info)
    from .database import get_db_connection
    title = request.form.get('title', '').strip()
    content = request.form.get('content', '').strip()
    effect = request.form.get('effect', '').strip()
    specialty = request.form.get('specialty', '').strip()
    location = request.form.get('location', '').strip()
    event = request.form.get('event', '').strip()
    subtitle = request.form.get('subtitle', '').strip()
    env = request.form.get('env', '').strip()
    sci = request.form.get('sci', '').strip()
    name_param = request.args.get('name', title)
    plant_key = request.form.get('plant_key', '').strip() or (name_param.split('·')[-1] if '·' in name_param else name_param)
    icon_emoji = request.form.get('icon_emoji', '').strip()
    note = ' | '.join([effect, specialty, location, event, subtitle, env, plant_key, icon_emoji, sci])
    icon_class = request.form.get('icon_class', 'fa-leaf').strip()
    icon_bg = request.form.get('icon_bg', 'red').strip()
    sort_order = request.form.get('sort_order', 0, type=int)
    video_url = ''
    if 'video_file' in request.files:
        file = request.files['video_file']
        if file and file.filename:
            os.makedirs('static/videos/redarmy', exist_ok=True)
            ext = file.filename.rsplit('.', 1)[-1].lower()
            filename = f'redarmy_{uuid.uuid4().hex[:8]}.{ext}'
            file.save(os.path.join('static/videos/redarmy', filename))
            video_url = f'videos/redarmy/{filename}'
    import urllib.parse
    if not title or not content:
        flash('标题和内容不能为空', 'error')
        return redirect('/admin/redarmy/plant/add?name=' + urllib.parse.quote(name_param))
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor()
        cursor.execute("INSERT INTO redarmy_stories (title, content, note, video_url, icon_class, icon_bg, sort_order, is_active) VALUES (%s,%s,%s,%s,%s,%s,%s,1)",
                      (title, content, note, video_url, icon_class, icon_bg, sort_order))
        story_id = cursor.lastrowid
        conn.commit()
        _save_plant_photos(conn, story_id, current_user)
        cursor.close()
        conn.close()
        flash('添加成功', 'success')
        return redirect('/redarmy/plant/?name=' + urllib.parse.quote(title))
    else:
        flash('数据库连接失败', 'error')
    return redirect('/admin/redarmy/plant/add?name=' + urllib.parse.quote(name_param))


@specimen_bp.route('/admin/redarmy/plant/edit/<int:id>', methods=['GET', 'POST'])
@login_required
@role_required('Teacher', 'Admin')
def admin_redarmy_plant_edit(id):
    """植物详情页的信息编辑（与 story edit 界面相同，路由分开）"""
    from .database import get_db_connection
    conn = get_db_connection()
    if not conn:
        flash('数据库连接失败', 'error')
        return redirect('/about/redarmy')
    if request.method == 'GET':
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM redarmy_stories WHERE id=%s", (id,))
        story = cursor.fetchone()
        cursor.close()
        conn.close()
        if not story:
            flash('不存在', 'error')
            return redirect('/about/redarmy')
        # 编辑页回填：优先从 note 解析稳定键，未命中则按标题反查基础植物字典，
        # 让旧记录（note 为空或旧版三段格式）也能回填原有信息，避免表单空白。
        plant_key = _redarmy_note_parts(story.get('note')).get('plant_key') or ''
        title = story.get('title') or ''
        plant_info = None
        plants = _get_redarmy_plants()
        if plant_key and plant_key in plants:
            plant_info = dict(plants[plant_key])
        else:
            for k, v in plants.items():
                if v.get('name') == title or k in title or v['name'] in title:
                    plant_info = dict(v)
                    plant_key = k
                    break
        if plant_info:
            plant_info.update(_get_redarmy_extra().get(plant_info.get('name', ''), {}))
        plant_photos = get_plant_photos_for_story(id)
        return render_template('admin_redarmy_story_edit.html', story=story, page_type='plant',
                              plant_info=plant_info, plant_photos=plant_photos)
    title = request.form.get('title', '').strip()
    content = request.form.get('content', '').strip()
    effect = request.form.get('effect', '').strip()
    specialty = request.form.get('specialty', '').strip()
    location = request.form.get('location', '').strip()
    event = request.form.get('event', '').strip()
    subtitle = request.form.get('subtitle', '').strip()
    env = request.form.get('env', '').strip()
    sci = request.form.get('sci', '').strip()
    plant_key = request.form.get('plant_key', '').strip()
    if not plant_key:
        plant_key = _redarmy_note_parts(request.form.get('existing_note', '')).get('plant_key', '')
    if not plant_key:
        # 兼容旧记录：从原始标题反查稳定键。
        for k, v in _get_redarmy_plants().items():
            if v.get('name') and (v['name'] in title or k in title):
                plant_key = k
                break
    icon_emoji = request.form.get('icon_emoji', '').strip()
    note = ' | '.join([effect, specialty, location, event, subtitle, env, plant_key, icon_emoji, sci])
    icon_class = request.form.get('icon_class', 'fa-leaf').strip()
    icon_bg = request.form.get('icon_bg', 'red').strip()
    sort_order = request.form.get('sort_order', 0, type=int)
    is_active = 1 if request.form.get('is_active') else 0
    video_url = request.form.get('video_url', '').strip()
    if 'video_file' in request.files:
        file = request.files['video_file']
        if file and file.filename:
            os.makedirs('static/videos/redarmy', exist_ok=True)
            ext = file.filename.rsplit('.', 1)[-1].lower()
            filename = f'redarmy_{uuid.uuid4().hex[:8]}.{ext}'
            file.save(os.path.join('static/videos/redarmy', filename))
            video_url = f'videos/redarmy/{filename}'
    if not title or not content:
        flash('标题和内容不能为空', 'error')
        return redirect(f'/admin/redarmy/plant/edit/{id}')
    cursor = conn.cursor()
    cursor.execute("UPDATE redarmy_stories SET title=%s, content=%s, note=%s, video_url=%s, icon_class=%s, icon_bg=%s, sort_order=%s, is_active=%s WHERE id=%s",
                  (title, content, note, video_url, icon_class, icon_bg, sort_order, is_active, id))
    conn.commit()
    _save_plant_photos(conn, id, current_user)
    cursor.close()
    conn.close()
    flash('修改成功', 'success')
    import urllib.parse
    return redirect('/redarmy/plant/?name=' + urllib.parse.quote(title))
@specimen_bp.route('/about/guide')
def about_guide():
    return render_template('about_guide.html')


@specimen_bp.route('/about/background')
def about_background():
    return render_template('about_background.html')


@specimen_bp.route('/about/team')
def about_team():
    from .database import get_db_connection
    conn = get_db_connection()
    if not conn:
        return render_template('about_team.html', members=[])
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SELECT * FROM team_members WHERE is_active = 1 ORDER BY sort_order ASC")
        members = cursor.fetchall()
        return render_template('about_team.html', members=members)
    finally:
        cursor.close()
        conn.close()


@specimen_bp.route('/admin/banners')
@login_required
def admin_banners():
    """轮播图管理 — 管理员看全部，教师/学生看已上架的+自己待审核的"""
    from .database import get_db_connection
    conn = get_db_connection()
    banners = []
    if conn:
        cursor = conn.cursor(dictionary=True)
        try:
            if current_user.role == 'Admin':
                cursor.execute("SELECT * FROM banners ORDER BY sort_order ASC")
            else:
                # 教师/学生：已上架的 + 自己提交的待审核
                cursor.execute("""
                    SELECT * FROM banners
                    WHERE status = 1 OR (status = 0 AND entry_user_id = %s)
                    ORDER BY sort_order ASC
                """, (current_user.id,))
            banners = cursor.fetchall()
        finally:
            cursor.close(); conn.close()
    return render_template('admin_banners.html', banners=banners)

@specimen_bp.route('/admin/banner/add', methods=['POST'])
@login_required
def admin_banner_add():
    """添加轮播图 — 管理员直接上架，教师/学生提交需审核"""
    file = request.files.get('banner_image')
    if not file or not file.filename:
        flash('请选择图片', 'error')
        return redirect('/admin/banners')
    ext = file.filename.rsplit('.', 1)[1].lower() if '.' in file.filename else 'jpg'
    if ext not in Config.ALLOWED_EXTENSIONS:
        flash('仅支持 jpg/png/gif 格式', 'error')
        return redirect('/admin/banners')
    filename = f"banner_{uuid.uuid4().hex}.{ext}"
    file.save(os.path.join('static/images', filename))
    title = request.form.get('title', '').strip()
    sort_order = request.form.get('sort_order', 0, type=int)
    image_path = f'images/{filename}'

    if current_user.role == 'Admin':
        # 管理员直接插入上架
        from .database import get_db_connection
        conn = get_db_connection()
        if conn:
            cursor = conn.cursor()
            cursor.execute("INSERT INTO banners (image_path, title, sort_order, is_active, status) VALUES (%s,%s,%s,1,1)",
                           (image_path, title, sort_order))
            conn.commit(); cursor.close(); conn.close()
        flash('轮播图已添加', 'success')
    else:
        # 教师/学生提交需审核
        if insert_student_banner(image_path, title, current_user.id):
            flash('轮播图已提交，等待管理员审核', 'success')
        else:
            flash('提交失败，请重试', 'error')
    return redirect('/admin/banners')

@specimen_bp.route('/admin/banner/delete/<int:id>', methods=['POST'])
@login_required
def admin_banner_delete(id):
    """删除轮播图 — 管理员删除任意，教师/学生仅能删除自己待审核的"""
    from .database import get_db_connection
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor(dictionary=True)
        if current_user.role == 'Admin':
            cursor.execute("SELECT image_path FROM banners WHERE id=%s", (id,))
            row = cursor.fetchone()
            if row:
                path = os.path.join('static', row['image_path']) if not row['image_path'].startswith('static/') else row['image_path']
                if os.path.exists(path):
                    os.remove(path)
            cursor.execute("DELETE FROM banners WHERE id=%s", (id,))
            conn.commit()
            flash('轮播图已删除', 'success')
        else:
            # 教师/学生只能删除自己提交的待审核轮播图
            cursor.execute("SELECT * FROM banners WHERE id=%s AND entry_user_id=%s AND status=0", (id, current_user.id))
            row = cursor.fetchone()
            if row:
                path = os.path.join('static', row['image_path']) if not row['image_path'].startswith('static/') else row['image_path']
                if os.path.exists(path):
                    os.remove(path)
                cursor.execute("DELETE FROM banners WHERE id=%s", (id,))
                conn.commit()
                flash('轮播图已删除', 'success')
            else:
                flash('无法删除：只能删除自己提交的待审核轮播图', 'error')
        cursor.close(); conn.close()
    return redirect('/admin/banners')

@specimen_bp.route('/admin/banner/sort', methods=['POST'])
@login_required
def admin_banner_sort():
    """更新排序和激活状态 — 仅管理员"""
    if current_user.role != 'Admin':
        flash('仅管理员可调整排序', 'error')
        return redirect('/admin/banners')
    from .database import get_db_connection
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor()
        for key, val in request.form.items():
            if key.startswith('sort_'):
                bid = key.replace('sort_', '')
                cursor.execute("UPDATE banners SET sort_order=%s WHERE id=%s", (int(val), int(bid)))
            elif key.startswith('active_'):
                bid = key.replace('active_', '')
                cursor.execute("UPDATE banners SET is_active=%s WHERE id=%s", (1 if val == 'on' else 0, int(bid)))
        conn.commit(); cursor.close(); conn.close()
    flash('排序已更新', 'success')
    return redirect('/admin/banners')


# ==================== 学生端多媒体上传 ====================

@specimen_bp.route('/specimen/<type>/<id>/photos/upload', methods=['POST'])
@login_required
def upload_specimen_photos(type, id):
    """学生上传标本附加照片（需审核）"""
    if 'photos' not in request.files:
        flash('请选择照片文件', 'error')
        return redirect(request.referrer or url_for('specimen.index'))

    files = request.files.getlist('photos')
    uploaded = 0
    is_admin = current_user.role == 'Admin'
    for file in files:
        if file and file.filename and allowed_file(file.filename, Config.ALLOWED_EXTENSIONS):
            ext = file.filename.rsplit('.', 1)[1].lower()
            filename = f"sp_{type}_{uuid.uuid4().hex}.{ext}"
            file.save(os.path.join(current_app.config['UPLOAD_FOLDER'], filename))
            caption = request.form.get('caption', '').strip()
            if insert_specimen_photo(type, id, f"uploads/{filename}", caption, current_user.id, auto_approve=is_admin):
                uploaded += 1

    if is_admin:
        flash(f'成功上传 {uploaded} 张照片（已自动通过）', 'success')
    else:
        flash(f'成功上传 {uploaded} 张照片，等待管理员审核', 'success')

    return redirect(request.referrer or url_for('specimen.index'))


@specimen_bp.route('/redarmy/plant/media/upload', methods=['POST'])
@login_required
def upload_redarmy_media():
    """红军本草详情页上传标本照片/视频。管理员/教师自动通过，学生需审核。"""
    plant_key = request.form.get('plant_key', '').strip()
    plant_name = request.form.get('plant_name', '').strip()
    if not plant_key:
        flash('缺少植物标识', 'error')
        return redirect(request.referrer or url_for('specimen.index'))

    media_type = request.form.get('media_type', 'photo')
    caption = request.form.get('caption', '').strip()
    auto_approve = current_user.role in ['Admin', 'Teacher']

    if media_type == 'video':
        # 处理视频文件上传
        video_url = None
        external_url = request.form.get('external_url', '').strip()
        cover_image = None
        if 'video_file' in request.files:
            file = request.files['video_file']
            if file and file.filename:
                ext = file.filename.rsplit('.', 1)[1].lower() if '.' in file.filename else 'mp4'
                video_extensions = {'mp4', 'webm', 'ogg', 'mov', 'avi', 'wmv', 'flv', 'mkv'}
                if ext in video_extensions:
                    os.makedirs('static/videos/redarmy', exist_ok=True)
                    filename = f"redarmy_{uuid.uuid4().hex[:8]}.{ext}"
                    file.save(os.path.join('static/videos/redarmy', filename))
                    video_url = f"videos/redarmy/{filename}"
        if 'cover_file' in request.files:
            file = request.files['cover_file']
            if file and file.filename and allowed_file(file.filename, Config.ALLOWED_EXTENSIONS):
                ext = file.filename.rsplit('.', 1)[1].lower()
                filename = f"rm_cover_{uuid.uuid4().hex[:8]}.{ext}"
                os.makedirs(os.path.join(current_app.config['UPLOAD_FOLDER'], 'redarmy'), exist_ok=True)
                file.save(os.path.join(current_app.config['UPLOAD_FOLDER'], 'redarmy', filename))
                cover_image = f"uploads/redarmy/{filename}"
        if not video_url and not external_url:
            flash('请上传视频文件或提供外部链接', 'error')
            return redirect(request.referrer or url_for('specimen.index'))
        ok = insert_redarmy_media(plant_key, plant_name, 'video', file_path=video_url,
                                  external_url=external_url, cover_image=cover_image,
                                  caption=caption, user_id=current_user.id, auto_approve=auto_approve)
    else:
        # 处理照片上传（支持多张）
        if 'photos' not in request.files:
            flash('请选择照片文件', 'error')
            return redirect(request.referrer or url_for('specimen.index'))
        files = request.files.getlist('photos')
        uploaded = 0
        for file in files:
            if file and file.filename and allowed_file(file.filename, Config.ALLOWED_EXTENSIONS):
                ext = file.filename.rsplit('.', 1)[1].lower()
                filename = f"rm_{uuid.uuid4().hex[:8]}.{ext}"
                os.makedirs(os.path.join(current_app.config['UPLOAD_FOLDER'], 'redarmy'), exist_ok=True)
                file.save(os.path.join(current_app.config['UPLOAD_FOLDER'], 'redarmy', filename))
                if insert_redarmy_media(plant_key, plant_name, 'photo', file_path=f"uploads/redarmy/{filename}",
                                        caption=caption, user_id=current_user.id, auto_approve=auto_approve):
                    uploaded += 1
        ok = uploaded > 0

    if ok:
        if auto_approve:
            flash('上传成功（已自动通过）', 'success')
        else:
            flash('上传成功，等待管理员审核', 'success')
    else:
        flash('上传失败，请重试', 'error')

    return redirect(request.referrer or url_for('specimen.index'))


@specimen_bp.route('/specimen/<type>/<id>/videos/upload', methods=['POST'])
@login_required
def upload_specimen_videos(type, id):
    """学生上传标本附加视频（需审核）"""
    title = request.form.get('video_title', '').strip()
    external_url = request.form.get('external_url', '').strip()

    video_url = None
    cover_image = None

    # 处理视频文件上传
    if 'video_file' in request.files:
        file = request.files['video_file']
        if file and file.filename:
            ext = file.filename.rsplit('.', 1)[1].lower() if '.' in file.filename else 'mp4'
            video_extensions = {'mp4', 'webm', 'ogg', 'mov', 'avi', 'wmv', 'flv', 'mkv'}
            if ext in video_extensions:
                os.makedirs('static/videos/specimen', exist_ok=True)
                filename = f"specimen_{uuid.uuid4().hex}.{ext}"
                file.save(os.path.join('static/videos/specimen', filename))
                video_url = f"videos/specimen/{filename}"

    # 处理封面
    if 'cover_file' in request.files:
        file = request.files['cover_file']
        if file and file.filename and allowed_file(file.filename, Config.ALLOWED_EXTENSIONS):
            ext = file.filename.rsplit('.', 1)[1].lower()
            filename = f"sp_cover_{uuid.uuid4().hex}.{ext}"
            file.save(os.path.join(current_app.config['UPLOAD_FOLDER'], filename))
            cover_image = f"uploads/{filename}"

    if not video_url and not external_url:
        flash('请上传视频文件或提供外部链接', 'error')
        return redirect(request.referrer or url_for('specimen.index'))

    is_admin = current_user.role == 'Admin'
    if insert_specimen_video(type, id, video_url, external_url, cover_image, title, current_user.id, auto_approve=is_admin):
        if is_admin:
            flash('视频上传成功（已自动通过）', 'success')
        else:
            flash('视频已提交，等待管理员审核', 'success')
    else:
        flash('视频上传失败', 'error')

    return redirect(request.referrer or url_for('specimen.index'))


# ==================== 学生端轮播图上传 ====================

@specimen_bp.route('/student/banner/upload', methods=['POST'])
@login_required
def student_banner_upload():
    """学生上传轮播图（需审核）"""
    file = request.files.get('banner_image')
    if not file or not file.filename:
        flash('请选择图片', 'error')
        return redirect(request.referrer or url_for('specimen.index'))

    ext = file.filename.rsplit('.', 1)[1].lower() if '.' in file.filename else 'jpg'
    if ext not in Config.ALLOWED_EXTENSIONS:
        flash('仅支持 jpg/png/gif 格式', 'error')
        return redirect(request.referrer or url_for('specimen.index'))

    filename = f"banner_{uuid.uuid4().hex}.{ext}"
    os.makedirs('static/images', exist_ok=True)
    file.save(os.path.join('static/images', filename))
    title = request.form.get('title', '').strip()

    if insert_student_banner(f'images/{filename}', title, current_user.id):
        if current_user.role == 'Admin':
            flash('轮播图已添加', 'success')
        else:
            flash('轮播图已提交，等待管理员审核', 'success')
    else:
        flash('上传失败，请重试', 'error')

    return redirect(request.referrer or url_for('specimen.index'))


@specimen_bp.route('/student/banners')
@login_required
def student_banners():
    """学生查看自己上传的轮播图状态"""
    banners = get_student_banners(current_user.id)
    return render_template('dashboard.html', items=[], student_banners=banners)


# ==================== 多媒体审核接口 ====================

@specimen_bp.route('/audit/media/<action>/<media_type>/<int:media_id>', methods=['POST'])
@login_required
def audit_media_action(action, media_type, media_id):
    """审核标本多媒体（照片/视频）"""
    if current_user.role not in ['Teacher', 'Admin']:
        flash('权限不足', 'error')
        return redirect(url_for('specimen.index'))

    if audit_specimen_media(media_type, media_id, action, current_user.id):
        status_text = '通过' if action == 'approve' else '驳回'
        flash(f'已{status_text}', 'success')
    else:
        flash('操作失败', 'error')

    return redirect(url_for('specimen.audit_page'))


@specimen_bp.route('/audit/redarmy-media/<action>/<int:media_id>', methods=['POST'])
@login_required
def audit_redarmy_media_action(action, media_id):
    """审核红军本草植物媒体（照片/视频）"""
    if current_user.role not in ['Teacher', 'Admin']:
        flash('权限不足', 'error')
        return redirect(url_for('specimen.index'))

    if audit_redarmy_media(media_id, action, current_user.id):
        status_text = '通过' if action == 'approve' else '驳回'
        flash(f'已{status_text}', 'success')
    else:
        flash('操作失败', 'error')

    return redirect(url_for('specimen.audit_page'))


@specimen_bp.route('/audit/redarmy-plant-photo/<action>/<int:photo_id>', methods=['POST'])
@login_required
def audit_redarmy_plant_photo_action(action, photo_id):
    """审核红军本草植物照片（redarmy_plant_photos，教师/学生上传，需审核）"""
    if current_user.role not in ['Teacher', 'Admin']:
        flash('权限不足', 'error')
        return redirect(url_for('specimen.index'))

    if audit_redarmy_plant_photo(photo_id, action, current_user.id):
        status_text = '通过' if action == 'approve' else '驳回'
        flash(f'已{status_text}', 'success')
    else:
        flash('操作失败', 'error')

    return redirect(url_for('specimen.audit_page'))


@specimen_bp.route('/audit/banner/<action>/<int:banner_id>', methods=['POST'])
@login_required
def audit_banner_action(action, banner_id):
    """审核轮播图"""
    if current_user.role not in ['Teacher', 'Admin']:
        flash('权限不足', 'error')
        return redirect(url_for('specimen.index'))

    reject_reason = request.form.get('reject_reason', '').strip() if action == 'reject' else None
    if audit_banner(banner_id, action, current_user.id, reject_reason):
        status_text = '通过' if action == 'approve' else '驳回'
        flash(f'轮播图已{status_text}', 'success')
    else:
        flash('操作失败', 'error')

    return redirect(url_for('specimen.audit_page'))


def get_filter_options():
    from .database import get_db_connection
    conn = get_db_connection()
    if not conn:
        flash('系统繁忙，请稍后再试', 'error')
        return redirect('/')
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SELECT DISTINCT Family FROM plant_species WHERE Family IS NOT NULL AND Family != ''")
        families = [r['Family'] for r in cursor.fetchall()]
        
        cursor.execute("SELECT DISTINCT Location FROM herbarium_specimen WHERE Location IS NOT NULL AND Location != ''")
        locations = [r['Location'] for r in cursor.fetchall()]
        
        return {'families': families, 'locations': locations}
    finally:
        cursor.close()
        conn.close()