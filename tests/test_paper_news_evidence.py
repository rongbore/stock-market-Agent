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

    def test_imprecise_capture_cannot_invalidate_timely_news(self):
        for clock in ("T01:00:00.0000001Z", "T02:00:00+00:60"):
            later = row(captured_at=DAY + clock, content_sha256="b" * 64)
            r = self.gate(row(), later)
            self.assertEqual(r["eligible_metadata"], self.gate(row())["eligible_metadata"])
            self.assertEqual(r["rejected"], [{"row": 1, "reason": "invalid_provenance"}])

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

    def test_earliest_capture_wins_regardless_of_ingestion_order(self):
        later = evidence(source_url="https://example.net/late", captured_at=DAY + "T00:45:00Z")
        earlier = evidence(captured_at=DAY + "T08:40:00+08:00")
        for rows in ((later, earlier), (earlier, later)):
            result = self.gate(*rows)
            self.assertEqual(result["eligible_metadata"][0]["source_url"], earlier["source_url"])
            self.assertEqual(result["rejected"][0]["reason"], "duplicate_content")

    def test_tied_capture_has_stable_source_selection(self):
        a = row()
        b = evidence(source_url="https://example.net/same-copy")
        self.assertEqual(self.gate(a, b)["eligible_metadata"],
                         self.gate(b, a)["eligible_metadata"])

    def test_fractional_seconds_sort_chronologically(self):
        base = row()
        later = evidence(source_url="https://example.net/later",
                         captured_at=DAY + "T00:40:00.1Z")
        self.assertEqual(self.gate(later, base)["eligible_metadata"][0]["source_url"],
                         base["source_url"])

    def test_conflicting_versions_do_not_create_coverage(self):
        a = row()
        b = evidence(content_sha256="b" * 64)
        for rows in ((a, b), (b, a)):
            result = self.gate(*rows)
            self.assertEqual(result["eligible_metadata"], [])
            self.assertEqual(result["missing_direct_evidence"], [S])
            self.assertEqual(result["rejected"], [
                {"row": 0, "reason": "conflicting_source_versions"},
                {"row": 1, "reason": "conflicting_source_versions"}])
            self.assertFalse(result["can_execute"])

    def test_late_revision_cannot_invalidate_cutoff_snapshot(self):
        a = row()
        b = evidence(content_sha256="b" * 64, captured_at=DAY + "T01:00:01Z")
        self.assertEqual(self.gate(b, a)["eligible_metadata"], self.gate(a)["eligible_metadata"])
        self.assertEqual(self.gate(b, a)["rejected"][0]["reason"], "not_available_at_cutoff")

    def test_unambiguous_copy_survives_conflicting_url(self):
        a = row()
        b = evidence(content_sha256="b" * 64)
        c = evidence(source_url="https://example.net/independent-copy")
        result = self.gate(a, b, c)
        self.assertEqual(len(result["eligible_metadata"]), 1)
        self.assertEqual(result["eligible_metadata"][0]["source_url"], c["source_url"])
        self.assertFalse(result["source_content_verified"])
