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
    "gates": ["GateArmsRoadway", "Gates", "GateArms", "GateConf"],
    "daily_trains": ["TotalDailyTrains", "TotalTrains", "DailyTrains"],
    "day_thru": ["DayThru", "DaytimeThroughTrains"],
    "night_thru": ["NghtThru", "NightThru", "NighttimeThroughTrains"],
    "max_speed": ["MaxTimetableSpeed", "MaxTtSpd", "MaxSpeed"],
    "tracks": ["MainTracks", "MainTrk", "TotalTracks"],
    "aadt": ["AADT", "Aadt", "AnnualAverageDailyTraffic"],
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
