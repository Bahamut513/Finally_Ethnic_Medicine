-- MySQL dump 10.13  Distrib 8.0.44, for Win64 (x86_64)
--
-- Host: localhost    Database: ethnic_medicine_db
-- ------------------------------------------------------
-- Server version	8.0.44

/*!40101 SET @OLD_CHARACTER_SET_CLIENT=@@CHARACTER_SET_CLIENT */;
/*!40101 SET @OLD_CHARACTER_SET_RESULTS=@@CHARACTER_SET_RESULTS */;
/*!40101 SET @OLD_COLLATION_CONNECTION=@@COLLATION_CONNECTION */;
/*!50503 SET NAMES utf8 */;
/*!40103 SET @OLD_TIME_ZONE=@@TIME_ZONE */;
/*!40103 SET TIME_ZONE='+00:00' */;
/*!40014 SET @OLD_UNIQUE_CHECKS=@@UNIQUE_CHECKS, UNIQUE_CHECKS=0 */;
/*!40014 SET @OLD_FOREIGN_KEY_CHECKS=@@FOREIGN_KEY_CHECKS, FOREIGN_KEY_CHECKS=0 */;
/*!40101 SET @OLD_SQL_MODE=@@SQL_MODE, SQL_MODE='NO_AUTO_VALUE_ON_ZERO' */;
/*!40111 SET @OLD_SQL_NOTES=@@SQL_NOTES, SQL_NOTES=0 */;

--
-- Table structure for table `material_specimen`
--

DROP TABLE IF EXISTS `material_specimen`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `material_specimen` (
  `MaterialID` varchar(20) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL COMMENT '自编编号',
  `PlantID` varchar(20) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL COMMENT '关联植物ID',
  `MedicineName` varchar(100) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci DEFAULT NULL COMMENT '药材名',
  `Category` varchar(50) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL COMMENT '分类',
  `Efficacy` text CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci COMMENT '功效',
  `Source` varchar(100) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci DEFAULT NULL COMMENT '来源',
  `QRCode_Link` varchar(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci DEFAULT NULL COMMENT '二维码链接',
  `EntryUserID` int DEFAULT NULL COMMENT '录入人ID',
  `AuditUserID` int DEFAULT NULL COMMENT '审核人ID',
  `AuditStatus` enum('Pending','Approved','Rejected') CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci DEFAULT 'Pending' COMMENT '审核状态',
  `AuditTime` datetime DEFAULT NULL COMMENT '审核时间',
  `ImagePath` varchar(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci DEFAULT NULL COMMENT '图片存储路径',
  `OcrImagePath` varchar(255) COLLATE utf8mb4_unicode_ci DEFAULT NULL COMMENT 'OCR识别原图路径',
  `PhysicalLocation` varchar(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci DEFAULT '暂无' COMMENT '物理存放位置',
  PRIMARY KEY (`MaterialID`),
  KEY `PlantID` (`PlantID`),
  KEY `EntryUserID` (`EntryUserID`),
  KEY `AuditUserID` (`AuditUserID`),
  KEY `idx_material_name` (`MedicineName`),
  CONSTRAINT `material_specimen_ibfk_1` FOREIGN KEY (`PlantID`) REFERENCES `plant_species` (`PlantID`),
  CONSTRAINT `material_specimen_ibfk_2` FOREIGN KEY (`EntryUserID`) REFERENCES `sys_user` (`UserID`),
  CONSTRAINT `material_specimen_ibfk_3` FOREIGN KEY (`AuditUserID`) REFERENCES `sys_user` (`UserID`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `material_specimen`
--

LOCK TABLES `material_specimen` WRITE;
/*!40000 ALTER TABLE `material_specimen` DISABLE KEYS */;
INSERT INTO `material_specimen` VALUES ('A','P-CB36A40C','a','根及根茎类','a','A',NULL,2,1,'Rejected','2025-12-10 23:09:29','uploads/mat_db132701271d494597eda2a4944dfc93.png',NULL,'暂无'),('CS-001','P-CB36A40C','佛掌参','根及根茎类','补肾益气、生精润肺。',NULL,NULL,1,1,'Approved','2025-12-10 22:55:04','uploads/update_2ea1cd5528f74f0d93ed53aefb21dee0.jpg',NULL,'暂无');
/*!40000 ALTER TABLE `material_specimen` ENABLE KEYS */;
UNLOCK TABLES;
/*!40103 SET TIME_ZONE=@OLD_TIME_ZONE */;

/*!40101 SET SQL_MODE=@OLD_SQL_MODE */;
/*!40014 SET FOREIGN_KEY_CHECKS=@OLD_FOREIGN_KEY_CHECKS */;
/*!40014 SET UNIQUE_CHECKS=@OLD_UNIQUE_CHECKS */;
/*!40101 SET CHARACTER_SET_CLIENT=@OLD_CHARACTER_SET_CLIENT */;
/*!40101 SET CHARACTER_SET_RESULTS=@OLD_CHARACTER_SET_RESULTS */;
/*!40101 SET COLLATION_CONNECTION=@OLD_COLLATION_CONNECTION */;
/*!40111 SET SQL_NOTES=@OLD_SQL_NOTES */;

-- Dump completed on 2026-05-20 19:57:49
