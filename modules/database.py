import mysql.connector
from mysql.connector import Error, pooling
from .config import Config
import logging
logger = logging.getLogger(__name__)

# 连接池 — 应用启动时创建，全局复用
_pool = None

def init_pool():
    """初始化连接池（应用启动时调用一次）"""
    global _pool
    try:
        _pool = pooling.MySQLConnectionPool(
            pool_name="ethnic_medicine_pool",
            pool_size=10,          # 保持 10 个连接
            pool_reset_session=True,
            host=Config.DB_HOST,
            port=Config.DB_PORT,
            user=Config.DB_USER,
            password=Config.DB_PASSWORD,
            database=Config.DB_NAME,
            charset='utf8mb4',
            autocommit=False
        )
        logger.info("[DB] 连接池已初始化 (pool_size=10)")
    except Error as e:
        logger.error(f"[DB] 连接池初始化失败: {e}")
        _pool = None


def get_db_connection():
    """从连接池获取数据库连接"""
    global _pool
    if _pool is None:
        # 连接池未初始化时自动创建
        init_pool()

    if _pool is None:
        # 初始化仍然失败，fallback 到直接连接
        logger.info("[DB] 连接池不可用，使用直连")
        try:
            connection = mysql.connector.connect(
                host=Config.DB_HOST,
                port=Config.DB_PORT,
                user=Config.DB_USER,
                password=Config.DB_PASSWORD,
                database=Config.DB_NAME,
                charset='utf8mb4'
            )
            return connection
        except Error as e:
            logger.error(f"[DB] 直连也失败: {e}")
            return None

    try:
        return _pool.get_connection()
    except Error as e:
        logger.error(f"[DB] 从连接池获取连接失败: {e}")
        return None
