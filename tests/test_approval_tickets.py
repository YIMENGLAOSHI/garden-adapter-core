# -*- coding: utf-8 -*-
"""Regression tests for local approval-ticket semantics."""
import os
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.contracts import (  # noqa: E402
    ApprovalTicketStore,
    JobReceipt,
    authorize_write_op,
)
from core.conformance import _receipt_shape_issues  # noqa: E402


class TestApprovalTickets(unittest.TestCase):
    def authorize(self, store, grant, subject="user-1", tool_name="device.submit"):
        return authorize_write_op(
            False, True, grant.token,
            approval_tickets=store,
            approval_subject=subject,
            tool_name=tool_name,
        )

    def test_ticket_is_one_time_and_receipt_uses_non_secret_reference(self):
        store = ApprovalTicketStore()
        grant = store.issue("user-1", "device.submit", 30)

        authorization = self.authorize(store, grant)
        self.assertTrue(authorization.allowed)
        self.assertEqual(authorization.approval_ref, grant.approval_ref)
        receipt = JobReceipt(
            "job-1", "device-1", "a" * 64, "executed", False, "accepted",
            approval_ref=authorization.approval_ref,
        )
        self.assertEqual(receipt.approval_ref, grant.approval_ref)
        self.assertNotIn(grant.token, repr(receipt))

        replay = self.authorize(store, grant)
        self.assertFalse(replay.allowed)
        self.assertIn("already used", replay.denial_reason)

    def test_subject_and_tool_must_match(self):
        store = ApprovalTicketStore()
        grant = store.issue("user-1", "device.submit", 30)

        wrong_subject = self.authorize(store, grant, subject="user-2")
        self.assertIn("subject does not match", wrong_subject.denial_reason)
        wrong_tool = self.authorize(store, grant, tool_name="device.erase")
        self.assertIn("tool does not match", wrong_tool.denial_reason)
        self.assertTrue(self.authorize(store, grant).allowed)

    def test_expired_ticket_is_rejected(self):
        now = [100.0]
        store = ApprovalTicketStore(clock=lambda: now[0])
        grant = store.issue("user-1", "device.submit", 5)
        now[0] = 105.0

        expired = self.authorize(store, grant)
        self.assertFalse(expired.allowed)
        self.assertEqual(expired.denial_reason, "approval ticket has expired")

    def test_dry_run_does_not_consume_ticket(self):
        store = ApprovalTicketStore()
        grant = store.issue("user-1", "device.submit", 30)

        dry_run = authorize_write_op(
            True, False, grant.token,
            approval_tickets=store,
            approval_subject="user-1",
            tool_name="device.submit",
        )
        self.assertTrue(dry_run.allowed)
        self.assertIsNone(dry_run.approval_ref)
        self.assertTrue(self.authorize(store, grant).allowed)

    def test_ticket_can_be_consumed_only_once_concurrently(self):
        store = ApprovalTicketStore()
        grant = store.issue("user-1", "device.submit", 30)
        barrier = threading.Barrier(2)

        def consume():
            barrier.wait()
            return self.authorize(store, grant).allowed

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: consume(), range(2)))
        self.assertEqual(results.count(True), 1)
        self.assertEqual(results.count(False), 1)

    def test_invalid_ttl_is_rejected(self):
        store = ApprovalTicketStore()
        for ttl in (0, -1, float("inf"), float("nan"), True):
            with self.subTest(ttl=ttl):
                with self.assertRaises(ValueError):
                    store.issue("user-1", "device.submit", ttl)

    def test_real_write_receipt_requires_approval_reference(self):
        base = {
            "job_id": "job-1",
            "adapter_id": "device-1",
            "artifact_sha256": "a" * 64,
            "evidence_level": "executed",
            "dry_run": False,
            "status": "accepted",
            "r4_disclaimer": "flag is a triage request, not a verdict of misconduct",
        }
        missing = _receipt_shape_issues(base)
        self.assertIn("missing approval_ref", " ".join(missing))

        approved = _receipt_shape_issues({
            **base,
            "approval_ref": "approval-" + "1" * 32,
        })
        self.assertEqual(approved, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
