"""独立验证固定演示数据。无模型调用，不读取业务本体或用户上传。"""
import argparse
import re
import shutil
import unicodedata
import unittest
from pathlib import Path
from xml.sax.saxutils import escape

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import DC, OWL, RDF, RDFS

HERE = Path(__file__).resolve().parent
HTML = (HERE.parents[1] / 'ai-draft-demo.html').read_text(encoding='utf8')
NS = Namespace('http://www.semanticweb.org/order-scheduling#')


def sample(name):
    return re.search(r'const ' + name + r'_SAMPLE = `' + r'(.*?)`', HTML, re.S)[1]


XML = sample('OWL')
TTL = sample('TTL')
# 用原型实际添加的片段构造修改稿，避免测试另造一份公理。
XML_RULE = re.search(r"next.owl.replace\('</rdf:RDF>','([^']+)'", HTML)[1]
TTL_RULE = re.search(r"next.ttl\+='([^']+)'", HTML)[1].replace(r'\n', '\n')
REVISED = XML.replace('</rdf:RDF>', XML_RULE)


def parse(xml=XML):
    return Graph().parse(data=xml, format='xml')


def norm(value):
    return unicodedata.normalize('NFKC', str(value)).casefold().strip()


def match(g, term, kind=OWL.Class):
    key = norm(term)
    if not key:
        return set()
    return {s for s in g.subjects(RDF.type, kind)
            if isinstance(s, URIRef) and
            (str(s) == term or key in {norm(v) for v in g.objects(s, RDFS.label)})}


def verdict(expected, actual):
    """实际结果按测试 ID 绑定。未执行、语法不支持和未知均不计通过。"""
    states = [actual.get(k) for k in expected]
    if any(s in {'Failed', 'Absent', 'Contradicted'} for s in states):
        return 'failed'
    passed = states.count('Passed')
    if not passed:
        return 'unverified'
    return 'passed' if passed == len(states) else 'partial'


class Checks(unittest.TestCase):
    def test_both_formats(self):
        for xml, ttl in [(XML, TTL), (REVISED, TTL + TTL_RULE)]:
            with self.subTest(revised=xml == REVISED):
                g = parse(xml)
                self.assertTrue(isomorphic(g, Graph().parse(data=ttl, format='turtle')))
                self.assertEqual([len(set(g.subjects(RDF.type, k))) for k in
                                  [OWL.Class, OWL.ObjectProperty, OWL.DatatypeProperty]], [8, 7, 6])
                print('triples:', len(g))

    def test_wrong_graph_is_detected(self):
        self.assertFalse(isomorphic(parse(REVISED), parse()))

    def test_only_confirmed_rule(self):
        for xml, required in [(XML, False), (REVISED, True)]:
            g = parse(xml)
            restrictions = [r for r in g.objects(NS.Order, RDFS.subClassOf)
                            if (r, OWL.onProperty, NS.drivesScheduling) in g and
                            (r, OWL.someValuesFrom, NS.SchedTask) in g]
            self.assertEqual(len(restrictions), int(required))

    def test_chinese(self):
        g = parse()
        self.assertEqual(match(g, ' 订单 '), {NS.Order})
        self.assertFalse(match(g, '供应商'))
        self.assertFalse(match(g, ''))
        self.assertFalse(match(g, '订单编号'))
        self.assertEqual(match(g, '订单编号', OWL.DatatypeProperty), {NS.orderCode})

    def test_ambiguity_and_type(self):
        g = parse()
        other = URIRef('https://example.org/x/Order')
        g.add((other, RDFS.label, Literal('订单')))
        self.assertEqual(match(g, '订单'), {NS.Order})
        g.add((other, RDF.type, OWL.Class))
        self.assertEqual(match(g, '订单'), {other, NS.Order})
        self.assertEqual(match(g, str(other)), {other})

    def test_citation_is_not_coverage(self):
        g = parse()
        g.remove((NS.endDate, RDF.type, OWL.DatatypeProperty))
        self.assertTrue(list(g.objects(NS.endDate, DC.source)))
        self.assertEqual([bool(match(g, x, OWL.DatatypeProperty))
                          for x in ['起排日期', '截止日期']], [True, False])

    def test_direction(self):
        g = parse()
        p = NS.drivesScheduling
        self.assertEqual(set(g.objects(p, RDFS.domain)), {NS.Order})
        self.assertEqual(set(g.objects(p, RDFS.range)), {NS.SchedTask})

    def test_test_status(self):
        for results, want in [({}, 'unverified'), ({1: 'UnsupportedSyntax'}, 'unverified'),
                              ({1: 'Passed'}, 'partial'), ({1: 'Passed', 2: 'Absent'}, 'failed'),
                              ({1: 'Passed', 2: 'Passed'}, 'passed')]:
            self.assertEqual(verdict([1, 2], results), want)
        self.assertEqual(verdict([], {}), 'unverified')


