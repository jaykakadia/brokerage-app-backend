import time
import re
import math
from datetime import datetime
from xml.sax.saxutils import escape
from urllib.parse import quote
from threading import RLock
from typing import Optional, Any, List, Dict
from collections import defaultdict
from fastapi import APIRouter, Depends, Response, HTTPException, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.core.dependencies import get_db
from app.db.models.listing import Listing
from app.db.models.blog import Blog
from app.core.cities import MIN_HUB_LISTINGS, MIN_LOCALITY_LISTINGS, is_indexable_locality_slug, slugify_city, slugify_locality, get_city_display_name
from app.core.validation_rules import is_buyer_requirement, is_thin_business, is_business_listing
from app.core.seo_routes import KNOWN_DELETED_LISTING_IDS, RESERVED_LISTING_PREFIXES, RESERVED_LOCALITY_SEGMENTS, is_noindex_path
from app.core.type_hubs import MIN_TYPE_HUB_LISTINGS, TYPE_TO_HUB_SLUG, canonical_prop_type, listing_city_slug

router = APIRouter(tags=["Sitemap"])

BASE_URL = "https://tradecall.in"
CACHE_TTL_SECONDS = 3600
MAX_URLS_PER_SITEMAP = 50000

_cache_lock = RLock()
_cache: Dict[str, Any] = {
    "index": None,
    "pages": None,
    "hubs": None,
    "listings": {},
    "businesses": {},
    "inventory": None,
    "blog": None,
    "timestamp": 0.0
}

STATIC_PAGES = [
    "/",
    "/about",
    "/contact",
    "/cities",
    "/business-directory",
    "/blog",
    "/faq",
]


def slugify(text: Optional[str]) -> str:
    """Matches frontend slugify() in url.ts: ASCII \\w, with typo corrections."""
    if not text:
        return ""
    text = str(text).lower().strip()
    text = re.sub(r"[^\w\s-]", "", text, flags=re.ASCII)
    text = re.sub(r"\s+", "-", text)
    text = re.sub(r"-+", "-", text)
    text = text.replace("panchwati-raod", "panchwati-road")
    text = re.sub(r"palwal-nuh-roa(?=-|$)", "palwal-nuh-road", text)
    text = text.replace("hospitcal", "hospital")
    return text


def get_listing_path(listing_id: int, title: Optional[str], location: Optional[str], form_data: Any) -> str:
    """Matches frontend getListingUrl() in url.ts: /:city/:slug/:uniqueId."""
    loc_part = None
    if location:
        parts = location.split(",")
        if parts and parts[0]:
            loc_part = parts[0].strip()

    city_candidate = loc_part
    if not city_candidate and isinstance(form_data, dict):
        city_candidate = form_data.get("city")
    if not city_candidate:
        city_candidate = "NCR"

    city = slugify(city_candidate) or "ncr"
    title_slug = slugify(title) or "property-listing"
    unique_id = f"TC011P-{listing_id}"
    return f"/{city}/{title_slug}/{unique_id}"


def _format_date(dt: Optional[datetime]) -> str:
    if dt:
        return dt.strftime("%Y-%m-%d")
    return ""


def is_buyer_post_or_junk(title: Optional[str], description: Optional[str], location: Optional[str]) -> bool:
    t = (title or "").lower().strip()
    d = (description or "").lower().strip()
    loc = (location or "").lower().strip()
    if "looking to buy" in t or "looking to buy" in d or t.startswith("looking for") or t.startswith("wanted"):
        return True
    if "anywhere" in loc:
        return True
    return False


def render_urlset(urls: List[Dict[str, Optional[str]]]) -> str:
    """Renders a standard <urlset> XML document."""
    elements = []
    for u in urls:
        lastmod_tag = f"\n    <lastmod>{escape(u['lastmod'])}</lastmod>" if u.get("lastmod") else ""
        elements.append(f"""  <url>
    <loc>{escape(u['loc'])}</loc>{lastmod_tag}
  </url>""")
    return '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "\n".join(elements) + "\n</urlset>\n"


