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
-- Table structure for table `search_history`
--

DROP TABLE IF EXISTS `search_history`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `search_history` (
  `HistoryID` int NOT NULL AUTO_INCREMENT,
  `UserID` int DEFAULT NULL,
  `Keyword` varchar(100) COLLATE utf8mb4_unicode_ci NOT NULL,
  `SearchTime` datetime DEFAULT CURRENT_TIMESTAMP,
  `ResultCount` int DEFAULT '0',
  `SearchType` enum('all','herbarium','material') COLLATE utf8mb4_unicode_ci DEFAULT 'all',
  PRIMARY KEY (`HistoryID`),
  KEY `UserID` (`UserID`),
  CONSTRAINT `search_history_ibfk_1` FOREIGN KEY (`UserID`) REFERENCES `sys_user` (`UserID`) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=51 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `search_history`
--

LOCK TABLES `search_history` WRITE;
/*!40000 ALTER TABLE `search_history` DISABLE KEYS */;
INSERT INTO `search_history` VALUES (1,5,'佛掌参','2026-03-07 16:44:56',1,'all'),(2,5,'佛掌参','2026-03-07 16:45:02',1,'all'),(3,5,'佛掌参','2026-03-07 16:45:04',1,'all'),(4,5,'佛掌参','2026-03-07 16:45:08',1,'all'),(5,5,'佛掌参','2026-03-07 16:47:50',1,'all'),(6,5,'佛掌参','2026-03-07 16:47:57',1,'all'),(7,5,'佛掌参','2026-03-07 16:48:07',1,'all'),(8,5,'佛掌','2026-03-07 16:48:27',1,'all'),(9,5,'佛掌','2026-03-07 16:48:32',1,'all'),(10,5,'佛掌参','2026-03-07 18:32:33',1,'all'),(11,5,'佛掌参','2026-03-07 18:41:21',1,'all'),(12,5,'佛掌参','2026-03-07 18:41:35',1,'all'),(13,5,'佛掌参','2026-03-07 18:41:41',1,'all'),(14,5,'佛掌参','2026-03-07 18:41:53',1,'all'),(15,5,'佛掌参','2026-03-07 18:46:59',1,'all'),(16,5,'佛掌参','2026-03-07 18:46:59',1,'all'),(17,5,'佛掌参','2026-03-07 18:47:19',1,'all'),(18,5,'佛掌参','2026-03-07 18:47:19',1,'all'),(19,5,'佛掌参','2026-03-07 18:47:25',1,'all'),(20,5,'佛掌参','2026-03-07 18:47:25',1,'all'),(21,5,'佛掌参','2026-03-07 18:51:18',1,'all'),(22,5,'佛掌参','2026-03-07 18:51:18',1,'all'),(23,5,'佛掌参','2026-03-07 18:51:34',0,'herbarium'),(24,5,'佛掌','2026-03-07 18:51:41',1,'all'),(25,5,'断面','2026-03-07 18:51:47',0,'all'),(26,5,'断面','2026-03-07 18:51:47',0,'all'),(27,5,'断面','2026-03-07 18:55:41',0,'all'),(28,5,'断面','2026-03-07 18:55:41',0,'all'),(29,5,'佛掌参','2026-03-07 19:00:59',1,'all'),(30,5,'佛掌参','2026-03-07 19:00:59',1,'all'),(31,5,'清热','2026-03-07 19:09:38',0,'all'),(32,5,'清热','2026-03-07 19:09:38',0,'all'),(33,5,'枸杞','2026-03-07 19:35:26',0,'all'),(34,5,'枸杞','2026-03-07 19:35:26',0,'all'),(35,5,'枸杞','2026-03-07 19:35:30',0,'all'),(36,5,'枸杞','2026-03-07 19:35:30',0,'all'),(37,5,'药食同源','2026-03-07 19:35:35',0,'all'),(38,5,'药食同源','2026-03-07 19:35:35',0,'all'),(39,5,'民族药','2026-03-07 19:35:39',0,'all'),(40,5,'民族药','2026-03-07 19:35:39',0,'all'),(41,5,'节气养生','2026-03-07 19:35:42',0,'all'),(42,5,'节气养生','2026-03-07 19:35:42',0,'all'),(43,5,'鉴别','2026-03-07 19:36:10',0,'all'),(44,5,'鉴别','2026-03-07 19:36:10',0,'all'),(45,5,'科普','2026-03-07 19:37:47',0,'all'),(46,5,'科普','2026-03-07 19:37:47',0,'all'),(47,5,'科普','2026-03-07 19:41:31',0,'all'),(48,5,'科普','2026-03-07 19:41:31',0,'all'),(49,5,'佛掌参','2026-04-12 21:03:57',1,'all'),(50,5,'佛掌参','2026-04-12 21:03:57',1,'all');
/*!40000 ALTER TABLE `search_history` ENABLE KEYS */;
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
