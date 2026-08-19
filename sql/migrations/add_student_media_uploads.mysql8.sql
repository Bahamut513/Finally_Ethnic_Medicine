-- =====================================================
-- 学生端多媒体上传 & 审核功能 数据库迁移（MySQL 8.0 兼容版）
-- 由 migrations/add_student_media_uploads.sql 转换：
--   * banners 的 ALTER 用逐列 ADD（MySQL 8.0 不支持 ADD COLUMN IF NOT EXISTS）
-- =====================================================

-- 1. 标本多图支持（每个标本可有多张照片）
CREATE TABLE IF NOT EXISTS specimen_photos (
    id INT AUTO_INCREMENT PRIMARY KEY,
    specimen_type ENUM('herbarium', 'material', 'resin') NOT NULL COMMENT '标本类型',
    specimen_id VARCHAR(50) NOT NULL COMMENT '标本编号（腊叶/药材/滴胶的ID）',
    image_path VARCHAR(500) NOT NULL COMMENT '图片路径',
    caption VARCHAR(200) DEFAULT NULL COMMENT '图片说明',
    sort_order INT DEFAULT 0 COMMENT '排序',
    status TINYINT DEFAULT 0 COMMENT '0=待审核 1=已通过 2=已驳回',
    entry_user_id INT NOT NULL COMMENT '上传者',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    audit_user_id INT DEFAULT NULL COMMENT '审核人',
    audit_time DATETIME DEFAULT NULL COMMENT '审核时间',
    INDEX idx_specimen (specimen_type, specimen_id),
    INDEX idx_status (status),
    FOREIGN KEY (entry_user_id) REFERENCES sys_user(UserID) ON DELETE CASCADE,
    FOREIGN KEY (audit_user_id) REFERENCES sys_user(UserID) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='标本多图';

-- 2. 标本视频支持（每个标本可有多个视频）
CREATE TABLE IF NOT EXISTS specimen_videos (
    id INT AUTO_INCREMENT PRIMARY KEY,
    specimen_type ENUM('herbarium', 'material', 'resin') NOT NULL COMMENT '标本类型',
    specimen_id VARCHAR(50) NOT NULL COMMENT '标本编号',
    video_url VARCHAR(500) DEFAULT NULL COMMENT '视频文件路径',
    external_url VARCHAR(500) DEFAULT NULL COMMENT '外部视频链接',
    cover_image VARCHAR(500) DEFAULT NULL COMMENT '视频封面',
    title VARCHAR(200) DEFAULT NULL COMMENT '视频标题',
    sort_order INT DEFAULT 0 COMMENT '排序',
    status TINYINT DEFAULT 0 COMMENT '0=待审核 1=已通过 2=已驳回',
    entry_user_id INT NOT NULL COMMENT '上传者',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    audit_user_id INT DEFAULT NULL COMMENT '审核人',
    audit_time DATETIME DEFAULT NULL COMMENT '审核时间',
    INDEX idx_specimen (specimen_type, specimen_id),
    INDEX idx_status (status),
    FOREIGN KEY (entry_user_id) REFERENCES sys_user(UserID) ON DELETE CASCADE,
    FOREIGN KEY (audit_user_id) REFERENCES sys_user(UserID) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='标本视频';

-- 3. 轮播图表增加学生上传审核字段
ALTER TABLE banners
    ADD COLUMN entry_user_id INT DEFAULT NULL COMMENT '上传者',
    ADD COLUMN status TINYINT DEFAULT 1 COMMENT '0=待审核 1=已通过 2=已驳回',
    ADD COLUMN audit_user_id INT DEFAULT NULL COMMENT '审核人',
    ADD COLUMN audit_time DATETIME DEFAULT NULL COMMENT '审核时间',
    ADD COLUMN reject_reason VARCHAR(500) DEFAULT NULL COMMENT '驳回原因';
