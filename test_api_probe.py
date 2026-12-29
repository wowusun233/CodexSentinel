"""Offline transport and tokenizer tests. No credentials or model calls."""
import json
import threading
import unittest
from unittest.mock import MagicMock, patch

import api_probe as api


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.cancel = threading.Event()
        self.conn = MagicMock()
        self.response = self.conn.getresponse.return_value.__enter__.return_value
        self.response.status = 200
        self.http = self.enterContext(patch.object(api.http.client, "HTTPConnection", return_value=self.conn))
        self.https = self.enterContext(patch.object(api.http.client, "HTTPSConnection", return_value=self.conn))

    def call(self, url="https://example.invalid", protocol="responses", key="sample-key", on_model=None):
        return api.ask(url, key, "gpt-5", "low", protocol, "测试", self.cancel, on_model=on_model)

    def test_responses(self):
        models = []
        data = {"model": "gpt-5-yyyymmdd", "output": [
            {"type": "reasoning", "content": [{"type": "reasoning_text", "text": "skip"}]},
            {"type": "message", "content": [{"type": "output_text", "text": "123, 99"}]},
        ]}
        self.response.read.return_value = json.dumps(data).encode()
        self.assertEqual(self.call(on_model=models.append), "123, 99")
        self.assertEqual(models, ["gpt-5-yyyymmdd"])
        self.https.assert_called_once()
        args, kw = self.conn.request.call_args
        self.assertEqual(args, ("POST", "/v1/responses"))
        self.assertEqual(kw["headers"]["Authorization"], "Bearer sample-key")
        self.assertEqual(json.loads(kw["body"]), {"model": "gpt-5", "input": "测试",
                                                  "store": False, "stream": False,
                                                  "reasoning": {"effort": "low"}})

    def test_local_chat(self):
        self.response.read.return_value = b'{"choices":[{"message":{"content":"1,2"}}]}'
        result = self.call("http://localhost:8080/compat/v1/chat/completions/", "chat_completions", "")
        self.assertEqual(result, "1,2")
        self.assertEqual(self.http.call_args.args, ("127.0.0.1", 8080))
        args, kw = self.conn.request.call_args
        self.assertEqual(args[1], "/compat/v1/chat/completions")
        self.assertNotIn("Authorization", kw["headers"])
        body = json.loads(kw["body"])
        self.assertEqual(body["reasoning_effort"], "low")
        self.assertEqual(body["messages"], [{"role": "user", "content": "测试"}])

    def test_reject_unsafe_or_mismatched_url(self):
        for value in ("http://example.invalid", "http://localhost.attacker.invalid",
                      "http://127.0.0.1@example.invalid", "https://user:sample-key@example.invalid",
                      "https://example.invalid/v1?key=sample-key", "https://example.invalid#sample-key",
                      "file:///etc/path", "http://[::2]", "https://example.invalid:65536",
                      "https://example.invalid/v1/chat/completions", "https://a\\b.invalid"):
            with self.subTest(value=value), self.assertRaises(api.ProbeError) as error:
                self.call(value)
            self.assertNotIn("sample-key", str(error.exception))
        self.assertEqual(api._endpoint("http://[::1]:12345/v2", "responses"),
                         ("http", "::1", 12345, "/v2/responses"))
        self.http.assert_not_called()
        self.https.assert_not_called()

    def test_no_redirect_or_error_echo(self):
        for status in (301, 302, 307, 308, 401, 429, 500):
            self.response.status = status
            self.response.read.return_value = b"sample-key"
            self.conn.request.reset_mock()
            with self.subTest(status=status), self.assertRaises(api.ProbeError) as error:
                self.call()
            self.assertNotIn("sample-key", str(error.exception))
            self.conn.request.assert_called_once()
            self.response.read.assert_not_called()

    def test_bad_response(self):
        models = []
        for raw in (b"sample-key", b"[]", b'{"error":{"message":"sample-key"}}',
                    b'{"model":"sample-key","output_text":"sample-key"}',
                    b'{"status":"incomplete","output_text":"12"}', b'{"output":[null]}'):
            self.response.read.return_value = raw
            with self.subTest(raw=raw), self.assertRaises(api.ProbeError) as error:
                self.call(on_model=models.append)
            self.assertNotIn("sample-key", str(error.exception))
        self.assertFalse(models)

    def test_cancel(self):
        self.conn.connect.side_effect = self.cancel.set
        with self.assertRaisesRegex(api.ProbeError, "取消"):
            self.call()
        self.conn.request.assert_not_called()
        self.https.reset_mock()
        with self.assertRaisesRegex(api.ProbeError, "取消"):
            self.call()
        self.https.assert_not_called()

    def test_cancel_in_flight(self):
        release = threading.Event()
        self.conn.sock.shutdown.side_effect = lambda *_: release.set()
        def delay(*_):
            self.cancel.set()
            release.wait(3)
            return b"{}"
        self.response.read.side_effect = delay
        with self.assertRaisesRegex(api.ProbeError, "取消"):
            self.call()
        self.assertTrue(release.is_set())


