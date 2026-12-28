"""Small geometry helpers shared by the rest of the pipeline.

Points are (latitude, longitude) tuples in degrees, in that order. That is
worth remembering because many map formats, GeoJSON included, use the
opposite order. Distances are meters unless a name says otherwise.

web/src/geo.js has JavaScript versions of haversine, bearing and tile_key.
tile_key in particular must stay identical in both, because the browser uses
it to work out which files this pipeline wrote.
"""

import math

EARTH_RADIUS_M = 6371008.8
FT_PER_M = 3.28084

# Output is split into square "tiles" this many degrees on a side, so the web
# app downloads only the area it needs rather than the whole country.
TILE_DEG = 1


def haversine(a, b):
    """Distance in meters between two points, allowing for the Earth's curve.

    "Haversine" is the name of the standard formula for this.
    """
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    s = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    # Rounding can push s a hair above 1, which asin() would reject.
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(s)))


def bearing(a, b):
    """Compass direction from a to b: 0 is north, 90 east, 180 south, 270 west."""
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    y = math.sin(lon2 - lon1) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(lon2 - lon1)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def angle_between(bearing1, bearing2):
    """Smallest angle between two bearings, 0 to 180.

    Compass bearings wrap around, so 350 and 10 are 20 degrees apart, not 340.
    """
    d = abs(bearing1 - bearing2) % 360
    return 360 - d if d > 180 else d


def tile_key(lat, lon):
    """Name of the tile holding a point, from its south-west corner.

    math.floor rounds toward minus infinity, so longitude -97.3 belongs to
    tile -98, not -97. (int() would round toward zero and get this wrong.)
    """
    return f"{math.floor(lat / TILE_DEG) * TILE_DEG}_{math.floor(lon / TILE_DEG) * TILE_DEG}"


def valid_coords(lat, lon):
    """Return (lat, lon) if they fall in the US region, otherwise None.

    US longitudes are negative, but some records lose the minus sign. A
    positive value in the right range is repaired rather than thrown away.
    """
    if lat is None or lon is None:
        return None
    if lon > 0 and 60 <= lon <= 180:
        lon = -lon
    if not (13 <= lat <= 72 and -180 <= lon <= -60):
        return None
    return lat, lon
