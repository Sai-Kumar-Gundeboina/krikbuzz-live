import json
import unittest
from unittest.mock import AsyncMock

from backend.app.ai import Gemini, UNKNOWN, answer_question
from backend.app.cricket import deliver, new_innings


class GeminiTests(unittest.IsolatedAsyncioTestCase):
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
        _, ball, _ = deliver(new_innings(2), '6')
        ai = Gemini('test-key', 'test-model')
        ai.complete = AsyncMock(return_value='top')
        answer = await answer_question(ai, 'Who is the top scorer?', ball['scoreboard'], ball)
        self.assertIn('6 runs from 1 ball', answer)
        ai.complete.return_value = 'Rohit Sharma scored 400 runs'
        self.assertEqual(await answer_question(ai, 'Who is the top scorer?', ball['scoreboard'], ball), UNKNOWN)
        self.assertEqual(await answer_question(ai, 'What is the weather tomorrow?', ball['scoreboard'], ball), UNKNOWN)


if __name__ == '__main__':
    unittest.main()
