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
    public static void main(String[] args) throws Exception {
        PrintStream err = System.err;
        System.setOut(new PrintStream(System.err));
        // same preset-DAO binding as ORProbe (the GUI binds it; core alone does not)
        OpenRocketCore.initialize(new info.openrocket.core.plugin.PluginModule(), new com.google.inject.AbstractModule() {
            @Override protected void configure() {
                bind(info.openrocket.core.database.ComponentPresetDao.class)
                    .to(info.openrocket.core.database.ComponentPresetDatabase.class);
            }
        });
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
