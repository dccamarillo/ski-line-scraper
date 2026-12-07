# Ski Line Scraper

Collects backcountry ski terrain published by third-party sources and puts it on a CalTopo map for trip planning.

## Language

**Route**:
A specific line that is skied or skinned, such as a couloir, face, or chute. A **Source** may draw it as a track or as a narrow outline; either way it is a Route.
_Avoid_: Line, trail, run, feature

**Descent**:
A **Route** that is skied downhill.
_Avoid_: Ski line, run

**Ascent**:
A **Route** that is skinned or booted uphill, including approaches and exits to a **Descent**.
_Avoid_: Skin track, approach, uptrack

**Zone**:
A general area of terrain that can contain many **Routes**, such as a pass, bowl complex, or drainage.
_Avoid_: Area, region, feature

**Hazard**:
A marked piece of dangerous terrain, such as a cliff band or avalanche path, published by a **Source** to warn rather than to ski.
_Avoid_: Danger zone, obstacle

**Trailhead**:
A point where a trip on a **Route** starts, usually a road access or parking spot.
_Avoid_: TH, access point, start

**Landmark**:
Any other named point or shape a **Source** publishes for orientation or logistics, such as a hut, peak, bridge, or parking lot.
_Avoid_: Marker, POI, waypoint

**Source**:
A third-party website that publishes **Routes** and/or **Zones**.
_Avoid_: Site, provider

**Region**:
The geographic extent a collection covers, such as Colorado. Only **Routes** and **Zones** inside it are kept.
_Avoid_: Area, state, scope
