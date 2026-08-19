"""标本 API — 复用 models.py 既有查询，不重写业务逻辑"""

from flask import Blueprint, request, jsonify

from modules.models import (
    advanced_search_specimens,
    get_material_detail,
    get_herbarium_detail,
    get_resin_detail,
)

specimens_api = Blueprint('api_specimens', __name__)


@specimens_api.route('/specimens', methods=['GET'])
def list_specimens():
    keys = ('keyword', 'type', 'family', 'location', 'altitude_min',
            'altitude_max', 'year_from', 'year_to', 'sort_by', 'sort_order',
            'page', 'per_page')
    params = {k: request.args.get(k) for k in keys if request.args.get(k)}
    params.setdefault('type', 'all')
    params.setdefault('sort_by', 'date')
    params.setdefault('sort_order', 'desc')
    try:
        results = advanced_search_specimens(params) or []
    except Exception as e:
        return jsonify({'success': False, 'message': f'查询失败: {e}'}), 500
    return jsonify({'success': True, 'total': len(results), 'results': results})


@specimens_api.route('/specimens/<type>/<sid>', methods=['GET'])
def specimen_detail(type, sid):
    try:
        if type == 'material':
            detail = get_material_detail(sid)
        elif type == 'herbarium':
            detail = get_herbarium_detail(sid)
        elif type == 'resin':
            detail = get_resin_detail(sid)
        else:
            return jsonify({'success': False, 'message': '未知标本类型'}), 400
    except Exception as e:
        return jsonify({'success': False, 'message': f'查询失败: {e}'}), 500

    if not detail:
        return jsonify({'success': False, 'message': '标本不存在'}), 404
    return jsonify({'success': True, 'result': detail})
