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
-- Table structure for table `herbarium_specimen`
--

DROP TABLE IF EXISTS `herbarium_specimen`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `herbarium_specimen` (
  `SpecimenID` varchar(50) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL COMMENT '采集号',
  `PlantID` varchar(20) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL COMMENT '关联植物ID',
  `CollectionDate` date DEFAULT NULL COMMENT '采集日期',
  `Location` varchar(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci DEFAULT NULL COMMENT '采集地点',
  `Altitude` int DEFAULT NULL COMMENT '海拔',
  `Habitat` varchar(100) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci DEFAULT NULL COMMENT '生境',
  `Identifier` varchar(50) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci DEFAULT NULL COMMENT '鉴定人',
  `IdentifyDate` date DEFAULT NULL COMMENT '鉴定日期',
  `EntryUserID` int DEFAULT NULL COMMENT '录入人ID',
  `AuditUserID` int DEFAULT NULL COMMENT '审核人ID',
  `AuditStatus` enum('Pending','Approved','Rejected') CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci DEFAULT 'Pending' COMMENT '审核状态',
  `AuditTime` datetime DEFAULT NULL COMMENT '审核时间',
  `MedicinalName` varchar(100) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci DEFAULT NULL COMMENT '药材名',
  `SpecimenCount` int DEFAULT NULL COMMENT '标本份数',
  `Usage_Text` text CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci COMMENT '用途',
  `ImagePath` varchar(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci DEFAULT NULL COMMENT '图片存储路径',
  `OcrImagePath` varchar(255) COLLATE utf8mb4_unicode_ci DEFAULT NULL COMMENT 'OCR识别原图路径',
  `PhysicalLocation` varchar(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci DEFAULT '暂无' COMMENT '物理存放位置',
  PRIMARY KEY (`SpecimenID`),
  KEY `PlantID` (`PlantID`),
  KEY `EntryUserID` (`EntryUserID`),
  KEY `AuditUserID` (`AuditUserID`),
  KEY `idx_herb_name` (`MedicinalName`),
  CONSTRAINT `herbarium_specimen_ibfk_1` FOREIGN KEY (`PlantID`) REFERENCES `plant_species` (`PlantID`),
  CONSTRAINT `herbarium_specimen_ibfk_2` FOREIGN KEY (`EntryUserID`) REFERENCES `sys_user` (`UserID`),
  CONSTRAINT `herbarium_specimen_ibfk_3` FOREIGN KEY (`AuditUserID`) REFERENCES `sys_user` (`UserID`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `herbarium_specimen`
--

LOCK TABLES `herbarium_specimen` WRITE;
/*!40000 ALTER TABLE `herbarium_specimen` DISABLE KEYS */;
INSERT INTO `herbarium_specimen` VALUES ('Y-01-01-01-148','P-0038','2025-12-21','四川省赣江县下沟段',2913,'树林','',NULL,5,NULL,'Pending',NULL,'葵花',6,'止血、消炎、止咳','uploads/herb_81a8a3d4d74946abaebd3238711b9de1.jpg','uploads/ocr_herb_137163cc82144794a4331f6aadf077c8.jpg','暂无');
/*!40000 ALTER TABLE `herbarium_specimen` ENABLE KEYS */;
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
