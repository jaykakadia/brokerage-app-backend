TradeCall India – refreshed XML sitemap package
Generated: 2026-12-08
Canonical host: https://tradecall.in

FILES
- sitemap.xml: master sitemap index; submit this one URL to Google Search Console.
- sitemap-core.xml: homepage and main informational hubs.
- sitemap-properties.xml: selected city property hubs.
- sitemap-blog.xml: selected blog articles.
- sitemap-businesses.xml: dedicated business-directory sitemap (directory hub).

DEPLOYMENT
Upload all five XML files to the public folder:
https://tradecall.in/sitemaps/
Then make sure https://tradecall.in/sitemaps/sitemap.xml is publicly accessible.
Add to root robots.txt:
Sitemap: https://tradecall.in/sitemaps/sitemap.xml
Submit that index URL in Google Search Console.

IMPORTANT ACCURACY NOTE
This is a starter package, not a complete crawl of the live site. The business
sitemap currently contains the known directory landing page only. Individual
business profile URLs were not available to verify and have not been invented.
To complete it, export public, canonical, indexable business-profile URLs from
the site's database/CMS and add them to sitemap-businesses.xml. Use actual
last-modified dates where available. Exclude redirects, 404s, noindex pages,
login/private profiles, duplicate URLs, and search/filter parameter URLs.

For a large inventory, split each sitemap at 50,000 URLs or 50 MB uncompressed.
Sitemap inclusion does not guarantee indexing or ranking.
