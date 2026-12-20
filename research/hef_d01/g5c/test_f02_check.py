from datetime import datetime
import unittest

from g5c.f02_check import eligibility


class TestF02(unittest.TestCase):
    cutoff = datetime.fromisoformat("2025-04-01T09:00:00+09:00")
    evidence = dict(estimated=False, published_at="2025-03-20T08:00:00+09:00",
                    available_at="2025-03-26T08:00:00+09:00",
                    ingested_at="2025-03-26T09:00:00+09:00",
                    ready_at="2025-03-26T10:00:00+09:00")

    def check(self, evidence, system=True):
        return eligibility(evidence, self.cutoff, system_as_known=system, source_zone="Asia/Seoul")

    def test_exact_cutoff_in_other_timezone(self):
        self.assertTrue(self.check(self.evidence))
        self.assertFalse(self.check(dict(self.evidence, ready_at="2025-04-01T00:00:00Z")))
        self.assertFalse(self.check(dict(self.evidence, available_at="2025-04-01T09:00:00+09:00"), False))

    def test_public_and_system_use_separate_evidence(self):
        later = dict(self.evidence, ingested_at="2025-04-02T00:00:00Z", ready_at=None)
        self.assertTrue(self.check(later, False))
        self.assertFalse(self.check(later))

    def test_date_only_in_source_zone(self):
        same_day = dict(self.evidence, available_at="2025-04-01")
        self.assertFalse(self.check(same_day))
        self.assertTrue(self.check(dict(same_day, available_at="2025-03-31")))
        self.assertFalse(eligibility(same_day, self.cutoff, system_as_known=False))

    def test_uncertain_and_estimated_time_are_held(self):
        self.assertFalse(self.check(dict(self.evidence, estimated=True)))
        self.assertFalse(self.check(dict(self.evidence, available_at="2025-03-26T09:00:00")))
        self.assertFalse(self.check(dict(self.evidence, available_at="unknown")))
