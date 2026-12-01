"""DART D&A regressions; fabricated rows test extraction, not actual issuer data."""
import unittest
import build_cards as bc


def row(name, cur, prev=None, aid="", sj="CF"):
    return {"sj_div": sj, "account_nm": name, "account_id": aid,
            "thstrm_amount": cur, "frmtrm_amount": prev}


class DnaV040Tests(unittest.TestCase):
    def test_combined_name(self):
        x = bc.extract_all([row("감가상각비 및 무형자산상각비", "40", "30")])
        self.assertEqual((x["dna"], x["_prev"]["dna"]), (40, 30))

    def test_combined_beats_components(self):
        x = bc.extract_all([row("감가상각비와 상각비", "40", "30"),
                            row("감가상각비", "35", "26"), row("무형자산상각비", "5", "4")])
        self.assertEqual(x["dna"], 40)

    def test_component_sum(self):
        x = bc.extract_all([row("유형자산의 감가상각비", "30", "25"),
                            row("사용권자산 감가상각비", "4", "3"),
                            row("무형자산의 상각비", "5", "4")])
        self.assertEqual((x["dna"], x["_prev"]["dna"]), (39, 32))

    def test_matching_aggregate_does_not_double_count(self):
        x = bc.extract_all([row("감가상각비", "30", "20"), row("유형자산감가상각비", "25", "16"),
                            row("사용권자산감가상각비", "5", "4"), row("무형자산상각비", "2", "1")])
        self.assertEqual((x["dna"], x["_prev"]["dna"]), (32, 21))

    def test_ambiguous_aggregate_is_withheld(self):
        x = bc.extract_all([row("감가상각비", "30", "20"),
                            row("사용권자산감가상각비", "5", "4"), row("무형자산상각비", "2", "1")])
        self.assertNotIn("dna", x)
        self.assertEqual(x["_dna_audit"]["current"], "OVERLAPPING_DEPRECIATION")

    def test_conflicting_totals(self):
        x = bc.extract_all([row("감가상각비와 상각비", "40", "30"),
                            row("감가상각비 및 무형자산상각비", "41", "30")])
        self.assertNotIn("dna", x)

    def test_identical_duplicates(self):
        r = row("감가상각비 및 무형자산상각비", "40", "30")
        self.assertEqual(bc.extract_all([r, r.copy()])["dna"], 40)

    def test_excluded_items_and_sections(self):
        x = bc.extract_all([row("감가상각누계액", "100"), row("감가상각비 및 손상차손", "20"),
                            row("감가상각비 및 무형자산상각비", "70", sj="IS"),
                            row("투자활동현금흐름", "80"), row("감가상각비 및 무형자산상각비", "99")])
        self.assertNotIn("dna", x)

    def test_missing_amortisation_not_zero(self):
        x = bc.extract_all([row("감가상각비", "40", "30")])
        self.assertNotIn("dna", x)
        self.assertEqual(x["_dna_audit"]["current"], "PARTIAL_COMPONENTS")

    def test_explicit_zero(self):
        x = bc.extract_all([row("감가상각비", "40", "30"), row("무형자산상각비", "0", "0")])
        self.assertEqual(x["dna"], 40)

    def test_missing_prior_is_not_current_zero(self):
        x = bc.extract_all([row("감가상각비 및 무형자산상각비", "40")])
        self.assertEqual(x["dna"], 40)
        self.assertNotIn("dna", x["_prev"])
        self.assertNotIn("dna", bc.ttm_from(x, {"dna": 50}, False))

    def test_large_exact_won_and_bad_amount(self):
        x = bc.extract_all([row("감가상각비와 상각비", "9,007,199,254,740,993", "0")])
        self.assertEqual(x["dna"], 9007199254740993)
        for bad in ("-3", "(3)", "1.5", "1,23", "-"):
            self.assertNotIn("dna", bc.extract_all([row("감가상각비와 상각비", bad)]))

    def test_negative_ttm_withheld(self):
        self.assertNotIn("dna", bc.ttm_from({"dna": 3, "_prev": {"dna": 10}}, {"dna": 2}, False))

    def test_generic_standard_id(self):
        x = bc.extract_all([row("기타 명칭", "40", "30",
                                "ifrs-full_AdjustmentsForDepreciationAndAmortisationExpense")])
        self.assertEqual(x["dna"], 40)
        self.assertEqual(x["_how"]["dna"], "id")

    def test_total_less_than_component(self):
        x = bc.extract_all([row("감가상각비와 상각비", "20"), row("감가상각비", "30")])
        self.assertNotIn("dna", x)


if __name__ == "__main__":
    unittest.main()
