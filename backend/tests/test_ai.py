import json
import time
import unittest
from unittest.mock import AsyncMock

from backend.app.ai import Gemini, UNKNOWN
from backend.app.cricket import deliver, new_innings
from backend.app.database import Database
from backend.app.match_query import answer_question, execute_match_sql, snapshot
from backend.app.main import MatchService
from backend.app.realtime import Hub


class GeminiTests(unittest.IsolatedAsyncioTestCase):
    async def test_background_ai_sleeps_without_active_viewers(self):
        db = Database(':memory:', 5, 20)
        hub = Hub()
        service = MatchService(db, hub, Gemini('test-key', 'test-model'))
        self.assertEqual(service.ai_status()['status'], 'idle')
        service.tick('1')
        self.assertTrue(service.commentary_queue.empty())
        viewer = hub.subscribe('demo')
        self.assertEqual(service.ai_status()['status'], 'active')
        service.tick('4')
        self.assertEqual(service.commentary_queue.qsize(), 1)
        viewer.last_active = time.monotonic() - 61
        service.tick('0')
        self.assertEqual(service.ai_status()['status'], 'idle')
        self.assertTrue(service.commentary_queue.empty())
        viewer.last_active = time.monotonic()
        db.update_ai_controls(False, 20)
        service.tick('6')
        self.assertEqual(service.ai_status()['status'], 'paused')
        self.assertTrue(service.commentary_queue.empty())
        db.close()

    async def test_commentary_batch_validates_each_delivery(self):
        state, first, _ = deliver(new_innings(2), '4')
        _, second, _ = deliver(state, 'W')
        first['seq'], second['seq'] = 12, 13
        ai = Gemini('test-key', 'test-model')
        ai.complete = AsyncMock(return_value=json.dumps([
            {'seq': 12, 'text': f"{first['batter']} hits a four!"},
            {'seq': 13, 'text': f"{second['bowler']} takes 25 wickets!"},
            {'seq': 999, 'text': 'Invented delivery'},
        ]))
        self.assertEqual(await ai.comment_batch([first, second]), {12: f"{first['batter']} hits a four!"})

    async def test_ask_renders_only_verified_answer(self):
        db = Database(':memory:', 5)
        for outcome in ('6','6','6','6'):
            db.tick(outcome=outcome)
        score = db.match()['scoreboard']
        balls = db.current_match_balls('demo', score['innings'])
        ai = Gemini('test-key', 'test-model')
        ai.complete = AsyncMock(return_value=json.dumps({'sql':'SELECT player,runs FROM batting WHERE runs > 20 ORDER BY runs DESC'}))
        answer = await answer_question(ai, 'Who scored more than 20?', score, balls)
        self.assertEqual(answer['source'], 'gemini')
        self.assertEqual(answer['rows'], [['Rohit Sharma', 24]])
        ai.complete.return_value = None
        answer = await answer_question(ai, 'Who scored more than 20?', score, balls)
        self.assertEqual(answer['source'], 'match_data')
        self.assertIn('24 runs', answer['answer'])
        self.assertEqual((await answer_question(ai, 'What is the weather tomorrow?', score, balls))['answer'], UNKNOWN)
        with snapshot(score, balls) as query_db:
            for sql in ('SELECT password_hash FROM users', 'DROP TABLE batting', 'SELECT 400 AS runs FROM batting', 'SELECT player FROM batting; DELETE FROM batting', 'SELECT load_extension(player) FROM batting'):
                with self.assertRaises((ValueError, __import__('sqlite3').Error)):
                    execute_match_sql(query_db, sql)
        db.close()


if __name__ == '__main__':
    unittest.main()
