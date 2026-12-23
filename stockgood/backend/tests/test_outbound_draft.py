from __future__ import annotations

import unittest

from fastapi import HTTPException

from app.services import outbound_draft as draft_svc
from harness import IsolatedDbTestCase


class OutboundDraftTests(IsolatedDbTestCase):
    def test_empty_save_load_and_clear(self) -> None:
        self.assertEqual(draft_svc.get_draft(), {"data": None, "rev": 0, "updated_at": None})
        data = {"draftBoxes": [{"uid": "a", "box_no": 1, "item_ids": [3]}], "batchNote": "小包"}
        saved = draft_svc.save_draft(data, base_rev=0)
        self.assertEqual(saved["rev"], 1)
        got = draft_svc.get_draft()
        self.assertEqual(got["data"], data)
        self.assertEqual(got["rev"], 1)
        cleared = draft_svc.save_draft(None, base_rev=1)
        self.assertEqual(cleared["rev"], 2)
        self.assertIsNone(draft_svc.get_draft()["data"])

    def test_stale_base_rev_is_rejected(self) -> None:
        draft_svc.save_draft({"draftBoxes": []}, base_rev=0)
        with self.assertRaises(HTTPException) as ctx:
            draft_svc.save_draft({"draftBoxes": [{"uid": "old"}]}, base_rev=0)
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(draft_svc.get_draft()["data"], {"draftBoxes": []})

    def test_rejects_bad_shape(self) -> None:
        with self.assertRaises(HTTPException) as ctx:
            draft_svc.save_draft({"nope": 1}, base_rev=None)
        self.assertEqual(ctx.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
