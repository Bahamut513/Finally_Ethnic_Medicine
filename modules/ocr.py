"""
OCR识别模块
改进特性：
1. OpenCV 图像预处理（灰度、去噪、二值化、倾斜校正、对比度增强）
2. 多引擎策略：百度OCR（主）→ PaddleOCR（本地备选）
3. 语言模型：模糊匹配已知植物/药材名进行纠错
4. 常见混淆字符替换表
5. 置信度过滤
6. 鲁棒性更强的正则解析
"""
from flask import Blueprint, request, jsonify, current_app
from flask_login import login_required
from .config import Config
import re
import logging
import io

ocr_bp = Blueprint('ocr', __name__)

# 百度OCR客户端（延迟初始化避免阻塞启动）
_baidu_client = None

def get_baidu_client():
    global _baidu_client
    if _baidu_client is None:
        from aip import AipOcr
        _baidu_client = AipOcr(Config.BAIDU_OCR_APP_ID, Config.BAIDU_OCR_API_KEY, Config.BAIDU_OCR_SECRET_KEY)
        current_app.logger.info('百度OCR客户端初始化成功')
    return _baidu_client

# PaddleOCR（延迟初始化）
_paddle_ocr = None

def get_paddle_ocr():
    global _paddle_ocr
    if _paddle_ocr is None:
        try:
            from paddleocr import PaddleOCR
            _paddle_ocr = PaddleOCR(use_angle_cls=True, lang='ch', show_log=False)
            try:
                current_app.logger.info('PaddleOCR 引擎初始化成功')
            except Exception:
                logging.info('PaddleOCR 引擎初始化成功')
        except Exception as e:
            try:
                current_app.logger.warning(f'PaddleOCR 初始化失败（使用纯百度OCR）: {e}')
            except Exception:
                logging.warning(f'PaddleOCR 初始化失败（使用纯百度OCR）: {e}')
            _paddle_ocr = None
    return _paddle_ocr

# 
# 从数据库预加载，运行时由 recognize 接口刷新
_known_plant_names = []
_known_medicine_names = []
_known_families = []

def refresh_known_names():
    """从数据库刷新已知名称词典"""
    global _known_plant_names, _known_medicine_names, _known_families
    try:
        from .database import get_db_connection
        conn = get_db_connection()
        if conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute("SELECT ChineseName FROM plant_species WHERE ChineseName IS NOT NULL AND ChineseName != ''")
            _known_plant_names = [r['ChineseName'] for r in cursor.fetchall()]
            cursor.execute("SELECT DISTINCT MedicineName FROM material_specimen WHERE MedicineName IS NOT NULL AND MedicineName != ''")
            _known_medicine_names = [r['MedicineName'] for r in cursor.fetchall()]
            cursor.execute("SELECT DISTINCT Family FROM plant_species WHERE Family IS NOT NULL AND Family != ''")
            _known_families = [r['Family'] for r in cursor.fetchall()]
            cursor.close()
            conn.close()
            current_app.logger.info(f'名称词典刷新: {len(_known_plant_names)} 植物, {len(_known_medicine_names)} 药材, {len(_known_families)} 科')
    except Exception as e:
        current_app.logger.warning(f'刷新名称词典失败: {e}')

# 中文标点/特殊字符标准化
PUNCTUATION_NORMALIZE = {
    '：': ':',
    '　': ' ',
    '，': ',',
    '。': '.',
    '；': ';',
    '、': ',',
    '（': '(',
    '）': ')',
    '【': '[',
    '】': ']',
    '“': '"',
    '”': '"',
    '‘': "'",
    '’': "'",
}

def apply_char_replacements(text):
    """应用字符替换，处理常见OCR混淆"""
    result = []
    for ch in text:
        # 先标准化标点
        if ch in PUNCTUATION_NORMALIZE:
            ch = PUNCTUATION_NORMALIZE[ch]
        result.append(ch)
    return ''.join(result)

