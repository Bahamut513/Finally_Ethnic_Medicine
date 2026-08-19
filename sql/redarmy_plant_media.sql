-- redarmy_plant_media: 红军本草植物标本照片/视频（含审核状态）
-- 需求：视觉资料下加标本照片；非管理员上传需审核（0=待审核,1=已通过,2=已驳回）
CREATE TABLE IF NOT EXISTS `redarmy_plant_media` (
  `id` int NOT NULL AUTO_INCREMENT,
  `plant_key` varchar(100) NOT NULL COMMENT '红军植物字典 key（如 金沙江石斛 / 两河口·甘松）',
  `plant_name` varchar(150) DEFAULT NULL COMMENT '展示名（如 皎平渡·金沙江石斛）',
  `media_type` enum('photo','video') NOT NULL COMMENT '照片/视频',
  `file_path` varchar(255) DEFAULT NULL COMMENT '本地文件路径（照片或视频）',
  `external_url` varchar(500) DEFAULT NULL COMMENT '外部视频链接',
  `cover_image` varchar(255) DEFAULT NULL COMMENT '视频封面图',
  `caption` varchar(200) DEFAULT NULL COMMENT '说明/标题',
  `status` tinyint DEFAULT 0 COMMENT '0=待审核,1=已通过,2=已驳回',
  `entry_user_id` int DEFAULT NULL COMMENT '上传人',
  `audit_user_id` int DEFAULT NULL COMMENT '审核人',
  `audit_time` datetime DEFAULT NULL COMMENT '审核时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `plant_key` (`plant_key`),
  KEY `status` (`status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
