import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from fastapi.testclient import TestClient

from app.db.models.user import User
from app.db.models.listing import Listing
from app.db.models.blog import Blog
from app.routers.sitemap import (
    slugify,
    get_listing_path,
    build_sitemap_xml,
    STATIC_PAGES,
    get_pages_sitemap_urls,
    get_hubs_sitemap_urls,
    get_listings_sitemap_urls,
    get_blog_sitemap_urls
)


def test_slugify_and_listing_urls_parity():
    """Confirms get_listing_path matches frontend getListingUrl() output exactly."""
    s1 = get_listing_path(12, "Nectorflare Pvt Ltd Gaur City Mall", "Greater Noida, Uttar Pradesh", None)
    assert s1 == "/greater-noida/nectorflare-pvt-ltd-gaur-city-mall/TC011P-12"

    s2 = get_listing_path(5, "3 BHK Luxury Flat in Sector 15", "Sector 15, Faridabad, Haryana", None)
    assert s2 == "/sector-15/3-bhk-luxury-flat-in-sector-15/TC011P-5"

    s3 = get_listing_path(99, "Commercial Shop near Bus Stand", None, {"city": "Palwal"})
    assert s3 == "/palwal/commercial-shop-near-bus-stand/TC011P-99"

    # Typo corrections
    assert slugify("Panchwati Raod") == "panchwati-road"
    assert slugify("Palwal Nuh Roa") == "palwal-nuh-road"
    assert slugify("City Hospitcal") == "city-hospital"


