"""知识库 API — 轻量 RAG 检索（检索逻辑在 services.knowledge）"""

from flask import Blueprint, request, jsonify

knowledge_api = Blueprint('api_knowledge', __name__)


@knowledge_api.route('/knowledge/query', methods=['GET'])
def query():
    q = (request.args.get('q') or '').strip()
    if not q:
        return jsonify({'success': False, 'message': '缺少参数 q'}), 400
    try:
        from modules.services.knowledge import retrieve
        results = retrieve(q, limit=int(request.args.get('limit', 5)))
        return jsonify({'success': True, 'results': results})
    except Exception as e:
        return jsonify({'success': False, 'message': f'检索失败: {e}'}), 500