def render_sitemap_index(sitemaps: List[str]) -> str:
    """Renders a <sitemapindex> pointing to child sitemaps."""
    elements = []
    for loc in sitemaps:
        elements.append(f"""  <sitemap>
    <loc>{escape(loc)}</loc>
  </sitemap>""")
    return '<?xml version="1.0" encoding="UTF-8"?>\n<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "\n".join(elements) + "\n</sitemapindex>\n"


def get_pages_sitemap_urls() -> List[Dict[str, Optional[str]]]:
    return [{"loc": f"{BASE_URL}{path}", "lastmod": None} for path in STATIC_PAGES]


def _eligible_listings(db: Session):
    """Read only SEO fields; exclude records that cannot have an indexable detail page."""
    rows = (
        db.query(
            Listing.id, Listing.title, Listing.description, Listing.location,
            Listing.price, Listing.form_data, Listing.updated_at, Listing.created_at,
        )
        .filter(
            Listing.status == "approved",
            Listing.is_deleted.is_(False),
            Listing.id.notin_(KNOWN_DELETED_LISTING_IDS),
        )
        .order_by(Listing.id.desc())
        .all()
    )
    for row in rows:
        if is_buyer_post_or_junk(row.title, row.description, row.location):
            continue
        if is_buyer_requirement(row.title, row.form_data) or is_thin_business(row):
            continue
        path = get_listing_path(row.id, row.title, row.location, row.form_data)
        _, city, title, _ = path.split("/")
        if is_noindex_path(path) or city in RESERVED_LISTING_PREFIXES or (city == "hi" and title == "properties"):
            continue
        yield row, path


def get_hubs_sitemap_urls(db: Session) -> List[Dict[str, Optional[str]]]:
    """Advertise populated, canonical hubs only, without speculative modification dates."""
    city_counts: Dict[str, int] = defaultdict(int)
    locality_counts: Dict[tuple, int] = defaultdict(int)
    type_counts: Dict[tuple, int] = defaultdict(int)
    businesses = []
    for row, _ in _eligible_listings(db):
        if is_business_listing(row.form_data, row.price):
            businesses.append(row)
            continue
        city = listing_city_slug(row.location, row.form_data)
        if not city:
            continue
        city_counts[city] += 1
        fd = row.form_data if isinstance(row.form_data, dict) else {}
        raw_loc = fd.get("locality")
        if not raw_loc and row.location:
            raw_loc = row.location.split(",")[0].strip()
        locality = slugify_locality(str(raw_loc or ""))
        if (
            locality and locality != city and slugify_city(str(raw_loc or "")) != city
            and not is_noindex_path(f"/{city}/{locality}")
            and city not in RESERVED_LISTING_PREFIXES
            and city not in RESERVED_LOCALITY_SEGMENTS
            and locality not in RESERVED_LOCALITY_SEGMENTS
            and is_indexable_locality_slug(locality)
        ):
            locality_counts[(city, locality)] += 1
        type_slug = TYPE_TO_HUB_SLUG.get(canonical_prop_type(fd) or "")
        if type_slug:
            type_counts[(city, type_slug)] += 1

    paths = set()
    known_cities = {city for city in city_counts if get_city_display_name(city, db=db)}
    for city in known_cities:
        if city_counts[city] >= MIN_HUB_LISTINGS:
            paths.add(f"/properties/{city}")
            if city in ("palwal", "faridabad"):
                paths.add(f"/hi/properties/{city}")
    for (city, locality), count in locality_counts.items():
        if city in known_cities and count >= MIN_LOCALITY_LISTINGS:
            paths.add(f"/{city}/{locality}")
    for (city, type_slug), count in type_counts.items():
        if city in known_cities and count >= MIN_TYPE_HUB_LISTINGS:
            paths.add(f"/properties/{city}/{type_slug}")

    # Preserve the curated directory landing pages, but only advertise those
    # with eligible business profiles matching the directory page's filters.
    from app.routers.public_pages import (
        DIRECTORY_CATEGORY_SLUGS, _extract_biz_city, _extract_biz_categories,
    )
    directory_hubs = [
        ("palwal", None), ("faridabad", None),
        ("palwal", "property-dealers"), ("faridabad", "property-dealers"),
        ("palwal", "builders-and-developers"), ("faridabad", "builders-and-developers"),
        ("gurugram", "property-dealers"), ("noida", "property-dealers"),
        ("ballabgarh", "property-dealers"), ("hodal", "property-dealers"),
    ]
    for city, category in directory_hubs:
        display = (get_city_display_name(city, db=db) or city).lower()
        category_name = DIRECTORY_CATEGORY_SLUGS.get(category, "").lower() if category else ""
        for business in businesses:
            b_city = _extract_biz_city(business).lower()
            if display not in b_city and display not in (business.location or "").lower():
                continue
            if category_name and not any(
                category_name.rstrip("s") in cat.lower() or cat.lower() in category_name
                for cat in _extract_biz_categories(business)
            ):
                continue
            suffix = f"/{category}" if category else ""
            paths.add(f"/business-directory/{city}{suffix}")
            break

    # An aggregate page changes when records are removed too; the latest
    # surviving listing timestamp alone is not a trustworthy lastmod.
    return [{"loc": f"{BASE_URL}{quote(path, safe='/')}", "lastmod": None} for path in sorted(paths)]


