import unittest
from datetime import datetime

from control.audit_log_control import GENESIS_HASH, _calculate_entry_hash
from entity.audit_log import AuditLog


class AuditHashingTests(unittest.TestCase):
    def _record(self) -> AuditLog:
        return AuditLog(
            log_id=1,
            actor_id=10,
            target_id=11,
            action="account.login",
            entity_type="user",
            entity_id="10",
            ip_address="127.0.0.1",
            timestamp=datetime(2026, 9, 6, 12, 30, 0),
            metadata_json={"result": "success", "role": "merchant"},
            previous_hash=GENESIS_HASH,
            entry_hash=GENESIS_HASH,
        )

    def test_same_record_produces_same_hash(self):
        record = self._record()
        key = b"test-key"

        first = _calculate_entry_hash(record, key)
        second = _calculate_entry_hash(record, key)

        self.assertEqual(first, second)
        self.assertEqual(len(first), 64)

    def test_changing_action_changes_hash(self):
        record = self._record()
        original = _calculate_entry_hash(record, b"test-key")

        record.action = "account.login.failed"

        self.assertNotEqual(original, _calculate_entry_hash(record, b"test-key"))

    def test_changing_previous_hash_changes_hash(self):
        record = self._record()
        original = _calculate_entry_hash(record, b"test-key")

        record.previous_hash = "a" * 64

        self.assertNotEqual(original, _calculate_entry_hash(record, b"test-key"))


if __name__ == "__main__":
    unittest.main()
