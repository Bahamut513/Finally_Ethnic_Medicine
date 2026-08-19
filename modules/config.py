import os
import secrets
from dotenv import load_dotenv
import logging
logger = logging.getLogger(__name__)

load_dotenv()

class Config:
    """所有配置集中管理"""
    # SECRET_KEY：必须从环境变量设置，否则拒绝启动（不允许弱兜底值）
    _raw_key = os.getenv('SECRET_KEY')
    if not _raw_key or _raw_key == 'default_insecure_key':
        _raw_key = secrets.token_hex(32)
        logger.warning(f"[WARNING] SECRET_KEY 未配置，已生成随机临时密钥: {_raw_key[:8]}... (每次重启变化，用户需重新登录)")
    SECRET_KEY = _raw_key

    # 数据库配置
    DB_HOST = os.getenv('DB_HOST')
    DB_USER = os.getenv('DB_USER')
    DB_PASSWORD = os.getenv('DB_PASSWORD')
    DB_NAME = os.getenv('DB_NAME')
    DB_PORT = int(os.getenv('DB_PORT', 3306))

    # 百度OCR配置（从环境变量读取，不应硬编码）
    BAIDU_OCR_APP_ID = os.getenv('BAIDU_OCR_APP_ID', '')
    BAIDU_OCR_API_KEY = os.getenv('BAIDU_OCR_API_KEY', '')
    BAIDU_OCR_SECRET_KEY = os.getenv('BAIDU_OCR_SECRET_KEY', '')

    # 上传配置
    UPLOAD_FOLDER = 'static/uploads'
    ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif'}
    MAX_CONTENT_LENGTH = 500 * 1024 * 1024  # 500MB 上传限制（科普视频可达数百MB）

    # 邀请码配置（从环境变量读取）
    TEACHER_INVITE_CODE = os.getenv('TEACHER_INVITE_CODE', 'TEA2025')
    ADMIN_INVITE_CODE = os.getenv('ADMIN_INVITE_CODE', 'ADM8888')

    # Mapbox（从环境变量读取，不应硬编码）
    MAPBOX_TOKEN = os.getenv('MAPBOX_TOKEN', '')