def _get_listing_inventory(db: Session) -> Dict[str, List[Dict[str, Optional[str]]]]:
    """Split one approved inventory scan into mutually exclusive sitemap groups."""
    groups: Dict[str, List[Dict[str, Optional[str]]]] = {"listings": [], "businesses": []}
    for row, path in _eligible_listings(db):
        group = "businesses" if is_business_listing(row.form_data, row.price) else "listings"
        groups[group].append({
            "loc": f"{BASE_URL}{path}",
            "lastmod": _format_date(row.updated_at or row.created_at) or None,
        })
    return groups


def get_listings_sitemap_urls(db: Session) -> List[Dict[str, Optional[str]]]:
    return _get_listing_inventory(db)["listings"]


def get_businesses_sitemap_urls(db: Session) -> List[Dict[str, Optional[str]]]:
    return _get_listing_inventory(db)["businesses"]


def get_blog_sitemap_urls(db: Session) -> List[Dict[str, Optional[str]]]:
    blogs = (
        db.query(Blog.id, Blog.permalink, Blog.updated_at, Blog.created_at)
        .filter(
            Blog.is_deleted.is_(False),
            Blog.status.in_(["published", "publish"]),
            Blog.permalink.isnot(None),
            Blog.permalink != ""
        )
        .order_by(Blog.id.desc())
        .all()
    )
    items: List[Dict[str, Optional[str]]] = []
    for b in blogs:
        slug = b.permalink or ""
        # The public detail route looks up the exact lowercase, single-segment slug.
        if not re.fullmatch(r"[\w-]+", slug) or slug != slug.lower():
            continue
        date_str = _format_date(b.updated_at or b.created_at)
        items.append({
            "loc": f"{BASE_URL}/blog/{quote(slug)}",
            "lastmod": date_str if date_str else None
        })
    return items


def _chunk_count(urls: list) -> int:
    return max(1, math.ceil(len(urls) / MAX_URLS_PER_SITEMAP))


def _business_sitemap_path(chunk: int) -> str:
    return "/sitemap-businesses.xml" if chunk == 1 else f"/sitemap-businesses-{chunk}.xml"


def count_listing_chunks(db: Session) -> int:
    return _chunk_count(get_listings_sitemap_urls(db))


