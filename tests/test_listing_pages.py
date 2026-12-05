import pytest
import re
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models.user import User
from app.db.models.listing import Listing, ListingImage


def test_listing_meta_injection_and_404(client: TestClient, db_session: Session):
    # 1. Create a test user and listing
    user = User(
        email="listing_seo_test@tradecall.in",
        password_hash="fakehashedpassword",
        name="Test SEO Owner",
        phone="9999999990",
        role="owner",
        status="active"
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    listing = Listing(
        user_id=user.id,
        title="3 BHK Luxury Villa in Sector 2",
        location="Sector 2, Palwal, Haryana",
        price=7500000.0,
        description="Spacious villa with private garden and modular kitchen.",
        owner_name="Test SEO Owner",
        status="approved"
    )
    db_session.add(listing)
    db_session.commit()
    db_session.refresh(listing)

    image = ListingImage(
        listing_id=listing.id,
        file_path="listings/test_villa.webp",
        sort_order=0
    )
    db_session.add(image)
    db_session.commit()

    # 2. Test /listing/{id} redirects 301 to canonical
    res_redir = client.get(f"/listing/{listing.id}", follow_redirects=False)
    assert res_redir.status_code == 301
    canon_url = res_redir.headers["location"]
    canon_path = canon_url.replace("https://tradecall.in", "")

    # Follow the redirect to the canonical path
    res = client.get(canon_path, follow_redirects=False)
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    body = res.text

    assert "3 BHK Luxury Villa in Sector 2" in body
    assert 'meta name="description"' in body
    assert "₹ 75 Lac" in body
    assert f'link rel="canonical" href="https://tradecall.in/sector-2/3-bhk-luxury-villa-in-sector-2/TC011P-{listing.id}"' in body
    assert 'meta property="og:title"' in body
    assert 'meta name="twitter:title"' in body
    assert 'meta property="og:image"' in body
    assert 'RealEstateListing' in body
    assert '"price": 7500000.0' in body

    # Verify real HTML content inside <div id="root">
    assert "<h1>" in body
    assert '<p class="listing-price">₹ 75 Lac</p>' in body
    assert '<p class="listing-location">Sector 2, Palwal, Haryana</p>' in body
    assert 'Spacious villa with private garden' in body

    # 3. Test 404 for non-existent listing
    res_404 = client.get("/listing/9999999")
    assert res_404.status_code == 404
    assert "Listing Not Found" in res_404.text

    res_slug_404 = client.get("/palwal/villa/TC011P-9999999")
    assert res_slug_404.status_code == 404

    # 4. Test 410 for deleted listing
    res_410 = client.get("/listing/49")
    assert res_410.status_code == 410
    assert "Listing No Longer Available" in res_410.text


def test_api_x_robots_tag_middleware(client: TestClient):
    # API responses must include X-Robots-Tag: noindex
    api_res = client.get("/api/v1/listings")
    assert api_res.headers.get("X-Robots-Tag") == "noindex"

    auth_res = client.get("/api/v1/auth/csrf")
    assert auth_res.headers.get("X-Robots-Tag") == "noindex"

    # Admin routes must include X-Robots-Tag: noindex, nofollow
    admin_res = client.get("/admin/login")
    assert admin_res.headers.get("X-Robots-Tag") == "noindex, nofollow"

    # Non-API public pages must NOT have X-Robots-Tag: noindex
    health_res = client.get("/health")
    assert "X-Robots-Tag" not in health_res.headers


def test_load_base_index_html_reloads_on_mtime_change(monkeypatch, tmp_path):
    import time
    from app.routers.city_pages import load_base_index_html, _html_cache

    _html_cache["path"] = None
    _html_cache["mtime"] = 0.0
    _html_cache["content"] = None

    test_file = tmp_path / "index.html"
    test_file.write_text("<html><head><title>Default</title><script src=\"bundle-v1.js\"></script></head><body></body></html>", encoding="utf-8")
    monkeypatch.setenv("FRONTEND_INDEX_PATH", str(test_file))

    try:
        v1 = load_base_index_html()
        assert "bundle-v1.js" in v1

        time.sleep(0.05)
        test_file.write_text("<html><head><title>Default</title><script src=\"bundle-v2.js\"></script></head><body></body></html>", encoding="utf-8")

        v2 = load_base_index_html()
        assert "bundle-v2.js" in v2
        assert "bundle-v1.js" not in v2
    finally:
        _html_cache["path"] = None
        _html_cache["mtime"] = 0.0
        _html_cache["content"] = None


def test_set_or_replace_canonical_replaces_duplicates():
    from app.routers.city_pages import set_or_replace_canonical

    dirty_html = (
        '<html><head>'
        '<link rel="canonical" href="https://old1.com" />'
        '<meta name="description" content="test" />'
        '<link href=\'https://old2.com\' rel=\'canonical\'>'
        '</head><body><div id="root"></div></body></html>'
    )
    clean_html = set_or_replace_canonical(dirty_html, "https://tradecall.in/clean")
    matches = re.findall(r'<link\b[^>]*\brel=["\']canonical["\']', clean_html, re.IGNORECASE)
    assert len(matches) == 1
    assert '<link rel="canonical" href="https://tradecall.in/clean" />' in clean_html
    assert "https://old1.com" not in clean_html
    assert "https://old2.com" not in clean_html


def test_single_canonical_count_on_all_pages(client: TestClient, db_session: Session):
    user = User(
        email="penthouse_test@tradecall.in",
        password_hash="fakehashedpassword",
        name="Penthouse Owner",
        phone="9999999998",
        role="owner",
        status="active"
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    listing = Listing(
        user_id=user.id,
        title="4 BHK Penthouse in Central Park",
        description="Exclusive penthouse with panoramic skyline views.",
        price=35000000.0,
        location="Sector 42, Gurugram, Haryana",
        owner_name="Penthouse Owner",
        status="approved",
        is_featured=True
    )
    db_session.add(listing)
    db_session.commit()
    db_session.refresh(listing)

    # 1. Home page "/"
    res_home = client.get("/")
    assert res_home.status_code == 200
    home_canonicals = re.findall(r'<link\b[^>]*\brel=["\']canonical["\']', res_home.text, re.IGNORECASE)
    assert len(home_canonicals) == 1
    assert '<link rel="canonical" href="https://tradecall.in/" />' in res_home.text
    assert "<title>Buy, Sell & Rent Property - TradeCall India</title>" in res_home.text
    assert "<h1>Buy, Sell & Rent Property</h1>" in res_home.text

    # 2. Slug listing page "/<city>/<slug>/TC011P-<id>"
    res_slug = client.get(f"/sector-42/4-bhk-penthouse-in-central-park/TC011P-{listing.id}")
    assert res_slug.status_code == 200
    slug_canonicals = re.findall(r'<link\b[^>]*\brel=["\']canonical["\']', res_slug.text, re.IGNORECASE)
    assert len(slug_canonicals) == 1
    assert f'href="https://tradecall.in/sector-42/4-bhk-penthouse-in-central-park/TC011P-{listing.id}"' in res_slug.text

    # 3. City page "/properties/<city>"
    res_city = client.get("/properties/mumbai")
    assert res_city.status_code == 200
    city_canonicals = re.findall(r'<link\b[^>]*\brel=["\']canonical["\']', res_city.text, re.IGNORECASE)
    assert len(city_canonicals) == 1
    assert '<link rel="canonical" href="https://tradecall.in/properties/mumbai" />' in res_city.text
    assert "<h1>Properties in Mumbai</h1>" in res_city.text


def test_non_residential_listings_do_not_inject_bhk(db_session: Session):
    from app.routers.listing_pages import compute_listing_seo_title

    # 1. Agriculture listing with dirty 2BHK in form_data
    agri_listing = Listing(
        id=7771,
        user_id=1,
        title="Agriculture Land for Sale on 33 ft Road, Sarai Khatela Palwal",
        location="Sarai Khatela, Palwal, Haryana",
        price=42500000.0,
        status="approved",
        form_data={
            "propType": "agriculture",
            "bhk": "2BHK",
            "locality": "Sarai Khatela",
            "city": "Palwal",
            "forWhat": "sale"
        }
    )
    agri_title = compute_listing_seo_title(agri_listing, db_session)
    assert "2BHK" not in agri_title
    assert "Agriculture Land for Sale on 33 ft Road, Sarai Khatela Palwal - ₹ 4.25 Cr | TradeCall India" == agri_title

    # 2. Commercial listing with dirty 2BHK in form_data
    comm_listing = Listing(
        id=7772,
        user_id=1,
        title="Commercial Property for Sale in Minar Gate, Palwal",
        location="Minar Gate, Palwal, Haryana",
        price=12000000.0,
        status="approved",
        form_data={
            "propType": "commercial",
            "bhk": "2BHK",
            "locality": "Minar Gate",
            "city": "Palwal",
            "forWhat": "sale"
        }
    )
    comm_title = compute_listing_seo_title(comm_listing, db_session)
    assert "2BHK" not in comm_title
    assert "Commercial Property for Sale in Minar Gate, Palwal - ₹ 1.2 Cr | TradeCall India" == comm_title

    # 3. Plot listing with dirty 2BHK in form_data
    plot_listing = Listing(
        id=7773,
        user_id=1,
        title="Plot for Sale in HUDA Sector, Palwal",
        location="HUDA Sector, Palwal, Haryana",
        price=14000000.0,
        status="approved",
        form_data={
            "propType": "plot",
            "bhk": "2BHK",
            "plotArea": "100",
            "plotUnit": "Sq.Yd",
            "locality": "HUDA Sector",
            "city": "Palwal",
            "forWhat": "sale"
        }
    )
    plot_title = compute_listing_seo_title(plot_listing, db_session)
    assert "2BHK" not in plot_title
    # The size of the plot leads the title, as it does in the app
    assert "100 Sq.Yd Plot for Sale in HUDA Sector, Palwal - ₹ 1.4 Cr | TradeCall India" == plot_title

    # 4. Residential Flat should keep BHK
    flat_listing = Listing(
        id=7774,
        user_id=1,
        title="3BHK Flat for Sale in Tarang Residency, Palwal",
        location="Tarang Residency, Palwal, Haryana",
        price=8335000.0,
        status="approved",
        form_data={
            "propType": "flat",
            "bhk": "3BHK",
            "locality": "Tarang Residency",
            "city": "Palwal",
            "forWhat": "sale"
        }
    )
    flat_title = compute_listing_seo_title(flat_listing, db_session)
    assert "3BHK Flat for Sale in Tarang Residency, Palwal - ₹ 83.35 Lac | TradeCall India" == flat_title


def test_trailing_quot_junk_redirects_and_two_part_city_location(client: TestClient, db_session: Session):
    from app.routers.listing_pages import parse_listing_id
    from app.routers.public_pages import _extract_biz_city

    user = User(
        email="quot_city_test@tradecall.in",
        password_hash="fakehashedpassword",
        name="City Test Owner",
        phone="9999999977",
        role="owner",
        status="active",
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    listing = Listing(
        user_id=user.id,
        title="Commercial Property for Sale in NIT 5, Faridabad",
        location="Palwal, Haryana",
        price=5500000.0,
        owner_name="City Test Owner",
        status="approved",
        form_data={"propType": "commercial", "forWhat": "sale"},
    )
    db_session.add(listing)
    db_session.commit()
    db_session.refresh(listing)

    assert parse_listing_id(f"TC011P-{listing.id}&quot") == listing.id
    assert parse_listing_id(f"TC011P-{listing.id}&quot;") == listing.id
    assert parse_listing_id(f'TC011P-{listing.id}"') == listing.id
    assert parse_listing_id(f"TC011P-{listing.id})") == listing.id
    assert parse_listing_id(f"TC011P-{listing.id}abc") is None
    assert parse_listing_id(f"TC011P-{listing.id}&quotabc") is None

    canonical = f"https://tradecall.in/palwal/commercial-property-for-sale-in-nit-5-faridabad/TC011P-{listing.id}"
    for suffix in ("&quot", "&quot;", '"', ")"):
        redir = client.get(
            f"/palwal/commercial-property-for-sale-in-nit-5-faridabad/TC011P-{listing.id}{suffix}",
            follow_redirects=False,
        )
        assert redir.status_code == 301
        assert redir.headers["location"] == canonical

    bad_alpha = client.get(
        f"/palwal/commercial-property-for-sale-in-nit-5-faridabad/TC011P-{listing.id}abc",
        follow_redirects=False,
    )
    assert bad_alpha.status_code == 410

    # 2-part "Palwal, Haryana" location resolves city=Palwal (not Haryana)
    page_res = client.get(f"/palwal/commercial-property-for-sale-in-nit-5-faridabad/TC011P-{listing.id}")
    assert page_res.status_code == 200
    assert 'href="/properties/palwal"' in page_res.text
    assert "/properties/haryana" not in page_res.text
    assert "/haryana/palwal" not in page_res.text
    assert _extract_biz_city(listing) == "Palwal"
