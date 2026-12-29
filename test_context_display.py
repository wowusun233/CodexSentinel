"""Session UI contract, no desktop interaction required."""
import unittest
from session_view import context_stats, session_title
from design import AMBER,RED,MINT

class ContextDisplay(unittest.TestCase):
    def test_context_is_not_lifetime_token_volume(self):
        x=context_stats(dict(input_tokens=360888888,context_limit=258400))
        self.assertIsNone(x['fraction'])
        self.assertNotIn('%',x['caption'])
        self.assertNotIn('360',x['caption'])
        y=context_stats(dict(input_tokens=360888888,context_used=64600,context_limit=258400))
        self.assertEqual(y['fraction'],.25)
        self.assertEqual(y['remaining'],193800)
        self.assertIn('25%',y['caption'])
        self.assertEqual(y['tone'],MINT)

    def test_unreported_limit_cannot_render_a_percentage(self):
        for value in [0,None,-1]:
            y=context_stats(dict(context_used=123,context_limit=value))
            self.assertIsNone(y['fraction'])
            self.assertIn('123',y['caption'])
            self.assertNotIn('%',y['caption'])
            self.assertIsNone(y['remaining'])

    def test_near_limit(self):
        self.assertEqual(context_stats(dict(context_used=82,context_limit=100))['tone'],AMBER)
        y=context_stats(dict(context_used=121,context_limit=100))
        self.assertEqual((y['remaining'],y['tone']),(0,RED))
        self.assertEqual(y['fraction'],1.21)

    def test_title_has_a_fallback(self):
        self.assertEqual(session_title(dict(label='开发任务',project='work')),'开发任务')
        self.assertIn('work',session_title(dict(project='work',session_id='012345678901')))
        self.assertIn('45678901',session_title(dict(id='012345678901')))
