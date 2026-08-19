-- redarmy_plant_photos: 红军本草植物照片
CREATE TABLE IF NOT EXISTS `redarmy_plant_photos` (
  `id` int NOT NULL AUTO_INCREMENT,
  `story_id` int NOT NULL COMMENT '关联的redarmy_stories.id',
  `image_path` varchar(255) NOT NULL COMMENT '图片存储路径',
  `status` tinyint DEFAULT 0 COMMENT '0=待审核, 1=已通过, 2=已驳回',
  `entry_user_id` int DEFAULT NULL COMMENT '上传人',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `story_id` (`story_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
