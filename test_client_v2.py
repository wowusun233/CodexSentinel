"""Regression checks for native CLI diagnostic extraction and fixture cleanup."""
import json
from pathlib import Path
import unittest
import client


def events(*items):
    def wrap(i, item):
        if 'item' in item or item.get('type', '').startswith('turn.'):
            return item
        return {'type':'item.completed','item':dict(item,id=item.get('id',str(i)))}
    return b'\n'.join(json.dumps(wrap(i,item)).encode() for i,item in enumerate(items))


def extract(*items):
    diag={}
    answer=client.parse_cli(events(*items,dict(type='agent_message',text='done'),
         dict(type='turn.completed',usage=dict(input_tokens=34,output_tokens=20,
             reasoning_output_tokens=7))),b'',0,True,None,diag=diag)
    assert answer=='done'
    return diag


class Diagnostics(unittest.TestCase):
    def test_no_call_is_not_a_proven_sandbox_block(self):
        d=extract(dict(type='error',severity='warning',message='model metadata missing'))
        self.assertEqual((d['tool_calls'],d['tool_failed'],d['tool_blocked']),(0,0,False))
        self.assertEqual((d['input_tokens'],d['output_tokens'],d['reasoning_tokens']),(34,20,7))
        self.assertIn('未',d['reason'])

    def test_failure_is_not_hidden_by_final_message(self):
        d=extract(dict(type='command_execution',exit_code=1,status='failed',command='secret-command',
            aggregated_output='secret-file-data PermissionDenied UnauthorizedAccessException'))
        self.assertEqual((d['tool_calls'],d['tool_failed'],d['tool_success']),(1,1,0))
        self.assertTrue(d['tool_blocked'])
        self.assertNotIn('secret',str(d))

    def test_path_missing_environment(self):
        d=extract(dict(type='command_execution',exit_code=1,status='failed',
                       aggregated_output='PathNotFound,Microsoft.PowerShell.Commands.GetContentCommand'))
        self.assertTrue(d['tool_blocked'])
        self.assertIn('路径',d['reason'])

    def test_start_end_only_one_invocation_and_recovery(self):
        call=dict(id='cmd',type='command_execution')
        d=extract(dict(type='item.started', item=call),
            dict(call,status='failed',exit_code=1,aggregated_output='access denied'),
            dict(type='command_execution',exit_code=0,status='completed'))
        self.assertEqual((d['tool_calls'],d['tool_failed'],d['tool_success']),(2,1,1))
        self.assertFalse(d['tool_blocked'])

    def test_unconfirmed_tool_call(self):
        d=extract(dict(type='tool_call',tool='exec_command'))
        self.assertEqual((d['tool_calls'],d['tool_success'],d['tool_failed']),(1,0,0))
        self.assertTrue(d['reason'])

    def test_empty_usage_unknown_not_zero(self):
        d={}
        client.parse_cli(events(dict(type='agent_message',text='done'),dict(type='turn.completed')),
                         b'',0,True,None,diag=d)
        self.assertIsNone(d['input_tokens'])
        self.assertIsNone(d['output_tokens'])
        self.assertIsNone(d['reasoning_tokens'])

    def test_fixture_paths_and_cleanup(self):
        with client.fixture_directory() as path:
            p=Path(path)
            self.assertTrue(p.is_dir())
            (p/'ticket.txt').write_text('fixture',encoding='utf8')
            self.assertEqual((p/'ticket.txt').read_text(encoding='utf8'),'fixture')
        self.assertFalse(p.exists())

    def test_verified_read_requires_both_distinct_secrets_in_successful_tool_output(self):
        files={'ticket-1.txt':'proof=1234ff\n','ticket-2.txt':'proof=abcd12\n'}
        first=dict(type='command_execution',exit_code=0,status='completed',
                   command='proof=abcd12',aggregated_output='proof=1234ff\r\n')
        second=dict(first,aggregated_output='proof=abcd12\r\n')
        for commands,want in [([first],False),([first,first],False),
                ([first,dict(second,exit_code=1,status='failed')],False),([first,second],True)]:
            d={}
            client.parse_cli(events(*commands,dict(type='agent_message',text='proof=1234ff proof=abcd12'),
                              dict(type='turn.completed')),b'',0,True,None,diag=d,files=files)
            self.assertEqual(d['read_verified'],want)
            self.assertNotIn('proof=',str(d))
