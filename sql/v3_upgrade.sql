-- =====================================================================
-- New Ethnic Medicine 3.0 数据库扩展脚本（幂等，可重复执行）
-- MySQL 8.0 / MariaDB 兼容：使用 information_schema 守卫 + PREPARE
-- 原则：保留原库，全部 ADD 扩展，无 DROP TABLE
-- =====================================================================

SET NAMES utf8mb4;

-- ════════════════ 1. sys_user 扩展 ════════════════

-- 1.1 Role ENUM 扩展（MODIFY 必须包含全部旧值，否则现有行被强转为空串）
SET @has_expert = (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'sys_user'
    AND COLUMN_NAME = 'Role' AND COLUMN_TYPE LIKE '%Expert%'
);
SET @ddl = IF(@has_expert = 0,
  "ALTER TABLE `sys_user` MODIFY COLUMN `Role` enum('Admin','Teacher','Student','Expert','Researcher') CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT 'Student' COMMENT '角色'",
  'SELECT 1');
PREPARE s FROM @ddl; EXECUTE s; DEALLOCATE PREPARE s;

-- 1.2 新增可空列（守卫式 ADD）
SET @c = (SELECT COUNT(*) FROM information_schema.COLUMNS
          WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='sys_user' AND COLUMN_NAME='Expertise');
SET @ddl = IF(@c=0, "ALTER TABLE `sys_user` ADD COLUMN `Expertise` VARCHAR(200) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci DEFAULT NULL COMMENT '专业领域'", 'SELECT 1');
PREPARE s FROM @ddl; EXECUTE s; DEALLOCATE PREPARE s;

SET @c = (SELECT COUNT(*) FROM information_schema.COLUMNS
          WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='sys_user' AND COLUMN_NAME='Organization');
SET @ddl = IF(@c=0, "ALTER TABLE `sys_user` ADD COLUMN `Organization` VARCHAR(200) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci DEFAULT NULL COMMENT '单位/机构'", 'SELECT 1');
PREPARE s FROM @ddl; EXECUTE s; DEALLOCATE PREPARE s;

SET @c = (SELECT COUNT(*) FROM information_schema.COLUMNS
          WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='sys_user' AND COLUMN_NAME='Title');
SET @ddl = IF(@c=0, "ALTER TABLE `sys_user` ADD COLUMN `Title` VARCHAR(100) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci DEFAULT NULL COMMENT '职称/头衔'", 'SELECT 1');
PREPARE s FROM @ddl; EXECUTE s; DEALLOCATE PREPARE s;

-- ════════════════ 2. plant_species 拼音索引列 ════════════════

SET @c = (SELECT COUNT(*) FROM information_schema.COLUMNS
          WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='plant_species' AND COLUMN_NAME='Pinyin');
SET @ddl = IF(@c=0,
  "ALTER TABLE `plant_species` ADD COLUMN `Pinyin` VARCHAR(300) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci DEFAULT NULL COMMENT '拼音全拼',
   ADD COLUMN `PinyinInitials` VARCHAR(100) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci DEFAULT NULL COMMENT '拼音首字母'",
  'SELECT 1');
PREPARE s FROM @ddl; EXECUTE s; DEALLOCATE PREPARE s;

-- ════════════════ 3. 10 张新表 ════════════════

