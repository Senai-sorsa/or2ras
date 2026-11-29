"""One module per conversion concern, each a mixin of the converter in or2ras/convert.py.

- nose.py: Nose cones: OpenRocket profile -> the RASAero nose shape.
- body.py: Body sections: tubes, transitions, boattails; tubes are cut so each RAS part holds one fin set/lug/rail.
- fincan.py: Diameter steps: a step up becomes a RAS FinCan (fin-can detection), a conical ramp, or is ignored.
- attach.py: Fins, launch lugs and rail buttons: find the body section each one sits on.
- fins.py: Fin sets: shapes (trapezoid, elliptical, freeform, tube fins), counts, airfoils, sets sharing a station.
- stages.py: Multi-stage: which OpenRocket stages become RAS Boosters; each booster's shoulder, fins and tail.
- settings.py: Rocket-wide settings: surface finish, analysis switches (Turbulence, Modified Barrowman), nozzle, site.
- notes.py: Drag and stability notes: what RASAero adds or misses (lugs, rail guides, blunt fins, overhangs, notches).
- common.py: shared constants and data types.
"""
