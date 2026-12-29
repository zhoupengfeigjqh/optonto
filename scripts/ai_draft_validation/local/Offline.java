import java.security.Permission;
import java.util.List;
import javax.xml.parsers.DocumentBuilderFactory;
import org.xml.sax.InputSource;
import java.io.StringReader;

@SuppressWarnings("removal")
final class Offline extends SecurityManager {
    private volatile boolean attempted;

    public void checkPermission(Permission p) {}
    public void checkConnect(String host, int port) {
        attempted = true;
        throw new SecurityException("External connection blocked");
    }
    public void checkConnect(String host, int port, Object context) { checkConnect(host, port); }

    public static void main(String[] args) throws Exception {
        var guard = new Offline();
        System.setSecurityManager(guard);
        var out = System.out;
        System.setOut(System.err);
        String xml = new String(System.in.readAllBytes(), java.nio.charset.StandardCharsets.UTF_8);
        var factory = DocumentBuilderFactory.newInstance();
        factory.setNamespaceAware(true);
        factory.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);
        var doc = factory.newDocumentBuilder().parse(new InputSource(new StringReader(xml)));
        if (!"RDF".equals(doc.getDocumentElement().getLocalName())
                || doc.getElementsByTagNameNS("*", "imports").getLength() != 0)
            throw new IllegalArgumentException("Expected self-contained RDF/XML");
        String result = Engine.run(xml, List.of(args));
        if (guard.attempted || result.isBlank()) throw new IllegalStateException("Unverified");
        out.println(result);
    }
}