CREATE TABLE IF NOT EXISTS `role` (
  `RoleID` INT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '角色ID',
  `RoleCode` VARCHAR(50) NOT NULL COMMENT '角色代码',
  `RoleName` VARCHAR(100) DEFAULT NULL COMMENT '角色名称',
  `Description` VARCHAR(255) DEFAULT NULL COMMENT '角色描述',
  PRIMARY KEY (`RoleID`),
  UNIQUE KEY `uk_role_code` (`RoleCode`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='角色表';

CREATE TABLE IF NOT EXISTS `permission` (
  `PermissionID` INT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '权限ID',
  `PermissionCode` VARCHAR(100) NOT NULL COMMENT '权限代码',
  `PermissionName` VARCHAR(100) DEFAULT NULL COMMENT '权限名称',
  `Description` VARCHAR(255) DEFAULT NULL COMMENT '权限描述',
  PRIMARY KEY (`PermissionID`),
  UNIQUE KEY `uk_perm_code` (`PermissionCode`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='权限表';

CREATE TABLE IF NOT EXISTS `role_permission` (
  `RoleID` INT UNSIGNED NOT NULL,
  `PermissionID` INT UNSIGNED NOT NULL,
  PRIMARY KEY (`RoleID`,`PermissionID`),
  KEY `idx_rp_permission` (`PermissionID`),
  CONSTRAINT `fk_rp_role` FOREIGN KEY (`RoleID`) REFERENCES `role` (`RoleID`) ON DELETE CASCADE,
  CONSTRAINT `fk_rp_perm` FOREIGN KEY (`PermissionID`) REFERENCES `permission` (`PermissionID`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='角色-权限关联';

CREATE TABLE IF NOT EXISTS `user_role` (
  `UserID` INT NOT NULL,
  `RoleID` INT UNSIGNED NOT NULL,
  PRIMARY KEY (`UserID`,`RoleID`),
  KEY `idx_ur_role` (`RoleID`),
  CONSTRAINT `fk_ur_user` FOREIGN KEY (`UserID`) REFERENCES `sys_user` (`UserID`) ON DELETE CASCADE,
  CONSTRAINT `fk_ur_role` FOREIGN KEY (`RoleID`) REFERENCES `role` (`RoleID`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='用户-角色关联';

CREATE TABLE IF NOT EXISTS `herb_relation` (
  `RelationID` INT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '关系ID',
  `SourceID` VARCHAR(50) NOT NULL COMMENT '源ID（植物/药材/标本/视频）',
  `SourceType` ENUM('plant','material','resin','herbarium','video') NOT NULL DEFAULT 'plant' COMMENT '源类型',
  `TargetID` VARCHAR(50) NOT NULL COMMENT '目标ID',
  `TargetType` ENUM('plant','material','resin','herbarium','video') NOT NULL DEFAULT 'material' COMMENT '目标类型',
  `RelationType` ENUM('produce','has_specimen','related','uses') NOT NULL DEFAULT 'related' COMMENT '关系类型',
  `RelationName` VARCHAR(200) DEFAULT NULL COMMENT '关系名称',
  `Description` VARCHAR(500) DEFAULT NULL COMMENT '关系描述',
  `CreatedAt` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (`RelationID`),
  UNIQUE KEY `uk_relation` (`SourceID`,`SourceType`,`TargetID`,`TargetType`,`RelationType`),
  KEY `idx_relation_source` (`SourceID`,`SourceType`),
  KEY `idx_relation_target` (`TargetID`,`TargetType`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='药材关系表（知识图谱）';

CREATE TABLE IF NOT EXISTS `specimen_extend` (
  `ExtendID` INT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '扩展ID',
  `SpecimenType` ENUM('herbarium','material','resin') NOT NULL DEFAULT 'herbarium' COMMENT '标本类型',
  `SpecimenID` VARCHAR(50) NOT NULL COMMENT '标本ID',
  `Key` VARCHAR(100) NOT NULL COMMENT '属性名',
  `Value` MEDIUMTEXT COMMENT '属性值',
  `CreatedAt` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (`ExtendID`),
  UNIQUE KEY `uk_extend` (`SpecimenType`,`SpecimenID`,`Key`),
  KEY `idx_extend` (`SpecimenType`,`SpecimenID`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='标本扩展表（科研属性）';

CREATE TABLE IF NOT EXISTS `knowledge_document` (
  `DocID` INT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '文档ID',
  `Title` VARCHAR(200) NOT NULL COMMENT '标题',
  `Content` MEDIUMTEXT COMMENT '内容',
  `Category` VARCHAR(50) DEFAULT 'general' COMMENT '分类',
  `SourceTable` VARCHAR(50) DEFAULT NULL COMMENT '来源表',
  `SourceID` VARCHAR(50) DEFAULT NULL COMMENT '来源记录ID',
  `Keywords` VARCHAR(500) DEFAULT NULL COMMENT '关键词',
  `CreatedAt` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `UpdatedAt` DATETIME DEFAULT NULL ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`DocID`),
  KEY `idx_kd_source` (`SourceTable`,`SourceID`),
  FULLTEXT KEY `ft_kd` (`Title`,`Content`,`Keywords`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='AI知识库文档';

CREATE TABLE IF NOT EXISTS `herb_location` (
  `LocationID` INT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '采集点ID',
  `PlantID` VARCHAR(20) NOT NULL COMMENT '植物ID',
  `Latitude` DECIMAL(10,7) NOT NULL COMMENT '纬度',
  `Longitude` DECIMAL(10,7) NOT NULL COMMENT '经度',
  `LocationName` VARCHAR(200) DEFAULT NULL COMMENT '地点名称',
  `Altitude` INT DEFAULT NULL COMMENT '海拔(米)',
  `CollectDate` DATE DEFAULT NULL COMMENT '采集日期',
  `Description` VARCHAR(500) DEFAULT NULL COMMENT '描述',
  `CreatedAt` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (`LocationID`),
  KEY `idx_hl_plant` (`PlantID`),
  KEY `idx_hl_latlon` (`Latitude`,`Longitude`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='药材采集点（GIS）';

CREATE TABLE IF NOT EXISTS `favorite` (
  `FavoriteID` INT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '收藏ID',
  `UserID` INT NOT NULL COMMENT '用户ID',
  `TargetType` ENUM('herbarium','material','resin','plant','video','article') NOT NULL DEFAULT 'plant' COMMENT '收藏对象类型',
  `TargetID` VARCHAR(50) NOT NULL COMMENT '收藏对象ID',
  `CreatedAt` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (`FavoriteID`),
  UNIQUE KEY `uk_fav` (`UserID`,`TargetType`,`TargetID`),
  KEY `idx_fav_user` (`UserID`),
  CONSTRAINT `fk_fav_user` FOREIGN KEY (`UserID`) REFERENCES `sys_user` (`UserID`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='收藏表';

CREATE TABLE IF NOT EXISTS `operation_log` (
  `LogID` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '日志ID',
  `UserID` INT DEFAULT NULL COMMENT '用户ID',
  `Action` VARCHAR(100) NOT NULL COMMENT '操作',
  `Module` VARCHAR(50) DEFAULT NULL COMMENT '模块',
  `Detail` VARCHAR(1000) DEFAULT NULL COMMENT '详情',
  `IP` VARCHAR(45) DEFAULT NULL COMMENT 'IP',
  `CreatedAt` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (`LogID`),
  KEY `idx_ol_user` (`UserID`),
  KEY `idx_ol_time` (`CreatedAt`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='操作日志';

-- ════════════════ 4. 种子数据 ════════════════

INSERT IGNORE INTO `role` (`RoleCode`,`RoleName`,`Description`) VALUES
 ('Admin','管理员','系统管理员，全部权限'),
 ('Teacher','教师','教师，可录入与审核'),
 ('Student','学生','学生，可录入'),
 ('Expert','专家','专家，内容与知识库维护'),
 ('Researcher','研究员','研究员，科研与数据导出');

INSERT IGNORE INTO `permission` (`PermissionCode`,`PermissionName`,`Description`) VALUES
 ('specimen.entry','标本录入','录入标本数据'),
 ('specimen.audit','标本审核','审核标本数据'),
 ('content.manage','内容管理','管理科普内容'),
 ('user.manage','用户管理','管理用户'),
 ('role.manage','角色管理','管理角色与权限'),
 ('ai.chat','AI对话','使用AI智能问答'),
 ('map.view','地图查看','查看采集分布地图'),
 ('stats.view','数据统计','查看数据统计中心'),
 ('knowledge.edit','知识库编辑','编辑AI知识库'),
 ('export.data','数据导出','导出数据');

INSERT IGNORE INTO `role_permission` (`RoleID`,`PermissionID`)
SELECT r.RoleID, p.PermissionID FROM `role` r JOIN `permission` p
WHERE r.RoleCode='Admin'
   OR (r.RoleCode='Teacher' AND p.PermissionCode IN ('specimen.entry','specimen.audit','content.manage','ai.chat','map.view','stats.view','export.data'))
   OR (r.RoleCode='Expert' AND p.PermissionCode IN ('specimen.entry','content.manage','ai.chat','map.view','stats.view','knowledge.edit'))
   OR (r.RoleCode='Researcher' AND p.PermissionCode IN ('ai.chat','map.view','stats.view','export.data','knowledge.edit'))
   OR (r.RoleCode='Student' AND p.PermissionCode IN ('specimen.entry','ai.chat','map.view'));

-- 旧用户回填 user_role（兼容层，保证 RBAC 有映射）
INSERT IGNORE INTO `user_role` (`UserID`,`RoleID`)
SELECT u.UserID, r.RoleID FROM `sys_user` u JOIN `role` r ON u.Role = r.RoleCode;

-- 知识图谱种子：植物 → 药材 / 滴胶 / 腊叶（来自现有数据联接）
INSERT IGNORE INTO `herb_relation` (`SourceID`,`SourceType`,`TargetID`,`TargetType`,`RelationType`,`RelationName`)
SELECT p.PlantID,'plant', m.MaterialID,'material','produce', m.MedicineName
FROM `material_specimen` m JOIN `plant_species` p ON m.PlantID=p.PlantID
WHERE m.AuditStatus='Approved';

INSERT IGNORE INTO `herb_relation` (`SourceID`,`SourceType`,`TargetID`,`TargetType`,`RelationType`,`RelationName`)
SELECT p.PlantID,'plant', r.ResinID,'resin','has_specimen', r.ResinName
FROM `resin_specimen` r JOIN `plant_species` p ON r.PlantID=p.PlantID
WHERE r.AuditStatus='Approved';

INSERT IGNORE INTO `herb_relation` (`SourceID`,`SourceType`,`TargetID`,`TargetType`,`RelationType`,`RelationName`)
SELECT p.PlantID,'plant', h.SpecimenID,'herbarium','has_specimen', p.ChineseName
FROM `herbarium_specimen` h JOIN `plant_species` p ON h.PlantID=p.PlantID
WHERE h.AuditStatus='Approved';

-- 演示采集点（保证地图首次打开非空）
INSERT IGNORE INTO `herb_location` (`PlantID`,`Latitude`,`Longitude`,`LocationName`,`Altitude`,`CollectDate`,`Description`) VALUES
 ('P-0060',30.0500000,101.9600000,'四川康定',3300,'2026-07-20','长鞭红景天采集点'),
 ('P-0041',30.0300000,100.9300000,'四川雅江·剪子弯山',3600,'2026-07-18','匙叶甘松采集点'),
 ('P-0040',30.9900000,103.1800000,'四川汶川·卧龙',2800,'2026-07-15','波叶大黄采集点'),
 ('P-0050',30.0000000,100.2700000,'四川理塘',4300,'2026-07-22','水母雪兔子采集点'),
 ('P-0045',33.5800000,102.9700000,'四川若尔盖',3400,'2026-07-25','红花绿绒蒿采集点');

-- ════════════════ 6. 修复：sys_user.Password 列宽（werkzeug≥3 默认 scrypt 哈希 162 字符） ════════════════
-- 原列为 VARCHAR(100)，注册/重置密码写入长哈希会超长失败（Data too long for column 'Password'）。
-- 守卫：仅当列宽 < 255 时扩宽，可重复执行。
SET @pw_len = (SELECT CHARACTER_MAXIMUM_LENGTH FROM information_schema.COLUMNS
               WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='sys_user' AND COLUMN_NAME='Password');
SET @ddl = IF(@pw_len IS NULL OR @pw_len < 255,
  "ALTER TABLE `sys_user` MODIFY COLUMN `Password` VARCHAR(255) NOT NULL COMMENT '密码（哈希或明文兼容）'",
  'SELECT 1');
PREPARE s FROM @ddl; EXECUTE s; DEALLOCATE PREPARE s;

-- ════════════════ 7. 红色本草资源卡片表（专题馆卡片，后台可增删改） ════════════════
CREATE TABLE IF NOT EXISTS `redarmy_resource` (
  `ResourceID` INT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '资源ID',
  `Name` VARCHAR(100) NOT NULL COMMENT '名称',
  `SciName` VARCHAR(200) DEFAULT NULL COMMENT '学名',
  `Place` VARCHAR(100) DEFAULT NULL COMMENT '地域标签',
  `Category` ENUM('medicinal','food','story') NOT NULL DEFAULT 'medicinal' COMMENT '资源分类：药用植物/食养资源/红色故事',
  `Event` VARCHAR(100) DEFAULT NULL COMMENT '红色文化标签/事件',
  `ImagePath` VARCHAR(500) DEFAULT NULL COMMENT '图片路径',
  `LinkName` VARCHAR(200) DEFAULT NULL COMMENT '关联本草故事显示名（详情页 name 参数）',
  `Description` VARCHAR(500) DEFAULT NULL COMMENT '简介',
  `SortOrder` INT NOT NULL DEFAULT 0 COMMENT '排序',
  `IsActive` TINYINT NOT NULL DEFAULT 1 COMMENT '是否显示',
  `CreatedAt` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `UpdatedAt` DATETIME DEFAULT NULL ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`ResourceID`),
  UNIQUE KEY `uk_rr_name` (`Name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='红色本草资源卡（长征专题馆卡片）';

-- 种子数据：14 张默认卡片（INSERT IGNORE，可重复执行）
INSERT IGNORE INTO `redarmy_resource`
  (`Name`,`SciName`,`Place`,`Category`,`Event`,`ImagePath`,`LinkName`,`Description`,`SortOrder`) VALUES
 ('金沙江石斛','Dendrobium nobile','皎平渡','medicinal','巧渡金沙江','/static/uploads/herb_5aa9e14abb8a489e98eaf5ae817f6341.png','皎平渡·金沙江石斛','金沙江河谷的"仙草"，滋阴清热、益胃生津，见证红军巧渡金沙江的战略转折。',1),
 ('蓝雪花','Ceratostigma plumbaginoides','泸定桥','medicinal','飞夺泸定桥','/static/uploads/herb_8b5c9ce69a174068b2b291a52d9ce911.jpg','飞夺泸定桥·蓝雪花','6月蓝雪如约盛放，清热解毒、活血通经，湛蓝花瓣恰似红军踏索夺桥的坚定信念。',2),
 ('红毛五加','Acanthopanax giraldii','夹金山 · 4114m','medicinal','翻越雪山','/static/uploads/herb_51faf651d931481e8030149ea494fd46.jpg','夹金山·红毛五加','祛风除湿、强筋壮骨，正是雪山行军最需要的支撑——雪域绒花见证超人的意志。',3),
 ('藏黄连','Coptis teeta','卓克基','medicinal','土司官寨','/static/uploads/herb_699c1fae97e04732a6b3326c93a839c6.jpg','卓克基·藏黄连','清热燥湿、泻火解毒，红军过土司官寨时，当地藏民以藏黄连等藏药相助。',4),
 ('毛儿盖大黄','Rheum officinale','毛儿盖','medicinal','毛儿盖会议','/static/uploads/herb_a02ec737679e45a18d7b8b211ec11ac8.jpg','毛儿盖·大黄','泻下攻积、清热泻火，助红军将士克服高原行军的身体难关。',5),
 ('松潘羌活','Notopterygium incisum','松潘草地','medicinal','过松潘草地','/static/uploads/herb_b754dd553c134f4492a8d52c89db9d93.jpg','松潘·羌活','解表散寒、祛风胜湿，为草地行军中的将士抵御风寒湿邪——一株本草守护生命。',6),
 ('巴西草原黄芪','Astragalus membranaceus','巴西','medicinal','巴西会议','/static/uploads/redarmy/herb_62fcc4b2e3864e51872f3e66cfd83bc2.jpg','巴西草原·黄芪','补气固表、利尿消肿，如同革命事业注入新的力量——走出草地，迎来新生。',7),
 ('石榴皮','Punica granatum','会理','food','会理会议','/static/uploads/herb_cdde295980aa408b9debd45fe1d07f04.jpg','会理·石榴皮','会理石榴鲜红如革命火种，涩肠止泻、止血驱虫，红军曾以石榴充饥解渴。',8),
 ('大渡河黄精','Polygonatum sibiricum','安顺场','food','强渡大渡河','/static/uploads/herb_c2a5d15156284407818e7af0027fb420.jpg','大渡河·黄精','补气养阴、健脾润肺，正是强渡大渡河后红军将士急需的能量补充。',9),
 ('小金贝母','Fritillaria unibracteata','懋功（小金）','food','两军会师','/static/uploads/herb_613a7bf7724b47b7a5b324852f5e5473.jpg','懋功·小金贝母','清热润肺、化痰止咳，如胜利的喜悦沁人心脾——两支铁流汇聚成不可战胜的力量。',10),
 ('甘孜杜鹃','Rhododendron','甘孜','food','甘孜会师','/static/uploads/herb_b98ebcf910384e6cb3c58d6cd5c6e079.jpg','甘孜·杜鹃','止咳平喘、祛风除湿，杜鹃如火绽放象征革命力量汇聚——长征精神代代相传。',11),
 ('两头毛','Incarvillea arguta','彝海 · 冕宁','story','彝海结盟','/static/uploads/herb_1d26d78916fd4a3db74b84be4bae625a.png','彝海结盟·两头毛','双角果荚恰似结盟时相握的两双手——一株植物见证民族团结的千古佳话。',12),
 ('甘松','Nardostachys jatamansi','两河口','story','两河口会议','/static/uploads/herb_ce461fd855c545a2bc52d89b5f93d346.png','两河口·甘松','理气止痛、开郁醒脾，正如会议拨开迷雾、为革命指明正确的方向。',13),
 ('红原雪莲','Saussurea involucrata','红原','story','穿越沼泽','/static/uploads/herb_1b222ea331134f84a225dfa4ae0e6d9a.jpg','红原·雪莲','温肾壮阳、调经止血，在极端高寒中傲然绽放——沼泽尽头，便是曙光。',14);

-- ════════════════ 8. 长征路线地点表（3D 地形地图节点，后台可增删改） ════════════════
CREATE TABLE IF NOT EXISTS `redarmy_node` (
  `NodeID` INT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '地点ID',
  `Place` VARCHAR(100) NOT NULL COMMENT '地点名称',
  `Lat` DECIMAL(10,7) NOT NULL COMMENT '纬度',
  `Lng` DECIMAL(10,7) NOT NULL COMMENT '经度',
  `DateEvent` VARCHAR(20) DEFAULT NULL COMMENT '事件日期',
  `Story` VARCHAR(200) DEFAULT NULL COMMENT '事件名称',
  `Icon` VARCHAR(50) NOT NULL DEFAULT 'fa-map-marker-alt' COMMENT 'FontAwesome 图标',
  `HerbName` VARCHAR(100) DEFAULT NULL COMMENT '关联本草名',
  `HerbEffect` VARCHAR(200) DEFAULT NULL COMMENT '本草功效',
  `PlantImg` VARCHAR(500) DEFAULT NULL COMMENT '本草图片路径',
  `Elevation` INT DEFAULT 0 COMMENT '海拔(米)',
  `SortOrder` INT NOT NULL DEFAULT 0 COMMENT '排序',
  `IsActive` TINYINT NOT NULL DEFAULT 1 COMMENT '是否显示',
  `CreatedAt` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `UpdatedAt` DATETIME DEFAULT NULL ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`NodeID`),
  UNIQUE KEY `uk_rn_place` (`Place`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='长征路线地图地点';

-- 种子数据：14 个默认地点（INSERT IGNORE，可重复执行）
INSERT IGNORE INTO `redarmy_node`
  (`Place`,`Lat`,`Lng`,`DateEvent`,`Story`,`Icon`,`HerbName`,`HerbEffect`,`PlantImg`,`Elevation`,`SortOrder`) VALUES
 ('皎平渡',26.3000000,102.2000000,'1935-05-03','巧渡金沙江','fa-ship','金沙江石斛','滋阴清热、益胃生津','/static/uploads/herb_5aa9e14abb8a489e98eaf5ae817f6341.png',820,1),
 ('会理',26.6500000,102.2500000,'1935-05-12','会理会议','fa-landmark','石榴皮','涩肠止泻、止血驱虫','/static/uploads/herb_cdde295980aa408b9debd45fe1d07f04.jpg',1800,2),
 ('彝海',28.8000000,102.2000000,'1935-05-22','彝海结盟','fa-handshake','两头毛','解酒醒神、清热解毒','/static/uploads/herb_1d26d78916fd4a3db74b84be4bae625a.png',2300,3),
 ('安顺场',29.4000000,102.3000000,'1935-05-25','强渡大渡河','fa-water','大渡河黄精','补气养阴、健脾润肺','/static/uploads/herb_c2a5d15156284407818e7af0027fb420.jpg',900,4),
 ('泸定桥',29.9100000,102.2300000,'1935-05-29','飞夺泸定桥','fa-bridge','蓝雪花','清热解毒、活血通经','/static/uploads/herb_8b5c9ce69a174068b2b291a52d9ce911.jpg',1320,5),
 ('夹金山',30.7500000,102.5500000,'1935-06-12','翻越雪山','fa-snowflake','红毛五加','祛风除湿、强筋壮骨','/static/uploads/herb_51faf651d931481e8030149ea494fd46.jpg',4114,6),
 ('懋功(小金)',30.9900000,102.2700000,'1935-06-12','两军会师','fa-handshake','小金贝母','清热润肺、化痰止咳','/static/uploads/herb_613a7bf7724b47b7a5b324852f5e5473.jpg',2367,7),
 ('两河口',31.1000000,102.5000000,'1935-06-26','两河口会议','fa-file-signature','甘松','理气止痛、开郁醒脾','/static/uploads/herb_ce461fd855c545a2bc52d89b5f93d346.png',3100,8),
 ('卓克基',31.6500000,102.4800000,'1935-07-01','土司官寨','fa-castle','藏黄连','清热燥湿、泻火解毒','/static/uploads/herb_699c1fae97e04732a6b3326c93a839c6.jpg',2700,9),
 ('毛儿盖',32.3500000,102.6500000,'1935-08-20','毛儿盖会议','fa-file-signature','毛儿盖大黄','泻下攻积、清热泻火','/static/uploads/herb_a02ec737679e45a18d7b8b211ec11ac8.jpg',3280,10),
 ('松潘',32.6400000,103.5900000,'1935-08-15','过草地','fa-leaf','松潘羌活','解表散寒、祛风胜湿','/static/uploads/herb_b754dd553c134f4492a8d52c89db9d93.jpg',2850,11),
 ('巴西',33.1500000,103.8000000,'1935-09-02','巴西会议','fa-flag','巴西草原黄芪','补气固表、利尿消肿','/static/uploads/redarmy/herb_62fcc4b2e3864e51872f3e66cfd83bc2.jpg',3500,12),
 ('红原',32.8000000,102.5500000,'1935-08-20','穿越沼泽','fa-hiking','红原雪莲','温肾壮阳、调经止血','/static/uploads/herb_1b222ea331134f84a225dfa4ae0e6d9a.jpg',3500,13),
 ('甘孜',31.6200000,99.9900000,'1936-07-01','甘孜会师','fa-trophy','甘孜杜鹃','止咳平喘、祛风除湿','/static/uploads/herb_b98ebcf910384e6cb3c58d6cd5c6e079.jpg',3400,14);

-- ════════════════ 9. 沿线风物·文化传承表（地域文化资源卡，后台可增删改） ════════════════
CREATE TABLE IF NOT EXISTS `redarmy_fengwu` (
  `ItemID` INT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '条目ID',
  `ItemKey` VARCHAR(50) NOT NULL COMMENT '唯一键（详情页 URL）',
  `Name` VARCHAR(100) NOT NULL COMMENT '名称',
  `Place` VARCHAR(100) DEFAULT NULL COMMENT '地域',
  `Category` ENUM('food','special','culture') NOT NULL DEFAULT 'food' COMMENT '分类：地方美食/山野特产/非遗文创',
  `Memory` VARCHAR(100) DEFAULT NULL COMMENT '红色记忆标签',
  `ImagePath` VARCHAR(500) DEFAULT NULL COMMENT '地域图片',
  `Craft` VARCHAR(300) DEFAULT NULL COMMENT '制作工艺/来源（卡片短述）',
  `Intro` TEXT COMMENT '资源介绍',
  `Env` TEXT COMMENT '生长环境',
  `Story` TEXT COMMENT '地方故事·长征记忆',
  `CraftDetail` TEXT COMMENT '制作工艺（详情）',
  `Culture` TEXT COMMENT '文化价值',
  `SortOrder` INT NOT NULL DEFAULT 0 COMMENT '排序',
  `IsActive` TINYINT NOT NULL DEFAULT 1 COMMENT '是否显示',
  `CreatedAt` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `UpdatedAt` DATETIME DEFAULT NULL ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`ItemID`),
  UNIQUE KEY `uk_rf_key` (`ItemKey`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='沿线风物·文化传承';

-- 种子数据：12 条默认风物（INSERT IGNORE，可重复执行）
INSERT IGNORE INTO `redarmy_fengwu`
  (`ItemKey`,`Name`,`Place`,`Category`,`Memory`,`ImagePath`,`Craft`,`Intro`,`Env`,`Story`,`CraftDetail`,`Culture`,`SortOrder`) VALUES
 ('jiao_ping_du','金沙江江鱼鲜','皎平渡','food','巧渡金沙江','/static/uploads/herb_5aa9e14abb8a489e98eaf5ae817f6341.png','金沙江野生江鱼，江水活水炖煮，佐河谷花椒与山葱提鲜','皎平渡位于云南禄劝与四川会理交界，金沙江河谷地带。1935年5月红军在此巧渡金沙江，江鱼是船工与红军同食的河谷风物。','金沙江河谷干热少雨，昼夜温差大，江水湍急，孕育肉质紧实的野生江鱼。','1935年5月3日至9日，中央红军在皎平渡依靠7条木船、36名船工昼夜抢渡，一举摆脱数十万追兵。江鱼炖汤，是渡江间隙军民相依最朴素的记忆。','当地渔家捕鱼后以江水洗净，整鱼入锅，佐山椒、野葱清炖，汤白味鲜；亦取鱼尾盐腌晾干，随军可携。','一江之渡，是战略转折；一碗江鱼，是军民同心。金沙江江鱼鲜承载着"渡"与"存"的生存智慧与红色记忆。',1),
 ('huili','石榴·黑山羊汤锅','会理','food','会理会议','/static/uploads/herb_cdde295980aa408b9debd45fe1d07f04.jpg','会理黑山羊慢炖数小时，汤色清亮；石榴籽入酱碟，酸香解腻','会理古称会川，川滇锁钥之地。1935年5月12日红军在此召开会理会议。会理石榴与黑山羊汤锅，是这片土地最地道的烟火。','会理日照充足、昼夜温差大，金沙江干热河谷气候成就了石榴的甜蜜与黑山羊的紧实。','会理会议进一步确立了北上方针，红军在会理短暂休整。当地群众以黑山羊、石榴招待红军，一锅羊肉暖了转战千里的将士。','黑山羊现宰现炖，配当归、山药清补；石榴籽打汁入蘸水，酸香甜辣俱全，是最具会理性格的吃法。','石榴象征红火，羊肉象征温暖。会理人的待客之道里，藏着长征路上的军民鱼水情。',2),
 ('yihai','彝家坨坨肉','彝海 · 冕宁','culture','彝海结盟','/static/uploads/herb_1d26d78916fd4a3db74b84be4bae625a.png','彝族传统"坨坨肉"：大块带骨猪肉清水煮透，蘸木姜子盐碟','彝海位于冕宁，1935年5月22日刘伯承与彝族首领小叶丹在此歃血结盟。彝家坨坨肉与苦荞粑粑，是结盟宴上的主角。','彝海为高原湖泊，四周群山环抱，苦荞在贫瘠高地顽强生长，成就彝人的主食记忆。','彝海结盟使红军顺利通过彝区，"彝海三杯酒"传为千古佳话。坨坨肉、苦荞粑粑见证了两个民族一诺千金的情谊。','坨坨肉沿袭彝族传统烹制：大块五花肉清水煮至七分熟，配花椒、木姜子盐碟蘸食；苦荞磨面揉团蒸烙，微苦回甘。','坨坨肉是彝族待客的最高礼遇，苦荞粑粑是高寒山地的生存馈赠。一餐之间，是民族相融、信念相托的红色记忆。',3),
 ('anshunchang','大渡河鱼·河滩烧烤','安顺场','food','强渡大渡河','/static/uploads/herb_c2a5d15156284407818e7af0027fb420.jpg','大渡河野生河鱼现捞现烤，河滩卵石为炉，炭火逼出油脂','安顺场在四川石棉，大渡河畔。1935年5月25日红军十七勇士强渡大渡河，大渡河鱼与河滩烧烤是渡口人家的日常。','大渡河水流湍急、山高谷深，河谷气候温润，鱼类肥美。','强渡大渡河是长征中惊心动魄的一战。勇士登岸处，河鲜与河滩烧烤是当地百姓犒劳红军的方式，也是渡口生息的延续。','河鱼以盐腌制，置于烧热的河滩卵石上炙烤，油脂滴落吱吱作响；配以石棉特有的板烧技法，最大限度保留原味。','一条大渡河，隔开生死也见证勇毅。河滩烧烤的烟火气里，是渡口人家对红军勇士最朴素的敬意。',4),
 ('ludingqiao','红樱桃·核桃糖','泸定桥','special','飞夺泸定桥','/static/uploads/herb_8b5c9ce69a174068b2b291a52d9ce911.jpg','泸定红樱桃鲜食或熬酱；核桃文火炒香，麦芽糖裹制琥珀核桃糖','泸定桥横跨大渡河，1935年5月29日红军飞夺泸定桥。泸定红樱桃、核桃糖是峡谷两岸的山野馈赠。','泸定河谷日照充足，樱桃皮薄汁甜；山核桃生于坡地，壳薄仁满。','飞夺泸定桥的壮举让"大渡桥横铁索寒"传颂至今。桥头人家以樱桃、核桃待客，甜了每一个南来北往的行人。','樱桃当日采摘即食，熬煮成酱保留酸甜；核桃仁炒香后入糖浆翻裹，冷后成糖，脆甜不粘牙，是走亲访友的佳礼。','铁索之寒与樱桃之甜，构成了泸定独特的气质——在最险的桥头，也最懂得珍惜生活的甜。',5),
 ('jiajinshan','藏香猪腊肉·牦牛酸奶','夹金山','special','翻越雪山','/static/uploads/herb_51faf651d931481e8030149ea494fd46.jpg','藏香猪散养于高原，腊肉经柏枝熏制；牦牛奶自然发酵成浓稠酸奶','夹金山海拔4000余米，是红军翻越的第一座大雪山。藏香猪、牦牛酸奶是高原牧场的珍馐。','高寒缺氧、雪线之上，藏香猪与牦牛在极端环境中生长，肉质紧实、营养丰富。','翻越夹金山，"翻过夹金，会师小金"。红军以糌粑、牦牛酸奶补充体力，藏乡人家的腊肉香飘雪山脚下。','藏香猪以高原野草饲喂，取腿肉盐腌、柏枝熏制，切片透亮；牦牛奶自然凝结，佐以青稞粉食用。','极寒之地的富饶，来自人与自然的相互成全。夹金山的腊肉与酸奶，是雪线之上最温暖的能量。',6),
 ('maogong','松茸·苹果干','懋功（小金）','special','两军会师','/static/uploads/herb_613a7bf7724b47b7a5b324852f5e5473.jpg','小金松茸清晨采挖、炭火烤食；高原苹果切片自然风干','懋功（今小金）地处高原，1935年6月红一、四方面军在此会师。松茸与苹果干是雪域小城的山野至味。','海拔2300余米，日照强烈、昼夜温差大，孕育清香肥厚的松茸与糖心苹果。','懋功会师使两支主力汇聚、士气大振。会师当日，百姓以松茸、苹果相庆，雪山脚下锣鼓喧天。','松茸以炭火轻烤、蘸盐食用最见本味；苹果切片悬挂风干，低温慢干保留脆甜，泡水即食皆宜。','会师是长征的转折点，松茸与苹果则是这座小城最慷慨的迎宾礼——高寒之地也有丰饶的喜悦。',7),
 ('lianghekou','野生菌汤锅','两河口','food','两河口会议','/static/uploads/herb_ce461fd855c545a2bc52d89b5f93d346.png','高原野生菌（青杠菌、松乳菇等）清水炖汤，不添荤腥，汤鲜味醇','两河口地处小金河谷，1935年6月26日中央在此召开两河口会议，确定北上方针。野生菌汤锅是高原人最朴素的盛宴。','高原林下湿润清凉，孕育数十种可食野生菌，天然纯净。','两河口会议为红军指明了北上建立川陕甘根据地的方向。菌汤鲜香，是山野对风尘仆仆的行军者最温柔的犒劳。','清晨采菌，去杂洗净，冷水入锅慢火清炖，仅以盐调味；菌香四溢、汤色金黄，是最地道的"山珍一锅鲜"。','一锅菌汤，百种山珍。两河口的汤锅里，煮的是高原的慷慨与红军的方向。',8),
 ('zhuokeji','青稞酒·酥油茶','卓克基','culture','土司官寨','/static/uploads/herb_699c1fae97e04732a6b3326c93a839c6.jpg','青稞发酵蒸馏成酒；砖茶熬煮兑酥油打制，咸香暖胃','卓克基土司官寨是嘉绒藏族建筑瑰宝，1935年7月红军在此休整。青稞酒与酥油茶是藏家待客的千年礼俗。','嘉绒藏区河谷高原，青稞耐寒生长，牦牛奶乳香醇厚。','毛泽东在官寨居住期间，对藏式建筑赞不绝口；藏族群众以青稞酒、酥油茶款待红军，一碗茶里是民族交融的暖意。','青稞蒸熟发酵、蒸馏取酒，微甜醇和；酥油茶取砖茶久熬，兑入酥油与盐，以茶筒"打"出乳白浓浆。','青稞酒与酥油茶是嘉绒藏族饮食文化的活态非遗。土司官寨的茶香酒香里，是藏族同胞对红军的深情。',9),
 ('maoergai','藏羊手抓·糌粑','毛儿盖','food','毛儿盖会议','/static/uploads/herb_a02ec737679e45a18d7b8b211ec11ac8.jpg','藏羊清炖手抓；青稞炒熟磨粉，拌酥油茶捏团成糌粑','毛儿盖在松潘草地边缘，1935年8月20日红军在此召开毛儿盖会议。藏羊手抓与糌粑是草地前的最后一顿"正餐"。','高原牧场水草丰美，藏羊逐草而牧、肉质鲜美；青稞耐寒，是高原主食。','毛儿盖会议决定穿越草地北上。出征前，群众以藏羊肉、糌粑为红军饯行——这一餐，撑起了最艰苦的草地行军。','藏羊肉清水加盐炖煮，配椒盐手抓食用；糌粑以炒青稞磨粉，兑酥油茶在碗中捏合成团，携行方便、耐饥。','一碗糌粑一壶茶，是高原人的生存哲学。毛儿盖的一餐一饭，化作红军走出草地的力量。',10),
 ('songpan','牦牛肉干·青稞饼','松潘','special','过草地','/static/uploads/herb_b754dd553c134f4492a8d52c89db9d93.jpg','牦牛后腿肉切条，花椒盐卤后风干；青稞饼烙制，耐储易携','松潘为"川西门户"，1935年8月红军由松潘草地进入沼泽地带。牦牛肉干与青稞饼，是走出草地的"行军粮"。','松潘高地辽阔，牦牛群逐草而居；青稞、小麦在高原成熟，磨粉制饼。','过草地是长征中最艰难的历程。牦牛肉干、青稞饼是红军随身携带的口粮，也凝结着高原百姓的无私支持。','牦牛肉切条，花椒、盐腌制，阴凉通风处风干，耐嚼咸香；青稞饼以青稞面烙制，外脆内韧、久放不坏。','一块肉干、一张青稞饼，就是"干粮即生命"的写照。松潘的风物里，藏着红军走出死亡草地的坚韧。',11),
 ('baxi','高原牦牛肉','巴西','special','巴西会议','/static/uploads/redarmy/herb_62fcc4b2e3864e51872f3e66cfd83bc2.jpg','高原牦牛散养，肉色鲜红、肌理细密，适宜生涮或酱卤','巴西位于若尔盖高地，1935年9月红军召开巴西会议，纠正错误、坚持北上。高原牦牛肉是这片草原的馈赠。','若尔盖高原海拔约3500米，牦牛耐寒粗放、逐水草而牧，肉味纯粹。','巴西会议使红军坚持了北上抗日的正确路线。草原牧民以牦牛肉相赠，成为红军翻山越岭的能量来源。','牦牛肉取背柳、腿肉，或切片涮煮，或配香料酱卤；肉质紧实、低脂高蛋白，是高原之巅的顶级食材。','巴西草原的牦牛，是高原民族几千年的伙伴。一片牛肉背后，是草原的辽阔与红军的坚持。',12);

-- ═══ 第 10 节：沿线风物·文化传承 仅保留「地方美食」（山野特产/非遗文创 前台停用，可逆） ═══
UPDATE `redarmy_fengwu` SET `IsActive` = 0 WHERE `Category` IN ('special', 'culture');
