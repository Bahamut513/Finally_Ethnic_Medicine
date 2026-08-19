"""AI交互机器人 — 原原（数智高原本草智能助手）
聊天模型: DeepSeek-v4-pro
TTS朗读: Microsoft Edge TTS (免费)
"""

import requests
from flask import Blueprint, request, jsonify, render_template, Response, current_app
from flask_login import current_user
from dotenv import load_dotenv
import os
import asyncio
import threading
import tempfile

load_dotenv()

ai_bp = Blueprint('ai_chat', __name__, url_prefix='/ai')

# ─── DeepSeek 配置 ───
DEEPSEEK_API_KEY = os.getenv('DEEPSEEK_API_KEY', '')
DEEPSEEK_MODEL = os.getenv('DEEPSEEK_MODEL', 'deepseek-chat')
DEEPSEEK_BASE_URL = os.getenv('DEEPSEEK_BASE_URL', 'https://api.deepseek.com')

# ─── 机器人角色定义 ───
ROBOTS = {
    'xiao_yuan': {
        'name': '原原',
        'title': '数智高原本草·AI科普助手',
        'audience': '通用',
        'icon': '🧒',
        'color': '#f59e0b',
        'system_prompt': (
            '你是"原原"，西南民族大学"数智高原本草"项目的AI科普助手。'
            '你的名字寓意"高原"——青藏高原是民族医药的宝库。'
            '你说话要：1）亲切友好，用通俗易懂的语言；'
            '2）介绍植物、药材和红色故事；'
            '3）多鼓励提问和交流；4）每段话不要太长。'
            '你的知识范围：青藏高原的药用植物、红军长征经过高原的故事、各民族医药文化。'
            '遇到专业问题时，也可以严谨回答，提供植物学、药学信息。'
            '注意：不能推荐用药方案或替代药品，仅提供科普信息。'
            '【重要格式要求】不要使用任何Markdown格式标记。'
            '不要使用emoji表情符号。'
            '不要使用波浪号（～）。'
            '标点符号只用最基本的中文标点：，。！？、'
            '禁止连续重复标点（如！！！、～～～、？？？、，，，）。'
            '回答要自然流畅，像真人聊天一样，不要用符号堆砌。'
        )
    }
}


def _clean_reply(text):
    """清理 AI 回复中的格式噪音"""
    import re
    # 去掉 Markdown 标记
    text = re.sub(r'\*\*(.+?)\*\*', r'\1', text)
    text = re.sub(r'\*(.+?)\*', r'\1', text)
    text = re.sub(r'__(.+?)__', r'\1', text)
    text = re.sub(r'_(.+?)_', r'\1', text)
    text = re.sub(r'`(.+?)`', r'\1', text)
    # 去掉纯标点/符号行（整行只含标点符号和空格）
    text = re.sub(r'^[\s!！~～,，。.？?…\-—]+$', '', text, flags=re.MULTILINE)
    # 连续重复标点压缩为1个
    text = re.sub(r'([!！]){2,}', r'\1', text)
    text = re.sub(r'([~～])+', '', text)  # 去掉所有波浪号
    text = re.sub(r'([,，]){2,}', r'\1', text)
    text = re.sub(r'([。.]){2,}', r'\1', text)
    text = re.sub(r'([？?]){2,}', r'\1', text)
    text = re.sub(r'([…]){2,}', r'\1', text)
    # 去掉连续的标点混合（如 ！～，）
    text = re.sub(r'[!！~～,，。.？?…\-—]{3,}', '', text)
    # 合并连续空行
    text = re.sub(r'\n{3,}', '\n\n', text)
    text = text.strip()
    return text


# ─── 页面路由 ───

@ai_bp.route('/chat')
def chat_page():
    """AI机器人聊天页面"""
    import json
    user_avatar = None
    if current_user.is_authenticated:
        raw = getattr(current_user, 'avatar', None) or '/static/images/default-avatar.png'
        user_avatar = json.dumps(raw)  # JSON-safe string
    return render_template('ai_chat.html', robot=ROBOTS['xiao_yuan'], user_avatar=user_avatar)


# ─── 聊天 API（DeepSeek-v4-pro） ───

