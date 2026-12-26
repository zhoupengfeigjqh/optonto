// Only run on generated test fixtures in an isolated container.
import java.io.File;
import org.semanticweb.owlapi.apibinding.OWLManager;
import org.semanticweb.owlapi.model.*;
import org.semanticweb.owlapi.profiles.OWL2DLProfile;
import org.semanticweb.HermiT.Reasoner;

public class CheckOntology {
    // 已知业务约束的独立蕴含检查。仅覆盖 CQ7，不能替代通用自然语言问题验证。
    private static boolean requiresTask(OWLOntology ontology, Reasoner reasoner) {
        OWLDataFactory factory = ontology.getOWLOntologyManager().getOWLDataFactory();
        String ns = "http://www.semanticweb.org/order-scheduling#";
        OWLClass order = factory.getOWLClass(IRI.create(ns + "Order"));
        OWLClass task = factory.getOWLClass(IRI.create(ns + "SchedTask"));
        OWLObjectProperty drives = factory.getOWLObjectProperty(IRI.create(ns + "drivesScheduling"));
        return reasoner.isEntailed(factory.getOWLSubClassOfAxiom(order,
            factory.getOWLObjectSomeValuesFrom(drives, task)));
    }

    public static void main(String[] args) throws Exception {
        boolean mismatch = false;
        for (String spec : args) {
            String[] pair = spec.split("=", 2);
            OWLOntology o = OWLManager.createOWLOntologyManager()
                .loadOntologyFromOntologyDocument(new File(pair[0]));
            var profile = new OWL2DLProfile().checkOntology(o);
            String result;
            if (!o.getABoxAxioms(false).isEmpty() || !o.getIndividualsInSignature().isEmpty()
                    || !o.getAnonymousIndividuals().isEmpty()) {
                result = "individual";
            } else if (!profile.isInProfile()) {
                result = "profile";
                System.out.println(profile.getViolations().iterator().next());
            } else {
                Reasoner reasoner = new Reasoner(o);
                try {
                    result = !reasoner.isConsistent() ? "inconsistent" :
                        reasoner.getUnsatisfiableClasses().getEntitiesMinusBottom().isEmpty()
                        ? "ok" : "unsatisfiable";
                    if (result.equals("ok") && pair[1].equals("ok")) {
                        boolean actual = requiresTask(o, reasoner);
                        boolean required = pair[0].endsWith("/revised.owl");
                        System.out.println("CQ7 entails minimum one = " + actual);
                        mismatch |= actual != required;
                    }
                } finally {
                    reasoner.dispose();
                }
            }
            System.out.println(pair[0] + " " + result + " expected=" + pair[1]);
            mismatch |= !result.equals(pair[1]);
        }
        if (mismatch) System.exit(1);
    }
}
