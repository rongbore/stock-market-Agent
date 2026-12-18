import unittest

from scripts.paper_news_evidence import audit_news


S = "000001.SZ"
DAY = "2026-01-05"


def row(**kwargs):
    return {"symbol": S, "source_url": "https://example.com/synthetic-notice",
            "content_sha256": "a" * 64, "published_at": DAY + "T08:35:00+08:00",
            "captured_at": DAY + "T00:40:00Z", "scope": "DIRECT_COMPANY", **kwargs}


def evidence(**kwargs):
    result = row()
    result.update(kwargs)
    return result


class EvidenceTests(unittest.TestCase):
    def gate(self, *rows):
        return audit_news([S], DAY, list(rows))

    def test_same_cutoff_different_timezone(self):
        r = self.gate(evidence(captured_at=DAY + "T01:00:00Z"))
        self.assertEqual(len(r["eligible_metadata"]), 1)
        self.assertFalse(r["source_content_verified"])
        self.assertFalse(r["can_execute"])

    def test_late_capture_from_old_publication_cannot_be_backdated(self):
        self.assertEqual(self.gate(evidence(captured_at=DAY + "T01:00:01Z"))
                         ["rejected"][0]["reason"], "not_available_at_cutoff")

    def test_capture_before_publication(self):
        self.assertEqual(self.gate(evidence(captured_at=DAY + "T08:34:59+08:00"))
                         ["rejected"][0]["reason"], "capture_before_publication")

    def test_sector_not_direct(self):
        r = self.gate(evidence(scope="SECTOR"))
        self.assertEqual(r["rejected"][0]["reason"], "sector_context_only")
        self.assertEqual(r["missing_direct_evidence"], [S])

    def test_syndication_content_is_counted_once(self):
        r = self.gate(row(), evidence(source_url="https://example.net/same-copy"))
        self.assertEqual(len(r["eligible_metadata"]), 1)
        self.assertEqual(r["rejected"][0]["reason"], "duplicate_content")

    def test_broken_provenance(self):
        for overrides in ({"published_at": DAY + "T08:35:00"},
                          {"source_url": "https://person@example.com/event"},
                          {"content_sha256": "not-a-fingerprint"}):
            with self.subTest(overrides=overrides):
                self.assertEqual(self.gate(evidence(**overrides))["rejected"][0]["reason"],
                                 "invalid_provenance")

    def test_outside_universe(self):
        self.assertEqual(self.gate(evidence(symbol="600000.SH"))["rejected"][0]["reason"],
                         "outside_universe")

    def test_invalid_pool_rejects_hk(self):
        with self.assertRaises(ValueError):
            audit_news(["1810.HK"], DAY, [])

    def test_empty_does_not_invent_evidence(self):
        self.assertEqual(self.gate()["missing_direct_evidence"], [S])

    def test_stale_week(self):
        self.assertEqual(self.gate(evidence(published_at="2025-12-28T08:00:00+08:00"))
                         ["rejected"][0]["reason"], "stale")
