"""统计 API — 数据中心（复用 models 统计 + environment 端点）"""

from flask import Blueprint, jsonify

from modules.models import (
    get_dashboard_stats,
    get_hot_search_terms,
    get_specimen_type_counts,
    get_submission_trend,
)

stats_api = Blueprint('api_stats', __name__)


@stats_api.route('/stats/overview', methods=['GET'])
def overview():
    try:
        data = get_dashboard_stats()
        data['specimen_types'] = get_specimen_type_counts()
        data['submission_trend'] = get_submission_trend(6)
        data['hot_terms'] = get_hot_search_terms(10)
        return jsonify({'success': True, 'result': data})
    except Exception as e:
        return jsonify({'success': False, 'message': f'统计失败: {e}'}), 500


@stats_api.route('/stats/specimens', methods=['GET'])
def specimens():
    try:
        return jsonify({'success': True, 'results': get_specimen_type_counts()})
    except Exception as e:
        return jsonify({'success': False, 'message': f'统计失败: {e}'}), 500


@stats_api.route('/stats/submissions', methods=['GET'])
def submissions():
    try:
        return jsonify({'success': True, 'results': get_submission_trend(6)})
    except Exception as e:
        return jsonify({'success': False, 'message': f'统计失败: {e}'}), 500


@stats_api.route('/hot-search', methods=['GET'])
def hot_search():
    try:
        return jsonify({'success': True, 'results': get_hot_search_terms(10)})
    except Exception as e:
        return jsonify({'success': False, 'message': f'查询失败: {e}'}), 500
