"""Railxing data pipeline: turns public government data into map tiles.

New here? Read the modules in this order. Each one only relies on the ones
above it, so nothing will surprise you:

    config.py         where the data comes from, and what its columns are called
    columns.py        finds those columns in a real file
    codes.py          turns raw cell values ("Y", "1", "At Grade") into Python values
    geo.py            distances, bearings and map tiles
    scoring.py        turns facts about a crossing into a 0-100 risk score
    fra.py            reads the two railroad files (crossings and collisions)
    osm_geometry.py   measures roads around a crossing, from OpenStreetMap
    osm.py            downloads that OpenStreetMap data and saves the measurements

Three commands tie them together:

    python -m railxing.fetch        download the government files
    python -m railxing.build        crossings  -> web/public/data/
    python -m railxing.structures   low bridges -> web/public/data/structures/

Everything uses the Python standard library only, so there is nothing to
install. docs/DEVELOPER_GUIDE.md explains the whole system and its vocabulary.
"""
