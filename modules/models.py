from flask import current_app
from flask_login import UserMixin
from .database import get_db_connection
import re

# 
class User(UserMixin):
    def __init__(self, user_data):
        self.id = user_data['UserID']
        self.username = user_data['Username']
        self.real_name = user_data['RealName']
        self.role = user_data['Role']
        self.password = user_data['Password']
        self.avatar = user_data.get('Avatar', '/static/images/default-avatar.png')

    @property
    def RealName(self):
        return self.real_name

    @property
    def Avatar(self):  # 添加这个属性，方便在模板中直接使用
        return self.avatar

    # ─── RBAC 方法（3.0 升级）：user_role 映射优先，缺失回退旧 Role 字段 ───
    def has_role(self, role_code):
        from .permissions import get_user_roles
        roles = get_user_roles(self.id)
        if roles is not None:
            return role_code in roles
        return self.role == role_code

    def has_permission(self, perm_code):
        from .permissions import get_user_permissions
        perms = get_user_permissions(self.id)
        if perms is not None:
            return perm_code in perms
        # 未建映射时的兼容回退：管理员默认全权
        if self.role == 'Admin':
            return True
        return False

    def roles(self):
        from .permissions import get_user_roles
        roles = get_user_roles(self.id)
        return roles or [self.role]

def get_user_by_id(user_id):
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM sys_user WHERE UserID = %s", (user_id,))
        user = cursor.fetchone()
        cursor.close()
        conn.close()
        return user
    return None

def get_user_by_username(username):
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM sys_user WHERE Username = %s", (username,))
        user = cursor.fetchone()
        cursor.close()
        conn.close()
        return user
    return None

def add_user(username, password, real_name, role='Student'):
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor()
        try:
            sql = "INSERT INTO sys_user (Username, Password, RealName, Role) VALUES (%s, %s, %s, %s)"
            cursor.execute(sql, (username, password, real_name, role))
            user_id = cursor.lastrowid
            # RBAC 兼容层：新用户同步写入 user_role 映射（role 表已预置 5 个角色）
            cursor.execute("SELECT RoleID FROM role WHERE RoleCode = %s", (role,))
            row = cursor.fetchone()
            if row:
                cursor.execute("INSERT IGNORE INTO user_role (UserID, RoleID) VALUES (%s, %s)",
                               (user_id, row[0]))
            conn.commit()
            return True
        except Exception as e:
            current_app.logger.error(f"注册失败: {e}")
            conn.rollback()
            return False
        finally:
            cursor.close()
            conn.close()
    return False

def log_operation(user_id, action, module='', detail='', ip=''):
    """写入操作日志（3.0 新增）"""
    conn = get_db_connection()
    if not conn:
        return
    cursor = conn.cursor()
    try:
        cursor.execute(
            "INSERT INTO operation_log (UserID, Action, Module, Detail, IP) VALUES (%s, %s, %s, %s, %s)",
            (user_id, action, module, detail or None, ip or None))
        conn.commit()
    except Exception as e:
        current_app.logger.info(f"[models] log_operation error: {e}")
        conn.rollback()
    finally:
        cursor.close()
        conn.close()


#
def generate_next_plant_id(cursor):
    """生成 P-0001 格式的植物ID"""
    cursor.execute("SELECT PlantID FROM plant_species ORDER BY PlantID DESC LIMIT 1")
    result = cursor.fetchone()
    
    if not result:
        next_num = 1
    else:
        last_id = result['PlantID']
        match = re.search(r'\d+', last_id)
        next_num = int(match.group()) + 1 if match else 1
    
    while True:
        candidate_id = f"P-{next_num:04d}"
        cursor.execute("SELECT 1 FROM plant_species WHERE PlantID = %s", (candidate_id,))
        if not cursor.fetchone():
            return candidate_id
        next_num += 1

def get_or_create_plant(chinese_name, latin_name=None, family=None, genus=None, latin_name_authority=None):
    conn = get_db_connection()
    if not conn:
        return None
    cursor = conn.cursor(dictionary=True)

    try:
        cursor.execute("SELECT PlantID FROM plant_species WHERE ChineseName = %s", (chinese_name,))
        res = cursor.fetchone()
        if res:
            return res['PlantID']

        if not latin_name or not family:
            return None

        new_id = generate_next_plant_id(cursor)
        cursor.execute(
            "INSERT INTO plant_species (PlantID, ChineseName, LatinName, Family, Genus, LatinNameAuthority) VALUES (%s, %s, %s, %s, %s, %s)",
            (new_id, chinese_name, latin_name, family, genus, latin_name_authority)
        )
        conn.commit()
        return new_id
    except Exception as e:
        current_app.logger.error(f"植物处理失败: {e}")
        conn.rollback()
        return None
    finally:
        cursor.close()
        conn.close()

