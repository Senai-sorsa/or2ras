// OpenRocket oracle: loads a design with OpenRocket's own code and prints what OpenRocket
// computes (resolved geometry, finish roughness, Barrowman CP/CNa/CD). Output: one JSON object.
// Usage: java -cp OpenRocket.jar;build ORProbe <file.ork> [mach,mach,...]
// Getters are called by reflection so the probe survives small OpenRocket API changes.

import info.openrocket.core.aerodynamics.AerodynamicForces;
import info.openrocket.core.aerodynamics.BarrowmanCalculator;
import info.openrocket.core.aerodynamics.FlightConditions;
import info.openrocket.core.document.OpenRocketDocument;
import info.openrocket.core.file.GeneralRocketLoader;
import info.openrocket.core.logging.WarningSet;
import info.openrocket.core.rocketcomponent.ExternalComponent;
import info.openrocket.core.rocketcomponent.FinSet;
import info.openrocket.core.rocketcomponent.FlightConfiguration;
import info.openrocket.core.rocketcomponent.Rocket;
import info.openrocket.core.rocketcomponent.RocketComponent;
import info.openrocket.core.startup.OpenRocketCore;
import info.openrocket.core.util.Coordinate;

import java.io.File;
import java.io.PrintStream;
import java.lang.reflect.Method;
import java.util.Map;

public class ORProbe {
    static final double AOA = Math.toRadians(0.5); // CNa = CN/AOA (Barrowman is linear here); CD taken at AOA 0
    static final String[] GETTERS = {
        "getLength", "getForeRadius", "getAftRadius", "getOuterRadius", "getInnerRadius", "getThickness",
        "getShapeParameter", "getShoulderLength", "getForeShoulderLength", "getAftShoulderLength",
        "getFinCount", "getRootChord", "getTipChord", "getSweep", "getHeight", "getSpan", "getPlanformArea",
        "getCantAngle", "getFilletRadius", "getTabHeight", "getTabLength", "getBodyRadius",
        "getOuterDiameter", "getTotalHeight", "getInstanceCount", "getInstanceSeparation",
        "getMotorOverhang", "getComponentWetArea", "getComponentPlanformArea", "getMaxRadius",
    };
    static final String[] FLAGS = {"isFlipped", "isMotorMount", "isFilled"};

    public static void main(String[] args) throws Exception {
        PrintStream out = System.out;
        System.setOut(new PrintStream(System.err)); // OpenRocket logs to stdout; keep stdout pure JSON
        // CoreModule binds ComponentPresetDatabase but not the ComponentPresetDao interface (only the GUI does);
        // designs that use parts-library presets need it to load. initialize(...) replaces the default PluginModule.
        OpenRocketCore.initialize(new info.openrocket.core.plugin.PluginModule(), new com.google.inject.AbstractModule() {
            @Override protected void configure() {
                bind(info.openrocket.core.database.ComponentPresetDao.class)
                    .to(info.openrocket.core.database.ComponentPresetDatabase.class);
            }
        });
        double[] machs = {0.1, 0.3, 0.5, 0.8, 0.95, 1.2, 2.0};
        if (args.length > 1) {
            String[] p = args[1].split(",");
            machs = new double[p.length];
            for (int i = 0; i < p.length; i++) machs[i] = Double.parseDouble(p[i]);
        }
        GeneralRocketLoader loader = new GeneralRocketLoader(new File(args[0]));
        OpenRocketDocument doc = loader.load();
        Rocket rocket = doc.getRocket();
        FlightConfiguration cfg = rocket.getSelectedConfiguration();

        StringBuilder sb = new StringBuilder("{");
        sb.append("\"or_version\":").append(q(OpenRocketCore.class.getPackage().getImplementationVersion())).append(',');
        sb.append("\"load_warnings\":").append(q(loader.getWarnings().toString())).append(',');
        sb.append("\"finishes\":{");
        ExternalComponent.Finish[] fs = ExternalComponent.Finish.values();
        for (int i = 0; i < fs.length; i++) {
            sb.append(q(fs[i].name())).append(':').append(fs[i].getRoughnessSize()).append(i + 1 < fs.length ? "," : "");
        }
        sb.append("},\"components\":[");
        boolean[] first = {true};
        walk(rocket, 0, sb, first);
        sb.append("],");

        FlightConditions fc0 = new FlightConditions(cfg);
        sb.append("\"ref_area\":").append(fc0.getRefArea()).append(',');
        sb.append("\"ref_length\":").append(fc0.getRefLength()).append(',');
        sb.append("\"aero\":[");
        BarrowmanCalculator calc = new BarrowmanCalculator();
        for (int i = 0; i < machs.length; i++) {
            FlightConditions fc = new FlightConditions(cfg);
            fc.setMach(machs[i]);
            fc.setAOA(0.0);
            WarningSet ws = new WarningSet();
            AerodynamicForces f = calc.getAerodynamicForces(cfg, fc, ws);
            FlightConditions fa = new FlightConditions(cfg);
            fa.setMach(machs[i]);
            fa.setAOA(AOA);
            AerodynamicForces fl = calc.getAerodynamicForces(cfg, fa, new WarningSet());
            Coordinate cp = fl.getCP();
            sb.append("{\"mach\":").append(machs[i])
              .append(",\"cp_x\":").append(num(cp.x))
              .append(",\"cna\":").append(num(fl.getCN() / AOA))
              .append(",\"cd\":").append(num(f.getCD()))
              .append(",\"cd_friction\":").append(num(f.getFrictionCD()))
              .append(",\"cd_pressure\":").append(num(f.getPressureCD()))
              .append(",\"cd_base\":").append(num(f.getBaseCD()))
              .append(",\"warnings\":").append(q(ws.toString()));
            sb.append(",\"by_component\":{");
            Map<RocketComponent, AerodynamicForces> m = calc.getForceAnalysis(cfg, fa, new WarningSet());
            boolean f1 = true;
            for (Map.Entry<RocketComponent, AerodynamicForces> e : m.entrySet()) {
                if (e.getKey() == null || e.getKey() instanceof Rocket) continue;
                AerodynamicForces a = e.getValue();
                if (!f1) sb.append(',');
                f1 = false;
                sb.append(q(String.valueOf(e.getKey().getID()))).append(":{\"cd_friction\":").append(num(a.getFrictionCD()))
                  .append(",\"cd_pressure\":").append(num(a.getPressureCD()))
                  .append(",\"cd_base\":").append(num(a.getBaseCD()))
                  .append(",\"cna\":").append(num(a.getCN() / AOA)).append('}');
            }
            sb.append("}}").append(i + 1 < machs.length ? "," : "");
        }
        sb.append("]}");
        out.println(sb);
        out.flush();
        System.exit(0); // OpenRocket may leave non-daemon threads running
    }