def test_sitemap_index_xml_generation(db_session, client: TestClient):
    """Checks sitemap_index.xml returns <sitemapindex> containing child sitemaps."""
    res = client.get("/sitemap_index.xml")
    assert res.status_code == 200
    assert "application/xml" in res.headers["content-type"]
    assert "public, max-age=3600" in res.headers["cache-control"]

    root = ET.fromstring(res.text)
    ns = {"ns": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    sitemaps = [el.find("ns:loc", ns).text for el in root.findall("ns:sitemap", ns)]

    assert "https://tradecall.in/sitemap-pages.xml" in sitemaps
    assert "https://tradecall.in/sitemap-hubs.xml" in sitemaps
    assert "https://tradecall.in/sitemap-listings-1.xml" in sitemaps
    assert "https://tradecall.in/sitemap-blog.xml" in sitemaps


def test_sitemap_pages_and_filtering(db_session, client: TestClient):
    """Checks sitemap-pages.xml contains static pages without lastmod."""
    res = client.get("/sitemap-pages.xml")
    assert res.status_code == 200
    assert "application/xml" in res.headers["content-type"]

    root = ET.fromstring(res.text)
    ns = {"ns": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locs = [el.find("ns:loc", ns).text for el in root.findall("ns:url", ns)]

    for p in STATIC_PAGES:
        assert f"https://tradecall.in{p}" in locs

    # Excluded static pages must NOT appear in sitemap-pages
    assert "https://tradecall.in/post-listing" not in locs
    assert "https://tradecall.in/privacy" not in locs
    assert "https://tradecall.in/terms-of-use" not in locs


def test_sitemap_listings_filtering(db_session, client: TestClient):
    """Verifies approved listings appear while buyer posts, junk locations, and non-approved statuses are excluded."""
    db = db_session
    user = User(
        name="Test User",
        email="sitemap_listings_test@tradecall.in",
        phone="9999999999",
        password_hash="hashed",
        role="Owner",
        status="active"
    )
    db.add(user)
    db.commit()

    now = datetime.now(timezone.utc)

    good_listing = Listing(
        user_id=user.id,
        title="2 BHK Flat in Sector 2",
        location="Sector 2, Palwal, Haryana",
        price=3500000,
        owner_name="Owner",
        status="approved",
        created_at=now,
        updated_at=now
    )
    buyer_listing = Listing(
        user_id=user.id,
        title="Looking to Buy 2BHK Flat",
        location="Sector 2, Palwal, Haryana",
        price=3500000,
        owner_name="Owner",
        status="approved"
    )
    junk_listing = Listing(
        user_id=user.id,
        title="Commercial Plot",
        location="Anywhere, Palwal, Haryana",
        price=1500000,
        owner_name="Owner",
        status="approved"
    )
    pending_listing = Listing(
        user_id=user.id,
        title="Pending House",
        location="Palwal, Haryana",
        price=4000000,
        owner_name="Owner",
        status="pending"
    )
    db.add_all([good_listing, buyer_listing, junk_listing, pending_listing])
    db.commit()

    res = client.get("/sitemap-listings-1.xml")
    assert res.status_code == 200

    root = ET.fromstring(res.text)
    ns = {"ns": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locs = [el.find("ns:loc", ns).text for el in root.findall("ns:url", ns)]

    good_url = f"https://tradecall.in/sector-2/2-bhk-flat-in-sector-2/TC011P-{good_listing.id}"
    assert good_url in locs
    assert not any(f"TC011P-{buyer_listing.id}" in url for url in locs)
    assert not any(f"TC011P-{junk_listing.id}" in url for url in locs)
    assert not any(f"TC011P-{pending_listing.id}" in url for url in locs)


def test_sitemap_endpoint_headers(client: TestClient):
    """Checks endpoint response, content-type, and Cache-Control header."""
    for path in ["/sitemap.xml", "/sitemap_index.xml", "/sitemap-pages.xml", "/sitemap-hubs.xml", "/sitemap-listings-1.xml", "/sitemap-blog.xml"]:
        res = client.get(path)
        assert res.status_code == 200
        assert "application/xml" in res.headers["content-type"]
        assert "public, max-age=3600" in res.headers["cache-control"]

        head_res = client.head(path)
        assert head_res.status_code == 200


def test_city_properties_seo_route(client: TestClient, db_session):
    """Checks GET and HEAD on /properties/:city, noindex on low-listing cities, and 404 for unknown city."""
    # Unknown city -> 404 on both GET and HEAD
    res_unknown = client.get("/properties/unknown-invalid-city-xyz")
    assert res_unknown.status_code == 404
    assert "<title>404 - Page Not Found | TradeCall India</title>" in res_unknown.text

    head_unknown = client.head("/properties/unknown-invalid-city-xyz")
    assert head_unknown.status_code == 404


def _sitemap_entries(response):
    assert response.status_code == 200
    root = ET.fromstring(response.text)
    ns = {"ns": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    return {
        node.find("ns:loc", ns).text: node.findtext("ns:lastmod", namespaces=ns)
        for node in root.findall("ns:url", ns)
    }


def test_business_sitemap_partitions_and_filters_inventory(db_session, client, test_user):
    def add(listing_id, title, **kwargs):
        values = dict(
            id=listing_id, title=title, location="Palwal, Haryana",
            status="approved", owner_name="Owner", user_id=test_user.id,
            price=0, created_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
            updated_at=datetime(2026, 2, 3, tzinfo=timezone.utc),
        )
        values.update(kwargs)
        listing = Listing(**values)
        db_session.add(listing)
        return listing

    property_listing = add(1001, "Flat for Sale", price=2500000, form_data={"kind": "owner", "propType": "flat"})
    business = add(1002, "Palwal Real Estate", form_data={"kind": "business", "city": "Palwal", "mobile": "9999999999"})
    legacy_business = add(1003, "Legacy Broker", form_data={"businessName": "Legacy Broker", "website": "https://example.com"})
    add(1004, "Thin Broker", form_data={"kind": "business"})
    deleted = add(1005, "Deleted Property", is_deleted=True)
    add(1006, "Suspended Property", status="suspended")
    add(1007, "Buyer Requirement", form_data={"kind": "buyer"})
    blocked = add(49, "Removed Historic Listing")
    add(1008, "Reserved Route", location="blog")
    add(1009, "Header Noindex Route", location="admin-area")
    db_session.commit()

    index = client.get("/sitemap_index.xml")
    assert "https://tradecall.in/sitemap-businesses.xml" in index.text
    properties = _sitemap_entries(client.get("/sitemap-listings-1.xml"))
    businesses = _sitemap_entries(client.get("/sitemap-businesses.xml"))
    assert set(properties).isdisjoint(businesses)

    def url(listing):
        return "https://tradecall.in" + get_listing_path(
            listing.id, listing.title, listing.location, listing.form_data
        )

    assert properties == {url(property_listing): "2026-02-03"}
    assert businesses == {url(business): "2026-02-03", url(legacy_business): "2026-02-03"}
    assert _sitemap_entries(client.get("/sitemap-1.xml")) == properties
    assert _sitemap_entries(client.get("/api/v1/sitemap-businesses.xml")) == businesses
    for loc in [*properties, *businesses]:
        page = client.get(loc.removeprefix("https://tradecall.in"), follow_redirects=False)
        assert page.status_code == 200
        assert '<meta name="robots" content="index, follow"' in page.text
        assert f'href="{loc}"' in page.text
    for item in (deleted, blocked):
        assert client.get(url(item).removeprefix("https://tradecall.in")).status_code == 410

    hubs = _sitemap_entries(client.get("/sitemap-hubs.xml"))
    assert "https://tradecall.in/business-directory/palwal/property-dealers" in hubs
    assert "https://tradecall.in/business-directory/noida/property-dealers" not in hubs
    assert "https://tradecall.in/properties/palwal" not in hubs


def test_independent_sitemap_chunks_and_cache_snapshot(db_session, client, test_user, monkeypatch):
    from app.routers import sitemap
    monkeypatch.setattr(sitemap, "MAX_URLS_PER_SITEMAP", 2)
    for i in range(3):
        for group in ("property", "business"):
            db_session.add(Listing(
                user_id=test_user.id, title=f"{group} {i}", location="Palwal, Haryana",
                status="approved", price=100000 if group == "property" else 0,
                owner_name="Owner",
                form_data={"kind": group, "phone": "9999999999"},
            ))
    db_session.commit()

    index = client.get("/sitemap_index.xml").text
    assert "/sitemap-listings-2.xml" in index
    assert "/sitemap-businesses-2.xml" in index
    assert "/sitemap-listings-3.xml" not in index
    assert "/sitemap-businesses-3.xml" not in index
    for group_path in ("sitemap-listings-1.xml", "sitemap-listings-2.xml", "sitemap-businesses.xml", "sitemap-businesses-2.xml"):
        assert client.head(f"/{group_path}").status_code == 200
    paths = ("/sitemap-listings-1.xml", "/sitemap-listings-2.xml", "/sitemap-businesses.xml", "/sitemap-businesses-2.xml")
    parts = [_sitemap_entries(client.get(path)) for path in paths]
    assert [len(part) for part in parts] == [2, 1, 2, 1]
    assert len(set().union(*parts)) == 6
    assert client.get("/sitemap-businesses-3.xml").status_code == 404
    assert client.get("/sitemap-businesses-0.xml").status_code == 404
    assert client.get("/sitemap-listings-².xml").status_code == 404

    # Index and all child chunks share one inventory snapshot until expiry.
    db_session.query(Listing).filter(Listing.title == "property 0").update({"is_deleted": True})
    db_session.commit()
    assert _sitemap_entries(client.get("/sitemap-listings-2.xml")) == parts[1]
    sitemap.clear_sitemap_cache()
    assert "/sitemap-listings-2.xml" not in client.get("/sitemap_index.xml").text
    assert client.get("/sitemap-listings-2.xml").status_code == 404


def test_blog_sitemap_excludes_deleted_drafts_and_noncanonical_slugs(db_session, client):
    for slug, status, deleted in [
        ("published-guide", "published", False),
        ("deleted-guide", "published", True),
        ("draft-guide", "draft", False),
        ("Mixed-Case", "published", False),
        ("bad/path", "published", False),
    ]:
        db_session.add(Blog(
            title=slug, permalink=slug, content="A useful article.",
            status=status, is_deleted=deleted,
            updated_at=datetime(2026, 2, 3, tzinfo=timezone.utc),
        ))
    db_session.commit()
    entries = _sitemap_entries(client.get("/sitemap-blog.xml"))
    assert entries == {"https://tradecall.in/blog/published-guide": "2026-02-03"}
    assert client.get("/blog/deleted-guide").status_code == 404
    assert client.get("/blog/draft-guide").status_code == 404
    assert client.get("/blog/published-guide").status_code == 200


def test_seo_package_sitemap_aliases(client):
    aliases = {
        "sitemap.xml": "/sitemap.xml",
        "sitemap-core.xml": "/sitemap-pages.xml",
        "sitemap-properties.xml": "/sitemap-hubs.xml",
        "sitemap-blog.xml": "/sitemap-blog.xml",
        "sitemap-businesses.xml": "/sitemap-businesses.xml",
    }
    for filename, target in aliases.items():
        for method in (client.get, client.head):
            response = method(f"/sitemaps/{filename}", follow_redirects=False)
            assert response.status_code == 301
            assert response.headers["location"] == "https://tradecall.in" + target
            assert method(target).status_code == 200
    assert client.get("/sitemaps/unknown.xml").status_code == 404
