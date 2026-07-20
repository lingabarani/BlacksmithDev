import pytest
from scraper_base.category_taxonomy import (
    gender_from_text,
    is_footwear_text,
    resolve_target,
    STORAGE_CATEGORIES
)
from scraper_base.portal_config import ScrapeTarget, PortalConfig
from scraper_base.quota_planner import QuotaPlanner
from scraper_base.target_tracker import TargetTracker

def test_gender_detection():
    assert gender_from_text("kids clothes") == "kids"
    assert gender_from_text("boys and girls") == "kids"
    assert gender_from_text("womens dresses") == "women"
    assert gender_from_text("ladies fashion") == "women"
    assert gender_from_text("mens shirts") == "men"
    assert gender_from_text("male jackets") == "men"
    assert gender_from_text("unknown text") is None

def test_product_group_detection():
    assert is_footwear_text("running shoes") is True
    assert is_footwear_text("leather boots") is True
    assert is_footwear_text("summer sandals") is True
    assert is_footwear_text("t-shirt") is False
    assert is_footwear_text("jeans") is False

def test_storage_category_resolution():
    config = PortalConfig(key="test", name="test", label="test", base_url="test")
    target = ScrapeTarget(portal="test", url="http://test.com/mens-shoes", category_key="men_shoes", category="")
    resolve_target(target, config)
    assert target.gender == "men"
    assert target.product_group == "footwear"
    assert target.storage_category == "Mens_Footwear"

    target2 = ScrapeTarget(portal="test", url="http://test.com/womens-dresses", category="women_clothes")
    resolve_target(target2, config)
    assert target2.gender == "women"
    assert target2.product_group == "clothes"
    assert target2.storage_category == "Womens_Clothes"

def test_resolution_priority():
    config = PortalConfig(key="test", name="test", label="test", base_url="test", default_category="kids")
    
    # URL says men, but breadcrumb says women. Breadcrumb has higher priority.
    target = ScrapeTarget(portal="test", url="http://test.com/mens", breadcrumb="womens fashion", category_key="unknown", category="")
    resolve_target(target, config)
    assert target.gender == "women"
    
    # URL says men, but Category string says kids. Category has higher priority.
    target2 = ScrapeTarget(portal="test", url="http://test.com/mens", category="kids clothes")
    resolve_target(target2, config)
    assert target2.gender == "kids"
    
    # No signals except default
    target3 = ScrapeTarget(portal="test", url="http://test.com/item", category="")
    resolve_target(target3, config)
    assert target3.gender == "kids"

def test_weight_normalization():
    config = PortalConfig(
        key="test", name="test", label="test", base_url="test",
        category_weights={"Mens_Clothes": 0.5, "Womens_Clothes": 0.5}
    )
    # The targets only have Mens_Clothes
    targets = [
        ScrapeTarget(portal="test", url="http://test.com/men1", category="men clothes")
    ]
    planner = QuotaPlanner(config, 100, targets)
    # Since Womens_Clothes is missing, Mens_Clothes should be normalized to 1.0
    assert planner.category_quotas["Mens_Clothes"] == 100

def test_category_quota_calculation():
    config = PortalConfig(
        key="test", name="test", label="test", base_url="test",
        category_weights={"Mens_Clothes": 0.6, "Womens_Clothes": 0.4}
    )
    targets = [
        ScrapeTarget(portal="test", url="http://test.com/men1", category="men clothes"),
        ScrapeTarget(portal="test", url="http://test.com/women1", category="women clothes")
    ]
    planner = QuotaPlanner(config, 100, targets)
    assert planner.category_quotas["Mens_Clothes"] == 60
    assert planner.category_quotas["Womens_Clothes"] == 40

def test_url_quota_distribution():
    config = PortalConfig(key="test", name="test", label="test", base_url="test")
    targets = [
        ScrapeTarget(portal="test", url="http://test.com/men1", category="men clothes"),
        ScrapeTarget(portal="test", url="http://test.com/men2", category="men clothes"),
        ScrapeTarget(portal="test", url="http://test.com/men3", category="men clothes")
    ]
    planner = QuotaPlanner(config, 10, targets)
    # 10 / 3 = 3 remainder 1. So 4, 3, 3.
    quotas = list(planner.source_quotas.values())
    assert sorted(quotas) == [3, 3, 4]
    assert sum(quotas) == 10

def test_target_completion_and_skip_logic():
    config = PortalConfig(
        key="test", name="test", label="test", base_url="test",
        category_weights={"Mens_Clothes": 1.0}
    )
    targets = [ScrapeTarget(portal="test", url="http://test.com/men1", category="men clothes")]
    planner = QuotaPlanner(config, 2, targets)
    tracker = TargetTracker(planner)
    
    assert not tracker.should_stop_portal()
    assert not tracker.should_skip_storage_category("Mens_Clothes")
    assert not tracker.should_stop_source("http://test.com/men1")
    
    tracker.record_download("Mens_Clothes", "http://test.com/men1")
    assert not tracker.should_stop_portal()
    
    tracker.record_download("Mens_Clothes", "http://test.com/men1")
    assert tracker.should_stop_portal()
    assert tracker.should_skip_storage_category("Mens_Clothes")
    assert tracker.should_stop_source("http://test.com/men1")