# 
def insert_herbarium(data, user_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        collection_date = data['date'] if data['date'] else None
        identify_date = data['identify_date'] if data['identify_date'] else None
        
        sql = """
            INSERT INTO herbarium_specimen
            (SpecimenID, CollectorID, PlantID, CollectionDate, Location, Altitude, Habitat,
             Identifier, IdentifyDate, EntryUserID, AuditStatus, ImagePath, OcrImagePath,
             MedicinalName, MedicinalPart, SpecimenCount, Usage_Text, Source, PhysicalLocation, VideoURL)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'Pending', %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        cursor.execute(sql, (
            data['specimen_id'],
            data.get('collector_id'),
            data['plant_id'],
            collection_date,
            data['location'],
            data['altitude'],
            data['habitat'],
            data['identifier'],
            identify_date,
            user_id,
            data['image_path'],
            data.get('ocr_image_path'),
            data.get('medicinal_name'),
            data.get('medicinal_part'),
            data.get('count'),
            data.get('usage'),
            data.get('source'),
            data.get('physical_location', '暂无'),
            data.get('video_url')
        ))
        
        if data.get('collectors'):
            process_collectors(data['specimen_id'], data['collectors'], cursor)
        
        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"插入腊叶失败: {e}")
        conn.rollback()
        return False
    finally:
        cursor.close()
        conn.close()


def update_rejected_herbarium(specimen_id, data, user_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        collection_date = data['date'] if data['date'] else None
        identify_date = data['identify_date'] if data['identify_date'] else None
        
        sql = """
            UPDATE herbarium_specimen
            SET PlantID = %s,
                CollectorID = %s,
                CollectionDate = %s,
                Location = %s,
                Altitude = %s,
                Habitat = %s,
                Identifier = %s,
                IdentifyDate = %s,
                EntryUserID = %s,
                AuditStatus = 'Pending',
                ImagePath = %s,
                OcrImagePath = %s,
                MedicinalName = %s,
                MedicinalPart = %s,
                SpecimenCount = %s,
                Usage_Text = %s,
                Source = %s,
                PhysicalLocation = %s,
                VideoURL = %s,
                AuditUserID = NULL,
                AuditTime = NULL
            WHERE SpecimenID = %s AND AuditStatus = 'Rejected'
        """
        cursor.execute(sql, (
            data['plant_id'],
            data.get('collector_id'),
            collection_date,
            data['location'],
            data['altitude'],
            data['habitat'],
            data['identifier'],
            identify_date,
            user_id,
            data['image_path'],
            data.get('ocr_image_path'),
            data.get('medicinal_name'),
            data.get('medicinal_part'),
            data.get('count'),
            data.get('usage'),
            data.get('source'),
            data.get('physical_location', '暂无'),
            data.get('video_url'),
            specimen_id
        ))
        
        cursor.execute("DELETE FROM collection_record WHERE SpecimenID = %s", (specimen_id,))
        
        if data.get('collectors'):
            names = data['collectors'].replace('，', ',').split(',')
            for name in names:
                name = name.strip()
                if not name:
                    continue
                
                cursor.execute("SELECT CollectorID FROM historical_collector WHERE Name = %s", (name,))
                res = cursor.fetchone()
                if res:
                    c_id = res[0]
                else:
                    cursor.execute("INSERT INTO historical_collector (Name) VALUES (%s)", (name,))
                    c_id = cursor.lastrowid
                
                cursor.execute(
                    "INSERT INTO collection_record (SpecimenID, CollectorID) VALUES (%s, %s)",
                    (specimen_id, c_id)
                )
        
        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"更新驳回腊叶失败: {e}")
        conn.rollback()
        return False
    finally:
        cursor.close()
        conn.close()


def process_collectors(specimen_id, collector_str, cursor):
    """处理多对多采集人"""
    if not collector_str:
        return
    
    names = collector_str.replace('，', ',').split(',')
    
    for name in names:
        name = name.strip()
        if not name:
            continue
        
        cursor.execute("SELECT CollectorID FROM historical_collector WHERE Name = %s", (name,))
        res = cursor.fetchone()
        
        if res:
            c_id = res['CollectorID']
        else:
            cursor.execute("INSERT INTO historical_collector (Name) VALUES (%s)", (name,))
            c_id = cursor.lastrowid
            
        cursor.execute(
            "INSERT INTO collection_record (SpecimenID, CollectorID) VALUES (%s, %s)",
            (specimen_id, c_id)
        )

def get_herbarium_detail(specimen_id):
    conn = get_db_connection()
    if not conn: 
        return None
    cursor = conn.cursor(dictionary=True)
    try:
        sql = """
            SELECT h.*, p.ChineseName, p.LatinName, p.LatinNameAuthority, p.Family, p.Genus, p.VideoUrl, u.RealName as EntryUser
            FROM herbarium_specimen h
            JOIN plant_species p ON h.PlantID = p.PlantID
            LEFT JOIN sys_user u ON h.EntryUserID = u.UserID
            WHERE h.SpecimenID = %s
        """
        cursor.execute(sql, (specimen_id,))
        result = cursor.fetchone()
        
        if result:
            cursor.execute("""
                SELECT h.Name FROM historical_collector h
                JOIN collection_record c ON h.CollectorID = c.CollectorID
                WHERE c.SpecimenID = %s
            """, (specimen_id,))
            collectors = cursor.fetchall()
            result['Collectors'] = ", ".join([c['Name'] for c in collectors])
            
        return result
    finally:
        cursor.close()
        conn.close()

# 
def insert_material(data, user_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        efficacy = data['efficacy'] if data['efficacy'] else None
        source = data['source'] if data['source'] else None
        
        sql = """
            INSERT INTO material_specimen
            (MaterialID, CollectorID, PlantID, MedicineName, Category, Efficacy, Source,
             EntryUserID, AuditStatus, ImagePath, OcrImagePath, PhysicalLocation, VideoURL)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'Pending', %s, %s, %s, %s)
        """
        cursor.execute(sql, (
            data['material_id'],
            data.get('collector_id'),
            data['plant_id'],
            data['medicine_name'],
            data['category'],
            efficacy,
            source,
            user_id,
            data['image_path'],
            data.get('ocr_image_path'),
            data.get('physical_location', '暂无'),
            data.get('video_url')
        ))
        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"插入药材失败: {e}")
        conn.rollback()
        return False
    finally:
        cursor.close()
        conn.close()

# 
def insert_resin(data, user_id):
    """插入滴胶标本"""
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        efficacy = data['efficacy'] if data['efficacy'] else None
        source = data['source'] if data['source'] else None
        identify_date = data.get('identify_date') if data.get('identify_date') else None

        sql = """
            INSERT INTO resin_specimen
            (ResinID, CollectorID, PlantID, ResinName, MedicinalName, MedicinalPart, SpecimenCount, Usage_Text, Category, Efficacy, Source,
             Habitat, Altitude, Identifier, IdentifyDate, EntryUserID, AuditStatus, ImagePath, OcrImagePath, PhysicalLocation, VideoURL)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'Pending', %s, %s, %s, %s)
        """
        cursor.execute(sql, (
            data['resin_id'],
            data.get('collector_id'),
            data['plant_id'],
            data['resin_name'],
            data.get('medicinal_name'),
            data.get('medicinal_part'),
            data.get('count'),
            data.get('usage'),
            data['category'],
            efficacy,
            source,
            data.get('habitat'),
            data.get('altitude'),
            data.get('identifier'),
            identify_date,
            user_id,
            data['image_path'],
            data.get('ocr_image_path'),
            data.get('physical_location', '暂无'),
            data.get('video_url')
        ))
        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"插入滴胶标本失败: {e}")
        conn.rollback()
        return False
    finally:
        cursor.close()
        conn.close()


def update_rejected_resin(resin_id, data, user_id):
    """更新驳回的滴胶标本"""
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        efficacy = data['efficacy'] if data['efficacy'] else None
        source = data['source'] if data['source'] else None
        identify_date = data.get('identify_date') if data.get('identify_date') else None

        sql = """
            UPDATE resin_specimen
            SET PlantID = %s,
                CollectorID = %s,
                ResinName = %s,
                MedicinalName = %s,
                MedicinalPart = %s,
                SpecimenCount = %s,
                Usage_Text = %s,
                Category = %s,
                Efficacy = %s,
                Source = %s,
                Habitat = %s,
                Altitude = %s,
                Identifier = %s,
                IdentifyDate = %s,
                EntryUserID = %s,
                AuditStatus = 'Pending',
                ImagePath = %s,
                OcrImagePath = %s,
                PhysicalLocation = %s,
                VideoURL = %s,
                AuditUserID = NULL,
                AuditTime = NULL
            WHERE ResinID = %s AND AuditStatus = 'Rejected'
        """
        cursor.execute(sql, (
            data['plant_id'],
            data.get('collector_id'),
            data['resin_name'],
            data.get('medicinal_name'),
            data.get('medicinal_part'),
            data.get('count'),
            data.get('usage'),
            data['category'],
            efficacy,
            source,
            data.get('habitat'),
            data.get('altitude'),
            data.get('identifier'),
            identify_date,
            user_id,
            data['image_path'],
            data.get('ocr_image_path'),
            data.get('physical_location', '暂无'),
            data.get('video_url'),
            resin_id
        ))

        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"更新驳回滴胶标本失败: {e}")
        conn.rollback()
        return False
    finally:
        cursor.close()
        conn.close()


def get_resin_detail(resin_id):
    """获取滴胶标本详情"""
    conn = get_db_connection()
    if not conn: 
        return None
    cursor = conn.cursor(dictionary=True)
    try:
        sql = """
            SELECT r.*, p.ChineseName as PlantName, p.LatinName, p.LatinNameAuthority, p.Family, p.Genus, p.VideoUrl, u.RealName as EntryUser
            FROM resin_specimen r
            JOIN plant_species p ON r.PlantID = p.PlantID
            LEFT JOIN sys_user u ON r.EntryUserID = u.UserID
            WHERE r.ResinID = %s
        """
        cursor.execute(sql, (resin_id,))
        return cursor.fetchone()
    finally:
        cursor.close()
        conn.close()


def update_rejected_material(material_id, data, user_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        efficacy = data['efficacy'] if data['efficacy'] else None
        source = data['source'] if data['source'] else None
        
        sql = """
            UPDATE material_specimen
            SET PlantID = %s,
                CollectorID = %s,
                MedicineName = %s,
                Category = %s,
                Efficacy = %s,
                Source = %s,
                EntryUserID = %s,
                AuditStatus = 'Pending',
                ImagePath = %s,
                OcrImagePath = %s,
                PhysicalLocation = %s,
                VideoURL = %s,
                AuditUserID = NULL,
                AuditTime = NULL
            WHERE MaterialID = %s AND AuditStatus = 'Rejected'
        """
        cursor.execute(sql, (
            data['plant_id'],
            data.get('collector_id'),
            data['medicine_name'],
            data['category'],
            efficacy,
            source,
            user_id,
            data['image_path'],
            data.get('ocr_image_path'),
            data.get('physical_location', '暂无'),
            data.get('video_url'),
            material_id
        ))
        
        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"更新驳回药材失败: {e}")
        conn.rollback()
        return False
    finally:
        cursor.close()
        conn.close()


def get_material_detail(material_id):
    conn = get_db_connection()
    if not conn: 
        return None
    cursor = conn.cursor(dictionary=True)
    try:
        sql = """
            SELECT m.*, p.ChineseName as PlantName, p.LatinName, p.LatinNameAuthority, p.Family, p.Genus, p.VideoUrl, u.RealName as EntryUser
            FROM material_specimen m
            JOIN plant_species p ON m.PlantID = p.PlantID
            LEFT JOIN sys_user u ON m.EntryUserID = u.UserID
            WHERE m.MaterialID = %s
        """
        cursor.execute(sql, (material_id,))
        return cursor.fetchone()
    finally:
        cursor.close()
        conn.close()

# 
def normalize_name(name):
    """标准化标本名称，去除空格和斜杠，用于模糊匹配"""
    if not name:
        return ""
    return name.replace(" ", "").replace("/", "").strip()

def get_material_id_by_name(name):
    """
    根据药材标本名称查询对应的 ID。
    返回 ID (如 'MAT-00002') 或 None。
    """
    conn = get_db_connection()
    if not conn:
        return None
    cursor = conn.cursor(dictionary=True)
    try:
        normalized = normalize_name(name)
        # 优先精确匹配
        cursor.execute("SELECT MaterialID FROM material_specimen WHERE MedicineName = %s", (name,))
        result = cursor.fetchone()
        if result:
            return result['MaterialID']
        # 再尝试标准化匹配
        # 注意：这里无法直接使用函数，需要查询所有记录后 Python 过滤，或者使用 LIKE 但可能不精确
        # 为简单高效，查询所有已通过的记录，然后 Python 过滤
        cursor.execute("SELECT MaterialID, MedicineName FROM material_specimen WHERE AuditStatus = 'Approved'")
        all_materials = cursor.fetchall()
        for mat in all_materials:
            if normalize_name(mat['MedicineName']) == normalized:
                return mat['MaterialID']
        return None
    finally:
        cursor.close()
        conn.close()

def get_herbarium_id_by_name(name):
    """
    根据腊叶标本名称查询对应的 ID。
    腊叶标本名称可能存储在 plant_species 的 ChineseName 或 herbarium_specimen 的 MedicinalName。
    返回 ID (如 'Y-01-01-01-271') 或 None。
    """
    conn = get_db_connection()
    if not conn:
        return None
    cursor = conn.cursor(dictionary=True)
    try:
        normalized = normalize_name(name)
        # 1. 通过关联植物表查询（常用）
        sql = """
            SELECT h.SpecimenID 
            FROM herbarium_specimen h
            JOIN plant_species p ON h.PlantID = p.PlantID
            WHERE p.ChineseName = %s AND h.AuditStatus = 'Approved'
        """
        cursor.execute(sql, (name,))
        result = cursor.fetchone()
        if result:
            return result['SpecimenID']
        
        # 2. 通过 MedicinalName 查询
        cursor.execute("SELECT SpecimenID FROM herbarium_specimen WHERE MedicinalName = %s AND AuditStatus = 'Approved'", (name,))
        result = cursor.fetchone()
        if result:
            return result['SpecimenID']
        
        # 3. 标准化匹配（遍历已通过记录）
        cursor.execute("""
            SELECT h.SpecimenID, p.ChineseName, h.MedicinalName
            FROM herbarium_specimen h
            JOIN plant_species p ON h.PlantID = p.PlantID
            WHERE h.AuditStatus = 'Approved'
        """)
        all_herb = cursor.fetchall()
        for herb in all_herb:
            if (herb['ChineseName'] and normalize_name(herb['ChineseName']) == normalized) or \
               (herb['MedicinalName'] and normalize_name(herb['MedicinalName']) == normalized):
                return herb['SpecimenID']
        return None
    finally:
        cursor.close()
        conn.close()

def get_specimen_id_by_name(name):
    """
    统一接口：根据标本名称自动识别类型并返回 ID 和类型。
    优先查药材标本，再查腊叶标本，再查滴胶标本。
    返回 dict: {'id': 'MAT-00001', 'type': 'material'} 或 {'id': 'Y-...', 'type': 'herbarium'} 或 None
    """
    # 1. 查询药材标本
    material_id = get_material_id_by_name(name)
    if material_id:
        return {'id': material_id, 'type': 'material'}
    
    # 2. 查询腊叶标本
    herbarium_id = get_herbarium_id_by_name(name)
    if herbarium_id:
        return {'id': herbarium_id, 'type': 'herbarium'}
    
    # 3. 查询滴胶标本
    resin_id = get_resin_id_by_name(name)
    if resin_id:
        return {'id': resin_id, 'type': 'resin'}
    
    return None


def get_resin_id_by_name(name):
    """根据名称查滴胶标本ID"""
    conn = get_db_connection()
    if not conn:
        return None
    cursor = conn.cursor(dictionary=True)
    try:
        # 按 ResinName 查
        cursor.execute("""
            SELECT r.ResinID FROM resin_specimen r
            JOIN plant_species p ON r.PlantID = p.PlantID
            WHERE (r.ResinName LIKE %s OR p.ChineseName LIKE %s) AND r.AuditStatus = 'Approved'
            LIMIT 1
        """, (f'%{name}%', f'%{name}%'))
        result = cursor.fetchone()
        return result['ResinID'] if result else None
    finally:
        cursor.close()
        conn.close()

# 
def get_all_herbarium(family=None, location=None, page=1, per_page=50):
    """分页查询通过审核的腊叶标本，返回 (items, total)。页码越界时钳制到最后一页。"""
    conn = get_db_connection()
    if not conn:
        return [], 0
    cursor = conn.cursor(dictionary=True)
    try:
        where = ["h.AuditStatus = 'Approved'"]
        params = []

        if family and family != 'all':
            where.append("p.Family = %s")
            params.append(family)

        if location and location != 'all':
            where.append("h.Location LIKE %s")
            params.append(f"%{location}%")

        where_sql = " AND ".join(where)

        # 总条数
        cursor.execute(
            "SELECT COUNT(*) AS c FROM herbarium_specimen h "
            "JOIN plant_species p ON h.PlantID = p.PlantID WHERE " + where_sql,
            tuple(params))
        total = int(cursor.fetchone()['c'])

        # 页码钳制（page/per_page 均为整数，LIMIT/OFFSET 内插安全）
        total_pages = max(1, -(-total // per_page))
        page = max(1, min(int(page), total_pages))
        offset = (page - 1) * per_page

        sql = (
            "SELECT h.SpecimenID, h.ImagePath, p.ChineseName, p.LatinName, p.LatinNameAuthority "
            "FROM herbarium_specimen h "
            "JOIN plant_species p ON h.PlantID = p.PlantID "
            "WHERE " + where_sql +
            f" ORDER BY h.SpecimenID DESC LIMIT {per_page} OFFSET {offset}"
        )
        cursor.execute(sql, tuple(params))
        return cursor.fetchall(), total
    finally:
        cursor.close()
        conn.close()


def get_featured_for_homepage(limit=30):
    """首页精选：一次查询获取三种标本混合结果"""
    conn = get_db_connection()
    if not conn:
        return []
    cursor = conn.cursor(dictionary=True)
    try:
        sql = """
            (SELECT h.SpecimenID as id, h.ImagePath, p.ChineseName as name, p.LatinName, p.LatinNameAuthority,
                    'herbarium' as type, h.SpecimenID as sort_key
             FROM herbarium_specimen h
             JOIN plant_species p ON h.PlantID = p.PlantID
             WHERE h.AuditStatus = 'Approved' AND h.ImagePath IS NOT NULL AND h.ImagePath != ''
             ORDER BY h.SpecimenID DESC LIMIT %s)
            UNION ALL
            (SELECT r.ResinID as id, r.ImagePath, r.ResinName as name, p.LatinName, p.LatinNameAuthority,
                    'resin' as type, r.ResinID as sort_key
             FROM resin_specimen r
             JOIN plant_species p ON r.PlantID = p.PlantID
             WHERE r.AuditStatus = 'Approved' AND r.ImagePath IS NOT NULL AND r.ImagePath != ''
             ORDER BY r.ResinID DESC LIMIT %s)
            UNION ALL
            (SELECT m.MaterialID as id, m.ImagePath, m.MedicineName as name, p.LatinName, p.LatinNameAuthority,
                    'material' as type, m.MaterialID as sort_key
             FROM material_specimen m
             JOIN plant_species p ON m.PlantID = p.PlantID
             WHERE m.AuditStatus = 'Approved' AND m.ImagePath IS NOT NULL AND m.ImagePath != ''
             ORDER BY m.MaterialID DESC LIMIT %s)
            ORDER BY RAND()
            LIMIT %s
        """
        per_type = max(limit // 3, 5)
        cursor.execute(sql, (per_type, per_type, per_type, limit))
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()


def get_homepage_videos():
    """首页视频：一次查询获取三个专区的视频"""
    conn = get_db_connection()
    if not conn:
        return {'base': [], 'liuyuan': [], 'redarmy': []}, {'total': 0, 'views': 0}
    cursor = conn.cursor(dictionary=True)
    try:
        # 专区一：基地科普（每区固定展示 8 条）
        cursor.execute("""
            SELECT id, title, cover_image, duration
            FROM science_videos
            WHERE status = 1 AND zone = 'base'
            ORDER BY create_time DESC LIMIT 8
        """)
        base_videos = cursor.fetchall()

        # 兼容旧数据
        if len(base_videos) < 8:
            cursor.execute("""
                SELECT id, title, cover_image, duration
                FROM science_videos
                WHERE status = 1 AND (zone IS NULL OR zone = '') AND id NOT IN (
                    SELECT id FROM science_videos WHERE status = 1 AND zone = 'base'
                )
                ORDER BY create_time DESC LIMIT %s
            """, (8 - len(base_videos),))
            base_videos.extend(cursor.fetchall())

        # 专区二：刘圆（每区固定展示 8 条）
        cursor.execute("""
            SELECT id, title, cover_image, duration
            FROM science_videos
            WHERE status = 1 AND zone = 'liuyuan'
            ORDER BY create_time DESC LIMIT 8
        """)
        liuyuan_videos = cursor.fetchall()

        # 专区三：山河本草——红军征途高原植物宣讲栏目（每区固定展示 8 条）
        cursor.execute("""
            SELECT id, title, cover_image, duration
            FROM science_videos
            WHERE status = 1 AND zone = 'redarmy'
            ORDER BY create_time DESC LIMIT 8
        """)
        redarmy_videos = cursor.fetchall()

        # 统计
        cursor.execute("""
            SELECT COUNT(*) as total, COALESCE(SUM(view_count), 0) as views
            FROM science_videos WHERE status = 1
        """)
        s = cursor.fetchone()
        video_stats = {'total': s['total'], 'views': s['views']} if s else {'total': 0, 'views': 0}

        return {'base': base_videos, 'liuyuan': liuyuan_videos, 'redarmy': redarmy_videos}, video_stats
    finally:
        cursor.close()
        conn.close()

def get_all_resins():
    """获取所有通过审核的滴胶标本"""
    conn = get_db_connection()
    if not conn: 
        return []
    cursor = conn.cursor(dictionary=True)
    try:
        sql = """
            SELECT r.ResinID, r.ImagePath, r.ResinName, p.LatinName, p.LatinNameAuthority, r.Category
            FROM resin_specimen r
            JOIN plant_species p ON r.PlantID = p.PlantID
            WHERE r.AuditStatus = 'Approved'
            ORDER BY r.ResinID DESC
        """
        cursor.execute(sql)
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()


def get_all_materials():
    conn = get_db_connection()
    if not conn: 
        return []
    cursor = conn.cursor(dictionary=True)
    try:
        sql = """
            SELECT m.MaterialID, m.ImagePath, m.MedicineName, p.LatinName, p.LatinNameAuthority, m.Category
            FROM material_specimen m
            JOIN plant_species p ON m.PlantID = p.PlantID
            WHERE m.AuditStatus = 'Approved'
            ORDER BY m.MaterialID DESC
        """
        cursor.execute(sql)
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()

# 
def get_pending_items():
    """查询所有待审核的记录，包含图片信息"""
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        items = []
        
        # 1. 查腊叶待审
        sql_h = """
            SELECT 
                h.SpecimenID as ID, 
                p.ChineseName as Name, 
                'herbarium' as Type, 
                u.RealName as Submitter, 
                h.CollectionDate as Date,
                h.ImagePath as SpecimenImage,
                h.OcrImagePath as OcrImage
            FROM herbarium_specimen h
            JOIN plant_species p ON h.PlantID = p.PlantID
            LEFT JOIN sys_user u ON h.EntryUserID = u.UserID
            WHERE h.AuditStatus = 'Pending'
        """
        cursor.execute(sql_h)
        items.extend(cursor.fetchall())
        
        # 2. 查药材待审
        sql_m = """
            SELECT 
                m.MaterialID as ID, 
                m.MedicineName as Name, 
                'material' as Type,
                u.RealName as Submitter, 
                'N/A' as Date,
                m.ImagePath as SpecimenImage,
                m.OcrImagePath as OcrImage
            FROM material_specimen m
            LEFT JOIN sys_user u ON m.EntryUserID = u.UserID
            WHERE m.AuditStatus = 'Pending'
        """
        cursor.execute(sql_m)
        items.extend(cursor.fetchall())

        # 3. 查滴胶待审
        sql_r = """
            SELECT
                r.ResinID as ID,
                r.ResinName as Name,
                'resin' as Type,
                u.RealName as Submitter,
                'N/A' as Date,
                r.ImagePath as SpecimenImage,
                r.OcrImagePath as OcrImage
            FROM resin_specimen r
            LEFT JOIN sys_user u ON r.EntryUserID = u.UserID
            WHERE r.AuditStatus = 'Pending'
        """
        cursor.execute(sql_r)
        items.extend(cursor.fetchall())
        
        return items
    finally:
        cursor.close()
        conn.close()

def get_pending_products():
    """查询所有待审核的商品（土特产·文创，学生提交需审核后上架）"""
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT
                m.id as ID,
                m.name as Name,
                m.category,
                m.price,
                m.image_path as SpecimenImage,
                u.RealName as Submitter,
                m.created_at as Date
            FROM self_medicines m
            LEFT JOIN sys_user u ON m.entry_user_id = u.UserID
            WHERE m.status = 0
            ORDER BY m.created_at DESC
        """)
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()

