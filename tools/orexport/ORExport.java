// Runs OpenRocket's own RASAero export (File > Export as > RASAero, RASAeroSaver.marshalToRASAero) headless.
// Usage: java -cp OpenRocket.jar;build ORExport <in.ork> <out.CDX1>
// Prints OpenRocket's export warnings/errors to stderr; used only to compare against or2ras, never as ground truth.

import info.openrocket.core.document.OpenRocketDocument;
import info.openrocket.core.file.GeneralRocketLoader;
import info.openrocket.core.file.rasaero.export.RASAeroSaver;
import info.openrocket.core.logging.ErrorSet;
import info.openrocket.core.logging.WarningSet;
import info.openrocket.core.startup.OpenRocketCore;

import java.io.File;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;

public class ORExport {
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
        PrintStream err = System.err;
        System.setOut(new PrintStream(System.err));
        // same initialisation as ORProbe: the preset DAO only where this release's core leaves it unbound
        com.google.inject.Module plugins = new info.openrocket.core.plugin.PluginModule();
        if (coreBindsPresetDao()) OpenRocketCore.initialize(plugins);
        else OpenRocketCore.initialize(plugins, presetDaoModule());
        OpenRocketDocument doc = new GeneralRocketLoader(new File(args[0])).load();
        WarningSet w = new WarningSet();
        ErrorSet e = new ErrorSet();
        String xml = new RASAeroSaver().marshalToRASAero(doc, w, e);
        if (xml == null) xml = "";
        Files.write(new File(args[1]).toPath(), xml.getBytes(StandardCharsets.UTF_8));
        err.println("OREXPORT_WARNINGS " + w);
        err.println("OREXPORT_ERRORS " + e);
    }
}