def _render_index(inventory: dict) -> str:
    sitemaps = [f"{BASE_URL}/sitemap-pages.xml", f"{BASE_URL}/sitemap-hubs.xml"]
    for chunk in range(1, _chunk_count(inventory["listings"]) + 1):
        sitemaps.append(f"{BASE_URL}/sitemap-listings-{chunk}.xml")
    if inventory["businesses"]:
        for chunk in range(1, _chunk_count(inventory["businesses"]) + 1):
            sitemaps.append(f"{BASE_URL}{_business_sitemap_path(chunk)}")
    sitemaps.append(f"{BASE_URL}/sitemap-blog.xml")
    return render_sitemap_index(sitemaps)


def build_sitemap_xml(db: Session) -> str:
    return _render_index(_get_listing_inventory(db))


def clear_sitemap_cache():
    with _cache_lock:
        _cache.update({
            "index": None, "pages": None, "hubs": None,
            "listings": {}, "businesses": {}, "inventory": None, "blog": None,
            "timestamp": time.monotonic(),
        })


def clear_cache_if_expired():
    with _cache_lock:
        if _cache["timestamp"] == 0 or time.monotonic() - _cache["timestamp"] >= CACHE_TTL_SECONDS:
            clear_sitemap_cache()


def _cached_inventory(db: Session):
    if _cache["inventory"] is None:
        _cache["inventory"] = _get_listing_inventory(db)
    return _cache["inventory"]


# --- ENDPOINTS ---

# Compatibility for the SEO starter package. Keep the root dynamic sitemaps
# authoritative instead of exposing stale, incomplete static XML inventories.
_PACKAGE_SITEMAPS = {
    "sitemap.xml": "/sitemap.xml",
    "sitemap-core.xml": "/sitemap-pages.xml",
    "sitemap-properties.xml": "/sitemap-hubs.xml",
    "sitemap-blog.xml": "/sitemap-blog.xml",
    "sitemap-businesses.xml": "/sitemap-businesses.xml",
}


@router.api_route("/sitemaps/{filename}", methods=["GET", "HEAD"], include_in_schema=False)
def redirect_package_sitemap(filename: str):
    target = _PACKAGE_SITEMAPS.get(filename)
    if target is None:
        raise HTTPException(status_code=404, detail="Sitemap not found")
    return RedirectResponse(f"{BASE_URL}{target}", status_code=301)


@router.api_route("/sitemap.xml", methods=["GET", "HEAD"], include_in_schema=False)
@router.api_route("/sitemap_index.xml", methods=["GET", "HEAD"], include_in_schema=False)
@router.api_route("/api/v1/sitemap.xml", methods=["GET", "HEAD"], include_in_schema=False)
@router.api_route("/api/v1/sitemap_index.xml", methods=["GET", "HEAD"], include_in_schema=False)
def get_sitemap_index_endpoint(db: Session = Depends(get_db)):
    with _cache_lock:
        clear_cache_if_expired()
        if _cache["index"] is None:
            _cache["index"] = _render_index(_cached_inventory(db))
        content = _cache["index"]

    return Response(
        content=content,
        media_type="application/xml",
        headers={"Cache-Control": f"public, max-age={CACHE_TTL_SECONDS}"}
    )


@router.api_route("/sitemap-pages.xml", methods=["GET", "HEAD"], include_in_schema=False)
@router.api_route("/api/v1/sitemap-pages.xml", methods=["GET", "HEAD"], include_in_schema=False)
def get_sitemap_pages_endpoint():
    with _cache_lock:
        clear_cache_if_expired()
        if _cache["pages"] is None:
            _cache["pages"] = render_urlset(get_pages_sitemap_urls())
        content = _cache["pages"]

    return Response(
        content=content,
        media_type="application/xml",
        headers={"Cache-Control": f"public, max-age={CACHE_TTL_SECONDS}"}
    )


