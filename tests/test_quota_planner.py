import unittest
from scraper_base import QuotaPlanner, PortalConfig, ScrapeTarget

class TestQuotaPlanner(unittest.TestCase):
    def test_weight_normalization(self):
        config = PortalConfig(
            key="test",
            name="test",
            label="Test",
            base_url="https://test.com",
            category_weights={
                "Mens_Clothes": 30,
                "Womens_Clothes": 30,
                "Kids_Clothes": 20,
                "Mens_Footwear": 10,
                "Womens_Footwear": 10
            }
        )
        targets = [
            ScrapeTarget("test", "men_clothes", "url1", gender="men", source_url="url1"),
            ScrapeTarget("test", "women_clothes", "url2", gender="women", source_url="url2"),
            ScrapeTarget("test", "kids_clothes", "url3", gender="kids", source_url="url3"),
            ScrapeTarget("test", "accessories", "url4", gender="men", category_key="men-footwear", source_url="url4", subcategory="footwear"),
            ScrapeTarget("test", "women_accessories", "url5", gender="women", category_key="women-footwear", source_url="url5", subcategory="footwear"),
        ]
        
        # 100 weights total
        planner = QuotaPlanner(config, 500, targets)
        
        self.assertEqual(planner.category_quotas["Mens_Clothes"], 150)
        self.assertEqual(planner.category_quotas["Womens_Clothes"], 150)
        self.assertEqual(planner.category_quotas["Kids_Clothes"], 100)
        self.assertEqual(planner.category_quotas["Mens_Footwear"], 50)
        self.assertEqual(planner.category_quotas["Womens_Footwear"], 50)

    def test_portal_defaults(self):
        # asos has defaults
        config = PortalConfig(
            key="asos",
            name="asos",
            label="ASOS",
            base_url="https://asos.com",
        )
        # Assuming only Mens_Clothes and Womens_Clothes targets are provided
        targets = [
            ScrapeTarget("asos", "men_clothes", "url1", gender="men", source_url="url1"),
            ScrapeTarget("asos", "women_clothes", "url2", gender="women", source_url="url2"),
        ]
        
        # Original asos default for Men/Women clothes is 0.30 each. Total present = 0.60
        # They should be normalized to 0.5 and 0.5.
        planner = QuotaPlanner(config, 500, targets)
        
        self.assertEqual(planner.category_quotas["Mens_Clothes"], 250)
        self.assertEqual(planner.category_quotas["Womens_Clothes"], 250)

    def test_source_url_distribution(self):
        config = PortalConfig(
            key="test",
            name="test",
            label="Test",
            base_url="https://test.com",
            category_weights={
                "Mens_Clothes": 1.0,
            }
        )
        targets = [
            ScrapeTarget("test", "men_clothes", "url1", gender="men", source_url="url1"),
            ScrapeTarget("test", "men_clothes", "url2", gender="men", source_url="url2"),
            ScrapeTarget("test", "men_clothes", "url3", gender="men", source_url="url3"),
        ]
        
        planner = QuotaPlanner(config, 100, targets)
        
        self.assertEqual(planner.category_quotas["Mens_Clothes"], 100)
        # 100 / 3 = 33, remainder 1
        # source_quotas should be 34, 33, 33
        quotas = sorted(list(planner.source_quotas.values()), reverse=True)
        self.assertEqual(quotas, [34, 33, 33])

if __name__ == '__main__':
    unittest.main()
