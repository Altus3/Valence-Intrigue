"""Where the data comes from, and what its columns are called.

This is the file to edit when a government website renames something. It holds
only settings; there is no logic here.

The pipeline reads four public sources:

* FRA Crossing Inventory (Form FRA F 6180.71, "Form 71"): one row per
  railroad crossing, with its location, shape and warning devices.
* FRA Highway-Rail Grade Crossing Incidents (Form FRA F 6180.57, "Form 57"):
  one row per reported collision between a train and a road user.
* OpenStreetMap (OSM): roads, stop signs and traffic signals. Optional.
* FHWA National Bridge Inventory (NBI): one or more rows per highway bridge.

How the *_COLUMNS tables work
-----------------------------
Each entry is   our_name: [spellings that a real file might use].
The rest of the code only ever uses our_name; columns.py finds the matching
column. Matching ignores case, spaces and punctuation, and the first spelling
found in the file wins.

NOT YET CONFIRMED: these spellings have not been checked against a real FRA
download. Some come from the FRA's data dictionary; others are best guesses
at the names the download site uses. Except for the crossing id and
location, a wrong guess doesn't stop the build; that field is just blank. So
after your first real download, run

    python -m railxing.build --print-columns raw/inventory.csv

and add the file's own spelling for anything listed as missing.
"""

# ------------------------------------------------------------ FRA downloads

# "Socrata" is the software behind data.transportation.gov. Each dataset has a
# short id. If a download fails, look the id up on that site: the FRA
# sometimes republishes a dataset under a new one.
INVENTORY_DATASET_ID = "m2f8-22s6"   # Crossing Inventory Data - Current
INCIDENT_DATASET_ID = "7wn6-i5b9"    # Highway-Rail Grade Crossing Incident Data (Form 57)

SOCRATA_CSV_URL = "https://data.transportation.gov/api/views/{id}/rows.csv?accessType=DOWNLOAD"

# ------------------------------------------------------ crossing inventory