# 
def preprocess_image(image_bytes):
    """
    使用 OpenCV 对图片进行预处理，提升 OCR 识别率。
    步骤：灰度 → 去噪 → 对比度增强 → 二值化 → 倾斜校正
    返回处理后的图片 bytes（JPEG格式）
    """
    import cv2
    import numpy as np
    from PIL import Image

    try:
        # 1. 读取图片
        nparr = np.frombuffer(image_bytes, np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img is None:
            return image_bytes  # 解码失败，返回原图

        h, w = img.shape[:2]
        if h == 0 or w == 0:
            return image_bytes

        # 2. 灰度化
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

        # 3. 去噪（双边滤波保留边缘）
        denoised = cv2.bilateralFilter(gray, 9, 75, 75)

        # 4. 自适应对比度增强（CLAHE）
        clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
        enhanced = clahe.apply(denoised)

        # 5. 锐化（Unsharp Masking）
        blurred = cv2.GaussianBlur(enhanced, (0, 0), 3)
        sharpened = cv2.addWeighted(enhanced, 1.5, blurred, -0.5, 0)

        # 6. 二值化（Otsu 自适应阈值）
        _, binary = cv2.threshold(sharpened, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

        # 7. 形态学操作 - 去除小噪点
        kernel = np.ones((2, 2), np.uint8)
        cleaned = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)
        cleaned = cv2.morphologyEx(cleaned, cv2.MORPH_OPEN, kernel)

        # 8. 倾斜校正（对文档类图片效果显著）
        try:
            coords = np.column_stack(np.where(cleaned > 0))
            if len(coords) > 100:  # 有足够内容才校正
                angle = cv2.minAreaRect(coords)[-1]
                if angle < -45:
                    angle = 90 + angle
                if abs(angle) > 0.5:  # 倾斜>0.5度才旋转
                    center = (w // 2, h // 2)
                    M = cv2.getRotationMatrix2D(center, angle, 1.0)
                    cleaned = cv2.warpAffine(cleaned, M, (w, h),
                                             flags=cv2.INTER_CUBIC,
                                             borderMode=cv2.BORDER_REPLICATE)
        except Exception:
            pass  # 倾斜校正失败不影响主流程

        # 9. 放大图片（小图放大提高识别率）
        if w < 800 or h < 800:
            scale = max(800/w, 800/h)
            cleaned = cv2.resize(cleaned, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)

        # 10. 编码为 JPEG 返回
        success, encoded = cv2.imencode('.jpg', cleaned, [cv2.IMWRITE_JPEG_QUALITY, 95])
        if success:
            return encoded.tobytes()
        return image_bytes
    except Exception as e:
        current_app.logger.warning(f'图像预处理失败，使用原图: {e}')
        return image_bytes

# 
def fuzzy_correct_name(ocr_name, known_list, threshold=0.6):
    """
    模糊匹配：对 OCR 识别出的名称，在已知列表中找最相似的。
    使用编辑距离 + 长度归一化。
    """
    if not ocr_name or not known_list:
        return ocr_name

    ocr_clean = ocr_name.strip().replace(' ', '')
    if not ocr_clean:
        return ocr_name

    # 精确匹配优先
    for known in known_list:
        if ocr_clean == known.replace(' ', ''):
            return known

    # 模糊匹配
    best_score = 0
    best_match = ocr_name

    def levenshtein_ratio(s1, s2):
        """归一化编辑距离相似度"""
        m, n = len(s1), len(s2)
        if m == 0 and n == 0:
            return 1.0
        if m == 0 or n == 0:
            return 0.0
        # 使用动态规划计算编辑距离
        dp = list(range(n + 1))
        for i in range(1, m + 1):
            prev = dp[0]
            dp[0] = i
            for j in range(1, n + 1):
                temp = dp[j]
                if s1[i-1] == s2[j-1]:
                    dp[j] = prev
                else:
                    dp[j] = 1 + min(prev, dp[j], dp[j-1])
                prev = temp
        return 1.0 - dp[n] / max(m, n)

    for known in known_list:
        known_clean = known.replace(' ', '')
        # 优先匹配长度相近的
        if abs(len(ocr_clean) - len(known_clean)) > 3:
            continue
        ratio = levenshtein_ratio(ocr_clean, known_clean)
        # 包含关系加分
        if ocr_clean in known_clean or known_clean in ocr_clean:
            ratio = max(ratio, 0.75)
        if ratio > best_score:
            best_score = ratio
            best_match = known

    if best_score >= threshold:
        return best_match
    return ocr_name

# 
def normalize_ocr_text(text):
    """OCR 识别文本规范化"""
    text = apply_char_replacements(text)
    # 合并多余空格
    text = re.sub(r'\s+', ' ', text)
    # 去掉首尾空格
    text = text.strip()
    return text

def extract_field_value(pattern, text, group=1, default=''):
    """从文本中提取字段值，更鲁棒的模式匹配"""
    m = re.search(pattern, text)
    if m:
        value = m.group(group).strip()
        # 清理连续空格为单个空格（保留拉丁名中的空格）
        value = re.sub(r'\s+', ' ', value)
        return value
    return default

# 
def baidu_ocr_recognize(image_data, options=None):
    """
    调用百度 OCR，带选项和降级策略。
    返回 (ocr_text, words_result, confidence)
    """
    if options is None:
        options = {
            'detect_direction': 'true',
            'probability': 'true',
            'language_type': 'CHN_ENG'
        }

    try:
        # 先尝试高精度版
        res = get_baidu_client().basicAccurate(image_data, options)
        words = res.get('words_result', [])
        if not words:
            res = get_baidu_client().basicGeneral(image_data, options)
            words = res.get('words_result', [])

        if not words:
            return '', [], 0.0

        # 计算平均置信度
        confidences = []
        for item in words:
            if 'probability' in item and 'average' in item['probability']:
                confidences.append(item['probability']['average'])

        avg_confidence = sum(confidences) / len(confidences) if confidences else 0.0
        ocr_text = ' '.join([item['words'] for item in words])
        ocr_text = normalize_ocr_text(ocr_text)

        return ocr_text, words, avg_confidence

    except Exception as e:
        current_app.logger.error(f'百度OCR调用失败: {e}')
        return '', [], 0.0

# 
def paddle_ocr_recognize(image_bytes):
    """使用 PaddleOCR 进行本地识别"""
    try:
        ocr = get_paddle_ocr()
        if ocr is None:
            return '', []

        import numpy as np
        import cv2

        nparr = np.frombuffer(image_bytes, np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img is None:
            return '', []

        result = ocr.ocr(img, cls=True)
        if not result or not result[0]:
            return '', []

        words = []
        for line in result[0]:
            box, (text, confidence) = line
            words.append({'words': text, 'confidence': confidence})

        ocr_text = ' '.join([w['words'] for w in words])
        ocr_text = normalize_ocr_text(ocr_text)

        return ocr_text, words
    except Exception as e:
        current_app.logger.warning(f'PaddleOCR 识别失败: {e}')
        return '', []

# 
def clean_date_str(raw):
    """标准化日期字符串"""
    if not raw:
        return ''
    # 常见日期分隔符统一
    raw = raw.replace('/', '-').replace('.', '-').replace('\\', '-').replace('年', '-').replace('月', '-').replace('日', '')
    # 提取日期模式 YYYY-MM-DD
    m = re.search(r'(\d{4})\s*[-\.]\s*(\d{1,2})\s*[-\.]\s*(\d{1,2})', raw)
    if m:
        return f'{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}'
    # YYYYMMDD
    m = re.search(r'(\d{4})(\d{2})(\d{2})', raw)
    if m:
        return f'{m.group(1)}-{m.group(2)}-{m.group(3)}'
    return raw

def clean_number(raw):
    """提取并标准化数字"""
    if not raw:
        return ''
    m = re.search(r'(\d+)', raw.replace('O', '0').replace('o', '0'))
    if m:
        return m.group(1)
    return ''

def clean_text(raw):
    """清洗文本字段"""
    if not raw:
        return ''
    raw = raw.strip().replace(' ', '').replace('　', '')
    return raw

# 
def parse_herbarium_ocr(text):
    r"""解析腊叶标本OCR文本 — 逐字段正则匹配，\s*处理字段间空格"""
    base_data = {}

    text = text.replace('：', ':').replace('　', ' ').replace('  ', ' ')

    # 所有可能的后续字段标签（用于截断值）
    NF = r'(?:采集号|标本份数|采集人|采集日期|采集地点|生境|海拔|科名|中文名|学名|药材名|药用部位|用途|来源|$)'

    # 采集号
    m = re.search(r'采集号\s*[:：]?\s*([^采集标本]+?)\s*' + NF, text)
    base_data['code'] = m.group(1).strip() if m else ''

    # 标本份数
    m = re.search(r'标本份数\s*[:：]?\s*(\d+)\s*' + NF, text)
    base_data['count'] = m.group(1) if m else ''

    # 采集人
    m = re.search(r'采集人\s*[:：]?\s*(.+?)\s*' + NF, text)
    base_data['collectors'] = m.group(1).strip() if m else ''

    # 采集日期
    m = re.search(r'采集日期\s*[:：]?\s*(.+?)\s*' + NF, text)
    base_data['date'] = clean_date_str(m.group(1)) if m else ''

    # 采集地点
    m = re.search(r'采集地点\s*[:：]?\s*(.+?)\s*' + NF, text)
    base_data['location'] = m.group(1).strip() if m else ''

    # 生境
    m = re.search(r'生境\s*[:：]?\s*(.+?)\s*' + NF, text)
    base_data['habitat'] = m.group(1).strip() if m else ''

    # 海拔
    m = re.search(r'海拔\s*[:：]?\s*(\d+)\s*米?\s*' + NF, text)
    base_data['altitude'] = m.group(1).strip() if m else ''

    # 科名
    m = re.search(r'科名\s*[:：]?\s*(.+?)\s*' + NF, text)
    family_raw = m.group(1).strip() if m else ''
    base_data['family'] = fuzzy_correct_name(family_raw, _known_families) if family_raw else ''

    # 中文名
    m = re.search(r'中文名\s*[:：]?\s*(.+?)\s*' + NF, text)
    plant_raw = m.group(1).strip() if m else ''
    base_data['plant_name'] = fuzzy_correct_name(plant_raw, _known_plant_names) if plant_raw else ''

    # 学名
    m = re.search(r'学名\s*[:：]?\s*(.+?)\s*' + NF, text)
    base_data['latin_name'] = m.group(1).strip() if m else ''

    # 药材名
    m = re.search(r'药材名\s*[:：]?\s*(.+?)\s*' + NF, text)
    med_raw = m.group(1).strip() if m else ''
    base_data['medicine_name'] = fuzzy_correct_name(med_raw, _known_medicine_names + _known_plant_names) if med_raw else ''

    # 药用部位
    m = re.search(r'药用部位\s*[:：]?\s*(.+?)\s*' + NF, text)
    base_data['part'] = m.group(1).strip() if m else ''

    # 用途/功效
    m = re.search(r'用途\s*[:：]?\s*(.+?)\s*' + NF, text)
    base_data['efficacy'] = m.group(1).strip() if m else ''

    # 来源
    m = re.search(r'来源\s*[:：]?\s*(.+?)\s*' + NF, text)
    base_data['source'] = m.group(1).strip() if m else ''

    return base_data

def parse_material_ocr(text):
    """解析药材标本OCR文本 — 逐字段正则匹配"""
    base_data = {}

    text = text.replace('：', ':').replace('　', ' ').replace('  ', ' ')

    NF = r'(?:编号|植物名|药材名|拉丁名|科属|功效|来源|$)'

    # 编号
    m = re.search(r'编号\s*[:：]?\s*(.+?)\s*' + NF, text)
    base_data['code'] = m.group(1).strip() if m else ''

    # 植物名
    m = re.search(r'植物名\s*[:：]?\s*(.+?)\s*' + NF, text)
    plant_raw = m.group(1).strip() if m else ''
    base_data['plant_name'] = fuzzy_correct_name(plant_raw, _known_plant_names) if plant_raw else ''

    # 药材名
    m = re.search(r'药材名\s*[:：]?\s*(.+?)\s*' + NF, text)
    med_raw = m.group(1).strip() if m else ''
    base_data['medicine_name'] = fuzzy_correct_name(med_raw, _known_medicine_names + _known_plant_names) if med_raw else ''

    # 拉丁名
    m = re.search(r'拉丁名\s*[:：]?\s*(.+?)\s*' + NF, text)
    base_data['latin_name'] = m.group(1).strip() if m else ''

    # 科属
    m = re.search(r'科属\s*[:：]?\s*(.+?)\s*' + NF, text)
    family_raw = m.group(1).strip() if m else ''
    base_data['family'] = fuzzy_correct_name(family_raw, _known_families) if family_raw else ''

    # 功效
    m = re.search(r'功效\s*[:：]?\s*(.+?)\s*' + NF, text)
    base_data['efficacy'] = m.group(1).strip() if m else ''

    # 来源
    m = re.search(r'来源\s*[:：]?\s*(.+?)\s*' + NF, text)
    base_data['source'] = m.group(1).strip() if m else ''

    return base_data

# 
def map_ocr_data_to_form(base_data, specimen_type):
    """将OCR解析的数据映射为表单字段（字段名与 entry.html 表单 name 一致）"""
    data = {}

    if specimen_type == 'herbarium':
        data['chinese_name'] = base_data.get('plant_name', '')
        data['latin_name'] = base_data.get('latin_name', '')
        data['family'] = base_data.get('family', '')
        data['specimen_id'] = base_data.get('code', '')
        data['count'] = base_data.get('count', '')
        data['collectors'] = base_data.get('collectors', '')
        data['date'] = base_data.get('date', '')
        data['location'] = base_data.get('location', '')
        data['habitat'] = base_data.get('habitat', '')
        data['altitude'] = base_data.get('altitude', '')
        data['medicinal_name'] = base_data.get('medicine_name', '')
        data['usage'] = base_data.get('efficacy', '')
        data['source'] = base_data.get('source', '')
        # 药用部位用 checkbox 形式（name="part"），需特殊处理
        part_value = base_data.get('part', '')
        if part_value:
            data['_part'] = part_value
    elif specimen_type == 'resin':
        # 滴胶标本 — 字段名与 herbarium 统一
        data['chinese_name'] = base_data.get('plant_name', '')
        data['latin_name'] = base_data.get('latin_name', '')
        data['family'] = base_data.get('family', '')
        data['resin_name'] = base_data.get('medicine_name', '')
        data['efficacy'] = base_data.get('efficacy', '')
        data['source'] = base_data.get('source', '')
        data['habitat'] = base_data.get('habitat', '')
        data['altitude'] = base_data.get('altitude', '')
        data['medicinal_name'] = base_data.get('medicine_name', '')
        data['usage'] = base_data.get('efficacy', '')
        # 从功效推断分类
        efficacy = base_data.get('efficacy', '')
        if any(kw in efficacy for kw in ['根', '根茎']):
            data['category'] = '根及根茎类'
        elif any(kw in efficacy for kw in ['花', '花粉']):
            data['category'] = '花类'
        elif any(kw in efficacy for kw in ['叶']):
            data['category'] = '叶类'
        elif any(kw in efficacy for kw in ['果', '实', '种子']):
            data['category'] = '果实种子类'
    else:
        # 药材标本 — 使用统一字段名
        data['chinese_name'] = base_data.get('plant_name', '')
        data['latin_name'] = base_data.get('latin_name', '')
        data['family'] = base_data.get('family', '')
        data['medicine_name'] = base_data.get('medicine_name', '')
        data['efficacy'] = base_data.get('efficacy', '')
        data['source'] = base_data.get('source', '')
        data['material_id'] = base_data.get('code', '')
        # 从功效推断分类
        efficacy = base_data.get('efficacy', '')
        if any(kw in efficacy for kw in ['根', '根茎']):
            data['category'] = '根及根茎类'
        elif any(kw in efficacy for kw in ['花', '花粉']):
            data['category'] = '花类'
        elif any(kw in efficacy for kw in ['叶']):
            data['category'] = '叶类'
        elif any(kw in efficacy for kw in ['果', '实', '种子']):
            data['category'] = '果实种子类'
        else:
            data['category'] = '根及根茎类'  # 默认

    return data


# 
@ocr_bp.route('/ocr/recognize', methods=['POST'])
@login_required
def ocr_recognize():
    """
    处理OCR识别请求（优化版）
    流程：图像预处理 → 百度OCR（主）→ PaddleOCR（备选）→ 文本解析 → 模糊纠错 → 字段映射
    """
    # 每次识别刷新名称词典
    refresh_known_names()

    try:
        if 'image' not in request.files:
            return jsonify({'success': False, 'message': '未上传图片文件'})

        file = request.files['image']
        specimen_type = request.form.get('type', 'material')

        if file.filename == '':
            return jsonify({'success': False, 'message': '图片文件名为空'})

        image_bytes = file.read()
        if len(image_bytes) == 0:
            return jsonify({'success': False, 'message': '上传的图片为空文件'})

        if len(image_bytes) > 10 * 1024 * 1024:
            return jsonify({'success': False, 'message': '图片大小超过10MB，请压缩后上传'})

        # 
        processed_bytes = preprocess_image(image_bytes)
        current_app.logger.info(f'图像预处理完成: 原图 {len(image_bytes)} bytes → 处理后 {len(processed_bytes)} bytes')

        # 
        ocr_text = ''
        words_result = []
        confidence = 0.0
        engine_used = 'none'

        ocr_text, words_result, confidence = baidu_ocr_recognize(processed_bytes)

        # 如果百度OCR结果为空或置信度过低，尝试 PaddleOCR
        if (not ocr_text or confidence < 0.3) and len(image_bytes) > 1024:
            current_app.logger.info('百度OCR置信度偏低，尝试PaddleOCR备用引擎')
            paddle_text, paddle_words = paddle_ocr_recognize(image_bytes)
            if paddle_text and len(paddle_text) > len(ocr_text):
                ocr_text = paddle_text
                words_result = paddle_words
                engine_used = 'paddle'
                current_app.logger.info(f'PaddleOCR识别成功: {len(paddle_words)} 个字段')
            else:
                engine_used = 'baidu' if ocr_text else 'none'
        else:
            engine_used = 'baidu' if ocr_text else 'none'

        current_app.logger.info(f'OCR引擎: {engine_used}, 置信度: {confidence:.2f}, 文本: {ocr_text[:100]}...')

        if not ocr_text:
            return jsonify({'success': False, 'message': 'OCR识别无结果，请确保图片上有清晰的文字信息'})

        #
        base_data = {}
        if specimen_type == 'herbarium' or specimen_type == 'resin':
            # 腊叶标本和滴胶标本都有采集信息字段（生境/海拔/地点等）
            base_data = parse_herbarium_ocr(ocr_text)
        else:
            base_data = parse_material_ocr(ocr_text)

        # 
        data = map_ocr_data_to_form(base_data, specimen_type)

        # 添加元信息
        data['_meta'] = {
            'engine': engine_used,
            'confidence': round(confidence, 3),
            'raw_text_length': len(ocr_text),
            'preprocessed': len(processed_bytes) != len(image_bytes)
        }

        current_app.logger.info(f'OCR提取字段（{specimen_type}）: { {k:v for k,v in data.items() if not k.startswith("_")} }')

        return jsonify({
            'success': True,
            'data': data,
            'type': specimen_type,
            'meta': data['_meta']
        })

    except Exception as e:
        current_app.logger.error(f'OCR识别异常: {str(e)}', exc_info=True)
        return jsonify({'success': False, 'message': f'服务器内部错误：{str(e)}'})