    static void walk(RocketComponent c, int depth, StringBuilder sb, boolean[] first) {
        if (!first[0]) sb.append(',');
        first[0] = false;
        sb.append("{\"id\":").append(q(String.valueOf(c.getID())))
          .append(",\"type\":").append(q(c.getClass().getSimpleName()))
          .append(",\"name\":").append(q(c.getName()))
          .append(",\"depth\":").append(depth)
          .append(",\"parent\":").append(q(c.getParent() == null ? null : String.valueOf(c.getParent().getID())));
        try {
            Coordinate[] loc = c.getComponentLocations();
            if (loc.length > 0) sb.append(",\"x_abs\":").append(num(loc[0].x));
        } catch (Exception ignored) { }
        for (String g : GETTERS) {
            Object v = call(c, g);
            if (v instanceof Number) sb.append(",\"").append(g.substring(3)).append("\":").append(num(((Number) v).doubleValue()));
        }
        for (String g : FLAGS) {
            Object v = call(c, g);
            if (v instanceof Boolean) sb.append(",\"").append(g).append("\":").append(v);
        }
        Object shape = call(c, "getShapeType");
        if (shape != null) sb.append(",\"shape\":").append(q(((Enum<?>) shape).name()));
        if (c instanceof ExternalComponent) {
            ExternalComponent.Finish fin = ((ExternalComponent) c).getFinish();
            sb.append(",\"finish\":").append(q(fin.name())).append(",\"roughness\":").append(fin.getRoughnessSize());
        }
        if (c instanceof FinSet) {
            FinSet f = (FinSet) c;
            sb.append(",\"cross_section\":").append(q(f.getCrossSection().name()));
            sb.append(",\"fin_points\":[");
            Coordinate[] pts = f.getFinPoints();
            for (int i = 0; i < pts.length; i++) {
                sb.append('[').append(num(pts[i].x)).append(',').append(num(pts[i].y)).append(']').append(i + 1 < pts.length ? "," : "");
            }
            sb.append(']');
        }
        sb.append('}');
        for (RocketComponent ch : c.getChildren()) walk(ch, depth + 1, sb, first);
    }

    static Object call(Object o, String name) {
        try {
            Method m = o.getClass().getMethod(name);
            return m.invoke(o);
        } catch (Exception e) {
            return null;
        }
    }

    static String num(double d) {
        return (Double.isNaN(d) || Double.isInfinite(d)) ? "null" : Double.toString(d);
    }

    static String q(String s) {
        if (s == null) return "null";
        StringBuilder b = new StringBuilder("\"");
        for (char ch : s.toCharArray()) {
            if (ch == '"' || ch == '\\') b.append('\\').append(ch);
            else if (ch < 0x20) b.append(String.format("\\u%04x", (int) ch));
            else b.append(ch);
        }
        return b.append('"').toString();
    }
}