def write_cases(out):
    out.mkdir(exist_ok=True, parents=True)
    shutil.copyfile(HERE / 'CheckOntology.java', out / 'CheckOntology.java')
    def add(data):
        return XML.replace('</rdf:RDF>', data + '</rdf:RDF>')
    cases = {
        'demo': ('ok', XML),
        'revised': ('ok', REVISED),
        'undeclared': ('profile', re.sub('<owl:AnnotationProperty [^>]+/>', '', XML)),
        'profile': ('profile', add('<owl:TransitiveProperty rdf:about="#drivesScheduling">'
                                   '<rdf:type rdf:resource="http://www.w3.org/2002/07/owl#FunctionalProperty"/>'
                                   '</owl:TransitiveProperty>')),
        'named': ('individual', add('<owl:NamedIndividual rdf:about="#A001"/>')),
        'external': ('individual', add('<owl:Class rdf:about="https://example.org/Other"/>'
            '<rdf:Description rdf:about="#A001"><rdf:type rdf:resource="https://example.org/Other"/></rdf:Description>')),
        'object': ('individual', add('<rdf:Description rdf:about="#A001">'
            '<order:drivesScheduling rdf:resource="#B"/></rdf:Description>')),
        'data': ('individual', add('<rdf:Description rdf:about="#A001">'
            '<order:orderCode>abc</order:orderCode></rdf:Description>')),
        'negative': ('individual', add('<owl:NegativePropertyAssertion><owl:sourceIndividual rdf:resource="#A"/>'
            '<owl:assertionProperty rdf:resource="#drivesScheduling"/><owl:targetIndividual rdf:resource="#B"/>'
            '</owl:NegativePropertyAssertion>')),
        'unsat': ('unsatisfiable', add('<owl:Class rdf:about="#Order"><rdfs:subClassOf '
            'rdf:resource="http://www.w3.org/2002/07/owl#Nothing"/></owl:Class>')),
        'inconsistent': ('inconsistent', add('<owl:Class rdf:about="http://www.w3.org/2002/07/owl#Thing">'
            '<rdfs:subClassOf rdf:resource="http://www.w3.org/2002/07/owl#Nothing"/></owl:Class>'))
    }
    args = []
    for name, (want, data) in cases.items():
        (out / (name + '.owl')).write_text(data, 'utf8')
        args.append('/cases/' + name + '.owl=' + want)
    (out / 'expected.txt').write_text(' '.join(args), 'utf8')
    for name, test in [('yes', 'Order type Class'), ('no', 'Order subClassOf SchedTask')]:
        (out / (name + '.txt')).write_text(test, 'utf8')
    for name, payload in [('clean', XML), ('missing', XML.replace('<rdfs:domain rdf:resource="#Order"/>', ''))]:
        (out / (name + '.xml')).write_text(
            '<OOPSRequest><OntologyUrl></OntologyUrl><OntologyContent>' + escape(payload) +
            '</OntologyContent><Pitfalls>P11</Pitfalls><OutputFormat>RDF/XML</OutputFormat></OOPSRequest>', 'utf8')


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('--cases', type=Path)
    opts = cli.parse_args()
    if opts.cases:
        write_cases(opts.cases)
    unittest.main(argv=['verify'], verbosity=2)
