from flask import Blueprint, request, jsonify, current_app
import os
import base64
import struct
import re
from dotenv import load_dotenv
from modules.database import get_db_connection

load_dotenv()

_dashscope_ready = False
_dashscope_globals = {}

def _init_dashscope():
    global _dashscope_ready, _dashscope_globals
    if not _dashscope_ready:
        import dashscope
        from dashscope import MultiModalConversation
        dashscope.api_key = os.getenv("DASHSCOPE_API_KEY")
        _dashscope_globals["MultiModalConversation"] = MultiModalConversation
        _dashscope_ready = True

# 创建蓝图
voice_bp = Blueprint('voice', __name__)

# ==================== 音频有效性检测 ====================

def is_valid_audio(audio_data, threshold=60):
    """检测音频是否有有效声音"""
    if len(audio_data) < 100:
        return False
    
    samples = []
    sample_count = min(len(audio_data) // 2, 4000)
    
    for i in range(0, sample_count * 2, 2):
        if i + 1 < len(audio_data):
            val = struct.unpack('<h', audio_data[i:i+2])[0]
            samples.append(abs(val))
    
    if not samples:
        return False
    
    max_vol = max(samples)
    current_app.logger.info(f"📊 音频检测: 最大音量={max_vol}")
    
    return max_vol > threshold

# ==================== PCM 转 WAV ====================

def pcm_to_wav(pcm_data, sample_rate=8000, channels=1, bits_per_sample=16):
    """将 PCM 数据转换为 WAV 格式"""
    import wave
    import io
    
    wav_buffer = io.BytesIO()
    with wave.open(wav_buffer, 'wb') as wav_file:
        wav_file.setnchannels(channels)
        wav_file.setsampwidth(bits_per_sample // 8)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm_data)
    
    return wav_buffer.getvalue()

# ==================== 解析识别结果 ====================

def extract_text_from_response(response):
    """从 DashScope 响应中提取识别文字"""
    try:
        output = response.output
        if output and 'choices' in output and len(output['choices']) > 0:
            for choice in output['choices']:
                if 'message' in choice and 'content' in choice['message']:
                    for item in choice['message']['content']:
                        if 'text' in item and item['text']:
                            return item['text']
    except Exception as e:
        current_app.logger.warning(f"⚠️ 解析响应失败: {e}")
    return None

# ==================== 从EPC提取文件夹和MP3编号 ====================

def parse_epc(epc):
    """
    从24位EPC码中提取文件夹编号和MP3编号
    规则：第19-20位是文件夹编号(Hex)，第21-22位是MP3编号(Hex)
    编号从01开始：01→1, 02→2, 0A→10, 0F→15, 10→16, FF→255
    """
    if not epc or len(epc) < 22:
        return None, None
    
    try:
        folder_hex = epc[18:20]   # 第19-20位
        mp3_hex = epc[20:22]      # 第21-22位
        
        folder = int(folder_hex, 16)
        mp3_num = int(mp3_hex, 16)
        
        # 范围检查
        if folder < 1 or folder > 99:
            current_app.logger.warning(f"⚠️ 文件夹编号超出范围(1-99): {folder}")
            folder = 1
        if mp3_num < 1 or mp3_num > 255:
            current_app.logger.warning(f"⚠️ MP3编号超出范围(1-255): {mp3_num}")
            mp3_num = 1
            
        return folder, mp3_num
    except ValueError as e:
        current_app.logger.error(f"❌ EPC解析失败: {e}")
        return None, None

# ==================== 数据库匹配：返回 EPC、文件夹、MP3编号 ====================

def match_specimen_from_db(text):
    """
    从数据库匹配标本，返回完整的24位EPC码、文件夹编号、MP3编号
    匹配字段：MedicineName, ChineseName, MedicinalName
    返回: (epc, folder, mp3_num) 或 (None, 0, 0)
    """
    if not text:
        return None, 0, 0
    
    # 清理文本
    cleaned = re.sub(r"""[，。、！？；：""''（）\.,!?;:'"()\s]""", '', text)
    current_app.logger.info(f"📝 清理后文本: '{cleaned}'")
    
    if not cleaned:
        return None, 0, 0
    
    conn = get_db_connection()
    if not conn:
        current_app.logger.error("❌ 数据库连接失败")
        return None, 0, 0
    
    cursor = conn.cursor(dictionary=True)
    
    try:
        # ============================================================
        # 第一步：匹配药材标本 (material_specimen)
        # ============================================================
        
        # 1.1 按药材名称匹配 (MedicineName)
        cursor.execute("""
            SELECT MaterialID, CollectorID 
            FROM material_specimen 
            WHERE MedicineName LIKE %s
            AND AuditStatus = 'Approved'
            LIMIT 1
        """, (f'%{cleaned}%',))
        
        result = cursor.fetchone()
        if result:
            epc = result['CollectorID']
            if epc and len(epc) >= 22:
                folder, mp3_num = parse_epc(epc)
                if folder and mp3_num:
                    current_app.logger.info(f"✅ 药材标本(药材名): {result['MaterialID']}")
                    current_app.logger.info(f"   → EPC: {epc}")
                    current_app.logger.info(f"   → 文件夹: {folder}, MP3编号: {mp3_num}")
                    return epc, folder, mp3_num
        
        # 1.2 按植物中文名匹配 (关联 plant_species)
        cursor.execute("""
            SELECT m.MaterialID, m.CollectorID 
            FROM material_specimen m
            JOIN plant_species p ON m.PlantID = p.PlantID
            WHERE p.ChineseName LIKE %s
            AND m.AuditStatus = 'Approved'
            LIMIT 1
        """, (f'%{cleaned}%',))
        
        result = cursor.fetchone()
        if result:
            epc = result['CollectorID']
            if epc and len(epc) >= 22:
                folder, mp3_num = parse_epc(epc)
                if folder and mp3_num:
                    current_app.logger.info(f"✅ 药材标本(植物名): {result['MaterialID']}")
                    current_app.logger.info(f"   → EPC: {epc}")
                    current_app.logger.info(f"   → 文件夹: {folder}, MP3编号: {mp3_num}")
                    return epc, folder, mp3_num
        
        # ============================================================
        # 第二步：匹配腊叶标本 (herbarium_specimen)
        # ============================================================
        
        # 2.1 按药用名称匹配 (MedicinalName)
        cursor.execute("""
            SELECT SpecimenID, CollectorID 
            FROM herbarium_specimen 
            WHERE MedicinalName LIKE %s
            AND AuditStatus = 'Approved'
            LIMIT 1
        """, (f'%{cleaned}%',))
        
        result = cursor.fetchone()
        if result:
            epc = result['CollectorID']
            if epc and len(epc) >= 22:
                folder, mp3_num = parse_epc(epc)
                if folder and mp3_num:
                    current_app.logger.info(f"✅ 腊叶标本(药用名): {result['SpecimenID']}")
                    current_app.logger.info(f"   → EPC: {epc}")
                    current_app.logger.info(f"   → 文件夹: {folder}, MP3编号: {mp3_num}")
                    return epc, folder, mp3_num
        
        # 2.2 按植物中文名匹配 (关联 plant_species)
        cursor.execute("""
            SELECT h.SpecimenID, h.CollectorID 
            FROM herbarium_specimen h
            JOIN plant_species p ON h.PlantID = p.PlantID
            WHERE p.ChineseName LIKE %s
            AND h.AuditStatus = 'Approved'
            LIMIT 1
        """, (f'%{cleaned}%',))
        
        result = cursor.fetchone()
        if result:
            epc = result['CollectorID']
            if epc and len(epc) >= 22:
                folder, mp3_num = parse_epc(epc)
                if folder and mp3_num:
                    current_app.logger.info(f"✅ 腊叶标本(植物名): {result['SpecimenID']}")
                    current_app.logger.info(f"   → EPC: {epc}")
                    current_app.logger.info(f"   → 文件夹: {folder}, MP3编号: {mp3_num}")
                    return epc, folder, mp3_num
        
        # ============================================================
        # 第三步：从文本提取数字（备选，用于直接说"标本一"等）
        # ============================================================
        numbers = re.findall(r'(\d+)', cleaned)
        if numbers:
            num = int(numbers[0])
            if 1 <= num <= 255:
                current_app.logger.info(f"✅ 数字提取: {num}")
                return None, 0, num
        
        current_app.logger.error(f"❌ 未匹配: '{text}'")
        return None, 0, 0
        
    except Exception as e:
        current_app.logger.error(f"❌ 数据库查询失败: {e}")
        return None, 0, 0
    finally:
        cursor.close()
        conn.close()

# ==================== 语音识别接口 ====================

@voice_bp.route('/api/voice/recognize', methods=['POST'])
def voice_recognize():
    """
    接收 PCM 音频，调用 Qwen3-ASR 识别，从数据库匹配标本
    返回: folder, mp3, epc, text, success
    """
    _init_dashscope()
    MultiModalConversation = _dashscope_globals["MultiModalConversation"]

    # 1. 接收音频数据
    audio_data = request.get_data()
    
    if not audio_data:
        return jsonify({"error": "No audio data"}), 400
    
    current_app.logger.info(f"📥 收到音频: {len(audio_data)} 字节")
    
    # 2. 检测音频是否有效
    if not is_valid_audio(audio_data, threshold=60):
        current_app.logger.warning("⚠️ 静音或无效音频，跳过识别")
        return jsonify({
            "folder": 0,
            "mp3": 0,
            "epc": "",
            "text": "",
            "success": False,
            "error": "静音或无效音频"
        })
    
    # 3. PCM 转 WAV
    try:
        wav_data = pcm_to_wav(audio_data, sample_rate=8000)
        current_app.logger.info(f"📁 WAV 大小: {len(wav_data)} 字节")
    except Exception as e:
        current_app.logger.error(f"❌ WAV 转换失败: {e}")
        return jsonify({
            "folder": 0,
            "mp3": 0,
            "epc": "",
            "text": "",
            "success": False,
            "error": f"WAV转换失败: {str(e)}"
        })
    
    # 4. Base64 编码
    audio_base64 = base64.b64encode(wav_data).decode('utf-8')
    
    # 5. 调用 DashScope 语音识别
    try:
        messages = [
            {
                'role': 'user',
                'content': [
                    {'audio': f'data:audio/wav;base64,{audio_base64}'}
                ]
            }
        ]
        
        current_app.logger.info("📤 调用 Qwen3-ASR...")
        response = MultiModalConversation.call(
            model='qwen3-asr-flash',
            messages=messages,
            result_format='message'
        )
        
        current_app.logger.info(f"📤 API 响应状态: {response.status_code}")
        
        if response.status_code == 200:
            recognized_text = extract_text_from_response(response)
            
            if recognized_text:
                current_app.logger.info(f"✅ 原始识别: {recognized_text}")
                epc, folder, mp3_num = match_specimen_from_db(recognized_text)
                
                if epc:
                    # 完整EPC匹配
                    return jsonify({
                        "folder": folder,
                        "mp3": mp3_num,
                        "epc": epc,
                        "text": recognized_text,
                        "success": True
                    })
                elif mp3_num > 0:
                    # 只有MP3编号（数字提取备选）
                    return jsonify({
                        "folder": 0,
                        "mp3": mp3_num,
                        "epc": "",
                        "text": recognized_text,
                        "success": True
                    })
                else:
                    return jsonify({
                        "folder": 0,
                        "mp3": 0,
                        "epc": "",
                        "text": recognized_text,
                        "success": False,
                        "message": "未找到匹配标本"
                    })
            else:
                current_app.logger.error("❌ 识别结果为空")
                return jsonify({
                    "folder": 0,
                    "mp3": 0,
                    "epc": "",
                    "text": "",
                    "success": False,
                    "error": "识别结果为空"
                })
        else:
            current_app.logger.error(f"❌ API 调用失败: {response.message}")
            return jsonify({
                "folder": 0,
                "mp3": 0,
                "epc": "",
                "text": "",
                "success": False,
                "error": response.message
            })
            
    except Exception as e:
        current_app.logger.error(f"❌ 异常: {e}")
        return jsonify({
            "folder": 0,
            "mp3": 0,
            "epc": "",
            "text": "",
            "success": False,
            "error": str(e)
        })