def update_audit_status(type, id, status, teacher_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        if type == 'herbarium':
            table = "herbarium_specimen"
            id_col = "SpecimenID"
        elif type == 'material':
            table = "material_specimen"
            id_col = "MaterialID"
        elif type == 'resin':
            table = "resin_specimen"
            id_col = "ResinID"
        else:
            return False
        
        sql = f"""
            UPDATE {table} 
            SET AuditStatus = %s, AuditUserID = %s, AuditTime = NOW() 
            WHERE {id_col} = %s
        """
        cursor.execute(sql, (status, teacher_id, id))
        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"审核失败: {e}")
        return False
    finally:
        cursor.close()
        conn.close()

# 
def get_pending_videos():
    """查询所有待审核的视频"""
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT 
                v.id as ID,
                v.title as Name,
                'video' as Type,
                u.RealName as Submitter,
                v.create_time as Date,
                v.cover_image as SpecimenImage,
                v.video_url as OcrImage,
                v.category,
                v.duration,
                v.description
            FROM science_videos v
            LEFT JOIN sys_user u ON v.entry_user_id = u.UserID
            WHERE v.status = 0
            ORDER BY v.create_time DESC
        """)
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()

def update_video_audit_status(video_id, action, teacher_id):
    """审核视频：approve=批准(publish), reject=驳回"""
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        new_status = 1 if action == 'approve' else 2
        sql = """
            UPDATE science_videos 
            SET status = %s, audit_user_id = %s, audit_time = NOW()
            WHERE id = %s
        """
        cursor.execute(sql, (new_status, teacher_id, video_id))
        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"视频审核失败: {e}")
        return False
    finally:
        cursor.close()
        conn.close()

# 
def get_dashboard_stats():
    conn = get_db_connection()
    if not conn:
        return {'specimens': 0, 'species': 0, 'families': 0, 'collectors': 0}
        
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SELECT COUNT(*) as c FROM herbarium_specimen WHERE AuditStatus = 'Approved'")
        h_count = cursor.fetchone()['c']
        
        cursor.execute("SELECT COUNT(*) as c FROM material_specimen WHERE AuditStatus = 'Approved'")
        m_count = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) as c FROM resin_specimen WHERE AuditStatus = 'Approved'")
        r_count = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) as c FROM plant_species")
        p_count = cursor.fetchone()['c']
        
        cursor.execute("SELECT COUNT(DISTINCT Family) as c FROM plant_species")
        f_count = cursor.fetchone()['c']
        
        cursor.execute("SELECT COUNT(*) as c FROM historical_collector")
        c_count = cursor.fetchone()['c']
        
        return {
            'specimens': h_count + m_count + r_count,
            'species': p_count,
            'families': f_count,
            'collectors': c_count
        }
    except Exception as e:
        current_app.logger.error(f"统计查询失败: {e}")
        return {'specimens': 0, 'species': 0, 'families': 0, 'collectors': 0}
    finally:
        cursor.close()
        conn.close()

def get_specimen_type_counts():
    """各标本类型通过审核的数量（3.0 统计中心用）"""
    conn = get_db_connection()
    if not conn:
        return []
    cursor = conn.cursor(dictionary=True)
    try:
        def _count(table):
            # 白名单校验：表名为内部硬编码常量，防止 SQL 注入
            if table not in {'herbarium_specimen', 'material_specimen', 'resin_specimen'}:
                raise ValueError(f"非法标本表名: {table}")
            cursor.execute(f"SELECT COUNT(*) AS c FROM {table} WHERE AuditStatus = 'Approved'")
            return cursor.fetchone()['c']
        return [
            {'type': 'herbarium', 'label': '腊叶标本', 'count': _count('herbarium_specimen')},
            {'type': 'material', 'label': '药材标本', 'count': _count('material_specimen')},
            {'type': 'resin', 'label': '滴胶标本', 'count': _count('resin_specimen')},
        ]
    except Exception as e:
        current_app.logger.error(f"标本类型统计失败: {e}")
        return []
    finally:
        cursor.close()
        conn.close()


def get_submission_trend(months=6):
    """近 N 个月录入趋势（3.0 统计中心折线图）"""
    conn = get_db_connection()
    if not conn:
        return []
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT DATE_FORMAT(CollectionDate, '%Y-%m') AS ym, COUNT(*) AS c
            FROM herbarium_specimen
            WHERE CollectionDate IS NOT NULL
            GROUP BY ym ORDER BY ym ASC LIMIT %s
        """, (months,))
        rows = cursor.fetchall()
        return [{'month': r['ym'], 'count': r['c']} for r in rows]
    except Exception as e:
        current_app.logger.error(f"录入趋势统计失败: {e}")
        return []
    finally:
        cursor.close()
        conn.close()


