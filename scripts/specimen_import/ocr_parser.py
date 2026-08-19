# -*- coding: utf-8 -*-
"""
解析「全国中药资源普查标本采集记录表」与「西南民族大学植物采集记录」两种 OCR 文本。
把每张照片的 OCR 结果解析为字段字典。
"""
import re

# 字段标签（长优先，避免 学名/拉丁学名 等子串冲突）
FIELD_LABELS = [
    "采集号", "采集日期", "采集人", "采集地点", "经度", "纬度", "海拔",
    "植被类型", "生活型", "光生态类型", "温度生态类型", "水分生态类型",
    "土壤生态类型", "资源类型", "出现多度", "株高",
    "拉丁学名", "科名", "植物名", "中文名", "别名", "药材名",
    "入药部位", "药用部位", "是否完成鉴定", "鉴定人",
    "标本份数", "生境", "用途", "功效", "学名", "编号",
]

# 单字形态标签：必须后跟冒号（或 括号+冒号），避免误匹配值内部的“叶/花/茎”等单字
SINGLE_CHAR_LABELS = {
    "根": r"根\s*[:：]",
    "茎": r"茎\s*(?:[（(]树皮[）)])?\s*[:：]",
    "叶": r"叶\s*[:：]",
    "花": r"花\s*[:：]",
    "果实": r"果实\s*[:：]",
}

# 标签在文中的正则形态：标签 + 可选 * ＊ 空格 + 必须的冒号
_LABEL_PARTS = [re.escape(L) + r"\s*[＊*]?\s*[:：]" for L in FIELD_LABELS]
_LABEL_PARTS += list(SINGLE_CHAR_LABELS.values())
_LABEL_RE = "|".join(_LABEL_PARTS)


def _match_label(text, pos):
    """在 pos 处识别命中的标签名。"""
    for L in FIELD_LABELS:
        if text.startswith(L, pos):
            return L
    for L, pat in SINGLE_CHAR_LABELS.items():
        m = re.match(pat, text[pos:])
        if m:
            return L
    return None


def split_fields(text):
    """按标签切分文本 → [(label, value)]。返回按出现顺序的列表。"""
    if not text:
        return []
    pattern = re.compile(_LABEL_RE)
    matches = list(pattern.finditer(text))
    if not matches:
        return []
    fields = []
    for i, m in enumerate(matches):
        label = _match_label(text, m.start())
        if label is None:
            continue
        value_start = m.end()
        value_end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        raw = text[value_start:value_end]
        fields.append((label, raw))
    return fields


def clean_value(raw):
    """清理字段值中的 OCR 噪声。"""
    if not raw:
        return ""
    v = raw.replace("|", "").replace("｜", "").replace("*", "").replace("＊", "")
    v = v.replace("_", " ").replace("　", " ")
    v = v.replace("m", "").replace("米", "").replace("M", "")
    v = re.sub(r"\s+", " ", v).strip()
    v = v.strip("：:。.")
    return v


