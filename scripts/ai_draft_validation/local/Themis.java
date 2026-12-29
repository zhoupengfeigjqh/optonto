import org.semanticweb.owlapi.model.IRI;
import org.semanticweb.owlapi.apibinding.OWLManager;
import org.semanticweb.owlapi.io.StringDocumentSource;
import org.semanticweb.owlapi.profiles.OWL2DLProfile;
import org.semanticweb.HermiT.Reasoner;
import java.util.List;
import oeg.albafernandez.tests.service.ThemisResultsGenerator;

class Engine {
    static String run(String xml, List<String> tests) throws Exception {
        if (!tests.isEmpty() && tests.get(0).equals("--hermit")) {
            var o = OWLManager.createOWLOntologyManager()
                .loadOntologyFromOntologyDocument(new StringDocumentSource(xml));
            var result = new org.json.JSONObject();
            if (!o.getABoxAxioms(false).isEmpty() || !o.getIndividualsInSignature().isEmpty()
                    || !o.getAnonymousIndividuals().isEmpty())
                return result.put("status", "individual").toString();
            if (!new OWL2DLProfile().checkOntology(o).isInProfile())
                return result.put("status", "profile").toString();
            var reasoner = new Reasoner(o);
            try {
                if (!reasoner.isConsistent()) return result.put("status", "inconsistent").toString();
                if (!reasoner.getUnsatisfiableClasses().getEntitiesMinusBottom().isEmpty())
                    return result.put("status", "unsatisfiable").toString();
                if (tests.size() > 1) {
                    if ((tests.size() - 1) % 3 != 0) throw new IllegalArgumentException("Expected triples");
                    var f = o.getOWLOntologyManager().getOWLDataFactory();
                    var flags = new org.json.JSONArray();
                    for (int i = 1; i < tests.size(); i += 3) {
                        var a = f.getOWLClass(IRI.create(tests.get(i)));
                        var p = f.getOWLObjectProperty(IRI.create(tests.get(i + 1)));
                        var b = f.getOWLClass(IRI.create(tests.get(i + 2)));
                        if (!o.containsEntityInSignature(a) || !o.containsEntityInSignature(p)
                                || !o.containsEntityInSignature(b))
                            throw new IllegalArgumentException("Unknown entity");
                        flags.put(reasoner.isEntailed(f.getOWLSubClassOfAxiom(a,
                            f.getOWLObjectSomeValuesFrom(p, b))));
                    }
                    return result.put("status", "ok").put("minimumOne", flags).toString();
                }
                return result.put("status", "ok")
                    .put("requiresTask", CheckOntology.requiresTask(o, reasoner)).toString();
            } finally {
                reasoner.dispose();
            }
        }
        if (tests.isEmpty() || tests.stream().anyMatch(String::isBlank))
            throw new IllegalArgumentException("Missing tests");
        var results = new ThemisResultsGenerator().getResults(null, tests, List.of(), List.of(xml));
        if (results.length() != tests.size()) throw new IllegalStateException("Incomplete results");
        for (int i = 0; i < tests.size(); i++) {
            var item = results.getJSONObject(i);
            var rows = item.getJSONArray("Results");
            if (!tests.get(i).equals(item.getString("Test")) || rows.length() != 1
                    || rows.getJSONObject(0).getString("Result").isBlank())
                throw new IllegalStateException("Invalid verdict");
        }
        return results.toString();
    }
}