def delete_specimen(type, id):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        deleted = 0
        if type == 'herbarium':
            cursor.execute("DELETE FROM collection_record WHERE SpecimenID = %s", (id,))
            cursor.execute("DELETE FROM herbarium_specimen WHERE SpecimenID = %s", (id,))
            deleted = cursor.rowcount
        elif type == 'material':
            cursor.execute("DELETE FROM material_specimen WHERE MaterialID = %s", (id,))
            deleted = cursor.rowcount
        elif type == 'resin':
            cursor.execute("DELETE FROM resin_specimen WHERE ResinID = %s", (id,))
            deleted = cursor.rowcount

        conn.commit()
        return deleted > 0
    except Exception as e:
        current_app.logger.error(f"删除失败: {e}")
        conn.rollback()
        return False
    finally:
        cursor.close()
        conn.close()

def get_user_submissions(user_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        sql_h = """
            SELECT h.SpecimenID as ID, p.ChineseName as Name, 'herbarium' as Type, 
                   h.AuditStatus, h.CollectionDate as Date
            FROM herbarium_specimen h
            JOIN plant_species p ON h.PlantID = p.PlantID
            WHERE h.EntryUserID = %s
            ORDER BY h.AuditTime DESC, h.CollectionDate DESC
        """
        cursor.execute(sql_h, (user_id,))
        items = cursor.fetchall()
        
        sql_m = """
            SELECT m.MaterialID as ID, m.MedicineName as Name, 'material' as Type,
                   m.AuditStatus, 'N/A' as Date
            FROM material_specimen m
            WHERE m.EntryUserID = %s
            ORDER BY m.AuditTime DESC
        """
        cursor.execute(sql_m, (user_id,))
        items.extend(cursor.fetchall())

        sql_r = """
            SELECT r.ResinID as ID, r.ResinName as Name, 'resin' as Type,
                   r.AuditStatus, 'N/A' as Date
            FROM resin_specimen r
            WHERE r.EntryUserID = %s
            ORDER BY r.AuditTime DESC
        """
        cursor.execute(sql_r, (user_id,))
        items.extend(cursor.fetchall())

        return items
    finally:
        cursor.close()
        conn.close()

# 
def update_herbarium(id, data):
    conn = get_db_connection()
    if not conn:
        return False
    cursor = conn.cursor()
    try:
        sql = """UPDATE herbarium_specimen
                 SET CollectorID=%s, CollectionDate=%s, Location=%s, Altitude=%s, Habitat=%s,
                     Identifier=%s, IdentifyDate=%s, MedicinalName=%s, MedicinalPart=%s, SpecimenCount=%s, Usage_Text=%s,
                     Source=%s, PhysicalLocation=%s, VideoURL=%s, AuditStatus='Pending'"""
        params = [
            data.get('collector_id', ''), data['date'], data['location'], data['altitude'], data['habitat'],
            data.get('identifier'), data.get('identify_date'), data.get('medicinal_name'), data.get('medicinal_part'), data.get('count'),
            data.get('usage'), data.get('source'), data.get('physical_location', '暂无'),
            data.get('video_url')
        ]

        if data.get('image_path'):
            sql += ", ImagePath=%s"
            params.append(data['image_path'])

        sql += " WHERE SpecimenID=%s"
        params.append(id)
        cursor.execute(sql, tuple(params))
        if data.get('collectors') is not None:
            cursor.execute("DELETE FROM collection_record WHERE SpecimenID = %s", (id,))
            names = data.get('collectors', '').replace('，', ',').split(',')
            for name in names:
                name = name.strip()
                if not name: continue
                cursor.execute("SELECT CollectorID FROM historical_collector WHERE Name=%s", (name,))
                row = cursor.fetchone()
                if row: c_id = row[0]
                else:
                    cursor.execute("INSERT INTO historical_collector (Name) VALUES (%s)", (name,))
                    c_id = cursor.lastrowid
                cursor.execute("INSERT INTO collection_record (SpecimenID, CollectorID) VALUES (%s,%s)", (id, c_id))
        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"更新腊叶标本失败: {e}")
        conn.rollback()
        return False
    finally:
        cursor.close()
        conn.close()


