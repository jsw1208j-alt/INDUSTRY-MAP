import unittest
from datetime import date
from dataclasses import replace
from pit_policy_reference import Filing, asof
D=date.fromisoformat
O=Filing('1',D('2020-03-30'),'ORIGINAL',100,'API',True,False,'KRW',True)
B=Filing('2',D('2020-04-01'),'CONTENT_AMEND',90,'API',True,False,'KRW',True,'1')
def query(rows, day, **kw):
    return asof(rows,D(day),**dict({'history_complete':True,'historical_identity':True,'approved_currencies':{'KRW','USD'}},**kw))
class Policy(unittest.TestCase):
    def test_strict_day(self): self.assertEqual(query([O],'2020-03-30')[0],'NOT_PUBLIC')
    def test_next_day(self): self.assertEqual(query([O],'2020-03-31')[1:3],('A2',100))
    def test_future_append_invariant(self): self.assertEqual(query([O],'2020-03-31'),query([O,B],'2020-03-31'))
    def test_corrected_next_day(self): self.assertEqual(query([O,B],'2020-04-02')[1:3],('B',90))
    def test_missing_current_blocks_stale(self): self.assertEqual(query([O,replace(B,value=None)],'2020-04-02')[0],'BLOCKED_MISSING_OR_INELIGIBLE_CURRENT_VINTAGE')
    def test_unknown_tag(self): self.assertEqual(query([O,replace(B,kind='UNKNOWN')],'2020-04-02')[0],'UNKNOWN_TAG')
    def test_unknown_currency(self): self.assertEqual(query([replace(O,currency=' ')],'2020-03-31')[0],'CURRENCY_UNCONFIRMED')
    def test_unproven_bulk(self): self.assertEqual(query([replace(O,source='BULK')],'2020-03-31')[0],'UNPROVEN_BULK')
    def test_same_day_conflict(self): self.assertEqual(query([O,replace(B,published=O.published,supersedes='')],'2020-03-31')[0],'SAME_DAY_CONFLICT')
    def test_same_day_proven_terminal(self): self.assertEqual(query([O,replace(B,published=O.published)],'2020-03-31')[1:3],('B',90))
    def test_withdraw(self): self.assertEqual(query([O,replace(B,kind='WITHDRAW')],'2020-04-02')[0],'WITHDRAWN')
    def test_attach_uncertain(self): self.assertEqual(query([O,replace(B,kind='ATTACH_ADD')],'2020-04-02')[0],'ATTACHMENT_EFFECT_UNKNOWN')
    def test_identity_unknown(self): self.assertEqual(query([O],'2020-03-31',historical_identity=False)[0],'INCOMPLETE_EVIDENCE')
    def test_incomplete_history(self): self.assertEqual(query([O],'2020-03-31',history_complete=False)[0],'INCOMPLETE_EVIDENCE')
    def test_a1(self): self.assertEqual(query([replace(O,source='XBRL_ORIGINAL')],'2020-03-31')[1],'A1')
    def test_unverified_original(self): self.assertEqual(query([B],'2020-04-02')[0],'AMBIGUOUS_ORIGINAL')
if __name__=='__main__': unittest.main()
