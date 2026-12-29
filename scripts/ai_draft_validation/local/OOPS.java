import java.util.List;
import es.upm.fi.oeg.oops.*;

class Engine {
    static final List<Integer> LOCAL = List.of(2,3,4,5,6,7,8,10,11,12,13,19,20,21,22,
        24,25,26,27,28,29,30,31,32,33,34,35,36,38);

    static String run(String xml, List<String> args) throws Exception {
        var ids = args.isEmpty() ? LOCAL : args.stream().map(Integer::valueOf).distinct().toList();
        if (ids.isEmpty() || !LOCAL.containsAll(ids)) throw new IllegalArgumentException("Disabled checker");
        var checkers = CheckersCatalogue.getAllCheckers().stream()
            .filter(c -> ids.contains(c.getInfo().getId().getNumeral())).toList();
        if (checkers.size() != ids.size()) throw new IllegalStateException("Available: " +
            checkers.stream().map(c -> c.getInfo().getId()).toList());
        var model = ModelLoader.load(new SrcSpec(SrcType.RDF_CODE, null, xml, null));
        var report = new Linter().partialExecution(model, ids, checkers);
        if (!report.getExceptions().isEmpty()) throw new IllegalStateException("Incomplete scan", report.getExceptions().get(0));
        return "{\"checkers\":" + ids + ",\"report\":" + report.toJson() + "}";
    }
}