def update_resin(id, data):
    """更新滴胶标本（不重新上传图片时）"""
    conn = get_db_connection()
    if not conn:
        return False
    cursor = conn.cursor()
    try:
        sql = """UPDATE resin_specimen
                 SET CollectorID=%s, ResinName=%s, MedicinalName=%s, MedicinalPart=%s, SpecimenCount=%s, Usage_Text=%s, Category=%s, Efficacy=%s, Source=%s,
                     Habitat=%s, Altitude=%s, Identifier=%s, IdentifyDate=%s, PhysicalLocation=%s, VideoURL=%s, AuditStatus='Pending'"""
        params = [
            data.get('collector_id', ''), data['resin_name'], data.get('medicinal_name'), data.get('medicinal_part'), data.get('count'), data.get('usage'), data['category'], data['efficacy'],
            data['source'], data.get('habitat'), data.get('altitude'), data.get('identifier'), data.get('identify_date'), data.get('physical_location', '暂无'),
            data.get('video_url')
        ]

        if data.get('image_path'):
            sql += ", ImagePath=%s"
            params.append(data['image_path'])

        sql += " WHERE ResinID=%s"
        params.append(id)

        cursor.execute(sql, tuple(params))
        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"更新滴胶标本失败: {e}")
        conn.rollback()
        return False
    finally:
        cursor.close()
        conn.close()


def update_material(id, data):
    conn = get_db_connection()
    if not conn:
        return False
    cursor = conn.cursor()
    try:
        sql = """UPDATE material_specimen
                 SET CollectorID=%s, MedicineName=%s, MedicinalName=%s, MedicinalPart=%s, SpecimenCount=%s, Usage_Text=%s, Category=%s, Efficacy=%s, Source=%s,
                     PhysicalLocation=%s, VideoURL=%s, AuditStatus='Pending'"""
        params = [
            data.get('collector_id', ''), data['medicine_name'], data.get('medicinal_name'), data.get('medicinal_part'), data.get('count'), data.get('usage'), data['category'], data['efficacy'],
            data['source'], data.get('physical_location', '暂无'),
            data.get('video_url')
        ]

        if data.get('image_path'):
            sql += ", ImagePath=%s"
            params.append(data['image_path'])

        sql += " WHERE MaterialID=%s"
        params.append(id)
        
        cursor.execute(sql, tuple(params))
        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"更新药材标本失败: {e}")
        conn.rollback()
        return False
    finally:
        cursor.close()
        conn.close()


# 

def get_user_profile(user_id):
    """获取用户完整资料"""
    conn = get_db_connection()
    if not conn:
        return None
    cursor = conn.cursor(dictionary=True)
    try:
        sql = """
            SELECT UserID, Username, RealName, Role, Avatar, Bio, Gender, 
                   Phone, Email, JoinDate, LastLogin, Theme
            FROM sys_user 
            WHERE UserID = %s
        """
        cursor.execute(sql, (user_id,))
        user = cursor.fetchone()
        
        # 获取用户统计
        if user:
            stats = get_user_statistics(user_id)
            user['Stats'] = stats
            
        return user
    finally:
        cursor.close()
        conn.close()

def update_user_profile(user_id, data):
    """更新用户资料"""
    conn = get_db_connection()
    if not conn:
        return False
    cursor = conn.cursor()
    try:
        # 动态构建更新语句
        update_fields = []
        params = []
        
        allowed_fields = ['Bio', 'Gender', 'Phone', 'Email', 'Theme']
        for field in allowed_fields:
            if field in data and data[field] is not None:
                update_fields.append(f"{field} = %s")
                params.append(data[field])
        
        if not update_fields:
            return True  # 没有要更新的字段
            
        sql = f"UPDATE sys_user SET {', '.join(update_fields)} WHERE UserID = %s"
        params.append(user_id)
        
        cursor.execute(sql, tuple(params))
        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"更新用户资料失败: {e}")
        conn.rollback()
        return False
    finally:
        cursor.close()
        conn.close()

def update_user_avatar(user_id, avatar_path):
    """更新用户头像"""
    conn = get_db_connection()
    if not conn:
        return False
    cursor = conn.cursor()
    try:
        cursor.execute(
            "UPDATE sys_user SET Avatar = %s WHERE UserID = %s",
            (avatar_path, user_id)
        )
        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"更新头像失败: {e}")
        conn.rollback()
        return False
    finally:
        cursor.close()
        conn.close()

def get_user_statistics(user_id):
    """获取用户统计信息"""
    conn = get_db_connection()
    if not conn:
        return {}
    cursor = conn.cursor(dictionary=True)
    try:
        stats = {}
        
        # 1. 提交总数
        cursor.execute("""
            SELECT 
                COUNT(*) as total,
                SUM(CASE WHEN AuditStatus = 'Approved' THEN 1 ELSE 0 END) as approved,
                SUM(CASE WHEN AuditStatus = 'Pending' THEN 1 ELSE 0 END) as pending,
                SUM(CASE WHEN AuditStatus = 'Rejected' THEN 1 ELSE 0 END) as rejected
            FROM (
                SELECT AuditStatus FROM herbarium_specimen WHERE EntryUserID = %s
                UNION ALL
                SELECT AuditStatus FROM material_specimen WHERE EntryUserID = %s
            ) as all_specimens
        """, (user_id, user_id))
        sub_stats = cursor.fetchone()
        stats.update(sub_stats)
        
        # 2. 采集天数（仅腊叶标本）
        cursor.execute("""
            SELECT COUNT(DISTINCT CollectionDate) as collection_days
            FROM herbarium_specimen 
            WHERE EntryUserID = %s AND CollectionDate IS NOT NULL
        """, (user_id,))
        days = cursor.fetchone()
        stats['collection_days'] = days['collection_days'] if days else 0
        
        # 3. 首次提交和最近提交
        cursor.execute("""
            SELECT MIN(CollectionDate) as first_submission,
                   MAX(CollectionDate) as last_submission
            FROM herbarium_specimen 
            WHERE EntryUserID = %s
        """, (user_id,))
        dates = cursor.fetchone()
        stats['first_submission'] = dates['first_submission']
        stats['last_submission'] = dates['last_submission']
        
        # 4. 评论数量（如果有评论表）
        # 暂时设为0，等加了评论功能再实现
        
        return stats
    except Exception as e:
        current_app.logger.error(f"获取用户统计失败: {e}")
        return {}
    finally:
        cursor.close()
        conn.close()

def update_last_login(user_id):
    """更新最后登录时间"""
    conn = get_db_connection()
    if not conn:
        return
    cursor = conn.cursor()
    try:
        cursor.execute(
            "UPDATE sys_user SET LastLogin = NOW() WHERE UserID = %s",
            (user_id,)
        )
        conn.commit()
    finally:
        cursor.close()
        conn.close()


def update_user_password(user_id, hashed_password):
    """更新用户密码（存储哈希后的密码）"""
    conn = get_db_connection()
    if not conn:
        return False
    cursor = conn.cursor()
    try:
        cursor.execute(
            "UPDATE sys_user SET Password = %s WHERE UserID = %s",
            (hashed_password, user_id)
        )
        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"更新密码失败: {e}")
        conn.rollback()
        return False
    finally:
        cursor.close()
        conn.close()

# 

