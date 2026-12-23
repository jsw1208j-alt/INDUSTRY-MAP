import unittest
from .pit_facts import parse_instance,Hold

def sample():
 return b'''<xbrl xmlns="http://www.xbrl.org/2003/instance"
 xmlns:ifrs="http://xbrl.ifrs.org/taxonomy/2019-03-27/ifrs-full"
 xmlns:iso4217="http://www.xbrl.org/2003/iso4217"
 xmlns:xbrldi="http://xbrl.org/2006/xbrldi">
 <context id="c"><entity><identifier scheme="http://dart.fss.or.kr/ifrs/CIK">00413046</identifier></entity>
 <period><startDate>2019-01-01</startDate><endDate>2019-12-31</endDate></period>
 <scenario><xbrldi:explicitMember dimension="ifrs:ConsolidatedAndSeparateFinancialStatementsAxis">ifrs:ConsolidatedMember</xbrldi:explicitMember></scenario></context>
 <unit id="u"><measure>iso4217:KRW</measure></unit>
 <ifrs:Revenue contextRef="c" unitRef="u" decimals="-3">1000</ifrs:Revenue>
 </xbrl>'''
def read(b):return parse_instance(b,'00413046','2019-01-01','2019-12-31')
class TestFacts(unittest.TestCase):
 def test_value_and_rounding_metadata_not_scale(self):
  r,=read(sample());self.assertEqual((r['scope'],r['value_won'],r['decimals']),('CONSOLIDATED',1000,'-3'))
 def test_unknown_unit(self):
  with self.assertRaisesRegex(Hold,'UNKNOWN_UNIT'):read(sample().replace(b'unitRef="u"',b'unitRef="v"'))
 def test_usd_even_if_unit_id_unchanged(self):
  with self.assertRaisesRegex(Hold,'NON_KRW'):read(sample().replace(b'iso4217:KRW',b'iso4217:USD'))
 def test_scope_dont_infer_from_name(self):
  with self.assertRaisesRegex(Hold,'NO_SUPPORTED'):read(sample().replace(b'ifrs:ConsolidatedMember',b'ifrs:Unclassified'))
 def test_wrong_legal_entity(self):
  with self.assertRaisesRegex(Hold,'ENTITY_MISMATCH'):read(sample().replace(b'00413046',b'00413047'))
 def test_exact_period(self):
  with self.assertRaisesRegex(Hold,'NO_SUPPORTED'):read(sample().replace(b'2019-01-01',b'2018-01-01'))
 def test_duplicate_fact_hold(self):
  with self.assertRaisesRegex(Hold,'AMBIGUOUS_FACT'):read(sample().replace(b'</xbrl>',b'<ifrs:Revenue contextRef="c" unitRef="u" decimals="0">1001</ifrs:Revenue></xbrl>'))
 def test_untrusted_namespace_rejected(self):
  with self.assertRaisesRegex(Hold,'NO_SUPPORTED'):read(sample().replace(b'xbrl.ifrs.org',b'notifrs.test'))
 def test_separate_distinct(self):
  r,=read(sample().replace(b'ifrs:ConsolidatedMember',b'ifrs:SeparateMember'));self.assertEqual(r['scope'],'SEPARATE')
