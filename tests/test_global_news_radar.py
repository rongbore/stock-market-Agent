"""Synthetic only: no real companies, headlines, holdings or external calls."""
import copy
import unittest
from scripts.global_news_radar import audit_event

CUTOFF = "2026-01-05T09:00:00+08:00"
A, B, C = "a"*64, "b"*64, "c"*64


def evidence(origin="origin-a", host="one.example", digest=A, fact=C,
             captured="2026-01-05T08:59:59+08:00", kind="independent_report"):
    return {"source_url": f"https://{host}/event?id=1", "origin_group": origin,
            "source_kind": kind, "published_at": "2026-01-05T08:00:00+08:00",
            "captured_at": captured, "content_sha256": digest, "fact_sha256": fact}


def event(rows):
    return {"entity": "issuer-x", "kind": "supply", "event_date": "2026-01-05",
            "event_key": "synthetic-event-1", "evidence": rows,
            "impacts": [{"subject": "sector-y", "relation": "INDIRECT_HYPOTHESIS",
                         "direction": "mixed", "horizon": "weeks",
                         "path": ["event", "input availability", "sector-y"],
                         "condition": "qualification and order confirmed",
                         "invalidation": "alternate supply approved or demand falls"}]}


class RadarTest(unittest.TestCase):
    def audit(self, rows, previous=None):
        item = event(rows)
        prior = None if previous is None else {
            "event_id": audit_event(item, CUTOFF)["event_id"], "fact_sha256": previous}
        result = audit_event(item, CUTOFF, prior)
        self.assertFalse(result["can_notify"])
        self.assertFalse(result["can_execute"])
        self.assertFalse(result["source_content_verified"])
        self.assertFalse(result["source_independence_verified"])
        return result

    def test_host_aliases_do_not_create_corroboration(self):
        for host, alias in [("one.example", "ONE.example."),
                            ("例子.example", "xn--fsqu00a.example"),
                            ("[2001:db8::1]", "[2001:0db8::1]")]:
            with self.subTest(alias=alias):
                rows = [evidence(host=host), evidence("origin-b", alias, B)]
                result = self.audit(rows)
                self.assertEqual(result["declared_distinct_sources"], 1)
                self.assertEqual(result["diagnostics"], [])
                self.assertFalse(result["metadata_review_ready"])
                self.assertEqual(result, self.audit(rows[::-1]))

    def test_malformed_source_cannot_qualify(self):
        for host in ("one.example:invalid", "one.example:99999", "@one.example", "one..example"):
            with self.subTest(host=host):
                r = self.audit([evidence(host=host, kind="official")])
                self.assertEqual(r["status"], "missing_evidence")
                self.assertEqual(r["diagnostics"], [{"row": 0, "reason": "invalid_evidence"}])

    def test_reject_lossy_or_invalid_time(self):
        for stamp in ("2026-01-05T09:00:00.0000001+08:00", "2026-01-05T10:00:00+08:60"):
            with self.subTest(stamp=stamp):
                r = self.audit([evidence(captured=stamp, kind="official")])
                self.assertEqual(r["status"], "missing_evidence")
                self.assertEqual(r["diagnostics"], [{"row": 0, "reason": "invalid_evidence"}])
                with self.assertRaises(ValueError):
                    audit_event(event([]), stamp)

    def test_empty(self):
        self.assertEqual(self.audit([])["status"], "missing_evidence")

    def test_single_report_insufficient(self):
        self.assertEqual(self.audit([evidence()])["status"], "insufficient_source_metadata")

    def test_declared_official_only_reviewable(self):
        self.assertTrue(self.audit([evidence(kind="official")])["metadata_review_ready"])

    def test_independent_origin_metadata_threshold(self):
        r = self.audit([evidence(), evidence("origin-b", "two.example", B)])
        self.assertEqual(r["declared_distinct_sources"], 2)
        self.assertTrue(r["metadata_review_ready"])

    def test_syndicated_origin_not_independent(self):
        r = self.audit([evidence(), evidence("origin-a", "two.example", B)])
        self.assertEqual(r["status"], "insufficient_source_metadata")

    def test_identical_content_not_independent(self):
        r = self.audit([evidence(), evidence("origin-b", "two.example", A)])
        self.assertEqual(r["declared_distinct_sources"], 1)

    def test_same_host_not_independent(self):
        r = self.audit([evidence(), evidence("origin-b", "one.example", B)])
        self.assertEqual(r["declared_distinct_sources"], 1)

    def test_transitive_syndication_cannot_create_false_independence(self):
        rows = [evidence(), evidence("origin-a", "two.example", B),
                evidence("origin-b", "three.example", B)]
        self.assertEqual(self.audit(rows)["declared_distinct_sources"], 1)
        self.assertEqual(self.audit(rows), self.audit(rows[::-1]))

    def test_prior_record_bound_to_event_identity(self):
        e = event([evidence(kind="official")])
        with self.assertRaises(ValueError):
            audit_event(e, CUTOFF, {"event_id": A, "fact_sha256": C})

    def test_exact_cutoff_and_late_conflict(self):
        on = evidence(kind="official", captured=CUTOFF)
        late = evidence("origin-b", "two.example", B, B, "2026-01-05T09:00:01+08:00")
        r = self.audit([on, late])
        self.assertEqual(r["fact_sha256"], C)
        self.assertEqual(r["status"], "new_fact_requires_review")
        self.assertEqual(r["diagnostics"], [{"row": 1, "reason": "late_only"}])
        self.assertEqual(self.audit([late])["status"], "missing_evidence")

    def test_0945_late_capture_excluded(self):
        cutoff = "2026-01-05T09:45:00+08:00"
        on = evidence(kind="official", captured="2026-01-05T01:45:00Z")
        late = evidence("origin-b", "two.example", B, B, "2026-01-05T09:45:01+08:00")
        r = audit_event(event([on, late]), cutoff)
        self.assertEqual(r["fact_sha256"], C)
        self.assertEqual(r["diagnostics"], [{"row": 1, "reason": "late_only"}])
        self.assertFalse(r["can_execute"])

    def test_missing_timezone_rejected(self):
        r = self.audit([evidence(captured="2026-01-05T08:59:00")])
        self.assertEqual(r["status"], "missing_evidence")
        with self.assertRaises(ValueError):
            audit_event(event([]), "2026-01-05T09:00:00")

    def test_conflicting_timely_facts_quarantined(self):
        r = self.audit([evidence(kind="official"), evidence("origin-b", "two.example", B, B)])
        self.assertEqual(r["status"], "conflicting_facts")
        self.assertIsNone(r["fact_sha256"])

    def test_replay_same_fact_not_new(self):
        r = self.audit([evidence(kind="official")], C)
        self.assertEqual(r["status"], "unchanged_fact")
        self.assertFalse(r["metadata_review_ready"])

    def test_changed_fact_review_not_auto_notification(self):
        r = self.audit([evidence(kind="official")], B)
        self.assertEqual(r["status"], "changed_fact_requires_review")
        self.assertTrue(r["metadata_review_ready"])

    def test_reversed_inputs_stable(self):
        rows = [evidence(), evidence("origin-b", "two.example", B)]
        self.assertEqual(self.audit(rows), self.audit(rows[::-1]))

    def test_invalid_source_and_time(self):
        credential = {**evidence(), "source_url": "https://user:secret@one.example/a"}
        early = {**evidence(), "captured_at": "2026-01-05T07:59:59+08:00"}
        r = self.audit([credential, early])
        self.assertEqual(r["status"], "missing_evidence")
        self.assertEqual(len(r["diagnostics"]), 2)

    def test_event_key_distinguishes_same_day(self):
        e = event([evidence(kind="official")])
        other = copy.deepcopy(e)
        other["event_key"] = "synthetic-event-2"
        self.assertNotEqual(audit_event(e, CUTOFF)["event_id"], audit_event(other, CUTOFF)["event_id"])

    def test_impact_requires_invalidation_and_path(self):
        e = event([evidence(kind="official")])
        self.assertFalse(audit_event(e, CUTOFF)["impacts"][0]["interpretation_verified"])
        e["impacts"][0]["invalidation"] = ""
        with self.assertRaises(ValueError):
            audit_event(e, CUTOFF)
        e = event([])
        e["impacts"][0]["path"][-1] = "wrong"
        with self.assertRaises(ValueError):
            audit_event(e, CUTOFF)


if __name__ == "__main__":
    unittest.main()