def advanced_search_specimens(params):
    """
    高级搜索标本
    params 包含：
    - keyword: 关键词
    - type: 类型 ('all', 'herbarium', 'material', 'resin')
    - family: 科名
    - location: 采集地点
    - altitude_min: 最小海拔
    - altitude_max: 最大海拔
    - year_from: 起始年份
    - year_to: 结束年份
    - status: 审核状态 (仅教师/管理员可用)
    - sort_by: 排序字段
    - sort_order: 排序方式 ('asc', 'desc')
    - page: 页码
    - per_page: 每页数量
    """
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        from flask_login import current_user  # 顶部引入，避免 type 缺省时下方引用未绑定
        is_staff = getattr(current_user, 'role', None) in ('Teacher', 'Admin')  # 匿名用户无 role，容错
        results = []
        params_list = []

        # 基础查询条件
        base_conditions = []
        
        # 关键词搜索
        keyword = None
        pinyin_kw = None
        if params.get('keyword'):
            keyword = f"%{params['keyword']}%"
            # 纯字母输入视为拼音，匹配 Pinyin/PinyinInitials/LatinName
            if params['keyword'].strip().isascii():
                pinyin_kw = f"%{params['keyword'].strip().lower()}%"

        # 排序参数（各类型分支共用，提到顶部避免仅查单一类型时未定义）
        sort_field = params.get('sort_by', 'date')
        sort_order = 'DESC' if params.get('sort_order', 'desc').upper() == 'DESC' else 'ASC'
        allowed_sort_fields = {'name': 'p.ChineseName', 'date': 'h.CollectionDate', 'altitude': 'h.Altitude'}
        order_col = allowed_sort_fields.get(sort_field, 'h.CollectionDate')

        # 根据类型分别查询
        if params.get('type') in ['all', 'herbarium']:
            herb_conditions = base_conditions.copy()
            herb_params = []
            
            sql_h = """
                SELECT 
                    h.SpecimenID as id, 
                    h.ImagePath, 
                    p.ChineseName as title,
                    p.LatinName as subtitle,
                    p.LatinNameAuthority as subtitle_authority,
                    p.Family,
                    h.Location,
                    h.Altitude,
                    h.CollectionDate,
                    'herbarium' as type,
                    '腊叶标本' as type_label,
                    h.AuditStatus
                FROM herbarium_specimen h
                JOIN plant_species p ON h.PlantID = p.PlantID
                WHERE 1=1
            """
            
            if params.get('keyword'):
                sql_h += """ AND (
                    p.ChineseName LIKE %s OR
                    p.LatinName LIKE %s OR
                    p.Family LIKE %s OR
                    h.Usage_Text LIKE %s OR
                    h.Location LIKE %s OR
                    h.MedicinalName LIKE %s
                )"""
                herb_params.extend([keyword] * 6)
                if pinyin_kw:
                    sql_h += " OR p.Pinyin LIKE %s OR p.PinyinInitials LIKE %s"
                    herb_params.extend([pinyin_kw, pinyin_kw])
            
            if params.get('family') and params['family'] != 'all':
                sql_h += " AND p.Family = %s"
                herb_params.append(params['family'])
            
            if params.get('location') and params['location'] != 'all':
                sql_h += " AND h.Location LIKE %s"
                herb_params.append(f"%{params['location']}%")
            
            if params.get('altitude_min'):
                sql_h += " AND h.Altitude >= %s"
                herb_params.append(params['altitude_min'])
            
            if params.get('altitude_max'):
                sql_h += " AND h.Altitude <= %s"
                herb_params.append(params['altitude_max'])
            
            if params.get('year_from'):
                sql_h += " AND YEAR(h.CollectionDate) >= %s"
                herb_params.append(params['year_from'])
            
            if params.get('year_to'):
                sql_h += " AND YEAR(h.CollectionDate) <= %s"
                herb_params.append(params['year_to'])
            
            # 非教师/管理员只能看到已通过的
            if not is_staff:
                sql_h += " AND h.AuditStatus = 'Approved'"
            elif params.get('status') and params['status'] != 'all':
                sql_h += " AND h.AuditStatus = %s"
                herb_params.append(params['status'])
            
            # 排序（白名单防注入）
            sql_h += f" ORDER BY {order_col} {sort_order}"
            
            cursor.execute(sql_h, tuple(herb_params) if herb_params else None)
            results.extend(cursor.fetchall())
        
        if params.get('type') in ['all', 'material']:
            # 类似地查询药材标本
            mat_conditions = base_conditions.copy()
            mat_params = []
            
            sql_m = """
                SELECT 
                    m.MaterialID as id, 
                    m.ImagePath, 
                    m.MedicineName as title, 
                    m.Efficacy as subtitle,
                    p.Family,
                    m.Category,
                    m.Source,
                    'material' as type, 
                    '药材标本' as type_label,
                    m.AuditStatus
                FROM material_specimen m
                JOIN plant_species p ON m.PlantID = p.PlantID
                WHERE 1=1
            """
            
            if params.get('keyword'):
                sql_m += """ AND (
                    m.MedicineName LIKE %s OR
                    m.Efficacy LIKE %s OR
                    p.ChineseName LIKE %s OR
                    p.Family LIKE %s OR
                    m.Category LIKE %s
                )"""
                mat_params.extend([keyword] * 5)
                if pinyin_kw:
                    sql_m += " OR p.Pinyin LIKE %s OR p.PinyinInitials LIKE %s"
                    mat_params.extend([pinyin_kw, pinyin_kw])
            
            if params.get('family') and params['family'] != 'all':
                sql_m += " AND p.Family = %s"
                mat_params.append(params['family'])
            
            if params.get('category') and params['category'] != 'all':
                sql_m += " AND m.Category = %s"
                mat_params.append(params['category'])
            
            # 非教师/管理员只能看到已通过的
            if not is_staff:
                sql_m += " AND m.AuditStatus = 'Approved'"
            elif params.get('status') and params['status'] != 'all':
                sql_m += " AND m.AuditStatus = %s"
                mat_params.append(params['status'])
            
            # 排序
            if sort_field == 'name':
                sql_m += f" ORDER BY m.MedicineName {sort_order}"
            else:
                sql_m += " ORDER BY m.MaterialID DESC"
            
            cursor.execute(sql_m, tuple(mat_params) if mat_params else None)
            results.extend(cursor.fetchall())

        if params.get('type') in ['all', 'resin']:
            # 滴胶标本（3.0 新增检索分支）
            res_params = []
            sql_r = """
                SELECT
                    r.ResinID as id,
                    r.ImagePath,
                    r.ResinName as title,
                    r.Efficacy as subtitle,
                    r.Category,
                    p.Family,
                    p.ChineseName,
                    'resin' as type,
                    '滴胶标本' as type_label,
                    r.AuditStatus
                FROM resin_specimen r
                JOIN plant_species p ON r.PlantID = p.PlantID
                WHERE 1=1
            """

            if params.get('keyword'):
                sql_r += """ AND (
                    r.ResinName LIKE %s OR
                    r.MedicinalName LIKE %s OR
                    r.Usage_Text LIKE %s OR
                    r.Efficacy LIKE %s OR
                    r.Category LIKE %s OR
                    p.ChineseName LIKE %s OR
                    p.Family LIKE %s
                )"""
                res_params.extend([keyword] * 7)
                if pinyin_kw:
                    sql_r += " OR p.Pinyin LIKE %s OR p.PinyinInitials LIKE %s"
                    res_params.extend([pinyin_kw, pinyin_kw])

            if params.get('family') and params['family'] != 'all':
                sql_r += " AND p.Family = %s"
                res_params.append(params['family'])

            if params.get('category') and params['category'] != 'all':
                sql_r += " AND r.Category = %s"
                res_params.append(params['category'])

            # 非教师/管理员只能看到已通过的
            if not is_staff:
                sql_r += " AND r.AuditStatus = 'Approved'"
            elif params.get('status') and params['status'] != 'all':
                sql_r += " AND r.AuditStatus = %s"
                res_params.append(params['status'])

            # 排序
            if sort_field == 'name':
                sql_r += f" ORDER BY r.ResinName {sort_order}"
            else:
                sql_r += " ORDER BY r.ResinID DESC"

            cursor.execute(sql_r, tuple(res_params) if res_params else None)
            results.extend(cursor.fetchall())

        # 记录搜索历史（如果用户已登录）
        if params.get('keyword') and current_user and current_user.is_authenticated:
            record_search_history(current_user.id, params['keyword'], len(results), params.get('type', 'all'))
        
        return results
    finally:
        cursor.close()
        conn.close()


def build_pinyin_index():
    """回填 plant_species 的 Pinyin / PinyinInitials 列（拼音搜索用）

    Pinyin 为无声调全拼（如 红景天 -> hongjingtian），
    PinyinInitials 为首字母（如 hjt）。依赖 pypinyin，未安装时跳过不报错。
    """
    try:
        from pypinyin import lazy_pinyin
    except ImportError:
        current_app.logger.info('[models] pypinyin 未安装，跳过拼音索引回填')
        return 0
    conn = get_db_connection()
    if not conn:
        return 0
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT PlantID, ChineseName FROM plant_species")
        rows = cursor.fetchall()
        updated = 0
        for pid, name in rows:
            if not name:
                continue
            syls = [s for s in lazy_pinyin(name)]
            pinyin = ''.join(syls)
            initials = ''.join(s[0] for s in syls if s)
            cursor.execute(
                "UPDATE plant_species SET Pinyin=%s, PinyinInitials=%s WHERE PlantID=%s",
                (pinyin, initials, pid))
            updated += 1
        conn.commit()
        return updated
    except Exception as e:
        current_app.logger.info(f"[models] build_pinyin_index error: {e}")
        conn.rollback()
        return 0
    finally:
        cursor.close()
        conn.close()

def record_search_history(user_id, keyword, result_count, search_type='all'):
    """记录用户搜索历史"""
    conn = get_db_connection()
    if not conn:
        return
    cursor = conn.cursor()
    try:
        # 记录到 search_history
        cursor.execute("""
            INSERT INTO search_history (UserID, Keyword, ResultCount, SearchType)
            VALUES (%s, %s, %s, %s)
        """, (user_id, keyword, result_count, search_type))
        
        # 更新热门搜索词
        cursor.execute("""
            INSERT INTO hot_search_terms (Keyword, SearchCount)
            VALUES (%s, 1)
            ON DUPLICATE KEY UPDATE
            SearchCount = SearchCount + 1,
            LastSearched = CURRENT_TIMESTAMP
        """, (keyword,))
        
        conn.commit()
    except Exception as e:
        current_app.logger.error(f"记录搜索历史失败: {e}")
        conn.rollback()
    finally:
        cursor.close()
        conn.close()

