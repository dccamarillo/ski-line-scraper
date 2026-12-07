# Deliver to CalTopo by manual GeoJSON import, not the API

The tool writes one CalTopo-style GeoJSON file per **Region** × **Source**, and the user imports each one by hand into that Region's CalTopo map. CalTopo's only official API is for Teams accounts. The unofficial path for personal accounts (`caltopo_python`, with a credential pulled from the browser) conflicts with CalTopo's terms, which ban automated use and bulk uploads. GeoJSON is the only import format that keeps folders and styles. GPX was rejected because it flattens polygons and drops folders.

## Consequences

Import does not merge, so to refresh a Source you delete its folder in CalTopo and re-import its file. An automated uploader can be added later as a separate step that reads the same GeoJSON, without changing fetch or build.
