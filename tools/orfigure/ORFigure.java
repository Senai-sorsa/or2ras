// OpenRocket's own side view of a design, drawn headless into a PNG with OpenRocket's RocketFigure (the same code
// that paints the "Side view" in the OpenRocket window). Used to check or2ras.ui.orview against the real thing.
// Usage: java -Djava.awt.headless=true -cp OpenRocket.jar;build ORFigure <file.ork> <out.png> [width] [height]
// Prints one JSON line: {"scale": px per metre, "ox": px, "oy": px} so a caller can map metres onto the PNG:
//   px = ox + x_m * scale,  py = oy - y_m * scale   (x aft from the nose tip, y up)

import info.openrocket.core.document.OpenRocketDocument;
import info.openrocket.core.file.GeneralRocketLoader;
import info.openrocket.core.preferences.ApplicationPreferences;
import info.openrocket.core.rocketcomponent.Rocket;
import info.openrocket.core.startup.Application;
import info.openrocket.core.startup.CoreModule;
import com.google.inject.AbstractModule;
import com.google.inject.Guice;
import com.google.inject.util.Modules;
import info.openrocket.swing.gui.scalefigure.RocketFigure;
import info.openrocket.swing.gui.scalefigure.RocketPanel;
import info.openrocket.swing.gui.util.SwingPreferences;

import javax.imageio.ImageIO;
import java.awt.Color;
import java.awt.Dimension;
import java.awt.Graphics2D;
import java.awt.Point;
import java.awt.image.BufferedImage;
import java.io.File;
import java.io.PrintStream;

public class ORFigure {
    // OpenRocket 24.12's CoreModule leaves the ComponentPresetDao interface unbound (only its GUI binds it), and designs
    // that use parts-library presets need it to load; 26.11's CoreModule binds it itself (to its own preset provider),
    // and a second binding is a Guice CreationException. So read this release's own CoreModule bindings and add the
    // preset binding only where it is missing, instead of hard-coding which release does what.
    static boolean coreBindsPresetDao() {
        com.google.inject.Key<?> k = com.google.inject.Key.get(info.openrocket.core.database.ComponentPresetDao.class);
        for (com.google.inject.spi.Element el : com.google.inject.spi.Elements.getElements(new info.openrocket.core.startup.CoreModule()))
            if (el instanceof com.google.inject.Binding && ((com.google.inject.Binding<?>) el).getKey().equals(k)) return true;
        return false;
    }

    static com.google.inject.Module presetDaoModule() {
        return new com.google.inject.AbstractModule() {
            @Override protected void configure() {
                bind(info.openrocket.core.database.ComponentPresetDao.class)
                    .to(info.openrocket.core.database.ComponentPresetDatabase.class);
            }
        };
    }

    public static void main(String[] args) throws Exception {
        PrintStream out = System.out;
        System.setOut(new PrintStream(System.err)); // OpenRocket logs to stdout; keep stdout for the JSON line
        // OpenRocketCore.initialize, done by hand: CoreModule binds plain ApplicationPreferences, but RocketFigure casts
        // them to SwingPreferences (its colours / line styles), which only the GUI binds, so override that one binding.
        // The preset DAO binding is ORProbe's (designs using parts-library presets need it to load), added only where
        // this release's CoreModule leaves it unbound (24.12; 26.11 binds it itself).
        CoreModule core = new CoreModule();
        com.google.inject.Module plugins = new info.openrocket.core.plugin.PluginModule();
        com.google.inject.Module[] base = coreBindsPresetDao()
            ? new com.google.inject.Module[] {core, plugins}
            : new com.google.inject.Module[] {core, plugins, presetDaoModule()};
        Application.setInjector(Guice.createInjector(Modules.override(base).with(new AbstractModule() {
                @Override protected void configure() {
                    bind(ApplicationPreferences.class).toInstance(new SwingPreferences());
                }
            })));
        core.startLoader();
        int w = args.length > 2 ? Integer.parseInt(args[2]) : 1600;
        int h = args.length > 3 ? Integer.parseInt(args[3]) : 500;
        OpenRocketDocument doc = new GeneralRocketLoader(new File(args[0])).load();
        Rocket rocket = doc.getRocket();

        RocketFigure fig = new RocketFigure(rocket);
        fig.setType(RocketPanel.VIEW_TYPE.SideView);
        fig.setSize(w, h);
        fig.scaleTo(new Dimension(w, h)); // fit, like OpenRocket's "Zoom to fit"
        fig.updateFigure();
        // updateFigure can resize the panel to the content; draw at the size it settled on
        Dimension d = fig.getPreferredSize();
        int pw = Math.max(w, d.width), ph = Math.max(h, d.height);
        fig.setSize(pw, ph);

        BufferedImage img = new BufferedImage(pw, ph, BufferedImage.TYPE_INT_RGB);
        Graphics2D g = img.createGraphics();
        g.setColor(Color.WHITE);
        g.fillRect(0, 0, pw, ph);
        fig.paintComponent(g);
        g.dispose();
        ImageIO.write(img, "png", new File(args[1]));

        Point o = fig.getSubjectOrigin();
        out.println("{\"scale\":" + fig.getAbsoluteScale() + ",\"ox\":" + o.x + ",\"oy\":" + o.y
                    + ",\"w\":" + pw + ",\"h\":" + ph + "}");
        out.flush();
        System.exit(0); // OpenRocket's database loader threads would keep the JVM alive
    }
}