def get_search_history(user_id, limit=10):
    """获取用户的搜索历史"""
    conn = get_db_connection()
    if not conn:
        return []
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT Keyword, SearchTime, ResultCount, SearchType
            FROM search_history
            WHERE UserID = %s
            ORDER BY SearchTime DESC
            LIMIT %s
        """, (user_id, limit))
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()

def get_hot_search_terms(limit=10):
    """获取热门搜索词"""
    conn = get_db_connection()
    if not conn:
        return []
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT Keyword, SearchCount
            FROM hot_search_terms
            ORDER BY SearchCount DESC, LastSearched DESC
            LIMIT %s
        """, (limit,))
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()

def get_search_filters():
    """获取所有筛选选项"""
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        filters = {
            'families': [],
            'locations': [],
            'categories': [],
            'years': []
        }
        
        # 科名
        cursor.execute("SELECT DISTINCT Family FROM plant_species WHERE Family IS NOT NULL AND Family != '' ORDER BY Family")
        filters['families'] = [r['Family'] for r in cursor.fetchall()]
        
        # 采集地点
        cursor.execute("SELECT DISTINCT Location FROM herbarium_specimen WHERE Location IS NOT NULL AND Location != '' ORDER BY Location")
        filters['locations'] = [r['Location'] for r in cursor.fetchall()]
        
        # 药材分类
        cursor.execute("SELECT DISTINCT Category FROM material_specimen WHERE Category IS NOT NULL AND Category != '' ORDER BY Category")
        filters['categories'] = [r['Category'] for r in cursor.fetchall()]
        
        # 年份范围
        cursor.execute("SELECT MIN(YEAR(CollectionDate)) as min_year, MAX(YEAR(CollectionDate)) as max_year FROM herbarium_specimen")
        year_range = cursor.fetchone()
        if year_range['min_year']:
            filters['min_year'] = year_range['min_year']
            filters['max_year'] = year_range['max_year']
        else:
            filters['min_year'] = 2000
            filters['max_year'] = 2026
        
        return filters
    finally:
        cursor.close()
        conn.close()


def get_plant_intro(plant_name, family, latin_name):
    """获取植物简介信息（内部百科）"""
    conn = get_db_connection()
    if not conn:
        return None
    cursor = conn.cursor(dictionary=True)
    try:
        # 先从 plant_species 表查询详细信息
        sql = """
            SELECT p.*,
                   (SELECT COUNT(*) FROM herbarium_specimen h WHERE h.PlantID = p.PlantID AND h.AuditStatus = 'Approved') as herbarium_count,
                   (SELECT COUNT(*) FROM material_specimen m WHERE m.PlantID = p.PlantID AND m.AuditStatus = 'Approved') as material_count
            FROM plant_species p
            WHERE p.ChineseName = %s OR p.LatinName = %s
            LIMIT 1
        """
        cursor.execute(sql, (plant_name, latin_name))
        plant = cursor.fetchone()
        
        if not plant and family:
            # 如果没找到精确匹配，尝试按科名找代表植物
            sql = """
                SELECT p.*,
                       (SELECT COUNT(*) FROM herbarium_specimen h WHERE h.PlantID = p.PlantID AND h.AuditStatus = 'Approved') as herbarium_count,
                       (SELECT COUNT(*) FROM material_specimen m WHERE m.PlantID = p.PlantID AND m.AuditStatus = 'Approved') as material_count
                FROM plant_species p
                WHERE p.Family = %s
                ORDER BY p.ChineseName
                LIMIT 1
            """
            cursor.execute(sql, (family,))
            plant = cursor.fetchone()
        
        return plant
    except Exception as e:
        current_app.logger.error(f"获取植物简介失败: {e}")
        return None
    finally:
        cursor.close()
        conn.close()


# ==================== 标本多媒体（学生上传多图/视频） ====================

def insert_specimen_photo(specimen_type, specimen_id, image_path, caption, user_id, auto_approve=False):
    """学生上传标本附加照片，状态为待审核。教师/管理员自动通过。"""
    conn = get_db_connection()
    if not conn:
        return False
    cursor = conn.cursor()
    try:
        status = 1 if auto_approve else 0
        audit_user = user_id if auto_approve else None
        audit_time = 'NOW()' if auto_approve else None
        if auto_approve:
            cursor.execute("""
                INSERT INTO specimen_photos (specimen_type, specimen_id, image_path, caption, status, entry_user_id, audit_user_id, audit_time)
                VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
            """, (specimen_type, specimen_id, image_path, caption, status, user_id, audit_user))
        else:
            cursor.execute("""
                INSERT INTO specimen_photos (specimen_type, specimen_id, image_path, caption, status, entry_user_id)
                VALUES (%s, %s, %s, %s, 0, %s)
            """, (specimen_type, specimen_id, image_path, caption, user_id))
        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"上传标本照片失败: {e}")
        conn.rollback()
        return False
    finally:
        cursor.close()
        conn.close()


def insert_specimen_video(specimen_type, specimen_id, video_url, external_url, cover_image, title, user_id, auto_approve=False):
    """学生上传标本附加视频，状态为待审核。教师/管理员自动通过。"""
    conn = get_db_connection()
    if not conn:
        return False
    cursor = conn.cursor()
    try:
        status = 1 if auto_approve else 0
        if auto_approve:
            cursor.execute("""
                INSERT INTO specimen_videos (specimen_type, specimen_id, video_url, external_url, cover_image, title, status, entry_user_id, audit_user_id, audit_time)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
            """, (specimen_type, specimen_id, video_url, external_url, cover_image, title, status, user_id, user_id))
        else:
            cursor.execute("""
                INSERT INTO specimen_videos (specimen_type, specimen_id, video_url, external_url, cover_image, title, status, entry_user_id)
                VALUES (%s, %s, %s, %s, %s, %s, 0, %s)
            """, (specimen_type, specimen_id, video_url, external_url, cover_image, title, user_id))
        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"上传标本视频失败: {e}")
        conn.rollback()
        return False
    finally:
        cursor.close()
        conn.close()


def get_specimen_photos(specimen_type, specimen_id, include_pending=False):
    """获取标本关联照片（默认只返回已通过的）"""
    conn = get_db_connection()
    if not conn:
        return []
    cursor = conn.cursor(dictionary=True)
    try:
        if include_pending:
            cursor.execute("""
                SELECT * FROM specimen_photos
                WHERE specimen_type=%s AND specimen_id=%s AND status != 2
                ORDER BY sort_order ASC, id DESC
            """, (specimen_type, specimen_id))
        else:
            cursor.execute("""
                SELECT * FROM specimen_photos
                WHERE specimen_type=%s AND specimen_id=%s AND status=1
                ORDER BY sort_order ASC, id DESC
            """, (specimen_type, specimen_id))
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()


def get_specimen_videos(specimen_type, specimen_id, include_pending=False):
    """获取标本关联视频（默认只返回已通过的）"""
    conn = get_db_connection()
    if not conn:
        return []
    cursor = conn.cursor(dictionary=True)
    try:
        if include_pending:
            cursor.execute("""
                SELECT * FROM specimen_videos
                WHERE specimen_type=%s AND specimen_id=%s AND status != 2
                ORDER BY sort_order ASC, id DESC
            """, (specimen_type, specimen_id))
        else:
            cursor.execute("""
                SELECT * FROM specimen_videos
                WHERE specimen_type=%s AND specimen_id=%s AND status=1
                ORDER BY sort_order ASC, id DESC
            """, (specimen_type, specimen_id))
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()


def get_pending_specimen_media():
    """查询所有待审核的标本多媒体（照片+视频）"""
    conn = get_db_connection()
    if not conn:
        return [], []
    cursor = conn.cursor(dictionary=True)
    try:
        # 待审照片
        cursor.execute("""
            SELECT sp.*, u.RealName as submitter_name
            FROM specimen_photos sp
            LEFT JOIN sys_user u ON sp.entry_user_id = u.UserID
            WHERE sp.status = 0
            ORDER BY sp.created_at DESC
        """)
        pending_photos = cursor.fetchall()

        # 待审视频
        cursor.execute("""
            SELECT sv.*, u.RealName as submitter_name
            FROM specimen_videos sv
            LEFT JOIN sys_user u ON sv.entry_user_id = u.UserID
            WHERE sv.status = 0
            ORDER BY sv.created_at DESC
        """)
        pending_videos = cursor.fetchall()

        return pending_photos, pending_videos
    finally:
        cursor.close()
        conn.close()


def audit_specimen_media(media_type, media_id, action, user_id):
    """审核标本多媒体（photo/video）"""
    conn = get_db_connection()
    if not conn:
        return False
    cursor = conn.cursor()
    try:
        new_status = 1 if action == 'approve' else 2
        table = 'specimen_photos' if media_type == 'photo' else 'specimen_videos'
        # 白名单校验：表名为内部硬编码常量，防止 SQL 注入
        if table not in {'specimen_photos', 'specimen_videos'}:
            raise ValueError(f"非法媒体表名: {table}")
        cursor.execute(f"""
            UPDATE {table}
            SET status=%s, audit_user_id=%s, audit_time=NOW()
            WHERE id=%s
        """, (new_status, user_id, media_id))
        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"审核标本多媒体失败: {e}")
        conn.rollback()
        return False
    finally:
        cursor.close()
        conn.close()


# ==================== 红军本草植物媒体（标本照片/视频） ====================