INVENTORY_COLUMNS = {
    # Identity and location
    "crossing_id": ["CrossingID", "Crossing", "CrossingNumber", "XingID"],
    "latitude": ["Latitude", "Lat"],
    "longitude": ["Longitude", "Long", "Lon"],
    "state": ["StateName", "State", "StateCode"],
    "county": ["CountyName", "County"],
    "city": ["CityName", "City"],
    "street": ["Street", "StreetName", "RoadName"],
    "highway": ["HighwayName", "Highway"],
    "railroad": ["RailroadName", "Railroad", "RailroadCode", "RrName"],
    # 1 = at grade, 2 = railroad under, 3 = railroad over
    "position": ["CrossingPosition", "PosXing", "Position"],
    # 3 = public, 4 = private (new form); older files use text
    "crossing_type": ["CrossingType", "TypeXing", "XingType"],
    "closed": ["CrossingClosed", "Closed", "XingClosed"],
    "reason": ["ReasonDescription", "Reason", "ReasonID"],

    # Clues that a low trailer could hang up. W10-5 is the official number of
    # the "Low Ground Clearance" road sign.
    "hump": ["HumpCrossing", "HumpXing", "Hump", "IsHumpCrossing"],
    "low_clearance_sign": [
        "LowGroundClearanceSigns", "LowGroundClearanceSign", "LowGndSigns",
        "LowGroundClearance", "W105Signs", "W105",
    ],
    "low_clearance_sign_count": [
        "LowGroundClearanceSignsCount", "LowGndSignsCount", "LowGroundClearanceCount",
    ],
    "paved": ["RoadwayPaved", "PavedRoadway", "Paved", "HwyPved", "IsRoadwayPaved"],
    "surface": ["CrossingSurface", "CrossingSurfaceIDs", "XSurfaceIDs", "Surface"],
    "angle": ["SmallestCrossingAngle", "CrossingAngle", "XingAngle"],

    # How bad a collision would be. Shown to the driver but not scored. AADT is
    # the average number of vehicles per day.
    "warning_device": ["WarningDevice", "WdCode", "WarningDeviceCode", "TypeOfWarningDevice"],
    "gates": ["GateArmsRoadway", "Gates", "GateArms", "CountOfRoadwayGateArms", "GateConf"],
    "daily_trains": ["TotalDailyTrains", "TotalTrains", "DailyTrains"],
    "day_thru": ["DayThru", "DaytimeThroughTrains"],
    "night_thru": ["NghtThru", "NightThru", "NighttimeThroughTrains"],
    "max_speed": ["MaxTimetableSpeed", "MaxTtSpd", "MaxSpeed"],
    "tracks": ["MainTracks", "MainTrk", "TotalTracks"],
    "other_tracks": ["OtherTracks", "OthrTrk", "OtherTrk"],
    "aadt": ["AADT", "Aadt", "AnnualAverageDailyTraffic"],

    # Turning and stopping near the crossing. In these lists the FRA's own
    # field names (GCIS Data Dictionary v3.2) come first, followed by guesses at
    # the download site's display names.
    #
    # Part IV.6: intersecting roadway within 500 feet? (1 yes, 2 no) and its
    # approximate distance in feet.
    "intersection_near": [
        "HwyNear", "IntersectingRoadwayWithin500Feet", "IntersectingRoadway",
        "IntersectingRoadwayWithin500Ft",
    ],
    "intersection_distance": [
        "HwynDist", "IntersectingRoadwayDistance", "ApproximateIntersectingRoadwayDistance",
        "IntersectingRoadwayDistanceFeet",
    ],
    # Part III.4.A: does the nearby highway intersection have traffic signals?
    "intersection_signals": [
        "HwynrSig", "NearbyIntersectionTrafficSignals", "DoesNearbyHwyIntersectionHaveTrafficSignals",
        "NearbyHighwayIntersectionHasTrafficSignals", "HighwayTrafficSignalsNearbyIntersection",
    ],
    # Part III.3.H: highway traffic signals controlling the crossing.
    "traffic_signals_control": [
        "HwyTrafSignl", "HighwayTrafficSignalsControllingCrossing", "HighwayTrafficSignals",
    ],
    # Part III.4.B: 1 not interconnected, 2 for traffic signals, 3 for warning signs.
    "interconnection": [
        "Intrprmp", "HwyTrafficSignalInterconnection", "HighwayTrafficSignalInterconnection",
        "TrafficSignalInterconnection",
    ],
    # Part III.4.C: 1 simultaneous, 2 advance (older layouts: yes/no).
    "preemption": [
        "PrempType", "HwyTrafficSignalPreemption", "HighwayTrafficSignalPreemption",
        "TrafficSignalPreemption",
    ],
    # Part III.5: highway traffic pre-signals, with storage and stop line
    # distances in feet.
    "pre_signals": ["HwtrfPsig", "HighwayTrafficPreSignals", "HwyTrafficPreSignals", "PreSignals"],
    "storage_distance": [
        "HwtrfPsigsdis", "HighwayTrafficPreSignalsStorageDistance", "PreSignalsStorageDistance",
        "StorageDistance",
    ],
    "stop_line_distance": [
        "HwtrfPsiglndis", "HighwayTrafficPreSignalsStopLineDistance", "PreSignalsStopLineDistance",
        "StopLineDistance",
    ],
    # Part III.3: signal hardware a turning trailer can strike.
    "mast_lights": ["FlashPost", "MastMountedFlashingLights", "MastMountedFlashingLightsCount"],
    "cantilevers": [
        "FlashOv", "CantileveredFlashingLightStructuresOverTrafficLane",
        "CountOfCantileveredFlashingLightStructuresOverTrafficLane",
    ],
    "cantilevers_off_lane": [
        "FlashNov", "CantileveredFlashingLightStructuresNotOverTrafficLane",
        "CountOfCantileveredFlashingLightStructuresNotOverTrafficLane",
    ],
    "pct_trucks": ["PercentTrucks", "PctTruk", "EstimatedPercentTrucks"],
}