def clean_date(raw):
    """采集日期 → YYYY-MM-DD。处理 2010年_7月26日 / 2010年7月28_日 / 2018年07月17日 等。"""
    if not raw:
        return None
    raw = raw.replace("_", "").replace("＿", "").replace("　", " ")
    # 提取 年月日 数字
    m = re.search(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日?", raw)
    if m:
        return "%04d-%02d-%02d" % (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(r"(\d{4})[-\/.年](\d{1,2})[-\/.月](\d{1,2})", raw)
    if m:
        return "%04d-%02d-%02d" % (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(r"(\d{4})(\d{2})(\d{2})", raw)
    if m:
        return "%s-%s-%s" % (m.group(1), m.group(2), m.group(3))
    return None


def clean_altitude(raw):
    """海拔 → 数字（支持范围 1000-2000）。"""
    if not raw:
        return None
    m = re.search(r"(\d{2,5})\s*[-~至]\s*(\d{2,5})", raw)
    if m:
        return "%s-%s" % (m.group(1), m.group(2))
    m = re.search(r"(\d+(?:\.\d+)?)", raw)
    if m:
        return str(int(float(m.group(1))))
    return None


# 采集人名不应包含的模板/地点/形态/生态/功效词（OCR 常把相邻字段混进采集人）
_TEMPLATE_WORDS = re.compile(
    r"省|市|县|乡|村|镇|州|区|采集|日期|海拔|经度|纬度|植被|生态|标本|药材|药用|"
    r"科名|学名|植物名|植物|别名|中文名|株高|出现|多度|资源|直径|果实|种子|"
    r"草本|灌木|乔木|藤本|野生|栽培|生境|用途|功效|鉴定|编号|份数|记录|调查|小组|"
    r"阳性|阴性|中生|旱生|湿生|沙土|黏土|壤土|水土|温度|水分|光照|耐荫|耐阴|"
    r"根|茎|叶|花|果|芽|瓣|萼|冠|鳞|荚|穗|序|卵形|圆形|披针|钟状|筒状|唇形|"
    r"片状|管状|头状|聚伞|圆锥|总状|伞形|圆锥形|卵状|三角状|条状|长圆|矩圆|"
    r"治|止|祛|补|清|解|除|湿|血|痛|炎|肿|瘀|风湿|调经|活血|化瘀|止痛|利湿|解毒|"
    r"度|℃|LY|://"
)


def _is_name(tok):
    """判断 token 是否像人名：2-4 字纯汉字，且不含模板/地点/形态/功效词。"""
    if not (2 <= len(tok) <= 4):
        return False
    if not re.fullmatch(r"[一-鿿]+", tok):
        return False
    if _TEMPLATE_WORDS.search(tok):
        return False
    return True


def clean_collectors(raw):
    """采集人：按分隔符和空白拆开，只保留像人名的片段，去重保持顺序。"""
    if not raw:
        return ""
    v = clean_value(raw)
    cands = [tok.strip() for tok in re.split(r"[、,，;；\s]+", v) if _is_name(tok.strip())]
    seen, out = set(), []
    for n in cands:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return "、".join(out)


def clean_location(raw):
    """采集地点：去掉表格模板占位符、坐标/海拔等相邻字段残渣。"""
    if not raw:
        return ""
    v = clean_value(raw)
    v = v.replace("省市（州）", "").replace("市（州）", "").replace("（市（州））", "")
    v = v.replace("省市", "").replace("（州）", "")
    v = re.sub(r"^[省市县乡]{1,4}", "", v)  # 去掉前缀模板字
    # 去掉 经度/纬度/海拔/海拨/植被类型 等标签及其后的坐标数字残渣
    v = re.sub(
        r"(经度|纬度|海拔|海拨|植被类型|植被|植被炎型)[（(]?[^）)\s]*[）)]?[：:]?[0-9*Ee°\'\"\.\-\s~,，]*",
        "", v)
    # 独立坐标/海拔数字（≥3 位，可带小数点/星号/单位符号）
    v = re.sub(r"\d{3,}(?:[.*]\d+)*[\'\"°]?", "", v)
    return v.strip()


def clean_latin(raw):
    """拉丁学名：压缩空格。"""
    if not raw:
        return ""
    return re.sub(r"\s+", " ", clean_value(raw)).strip()


def _y_code(text):
    """Y 普查码：Y-01-01-01-231 等。总数字 ≥6 防误配（如 'Y2018'）。"""
    m = re.search(r"[Yy]-?\d{1,2}(?:-?\d{1,2}){2,4}-?\d{1,3}", text)
    if m and len(re.findall(r"\d", m.group(0))) >= 6:
        return m.group(0)
    return ""


def clean_code(raw):
    """从『采集号』标签值提取干净采集号。
    标签下的裸数字也可信（比全文扫描宽松）：返回 数字+可选尾部字母。"""
    if not raw:
        return ""
    v = re.sub(r"\s+", "", clean_value(raw))
    y = _y_code(v)
    if y:
        return y
    m = re.search(r"[A-Za-z]?\d{8,}[A-Za-z]{0,4}", v)
    if m:
        return re.sub(r"\s+", "", m.group(0))
    return ""


def clean_code_fulltext(text):
    """全文回退提取：更严格，要求数字后跟尾部字母簇，
    避免把 经度/海拔/日期 等裸数字误当采集号。"""
    if not text:
        return ""
    v = re.sub(r"\s+", "", clean_value(text))
    y = _y_code(v)
    if y:
        return y
    # 数字 + 1~4 个尾部字母（如 513230180705315LY / S13221180610250LY / 201507120931Y）
    m = re.search(r"[A-Za-z]?\d{8,}[A-Za-z]{1,4}", v)
    if m:
        return re.sub(r"\s+", "", m.group(0))
    return ""


def parse_ocr_text(text):
    """解析整段 OCR 文本 → 字段字典。"""
    if not text:
        return {}
    fields = split_fields(text)
    data = {}
    for label, raw in fields:
        if label in data:
            # 相同标签再次出现，取非空者
            if clean_value(raw):
                data[label] = raw
            continue
        data[label] = raw

    result = {}
    # 采集号：遍历所有 采集号/编号 标签出现，取第一个能提取出有效码的；
    # 都无有效码时回退全文扫描（代码常出现在无标签处或被 OCR 挪进别的字段）。
    code = ""
    for lbl, raw in fields:
        if lbl in ("采集号", "编号"):
            code = clean_code(raw)
            if code:
                break
    if not code:
        code = clean_code_fulltext(text)
    result["code"] = code
    result["date"] = clean_date(data.get("采集日期", ""))
    result["collectors"] = clean_collectors(data.get("采集人", ""))
    result["location"] = clean_location(data.get("采集地点", ""))
    result["longitude"] = clean_value(data.get("经度", ""))
    result["latitude"] = clean_value(data.get("纬度", ""))
    result["altitude"] = clean_altitude(data.get("海拔", ""))
    # 生境优先取 植被类型/生活型，其次 生境
    veg = clean_value(data.get("植被类型", ""))
    life = clean_value(data.get("生活型", ""))
    habitat = clean_value(data.get("生境", ""))
    if habitat:
        result["habitat"] = habitat
    elif veg or life:
        result["habitat"] = (veg + (("，" + life) if life else "")).strip("，")
    else:
        result["habitat"] = ""
    # 鉴定人：只取首行，去掉夹杂的采集日期残渣
    idv = data.get("鉴定人", "")
    idv_first = idv.split("\n")[0] if idv else ""
    result["identifier"] = clean_value(idv_first)
    result["medicine_name"] = clean_value(data.get("药材名", ""))
    result["medicinal_part"] = clean_value(data.get("入药部位", "") or data.get("药用部位", ""))
    result["count"] = clean_number(data.get("标本份数", ""))
    result["usage"] = clean_value(data.get("功效", "") or data.get("用途", ""))
    result["family_ocr"] = clean_value(data.get("科名", ""))
    result["plant_name_ocr"] = clean_value(data.get("植物名", "") or data.get("中文名", ""))
    result["latin_ocr"] = clean_latin(data.get("拉丁学名", "") or data.get("学名", ""))
    result["leaf"] = clean_value(data.get("叶", ""))
    result["flower"] = clean_value(data.get("花", ""))
    result["fruit"] = clean_value(data.get("果实", ""))
    result["root"] = clean_value(data.get("根", ""))
    result["stem"] = clean_value(data.get("茎", ""))
    return result


def clean_number(raw):
    if not raw:
        return None
    m = re.search(r"(\d+)", raw)
    return m.group(1) if m else None


def field_count(parsed):
    """统计非空字段数（衡量 OCR 完整度）。"""
    keys = ["code", "date", "collectors", "location", "altitude", "habitat",
            "identifier", "medicine_name", "medicinal_part", "usage",
            "family_ocr", "plant_name_ocr", "latin_ocr"]
    return sum(1 for k in keys if parsed.get(k))


if __name__ == "__main__":
    # 自测
    samples = [
        "采集号*：201007261405LY采集日期*：2010年_7月26日采集人*：刘圆、李莹、李艳丹采集地点*：四川省市（州）康定市县四马桥乡",
        "科名：_Sinopteridaceae中文名：_银粉背蕨\n药材名：通经草药用部位：全草\n标本份数：6\n海拔：_2933_米\n生境：_林缘",
    ]
    for s in samples:
        print(parse_ocr_text(s))
