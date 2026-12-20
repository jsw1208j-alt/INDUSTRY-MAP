from datetime import date
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import tarfile
import unittest

from g5c.replay import check_bundle, select_version


def filing(receipt, tag=""):
    return dict(rcept_no=receipt, rcept_dt=receipt[:8], tags=tag)


class TestVersions(unittest.TestCase):
    original = filing("20150331000065")
    corrected = filing("20150515002299", "기재정정")

    def test_future_correction_cannot_change_history(self):
        cutoff = date(2015, 5, 15)
        self.assertEqual(select_version([self.corrected, self.original], cutoff),
                         select_version([self.original], cutoff))
        self.assertEqual(select_version([self.original, self.corrected], date(2015, 5, 16)),
                         ("SELECTED", self.corrected))

    def test_withdrawal_and_unproven_replacement(self):
        withdrawn = filing("20150601000001", "철회")
        post_withdrawal = filing("20150701000001", "기재정정")
        self.assertEqual(select_version([self.original, withdrawn], date(2015, 6, 2)),
                         ("WITHDRAWN", None))
        self.assertEqual(select_version([self.original, withdrawn, post_withdrawal], date(2015, 7, 2)),
                         ("VERSION_EFFECT_UNPROVEN", None))

    def test_ambiguity_and_absent_original(self):
        self.assertEqual(select_version([self.corrected], date(2015, 5, 16)),
                         ("ORIGINAL_UNPROVEN", None))
        other = filing("20150515002210", "기재정정")
        self.assertEqual(select_version([self.original, self.corrected, other], date(2015, 5, 16)),
                         ("VERSION_ORDER_UNPROVEN", None))

    def test_attachment_requires_evidence(self):
        attachment = filing("20150601000001", "첨부정정")
        self.assertEqual(select_version([self.original, attachment], date(2015, 6, 2)),
                         ("VERSION_EFFECT_UNPROVEN", None))

    def test_mismatched_receipt_date_is_rejected(self):
        wrong = dict(self.original, rcept_dt="20150330")
        with self.assertRaisesRegex(ValueError, "receipt date"):
            select_version([wrong], date(2015, 4, 1))


class TestRawBundle(unittest.TestCase):
    def test_member_inventory_and_hash(self):
        with TemporaryDirectory() as directory:
            bundle = Path(directory) / "bundle.tar.gz"
            name = "xbrl/201503/20150331000065.zip"
            payload = b"synthetic"
            with tarfile.open(bundle, "w:gz") as archive:
                member = tarfile.TarInfo(name)
                member.size = len(payload)
                archive.addfile(member, BytesIO(payload))
            asset = dict(asset_bytes=bundle.stat().st_size,
                         asset_sha256=sha256(bundle.read_bytes()).hexdigest(), n_files=1)
            record = dict(bytes=len(payload), sha256=sha256(payload).hexdigest())
            self.assertEqual(check_bundle(bundle, asset, {name: record}, keep=(name,)), {name: payload})
            with self.assertRaisesRegex(ValueError, "member hash"):
                check_bundle(bundle, asset, {name: dict(record, sha256="0"*64)})
            with self.assertRaisesRegex(ValueError, "missing archive members"):
                check_bundle(bundle, asset, {name: record, "missing": record})
            with self.assertRaisesRegex(ValueError, "asset hash"):
                check_bundle(bundle, dict(asset, asset_sha256="0"*64), {name: record})
