"""Data sources and column mappings for the FRA datasets.

The FRA publishes two datasets on data.transportation.gov (Socrata):

* Crossing Inventory (Form FRA F 6180.71): one row per crossing, with
  location, physical characteristics and warning devices.
* Highway-Rail Grade Crossing Incidents (Form FRA F 6180.57): one row per
  reported collision between a train and a highway user.

Socrata exports name their columns differently depending on how you pull
them (API field names vs. display names, old vs. new form layouts). So each
logical field lists several candidate column names. Matching ignores case,
spaces and punctuation. The first candidate found in the file's header wins.

Run `python -m railxing.build --print-columns FILE` to see what a downloaded
file actually contains, and add any missing spelling here.
"""

# Socrata dataset ids. Check them on data.transportation.gov if a download
# fails: the FRA sometimes republishes a dataset under a new id.
INVENTORY_DATASET_ID = "m2f8-22s6"   # Crossing Inventory Data - Current
INCIDENT_DATASET_ID = "7wn6-i5b9"    # Highway-Rail Grade Crossing Incident Data (Form 57)

SOCRATA_CSV_URL = "https://data.transportation.gov/api/views/{id}/rows.csv?accessType=DOWNLOAD"

INVENTORY_COLUMNS = {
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
    # Clearance indicators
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
    # Consequence indicators
    "warning_device": ["WarningDevice", "WdCode", "WarningDeviceCode", "TypeOfWarningDevice"],
    "gates": ["GateArmsRoadway", "Gates", "GateArms", "CountOfRoadwayGateArms", "GateConf"],
    "daily_trains": ["TotalDailyTrains", "TotalTrains", "DailyTrains"],
    "day_thru": ["DayThru", "DaytimeThroughTrains"],
    "night_thru": ["NghtThru", "NightThru", "NighttimeThroughTrains"],
    "max_speed": ["MaxTimetableSpeed", "MaxTtSpd", "MaxSpeed"],
    "tracks": ["MainTracks", "MainTrk", "TotalTracks"],
    "other_tracks": ["OtherTracks", "OthrTrk", "OtherTrk"],
    "aadt": ["AADT", "Aadt", "AnnualAverageDailyTraffic"],
    # Turning and stopping near the crossing. GCIS field names (FRA GCIS Data
    # Dictionary v3.2) come first, then Socrata-style display names.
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

# OpenStreetMap road geometry, used to measure how far each crossing is from
# the next intersection, how sharp the turn there is, and how far a traffic
# signal or stop sign sits past the tracks. The FRA inventory has no turn
# geometry and does not record stop signs past the crossing.
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
OSM_TILE_DEG = 0.5        # Overpass query size; dense metros may need 0.25
OSM_SEARCH_M = 160        # roads within this many meters of a crossing are fetched
OSM_WALK_M = 150          # how far along the road to look past the crossing
OSM_MATCH_M = 50          # OSM crossing to FRA crossing match radius
OSM_SIBLING_M = 40        # crossing nodes this close on one road are one crossing (multi-track)
# Tags that may carry the USDOT/FRA crossing number on an OSM crossing node.
OSM_REF_TAGS = ["ref:usdot", "ref:fra", "usdot:ref", "fra:ref", "ref:crossing"]


# FHWA National Bridge Inventory, delimited ("one file") format. Item numbers
# are in the names: MIN_VERT_CLR_010 is item 10, and so on. Clearances are
# in metres (XX.XX); 99.99 means unlimited.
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
