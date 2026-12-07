# Scrape Powder Project despite its terms of use, under strict limits

Powder Project's terms prohibit scrapers, but it is the only **Source** with structured **Route** geometry beyond Colorado, and its unauthenticated `/api/v2/routes/{id}` endpoint makes collection easy. We decided to collect it anyway, for personal non-commercial use only: at most one request per 60 seconds (its robots.txt crawl delay), never touching `/ajax*` or the login-gated GPX download, and never republishing the output (the CalTopo maps stay private).

## Considered Options

- **Leave Powder Project out** and rely on Front Range Skimo and Backcountry Recon, which have no anti-scraping terms. Rejected because those cover only Colorado (and Wyoming for BC Recon) and we want Utah and California later.
- **Ask onX for permission or API access first.** Still worth doing; if granted, this ADR should be replaced.

## Consequences

The 60-second limit makes a full pull take roughly 17–33 hours. No region-scoped listing is available without `/ajax`, so every route worldwide is fetched once and cached, and **Region** filtering happens offline.