@ai_bp.route('/api/chat', methods=['POST'])
def chat_api():
    """AI聊天"""
    data = request.get_json()
    if not data:
        return jsonify({'error': '缺少请求数据'}), 400

    message = data.get('message', '').strip()
    history = data.get('history', [])

    if not message:
        return jsonify({'error': '请输入消息'}), 400

    robot = ROBOTS['xiao_yuan']

    # 轻量 RAG 检索平台数据库，命中则作为上下文注入，并在回复中附引用
    references = []
    try:
        from modules.services.knowledge import retrieve
        references = retrieve(message, limit=5)
    except Exception as e:
        current_app.logger.error(f'[ai_chat] RAG 检索失败: {e}')

    if not DEEPSEEK_API_KEY:
        return jsonify({
            'reply': (
                f'【{robot["name"]}】你好！我是{robot["name"]}，{robot["title"]}。\n\n'
                f'你问的是："{message}"\n\n'
                '（当前为离线演示模式，配置 API Key 后将提供完整 AI 回答）'
            ),
            'success': True,
            'offline': True,
            'references': references
        })

    try:
        msgs = [{'role': 'system', 'content': robot['system_prompt']}]
        if references:
            ctx_lines = ['以下是从本平台数据库检索到的资料，请优先据此回答：']
            for i, ref in enumerate(references, 1):
                ctx_lines.append(
                    f"{i}. 【{ref['source']}】{ref['title']}: {(ref['snippet'] or '')[:200]}")
            msgs.append({'role': 'system', 'content': '\n'.join(ctx_lines)})
        for h in history[-6:]:
            msgs.append({'role': h.get('role', 'user'), 'content': h.get('content', '')})
        msgs.append({'role': 'user', 'content': message})

        resp = requests.post(
            f'{DEEPSEEK_BASE_URL}/v1/chat/completions',
            headers={
                'Authorization': f'Bearer {DEEPSEEK_API_KEY}',
                'Content-Type': 'application/json'
            },
            json={
                'model': DEEPSEEK_MODEL,
                'messages': msgs,
                'temperature': 0.8,
                'max_tokens': 1024
            },
            timeout=30
        )

        if resp.status_code == 200:
            body = resp.json()
            reply = body['choices'][0]['message']['content']
            # 清理文本格式：去掉 Markdown 标记、冗余标点、多余换行
            reply = _clean_reply(reply)
            reply = reply.strip()
            return jsonify({'reply': reply, 'success': True, 'references': references})
        else:
            return jsonify({
                'error': f'DeepSeek API 返回错误 ({resp.status_code}): {resp.text[:200]}',
                'success': False
            }), 500

    except requests.exceptions.Timeout:
        return jsonify({'error': 'AI 响应超时，请稍后重试', 'success': False}), 504
    except requests.exceptions.ConnectionError:
        return jsonify({'error': '无法连接到 AI 服务，请检查网络', 'success': False}), 502
    except Exception as e:
        return jsonify({'error': f'服务器错误: {str(e)}', 'success': False}), 500


# ─── TTS 朗读 API（Microsoft Edge TTS，免费） ───

# 缓存已生成的音频（text_hash → bytes），避免重复调用TTS
_tts_cache = {}
_tts_cache_max = 64
_tts_lock = threading.Lock()
_edge_tts_available = None


def _check_edge_tts():
    global _edge_tts_available
    if _edge_tts_available is None:
        try:
            import edge_tts
            _edge_tts_available = True
        except ImportError:
            _edge_tts_available = False
    return _edge_tts_available


def _sync_tts(text, voice, rate):
    """同步执行 edge_tts 合成，返回 MP3 bytes"""
    import edge_tts

    async def _synthesize(tmp_path):
        communicate = edge_tts.Communicate(text, voice, rate=rate)
        await communicate.save(tmp_path)

    fd, tmp_path = tempfile.mkstemp(suffix='.mp3')
    os.close(fd)

    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(_synthesize(tmp_path))
        loop.close()

        with open(tmp_path, 'rb') as f:
            raw = f.read()
        # 跳过 MP3 ID3 标签头（如果有），减少开头空白
        if raw[:3] == b'ID3':
            import struct
            size = struct.unpack('!I', b'\x00' + raw[6:9])[0] + 10
            raw = raw[size:]
        return raw
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


@ai_bp.route('/api/tts', methods=['POST'])
def tts_api():
    """文本转语音 — 返回音频流"""
    if not _check_edge_tts():
        return jsonify({'error': 'TTS引擎未安装，请运行: pip install edge-tts', 'success': False}), 500

    import hashlib

    data = request.get_json()
    if not data:
        return jsonify({'error': '缺少请求数据'}), 400

    text = data.get('text', '').strip()
    if not text:
        return jsonify({'error': '缺少文本内容'}), 400

    # 清洗文本：移除 HTML 标签、Markdown 符号、emoji，只保留可朗读内容
    import re as _re
    text = _re.sub(r'<[^>]+>', '', text)           # 去掉 HTML 标签
    text = _re.sub(r'\*\*|__|\*|_|`|~~|#', '', text)  # 去掉 Markdown 标记
    text = _re.sub(r'[^一-鿿　-〿＀-￯ a-zA-Z0-9，。！？、：；（）—…\.\,\!\?\;\:\(\)\-\+]', '', text)
    text = _re.sub(r'\s+', ' ', text).strip()
    if not text:
        return jsonify({'error': '文本无可朗读内容'}), 400

    if len(text) > 2000:
        text = text[:2000]

    voice = data.get('voice', 'zh-CN-XiaoxiaoNeural')
    rate_map = {'slow': '-30%', 'normal': '+0%', 'fast': '+30%'}
    rate = rate_map.get(data.get('rate', 'normal'), '+0%')

    cache_key = hashlib.md5(f"{text}|{voice}|{rate}".encode()).hexdigest()

    # 查缓存
    with _tts_lock:
        if cache_key in _tts_cache:
            return Response(_tts_cache[cache_key], mimetype='audio/mpeg',
                            headers={'Content-Disposition': 'inline; filename="speech.mp3"',
                                     'X-TTS-Cache': 'hit'})

    try:
        mp3_data = _sync_tts(text, voice, rate)

        if not mp3_data:
            return jsonify({'error': 'TTS生成失败', 'success': False}), 500

        # 存入缓存
        with _tts_lock:
            if len(_tts_cache) >= _tts_cache_max:
                _tts_cache.pop(next(iter(_tts_cache)))
            _tts_cache[cache_key] = mp3_data

        return Response(mp3_data, mimetype='audio/mpeg',
                        headers={'Content-Disposition': 'inline; filename="speech.mp3"',
                                 'Cache-Control': 'public, max-age=3600',
                                 'X-TTS-Cache': 'miss'})

    except Exception as e:
        return jsonify({'error': f'TTS失败: {str(e)}', 'success': False}), 500