class TokenizerTests(unittest.TestCase):
    def setUp(self):
        self.cancel = threading.Event()
        self.progress = []
        self.post = self.enterContext(patch.object(api, "_post"))
        self.bank = api._bank()
        self.calls = []

    def mock_counts(self, reference="o200k", drift=False):
        counts = next(c["counts"] for c in self.bank["classes"] if c["id"] == reference)
        table = {p["text"]: n for p, n in zip(self.bank["probes"], counts)}
        prefix, suffix = self.bank["wrapper"]["prefix"], self.bank["wrapper"]["suffix"]
        def fake(endpoint, key, body, cancel, timeout):
            chat = "messages" in body
            prompt = body["messages"][0]["content"] if chat else body["input"]
            self.assertTrue(prompt.startswith(prefix) and prompt.endswith(suffix))
            text = prompt[len(prefix):-len(suffix)]
            overhead = 51 + int(drift and self.calls and not text or False)
            self.calls.append(text)
            tokens = overhead + (table[text] if text else 0)
            return {"usage": {"prompt_tokens" if chat else "input_tokens": tokens}}
        self.post.side_effect = fake

    def run_probe(self, model="gpt-5", protocol="responses"):
        return api.probe("https://example.invalid", "", model, "", protocol,
                         self.cancel, self.progress.append)

    def test_expected_reference(self):
        self.mock_counts()
        result = self.run_probe("openai/gpt-5:sample")
        self.assertEqual(result["tokenizer"], "o200k")
        self.assertIs(result["match"], True)
        self.assertEqual(result["count"], len(self.calls))
        self.assertEqual(result["count"], len(self.progress))
        self.assertLessEqual(result["count"], api.MAX_CALLS)
        self.assertEqual(self.calls[0], "")
        self.assertEqual(self.calls[-1], "")
        self.assertEqual(len(set(self.calls[1:-1])), len(self.calls) - 2)

    def test_different_tokenizer(self):
        self.mock_counts("cl100k")
        result = self.run_probe(protocol="chat_completions")
        self.assertEqual(result["tokenizer"], "cl100k")
        self.assertIs(result["match"], False)

    def test_unknown_model(self):
        self.mock_counts()
        self.assertIsNone(self.run_probe("unknown-vendor-1")["match"])

    def test_baseline_drift(self):
        self.mock_counts(drift=True)
        result = self.run_probe()
        self.assertIsNone(result["match"])
        self.assertIn("基准", result["note"])

    def test_missing_usage(self):
        self.post.return_value = {"usage": {"input_tokens": True}}
        result = self.run_probe()
        self.assertIsNone(result["match"])
        self.assertEqual(result["count"], 1)
        self.assertIn("token", result["note"])

    def test_changing_model(self):
        self.post.side_effect = [{"model": m, "usage": {"input_tokens": 32}} for m in ("x", "y")]
        result = self.run_probe()
        self.assertIsNone(result["match"])
        self.assertEqual(result["count"], 2)

    def test_invalid_bank_never_calls_api(self):
        with patch.object(api.Path, "read_bytes", return_value=b"{}"), self.assertRaises(api.ProbeError):
            self.run_probe()
        self.post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
