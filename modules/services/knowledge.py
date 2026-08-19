"""轻量 RAG 检索 — 多来源带评分检索，注入 LLM 上下文

设计（3.1 升级）：不依赖向量数据库。先把自然语言问题拆成关键词
（去问句虚词），再用 MySQL LIKE + CASE 权重对五类来源做加权 OR 检索：
knowledge_document / plant_knowledge / material_specimen /
herbarium_specimen / science_videos。
输出 [{source, id, title, snippet, url, score}]，供 AI 聊天引用与知识库 API 使用。
"""

from flask import current_app
import re

from modules.database import get_db_connection

# 问句虚词/功能词，拆分关键词时剔除（功效/作用/有哪些 等）
_STOPWORDS = [
    '什么', '功效', '作用', '有哪些', '有什么', '怎么', '如何', '为什么', '为何',
    '的', '了', '呢', '吗', '请问', '是', '治', '能不能', '可以', '想', '知道',
    '介绍', '下', '都', '能', '可', '要', '说', '种', '样', '好不好', '哪些',
    '大家', '帮助', '请', '有没有', '介绍下',
    # 常用动词/虚词（中文无空格分词，靠停用词切出药材名）
    '有', '吃', '泡', '煮', '炖', '喝', '服', '好', '适合', '含', '成', '分',
    '预防', '缓解', '治疗', '需要', '影响', '不要', '记得', '注意', '事项',
]


def _extract_keywords(query):
    """从自然语言问题中提取检索关键词（至少2字符的词）"""
    q = query
    for s in _STOPWORDS:
        q = q.replace(s, ' ')
    parts = [p for p in re.split(r'[\s\W_]+', q) if p and len(p) >= 2]
    parts = [p for p in parts if len(p) >= 2]
    if not parts:
        parts = [query.strip()]
    return parts


# 字段表达式危险关键字黑名单（防止通过 cols 构造 SQL 注入；
# cols 为源码内硬编码常量，关键词 kw 走 %s 参数化，此处为防御性校验）
_SQL_DANGEROUS_TOKENS = (';', '--', '/*', '*/', 'into outfile', 'load_file', 'xp_')


def _validate_field_expr(col):
    """校验字段表达式不含 SQL 注入关键字。"""
    low = col.lower()
    for bad in _SQL_DANGEROUS_TOKENS:
        if bad in low:
            raise ValueError(f"字段表达式含危险关键字: {col!r}")


def _where_score(cols, kws):
    """构造加权 LIKE 检索

    cols: [(字段SQL, 权重), ...]
    kws: 关键词列表
    返回 (where_sql, score_sql, where_params, score_params)
    注意：SELECT 中的 score 占位符出现在 WHERE 之前，调用方需按
    score_params + where_params 的顺序传参。
    """
    where, score, where_params, score_params = [], [], [], []
    for col, w in cols:
        _validate_field_expr(col)
        if not isinstance(w, int) or w < 0:
            raise ValueError(f"非法权重: {w!r}")
        for kw in kws:
            like = f'%{kw}%'
            where.append(f'{col} LIKE %s')
            score.append(f"CASE WHEN {col} LIKE %s THEN {w} ELSE 0 END")
            where_params.append(like)
            score_params.append(like)
    return ' OR '.join(where), ' + '.join(score), where_params, score_params


def retrieve(query, limit=5):
    """检索知识库，返回按相关度降序的引用列表

    Args:
        query: 用户问题/关键词
        limit: 最多返回条数
    Returns:
        [{'source','id','title','snippet','url','score'}]
    """
    query = (query or '').strip()
    if not query:
        return []
    kws = _extract_keywords(query)

    conn = get_db_connection()
    if not conn:
        return []
    cursor = conn.cursor(dictionary=True)
    results = []
    try:
        # 1. 知识文档
        where, score, where_params, score_params = _where_score([
            ('Title', 3), ('Keywords', 2), ('Content', 1)], kws)
        cursor.execute(f"""
            SELECT DocID AS id, Title AS title, LEFT(Content, 160) AS snippet,
                   Category, ({score}) AS score
            FROM knowledge_document WHERE {where} LIMIT 10
        """, score_params + where_params)
        for r in cursor.fetchall():
            r['source'] = 'document'
            r['url'] = None
            results.append(r)

        # 2. 植物知识
        where, score, where_params, score_params = _where_score([
            ('pk.chinese_name', 3), ('pk.latin_name', 3),
            ('pk.alias_names', 2), ('COALESCE(pk.functional_use, "")', 1)], kws)
        cursor.execute(f"""
            SELECT pk.plant_id AS id, pk.chinese_name AS title,
                   LEFT(COALESCE(pk.functional_use, pk.morphology, ''), 160) AS snippet,
                   ({score}) AS score
            FROM plant_knowledge pk WHERE {where} LIMIT 10
        """, score_params + where_params)
        for r in cursor.fetchall():
            r['source'] = 'plant'
            r['url'] = f"/science/plant/{r['id']}"
            results.append(r)

        # 3. 药材标本
        where, score, where_params, score_params = _where_score([
            ('m.MedicineName', 3), ('m.Category', 2),
            ('COALESCE(m.Efficacy, "")', 1)], kws)
        cursor.execute(f"""
            SELECT m.MaterialID AS id, m.MedicineName AS title,
                   LEFT(m.Efficacy, 160) AS snippet, ({score}) AS score
            FROM material_specimen m WHERE {where} LIMIT 10
        """, score_params + where_params)
        for r in cursor.fetchall():
            r['source'] = 'material'
            r['url'] = f"/detail/material/{r['id']}"
            results.append(r)

        # 4. 腊叶标本
        where, score, where_params, score_params = _where_score([
            ('p.ChineseName', 3), ('COALESCE(h.Usage_Text, "")', 1),
            ('COALESCE(h.MedicinalName, "")', 2)], kws)
        cursor.execute(f"""
            SELECT h.SpecimenID AS id, p.ChineseName AS title,
                   LEFT(h.Usage_Text, 160) AS snippet, ({score}) AS score
            FROM herbarium_specimen h
            JOIN plant_species p ON h.PlantID = p.PlantID
            WHERE {where} LIMIT 10
        """, score_params + where_params)
        for r in cursor.fetchall():
            r['source'] = 'herbarium'
            r['url'] = f"/detail/herbarium/{r['id']}"
            results.append(r)

        # 5. 科普视频
        where, score, where_params, score_params = _where_score([
            ('title', 3), ('COALESCE(tags, "")', 2),
            ('COALESCE(plant_name, "")', 2), ('COALESCE(description, "")', 1)], kws)
        cursor.execute(f"""
            SELECT id, title, LEFT(COALESCE(description, ''), 160) AS snippet,
                   ({score}) AS score
            FROM science_videos WHERE status = 1 AND ({where}) LIMIT 10
        """, score_params + where_params)
        for r in cursor.fetchall():
            r['source'] = 'video'
            r['url'] = f"/science/{r['id']}"
            results.append(r)
    except Exception as e:
        current_app.logger.info(f'[knowledge] retrieve error: {e}')
        results = []
    finally:
        cursor.close()
        conn.close()

    results = [r for r in results if r.get('score', 0) > 0]
    results.sort(key=lambda x: -x['score'])
    return results[:limit]
