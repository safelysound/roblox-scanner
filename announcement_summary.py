"""Bounded, allowlisted announcement evidence for GitHub Checks notices."""
import json
import math
import re

REASONS = frozenset({"first_observation", "server_changed", "game_changed",
                     "observation_gap", "pending_from_previous_observation", "unknown"})


def _escape(value, property_value=False):
    text = str(value).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    if property_value:
        text = text.replace(":", "%3A").replace(",", "%2C")
    return text


class AnnouncementSummary:
    """Retain an ordered prefix; bounded memory and one bounded notice per run.

    IDs and tokens remain potentially sensitive relationship data in public CI.
    This is an allowlist, not arbitrary log sanitization.
    """
    def __init__(self, max_records=20, max_record_bytes=12000):
        self.max_records = max_records
        self.max_record_bytes = max_record_bytes
        self.records = []
        self.record_bytes = 0
        self.total = 0
        self.dropped = 0

    def add(self, evidence):
        self.total += 1
        record = {}
        uid = evidence.get("userId")
        if type(uid) is int and 0 < uid <= 10**18:
            record["userId"] = uid
        reason = evidence.get("reason")
        record["reason"] = reason if isinstance(reason, str) and reason in REASONS else "unknown"
        for key, length in (("fingerprintScope", 16), ("previousServerFingerprint", 24),
                            ("currentServerFingerprint", 24)):
            value = evidence.get(key)
            if value is None or isinstance(value, str) and re.fullmatch(f"[0-9a-f]{{{length}}}", value):
                record[key] = value
        for key in ("previousObservedAt", "observedAt", "pendingAgeSeconds", "observationGapSeconds"):
            value = evidence.get(key)
            if value is None or type(value) in (int, float) and math.isfinite(value) and abs(value) <= 10**12:
                record[key] = value
        for key in ("deliveryAccepted", "dryRun", "sameKnownServer", "serverVisible"):
            value = evidence.get(key)
            if type(value) is bool:
                record[key] = value
        encoded = json.dumps(record, separators=(",", ":"), sort_keys=True)
        size = len(encoded.encode("utf-8")) + 1
        if self.dropped or len(self.records) >= self.max_records or self.record_bytes + size > self.max_record_bytes:
            self.dropped += 1
            return
        self.records.append(record)
        self.record_bytes += size

    def notice(self, label):
        payload = json.dumps({"totalAttempts": self.total, "included": len(self.records),
                              "omitted": self.dropped, "records": self.records},
                             separators=(",", ":"), sort_keys=True)
        return f"::notice title={_escape('announcement evidence ' + str(label)[:120], True)}::{_escape(payload)}"
