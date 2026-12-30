from copy import deepcopy
import unittest

from scripts.public_board_archive import merge_public_records, validate_public_record

DAY = "2026-12-18"
CALENDAR = {DAY}


def record(phase="opening_review"):
    return {"day": DAY, "phase": phase, "summary": "Synthetic fixture, not market data.",
            "evidence": [{"label": "Example", "url": "https://example.com/notice",
                          "data_at": f"{DAY}T09:30:00+08:00",
                          "available_at": f"{DAY}T09:45:00+08:00"}]}


class PublicArchiveTests(unittest.TestCase):
    def test_reject_offset_rollover_and_fractional_seconds(self):
        for clock in ("T10:45:00+08:60", "T09:45:00.000000+08:00"):
            row = record()
            row["evidence"][0]["available_at"] = DAY + clock
            with self.assertRaises(ValueError):
                validate_public_record(row, CALENDAR)

    def test_exact_cutoff_with_utc_normalizes(self):
        row = record()
        row["evidence"][0]["available_at"] = DAY + "T01:45:00Z"
        self.assertEqual(validate_public_record(row, CALENDAR), record())

    def test_all_three_exact_cutoffs(self):
        for phase, clock in (("premarket", "09:00"), ("opening_review", "09:45"), ("after_close", "17:00")):
            with self.subTest(phase=phase):
                row = record(phase)
                row["evidence"][0]["data_at"] = row["evidence"][0]["available_at"] = f"{DAY}T{clock}:00+08:00"
                self.assertEqual(validate_public_record(row, CALENDAR), row)
                row["evidence"][0]["available_at"] = f"{DAY}T{clock}:01+08:00"
                with self.assertRaises(ValueError):
                    validate_public_record(row, CALENDAR)

    def test_weekend_even_if_in_provided_calendar(self):
        row = record()
        row["day"] = "2026-12-20"
        with self.assertRaises(ValueError):
            validate_public_record(row, {row["day"]})

    def test_unverified_date(self):
        with self.assertRaises(ValueError):
            validate_public_record(record(), set())

    def test_naive_time_and_timestamp_reversal(self):
        for stamp in (DAY + "T09:45:00", DAY + "T09:29:59+08:00"):
            row = record()
            row["evidence"][0]["available_at"] = stamp
            with self.assertRaises(ValueError):
                validate_public_record(row, CALENDAR)

    def test_private_fields_and_no_source(self):
        for row in (dict(record(), private_watchlist=[]), dict(record(), evidence=[])):
            with self.assertRaises(ValueError):
                validate_public_record(row, CALENDAR)

    def test_unsafe_links(self):
        for url in ("http://example.com", "https://secret@example.com/a", "https://example.com/a?x=1",
                    "https://example.com/a#token", "https://example.com\\evil"):
            row = record()
            row["evidence"][0]["url"] = url
            with self.assertRaises(ValueError):
                validate_public_record(row, CALENDAR)

    def test_retry_is_idempotent_and_does_not_fill_missing_slots(self):
        row = record("after_close")
        self.assertEqual(merge_public_records([row], [deepcopy(row)], CALENDAR), [row])

    def test_conflict_does_not_overwrite(self):
        row = record()
        with self.assertRaises(ValueError):
            merge_public_records([row], [dict(row, summary="Different")], CALENDAR)
        self.assertEqual(row, record())

    def test_duplicate_source(self):
        row = record()
        row["evidence"].append(deepcopy(row["evidence"][0]))
        with self.assertRaises(ValueError):
            validate_public_record(row, CALENDAR)

    def test_source_order_does_not_create_conflict(self):
        row = record()
        row["evidence"].append(dict(row["evidence"][0], url="https://example.com/other"))
        rev = dict(row, evidence=list(reversed(row["evidence"])))
        self.assertEqual(merge_public_records([row], [rev], CALENDAR), [row])
