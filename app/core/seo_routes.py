"""Shared SEO route exclusions used by server pages and XML sitemaps."""

# Historical URLs that deliberately return 410 even if an old record remains.
KNOWN_DELETED_LISTING_IDS = {49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 93, 95, 96, 97, 172, 227}

RESERVED_LISTING_PREFIXES = {
    "api", "uploads", "assets", "static", "docs", "redoc", "openapi.json",
    "sitemap", "properties", "pages", "blog", "search", "about", "contact",
    "cities", "business-directory", "businesses", "privacy", "terms-of-use",
    "advertise", "post-listing", "faq", "faqs",
}

RESERVED_LOCALITY_SEGMENTS = {
    "api", "assets", "uploads", "static", "properties", "listing", "blog",
    "about", "contact", "cities", "business-directory", "privacy", "privacy-policy",
    "terms", "terms-of-use", "advertise", "post-listing", "login", "register",
    "admin", "hi", "health", "sitemap", "favicon.ico", "robots.txt",
}

# Keep the same prefixes as the application's X-Robots-Tag middleware.
PRIVATE_PAGE_PREFIXES = (
    "/admin", "/adminpanel", "/admin-panel", "/admin-login",
    "/dashboard", "/account", "/login", "/register",
)


def is_noindex_path(path: str) -> bool:
    return path.lower().startswith(("/api", *PRIVATE_PAGE_PREFIXES))
