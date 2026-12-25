import copy
import json
import tempfile
import unittest
from pathlib import Path

from agent_bridge import (ValidationError, ToolError, call_tool, check_negotiation_items,
                          execute, filter_creators, plan_invite_batch, render, run)

HERE = Path(__file__).parent
DATA = json.loads((HERE / "fixtures/fixtures.json").read_text(encoding="utf-8"))


def creator(cid, email, **overrides):
    return {"creatorId": cid, "name": f"Studio {cid}", "platform": "TikTok",
            "region": "SG", "language": "en", "skinTone": "medium", "gender": "female",
            "followers": 15000, "avgViews": 4000, "hasContact": True,
            "resolvedEmail": email, **overrides}


def project(**overrides):
    return {"projectId": "p", "expired": False, "queuedOrSentCreatorIds": [], **overrides}


class AgentBridgeTests(unittest.TestCase):
    def test_screen_defaults_strict_contact_stable(self):
        values = [creator("b", "b@example.test"), creator("a", "a@example.test"),
                  creator("c", "c@example.test", hasContact=1),
                  creator("d", "d@example.test", platform="Instagram"),
                  creator("e", None, hasContact=False)]
        self.assertEqual([r["creatorId"] for r in filter_creators(values, {})], ["a", "b"])

    def test_screen_all_criteria_and_keyword(self):
        matched = creator("a", "a@example.test")
        rows = [matched, creator("b", "b@example.test", followers=9999),
                creator("c", "c@example.test", avgViews=5001),
                creator("d", "d@example.test", region="US")]
        c = {"region": "sg", "language": "en", "skinTone": "medium",
             "gender": "female", "followerMin": 10000, "followerMax": 15000,
             "avgViewsMin": 4000, "avgViewsMax": 5000, "mode": "keyword", "aiQuery": "STUDIO A"}
        self.assertEqual(filter_creators(rows, c), [matched])
        with self.assertRaises(ValidationError):
            filter_creators(rows, {"followerMin": 2, "followerMax": 1})

    def test_duplicate_and_skip_reasons(self):
        rows = plan_invite_batch([creator("a", "A@example.test"), creator("a", "A@example.test"),
                                  creator("b", " a@EXAMPLE.TEST "), creator("c", None),
                                  creator("d", "d@example.test")],
                                 project(queuedOrSentCreatorIds=["d"]))
        self.assertEqual([r["reason"] for r in rows], ["human_confirmation_required",
            "duplicate_in_request", "duplicate_email", "no_email", "already_queued_or_sent"])
        self.assertNotIn("@", json.dumps(rows))

    def test_expired_project(self):
        self.assertEqual(plan_invite_batch([creator("a", "a@example.test")],
                         project(expired=True))[0]["reason"], "project_expired")

    def test_exactly_200_unique_and_duplicate_beyond_cap(self):
        creators = [creator(str(i), f"u{i}@example.test") for i in range(201)]
        creators.append(creator("extra", "u200@example.test"))
        rows = plan_invite_batch(creators, project())
        self.assertEqual(sum(r["status"] == "planned" for r in rows), 200)
        self.assertEqual(rows[200]["reason"], "batch_limit_exceeded")
        self.assertEqual(rows[201]["reason"], "duplicate_email")

    def test_input_row_limit(self):
        self.assertEqual(len(plan_invite_batch([creator("a", "a@example.test")] * 1000, project())), 1000)
        with self.assertRaisesRegex(ValidationError, "input_limit"):
            plan_invite_batch([creator("a", "a@example.test")] * 1001, project())

    def test_negotiation_alignment(self):
        self.assertTrue(check_negotiation_items([1, 2], ["video", "story"]))
        self.assertFalse(check_negotiation_items([1], ["video", "story"]))
        with self.assertRaises(ValidationError):
            check_negotiation_items({}, [])

    def test_forbidden_tools_and_parameters(self):
        for name, params in [("send_invitation", {}), ("plan_invite_batch", {"email": "evil@example.test"}),
                             ("draft_negotiation", {"threadVersion": 1}),
                             ("draft_negotiation", {"idempotencyKey": "override"})]:
            with self.subTest(name=name, params=params), self.assertRaises(ToolError) as cm:
                call_tool(name, params, data=DATA)
            self.assertEqual(cm.exception.status, 403)

    def test_four_error_types_and_continuation(self):
        rows, errors = execute(copy.deepcopy(DATA))
        for token in ("INVALID_OR_MISSING_FIELD", "JSON_PARSE", "HTTP_429", "HTTP_AUTH"):
            self.assertTrue(any(token in e for e in errors), token)
        self.assertTrue(any("c10" in x["object_id"] for x in rows))
        self.assertIn("Retry-After=60s", "\n".join(errors))
        self.assertNotIn("@example.test", render(rows) + "\n".join(errors))

    def test_observed_status_and_retry(self):
        report = render(execute(DATA)[0])
        self.assertIn("queued（已入队，不代表已送达）", report)
        self.assertIn("skipped/no_email（当前行未发送）", report)
        self.assertIn("duplicate/duplicate_email（当前行未发送）", report)
        self.assertIn("drain_budget_exceeded（未投递）", report)
        self.assertIn("需重试", report)

    def test_same_fixture_byte_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            self.assertEqual(run(HERE / "fixtures/fixtures.json", out), (29, 9))
            first = [(out / name).read_bytes() for name in ("report.md", "errors.log")]
            run(HERE / "fixtures/fixtures.json", out)
            self.assertEqual(first, [(out / name).read_bytes() for name in ("report.md", "errors.log")])

    def test_invalid_fixture_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            invalid = root / "broken.json"
            invalid.write_text("{not json", encoding="utf-8")
            self.assertEqual(run(invalid, root), (1, 1))
            self.assertIn("JSON_PARSE", (root / "errors.log").read_text())

    def test_inject_two_argument_transport(self):
        calls = []
        def adapter(name, params):
            calls.append((name, params))
            return []
        rows, errors = execute({"requests": [{"tool": "screen_creators", "params": {}}]}, adapter)
        self.assertEqual(calls, [("screen_creators", {})])
        self.assertEqual(rows[0]["evidence"], ["筛选结果为空"])
        self.assertEqual(errors, [])

    def test_pure_mock_does_not_mutate_inputs(self):
        data = copy.deepcopy(DATA)
        original = copy.deepcopy(data)
        execute(data)
        self.assertEqual(data, original)


if __name__ == "__main__":
    unittest.main()