# ------------------------------------------------------- collision reports

INCIDENT_COLUMNS = {
    "crossing_id": ["GradeCrossingID", "CrossingID", "GXID", "Crossing", "CrossingNumber"],
    "date": ["Date", "IncidentDate", "AccidentDate"],
    "year": ["Year4", "IncidentYear", "Year", "YearOfIncident"],
    # A auto, B truck, C truck-trailer, D pick-up, E van, F bus, G school bus,
    # H motorcycle, J other motor vehicle, K pedestrian, M other
    "highway_user": ["HighwayUserCode", "HighwayUser", "TypeVeh", "TypeOfHighwayUser"],
    # 1 stalled or stuck, 2 stopped, 3 moving over, 4 trapped by traffic, 5 blocked by gates
    "user_position": ["HighwayUserPositionCode", "HighwayUserPosition", "Position", "VehPos"],
    "killed": ["TotalKilledForm57", "TotalKilled", "TotKld", "Killed"],
    "injured": ["TotalInjuredForm57", "TotalInjured", "TotInj", "Injured"],
}

# ----------------------------------------------------------- OpenStreetMap
#
# The FRA inventory doesn't record how sharp nearby turns are, or stop signs
# past the tracks, so we measure those from OpenStreetMap. Overpass is OSM's
# public query service. It is shared and rate limited, so host your own for a
# nationwide run. This download has not yet been run against a live server.

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
OSM_TILE_DEG = 0.5        # size of one download, in degrees; dense metros may need 0.25
OSM_SEARCH_M = 160        # download roads within this many meters of a crossing
OSM_WALK_M = 150          # how far along the road to look past the crossing
OSM_MATCH_M = 50          # an OSM crossing this close to an FRA one is the same crossing
OSM_SIBLING_M = 40        # crossing points this close on one road are one crossing (several tracks)

# Tags where OSM mappers may have written the official USDOT crossing number.
OSM_REF_TAGS = ["ref:usdot", "ref:fra", "usdot:ref", "fra:ref", "ref:crossing"]


# --------------------------------------------------------------- low bridges
#
# The NBI calls its fields "items", and the number is part of the column name:
# MIN_VERT_CLR_010 is item 10. Clearances are in meters; 99.99 means unlimited.
NBI_URL = "https://www.fhwa.dot.gov/bridge/nbi/{year}hwybronefiledel.zip"

NBI_COLUMNS = {
    "state": ["STATE_CODE_001", "StateCode"],
    "structure": ["STRUCTURE_NUMBER_008", "StructureNumber"],
    # 1 = route carried on the structure; 2 or A-Z = route(s) under it
    "record_type": ["RECORD_TYPE_005A", "RecordType"],
    "route_prefix": ["ROUTE_PREFIX_005B", "RoutePrefix"],
    "route_number": ["ROUTE_NUMBER_005D", "RouteNumber"],
    "features": ["FEATURES_DESC_006A", "FeaturesIntersected"],
    "carried": ["FACILITY_CARRIED_007", "FacilityCarried"],
    "location": ["LOCATION_009", "Location"],
    "min_clearance": ["MIN_VERT_CLR_010", "MinVertClr"],
    "latitude": ["LAT_016", "Latitude"],
    "longitude": ["LONG_017", "Longitude"],
    "length_m": ["STRUCTURE_LEN_MT_049", "StructureLength"],
    "over_clearance": ["VERT_CLR_OVER_MT_053", "VertClrOver"],
    # H = highway beneath, R = railroad beneath, N = neither
    "under_ref": ["VERT_CLR_UND_REF_054A", "VertClrUndRef"],
    "under_clearance": ["VERT_CLR_UND_054B", "VertClrUnd"],
    # K = closed to traffic
    "status": ["OPEN_CLOSED_POSTED_041", "OpenClosedPosted"],
}
