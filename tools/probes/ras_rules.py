"""Probe RASAero II rules empirically (headless host): mutate one field of a base design, see what RAS returns.

Run: .venv/Scripts/python tools/probes/ras_rules.py   (prints a table; results recorded in RAS_QUESTIONS.md)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tools/verify
from verify.oracles import RasHost  # noqa: E402

BASE = """<RASAeroDocument><FileVersion>2</FileVersion><RocketDesign>
<NoseCone><PartType>NoseCone</PartType><Length>16</Length><Diameter>4</Diameter><Shape>{shape}</Shape><BluntRadius>0</BluntRadius><Location>0</Location><Color>Black</Color>{pl}</NoseCone>
<BodyTube><PartType>BodyTube</PartType><Length>48</Length><Diameter>4</Diameter><LaunchLugDiameter>0</LaunchLugDiameter><LaunchLugLength>0</LaunchLugLength><RailGuideDiameter>0</RailGuideDiameter><RailGuideHeight>0</RailGuideHeight><LaunchShoeArea>0</LaunchShoeArea><Location>16</Location><Color>Black</Color><BoattailLength>0</BoattailLength><BoattailRearDiameter>0</BoattailRearDiameter><BoattailOffset>0</BoattailOffset><Overhang>0</Overhang>
<Fin><Count>{count}</Count><Chord>8</Chord><Span>4</Span><SweepDistance>4</SweepDistance><TipChord>3</TipChord><Thickness>0.15</Thickness><LERadius>0</LERadius><Location>{finloc}</Location><AirfoilSection>{af}</AirfoilSection><FX1>0.5</FX1><FX3>0.5</FX3></Fin></BodyTube>
<Surface>{surf}</Surface><CP>0</CP><ModifiedBarrowman>False</ModifiedBarrowman><Turbulence>{turb}</Turbulence><SustainerNozzle>0</SustainerNozzle><Booster1Nozzle>0</Booster1Nozzle><Booster2Nozzle>0</Booster2Nozzle><UseBooster1>False</UseBooster1><UseBooster2>False</UseBooster2><Comments></Comments>
</RocketDesign><LaunchSite><Altitude>0</Altitude><Pressure>0</Pressure><RodAngle>0</RodAngle><RodLength>0</RodLength><Temperature>59</Temperature><WindSpeed>0</WindSpeed></LaunchSite></RASAeroDocument>"""
D = dict(shape="Tangent Ogive", pl="", count=4, finloc=8, af="Square", surf="Smooth (Zero Roughness)", turb="True")


def run(h, label, **kw):
    x = BASE.format(**{**D, **kw})
    try:
        r = h.aero(x, [0.3, 2.0])
        a, b = r[0], r[1]
        print(f"{label:38s} CD.3={a['cd']:.5f} CNa.3={a['cn_alpha_0_4_per_rad']:.4f} CP.3={a['cp_in']:.3f} "
              f"finfr={a['cd_fin_frict']:.5f} CD2={b['cd']:.5f}")
    except Exception as e:  # noqa: BLE001
        print(f"{label:38s} ERROR {str(e)[:120]}")


if __name__ == "__main__":
    with RasHost() as h:
        for n in (1, 2, 3, 4, 5, 6, 7, 8, 12):
            run(h, f"fin count {n}", count=n)
        for s in ("Tangent Ogive", "Von Karman Ogive", "Von Karman", "LV-Haack", "Conical", "Parabolic", "Elliptical",
                  "Power Law", "Ogive", "Haack", "garbage"):
            run(h, f"shape {s!r}", shape=s)
        for n in ("0.5", "0.75", "0.3"):
            run(h, f"Power Law n={n}", shape="Power Law", pl=f"<PowerLaw>{n}</PowerLaw>")
        for af in ("Square", "Rounded", "Double Wedge", "Biconvex", "Hexagonal", "Hexagonal Blunt Base",
                   "Single Wedge", "Subsonic NACA", "NACA", "garbage"):
            run(h, f"airfoil {af!r}", af=af)
        for s in ("Smooth (Zero Roughness)", "Polished", "Sheet Metal", "Smooth Paint", "Camouflage Paint", "Rough Camouflage Paint",
                  "Galvanized Metal", "Cast Iron (Very Rough)", "Cast Iron", "garbage"):
            run(h, f"surface {s!r}", surf=s)
        for t in ("True", "False"):
            run(h, f"turbulence {t}", turb=t)
        for loc in (8, 10, 6, 4):
            run(h, f"fin Location {loc} (chord 8)", finloc=loc)
