import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock

import telemetry


class MonitorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.main = self.root / '2026' / '12' / '26' / 'main.jsonl'
        self.main.parent.mkdir(parents=True)
        self.mon = telemetry.Monitor(self.root)
        self.at = time.time()

    def write(self, kind, path=None, **payload):
        with (path or self.main).open('ab') as f:
            f.write((json.dumps(dict(type=kind, timestamp=self.at, payload=payload))+'\n').encode())

    def event(self, event, **extra):
        self.write("event_msg", type=event, **extra)

    def poll(self):
        for _ in range(10):
            result = self.mon.poll()
            if result['state'] not in ('会话同步中', '正在定位主会话'):
                break
        return result

    def test_empty_and_corrupt(self):
        self.assertIsNone(self.poll()['last_at'])
        self.main.write_bytes(b'invalid\n')
        self.assertIsNone(self.poll()['input_tokens'])
        self.event('task_started')
        with self.main.open('ab') as f:
            f.write(b'invalid\n{"payload":[],"type":{}}\n')
        self.assertTrue(self.poll()['active'])
        self.assertIn("片段", self.poll()['scope'])

    def test_usage_and_activities(self):
        self.write('session_meta', source='cli')
        self.event('task_started')
        self.write('turn_context', model='gpt-test', effort='high', cwd='sensitive')
        self.write('token_usage_record', thread_token_usage=dict(input_tokens=125, output_tokens=21))
        self.event('token_count', info={'total_token_usage':dict(
            input_tokens=125, cached_input_tokens=45, output_tokens=21, reasoning_output_tokens=14)})
        self.write('compacted')
        self.event('context_compacted')
        self.event('stream_error')
        data = self.poll()
        self.assertTrue(data['active'])
        self.assertEqual(data['model'], 'gpt-test')
        self.assertEqual(data['effort'], 'high')
        self.assertEqual(data['input_tokens'], 125)
        self.assertEqual(data['output_tokens'], 21)
        self.assertEqual(data['reasoning_tokens'], 14)
        self.assertEqual(data['cache_tokens'], 45)
        self.assertEqual(data['compactions'], 1)
        self.assertEqual(data['retries'], 1)
        self.assertNotIn('sensitive', repr(data))
        self.assertEqual(data, self.poll())
        self.event('task_complete', duration_ms=1234, time_to_first_token_ms=213)
        self.event('task_started')
        self.event('error')
        data = self.poll()
        self.assertEqual(data['turns'], 1)
        self.assertEqual(data['duration'], 1.234)
        self.assertEqual(data['ttft'], .213)
        self.assertEqual(data['failures'], 1)
        self.assertFalse(data['active'])

    def test_tools(self):
        self.event('task_started')
        for i in range(2):
            self.write('response_item', type='function_call', call_id=str(i), arguments='sensitive')
            self.write('response_item', type='function_call_output', call_id=str(i), output='Exit code: 1\n')
        self.assertEqual(self.poll()['repeated_errors'], 1)
        for code in [1, 1, 0, 1]:
            self.event('item_completed', item=dict(type='CommandExecution', command='sensitive', exit_code=code))
        self.event('item_completed', item=dict(type='McpToolCall', status='completed', result={'isError': True}))
        self.event('item_completed', item=dict(type='WebSearch'))
        self.event('item_completed', item=dict(type='Reasoning'))
        self.write('response_item', type='function_call_output', output='Exit code: 1\n')
        data = self.poll()
        self.assertEqual(data['tools'], 6)
        self.assertEqual(data['tools_checked'], 5)
        self.assertEqual(data['tool_errors'], 4)
        self.assertEqual(data['repeated_errors'], 1)
        self.assertNotIn("sensitive", repr(vars(self.mon)))

    def test_fork_ignored_resumed_old_main_selected(self):
        self.write('session_meta', source='cli')
        self.write('turn_context', model='main')
        child = self.root / 'fork.jsonl'
        self.write('session_meta', path=child, source={'subagent':{}})
        self.write('session_meta', path=child, source='cli')
        self.write('turn_context', path=child, model='child')
        os.utime(child, (self.at+5, self.at+5))
        self.assertEqual(self.poll()['model'], 'main')
        old = self.root / '2025' / '02' / '11' / 'old.jsonl'
        old.parent.mkdir(parents=True)
        self.write('turn_context', path=old, model='resumed')
        os.utime(old, (self.at+3, self.at+3))
        self.assertEqual(self.poll()['model'], 'resumed')
        old.unlink()
        self.assertEqual(self.poll()['model'], 'main')

    def test_partial_write_and_rotation(self):
        self.write('turn_context', model='a')
        with self.main.open('ab') as f:
            f.write(b'{"type":"event_msg","payload":{"type":"task_')
        self.assertEqual(self.mon.poll()['turns'], 0)
        with self.main.open('ab') as f:
            f.write(b'complete"}}\n')
        self.assertEqual(self.poll()['turns'], 1)
        self.main.write_bytes(b'')
        self.write('turn_context', model='b')
        self.assertEqual(self.poll()['turns'], 0)
        self.assertEqual(self.poll()['model'], 'b')

    def test_big_file(self):
        self.write('session_meta', source='cli')
        self.write('response_item', content='x' * (telemetry._TAIL + 5))
        self.event('task_started')
        self.write('turn_context', model='newest')
        self.event('task_complete', started_at=self.at - 17)
        self.assertEqual(self.poll()['model'], 'newest')
        self.assertIn("片段", self.poll()['scope'])
        self.assertAlmostEqual(self.poll()['duration'], 17)

    def test_config(self):
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(self.root)}):
            self.assertEqual(telemetry.defaults(), {'model': '', 'effort': ''})
            cfg = self.root / "config.toml"
            cfg.write_text('model="mock"\nprofile="x"\n[profiles.x]\nmodel_reasoning_effort="medium"')
            self.assertEqual(telemetry.defaults(), {'model':'mock', 'effort':'medium'})
            cfg.write_text('invalid data')
            self.assertEqual(telemetry.defaults(), {'model': '', 'effort': ''})


if __name__ == "__main__":
    unittest.main()