@router.api_route("/sitemap-hubs.xml", methods=["GET", "HEAD"], include_in_schema=False)
@router.api_route("/api/v1/sitemap-hubs.xml", methods=["GET", "HEAD"], include_in_schema=False)
def get_sitemap_hubs_endpoint(db: Session = Depends(get_db)):
    with _cache_lock:
        clear_cache_if_expired()
        if _cache["hubs"] is None:
            _cache["hubs"] = render_urlset(get_hubs_sitemap_urls(db))
        content = _cache["hubs"]

    return Response(
        content=content,
        media_type="application/xml",
        headers={"Cache-Control": f"public, max-age={CACHE_TTL_SECONDS}"}
    )


@router.api_route("/sitemap-blog.xml", methods=["GET", "HEAD"], include_in_schema=False)
@router.api_route("/api/v1/sitemap-blog.xml", methods=["GET", "HEAD"], include_in_schema=False)
def get_sitemap_blog_endpoint(db: Session = Depends(get_db)):
    with _cache_lock:
        clear_cache_if_expired()
        if _cache["blog"] is None:
            _cache["blog"] = render_urlset(get_blog_sitemap_urls(db))
        content = _cache["blog"]

    return Response(
        content=content,
        media_type="application/xml",
        headers={"Cache-Control": f"public, max-age={CACHE_TTL_SECONDS}"}
    )


def _serve_inventory_chunk(group: str, chunk: str, db: Session):
    if not chunk.isascii() or not chunk.isdigit() or len(chunk) > 10:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sitemap chunk not found")
    chunk_num = int(chunk)
    with _cache_lock:
        clear_cache_if_expired()
        cached = _cache[group].get(chunk_num)
        if cached is None:
            urls = _cached_inventory(db)[group]
            if chunk_num < 1 or chunk_num > _chunk_count(urls):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sitemap chunk not found")
            start = (chunk_num - 1) * MAX_URLS_PER_SITEMAP
            cached = render_urlset(urls[start:start + MAX_URLS_PER_SITEMAP])
            _cache[group][chunk_num] = cached
    return Response(
        content=cached, media_type="application/xml",
        headers={"Cache-Control": f"public, max-age={CACHE_TTL_SECONDS}"},
    )


@router.api_route("/sitemap-listings-{chunk}.xml", methods=["GET", "HEAD"], include_in_schema=False)
@router.api_route("/api/v1/sitemap-listings-{chunk}.xml", methods=["GET", "HEAD"], include_in_schema=False)
def get_sitemap_listings_chunk_endpoint(chunk: str, db: Session = Depends(get_db)):
    return _serve_inventory_chunk("listings", chunk, db)


@router.api_route("/sitemap-businesses.xml", methods=["GET", "HEAD"], include_in_schema=False)
@router.api_route("/api/v1/sitemap-businesses.xml", methods=["GET", "HEAD"], include_in_schema=False)
def get_sitemap_businesses_endpoint(db: Session = Depends(get_db)):
    return _serve_inventory_chunk("businesses", "1", db)


@router.api_route("/sitemap-businesses-{chunk}.xml", methods=["GET", "HEAD"], include_in_schema=False)
@router.api_route("/api/v1/sitemap-businesses-{chunk}.xml", methods=["GET", "HEAD"], include_in_schema=False)
def get_sitemap_businesses_chunk_endpoint(chunk: str, db: Session = Depends(get_db)):
    return _serve_inventory_chunk("businesses", chunk, db)


@router.api_route("/sitemap-{chunk}.xml", methods=["GET", "HEAD"], include_in_schema=False)
@router.api_route("/api/v1/sitemap-{chunk}.xml", methods=["GET", "HEAD"], include_in_schema=False)
def get_legacy_sitemap_chunk_endpoint(chunk: str, db: Session = Depends(get_db)):
    return get_sitemap_listings_chunk_endpoint(chunk=chunk, db=db)