def insert_redarmy_media(plant_key, plant_name, media_type, file_path=None, external_url=None,
                         cover_image=None, caption=None, user_id=None, auto_approve=False):
    """红军本草详情页上传标本照片/视频。管理员/教师自动通过，学生待审核。"""
    conn = get_db_connection()
    if not conn:
        return False
    cursor = conn.cursor()
    try:
        status = 1 if auto_approve else 0
        audit_user = user_id if auto_approve else None
        if auto_approve:
            cursor.execute("""
                INSERT INTO redarmy_plant_media
                    (plant_key, plant_name, media_type, file_path, external_url, cover_image,
                     caption, status, entry_user_id, audit_user_id, audit_time)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,NOW())
            """, (plant_key, plant_name, media_type, file_path, external_url, cover_image,
                  caption, status, user_id, audit_user))
        else:
            cursor.execute("""
                INSERT INTO redarmy_plant_media
                    (plant_key, plant_name, media_type, file_path, external_url, cover_image,
                     caption, status, entry_user_id)
                VALUES (%s,%s,%s,%s,%s,%s,%s,0,%s)
            """, (plant_key, plant_name, media_type, file_path, external_url, cover_image,
                  caption, user_id))
        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"上传红军本草媒体失败: {e}")
        conn.rollback()
        return False
    finally:
        cursor.close()
        conn.close()


def get_redarmy_media(plant_key, include_pending=False):
    """获取红军本草植物媒体（默认只返回已通过的 status=1）"""
    conn = get_db_connection()
    if not conn:
        return []
    cursor = conn.cursor(dictionary=True)
    try:
        if include_pending:
            cursor.execute("""
                SELECT * FROM redarmy_plant_media
                WHERE plant_key=%s AND status != 2
                ORDER BY media_type, id DESC
            """, (plant_key,))
        else:
            cursor.execute("""
                SELECT * FROM redarmy_plant_media
                WHERE plant_key=%s AND status=1
                ORDER BY media_type, id DESC
            """, (plant_key,))
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()


def get_pending_redarmy_media():
    """查询所有待审核的红军本草植物媒体"""
    conn = get_db_connection()
    if not conn:
        return []
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT rm.*, u.RealName as submitter_name
            FROM redarmy_plant_media rm
            LEFT JOIN sys_user u ON rm.entry_user_id = u.UserID
            WHERE rm.status = 0
            ORDER BY rm.created_at DESC
        """)
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()


def audit_redarmy_media(media_id, action, user_id):
    """审核红军本草植物媒体"""
    conn = get_db_connection()
    if not conn:
        return False
    cursor = conn.cursor()
    try:
        new_status = 1 if action == 'approve' else 2
        cursor.execute("""
            UPDATE redarmy_plant_media
            SET status=%s, audit_user_id=%s, audit_time=NOW()
            WHERE id=%s
        """, (new_status, user_id, media_id))
        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"审核红军本草媒体失败: {e}")
        conn.rollback()
        return False
    finally:
        cursor.close()
        conn.close()


def get_pending_redarmy_plant_photos():
    """查询所有待审核的红军本草植物照片（redarmy_plant_photos，教师/学生上传）"""
    conn = get_db_connection()
    if not conn:
        return []
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT p.id, p.story_id, p.image_path, p.status, p.created_at,
                   s.title AS story_title, u.RealName AS submitter_name
            FROM redarmy_plant_photos p
            LEFT JOIN redarmy_stories s ON p.story_id = s.id
            LEFT JOIN sys_user u ON p.entry_user_id = u.UserID
            WHERE p.status = 0
            ORDER BY p.created_at DESC
        """)
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()


def audit_redarmy_plant_photo(photo_id, action, user_id):
    """审核红军本草植物照片（approve → status=1 展示；reject → status=2 隐藏）"""
    conn = get_db_connection()
    if not conn:
        return False
    cursor = conn.cursor()
    try:
        new_status = 1 if action == 'approve' else 2
        cursor.execute("UPDATE redarmy_plant_photos SET status=%s WHERE id=%s", (new_status, photo_id))
        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"审核红军本草植物照片失败: {e}")
        conn.rollback()
        return False
    finally:
        cursor.close()
        conn.close()


def get_redarmy_specimen_photos(plant_key, plant_name):
    """按名称匹配标本库中已通过的照片（需求4：标本库有标本照片直接获取）。
    匹配 herbarium_specimen.MedicinalName / material_specimen.MedicineName。
    """
    conn = get_db_connection()
    if not conn:
        return []
    cursor = conn.cursor(dictionary=True)
    try:
        # 标本库中的名称短名（如 甘松、宝兴百合、金露梅）
        # 从 plant_key 提取：key 是短名（甘松），display name 是 两河口·甘松
        candidates = set()
        if plant_key:
            candidates.add(plant_key.strip())
        if plant_name:
            # 从展示名中提取 · 后面的部分
            for part in plant_name.split('·'):
                part = part.strip()
                if part:
                    candidates.add(part)
        results = []
        for cand in candidates:
            if len(cand) < 2:
                continue
            cursor.execute("""
                SELECT SpecimenID as id, MedicinalName as name, ImagePath
                FROM herbarium_specimen
                WHERE MedicinalName=%s AND AuditStatus='Approved' AND ImagePath IS NOT NULL AND ImagePath!=''
                UNION ALL
                SELECT MaterialID as id, MedicineName as name, ImagePath
                FROM material_specimen
                WHERE MedicineName=%s AND AuditStatus='Approved' AND ImagePath IS NOT NULL AND ImagePath!=''
            """, (cand, cand))
            for row in cursor.fetchall():
                if row['ImagePath'] and row['ImagePath'] not in [r['ImagePath'] for r in results]:
                    results.append({'type': 'herbarium' if row['name'] in candidates else 'material',
                                    'id': row['id'], 'name': row['name'], 'image_path': row['ImagePath']})
        return results
    finally:
        cursor.close()
        conn.close()


# ==================== 轮播图学生上传 ====================

def insert_student_banner(image_path, title, user_id):
    """学生上传轮播图，状态为待审核"""
    conn = get_db_connection()
    if not conn:
        return False
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT INTO banners (image_path, title, sort_order, is_active, status, entry_user_id)
            VALUES (%s, %s, 0, 0, 0, %s)
        """, (image_path, title, user_id))
        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"上传轮播图失败: {e}")
        conn.rollback()
        return False
    finally:
        cursor.close()
        conn.close()


def get_pending_banners():
    """查询所有待审核的轮播图"""
    conn = get_db_connection()
    if not conn:
        return []
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT b.*, u.RealName as submitter_name
            FROM banners b
            LEFT JOIN sys_user u ON b.entry_user_id = u.UserID
            WHERE b.status = 0
            ORDER BY b.id DESC
        """)
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()


def audit_banner(banner_id, action, user_id, reject_reason=None):
    """审核轮播图"""
    conn = get_db_connection()
    if not conn:
        return False
    cursor = conn.cursor()
    try:
        if action == 'approve':
            cursor.execute("""
                UPDATE banners
                SET is_active=1, status=1, audit_user_id=%s, audit_time=NOW()
                WHERE id=%s
            """, (user_id, banner_id))
        else:
            cursor.execute("""
                UPDATE banners
                SET status=2, audit_user_id=%s, audit_time=NOW(), reject_reason=%s
                WHERE id=%s
            """, (user_id, reject_reason, banner_id))
        conn.commit()
        return True
    except Exception as e:
        current_app.logger.error(f"审核轮播图失败: {e}")
        conn.rollback()
        return False
    finally:
        cursor.close()
        conn.close()


def get_student_banners(user_id):
    """获取学生自己上传的轮播图"""
    conn = get_db_connection()
    if not conn:
        return []
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT * FROM banners
            WHERE entry_user_id = %s
            ORDER BY id DESC
        """, (user_id,))
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()


__all__ = [
    'User', 'get_user_by_id', 'get_user_by_username', 'add_user',
    'update_user_password', 'update_last_login',
    'get_or_create_plant', 'insert_herbarium', 'insert_material', 'insert_resin',
    'get_herbarium_detail', 'get_material_detail', 'get_resin_detail',
    'get_all_herbarium', 'get_all_materials', 'get_all_resins',
    'get_featured_for_homepage', 'get_homepage_videos',
    'get_pending_items', 'get_pending_videos', 'update_audit_status', 'update_video_audit_status',
    'get_dashboard_stats', 'advanced_search_specimens',
    'delete_specimen', 'get_user_submissions',
    'update_herbarium', 'update_material', 'update_resin',
    'update_rejected_herbarium', 'update_rejected_material', 'update_rejected_resin',
    'get_user_profile', 'update_user_profile', 'update_user_avatar', 'get_user_statistics',
    'get_plant_intro',
    'record_search_history', 'get_search_history', 'get_hot_search_terms', 'get_search_filters',
    'normalize_name', 'get_material_id_by_name', 'get_herbarium_id_by_name',
    'get_specimen_id_by_name', 'get_resin_id_by_name',
    'process_collectors',
    'insert_specimen_photo', 'insert_specimen_video',
    'get_specimen_photos', 'get_specimen_videos',
    'get_pending_specimen_media', 'audit_specimen_media',
    'insert_redarmy_media', 'get_redarmy_media', 'get_pending_redarmy_media',
    'audit_redarmy_media', 'get_pending_redarmy_plant_photos', 'audit_redarmy_plant_photo', 'get_redarmy_specimen_photos',
    'insert_student_banner', 'get_pending_banners', 'audit_banner', 'get_student_banners',
]