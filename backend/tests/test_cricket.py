import tempfile
import unittest
from pathlib import Path

from backend.app.auth import hash_password, issue_token, verify_password, verify_token
from backend.app.cricket import deliver, new_innings, next_prediction, prediction_points, scoreboard
from backend.app.database import Database


class CricketTests(unittest.TestCase):
    def test_daily_ai_budget_persists_and_reserves_interactive_calls(self):
        with tempfile.TemporaryDirectory() as directory:
            filename = str(Path(directory) / 'quota.sqlite3')
            db = Database(filename, 5, ai_daily_budget=4)
            for _ in range(3):
                self.assertTrue(db.reserve_ai_request('commentary'))
            self.assertFalse(db.reserve_ai_request('summary'))
            self.assertTrue(db.reserve_ai_request('ask'))
            self.assertFalse(db.reserve_ai_request('moderation'))
            db.update_ai_controls(False, 8)
            db.close()
            db = Database(filename, 5)
            self.assertEqual(db.ai_controls()['requests_today'], 4)
            self.assertEqual(db.ai_controls()['daily_budget'], 8)
            self.assertFalse(db.reserve_ai_request('commentary'))
            self.assertTrue(db.reserve_ai_request('moderation'))
            db.close()

    def test_extras_and_legal_over(self):
        state = new_innings(2)
        for outcome in ('WD', 'NB', '1', '2', '4', '0', 'W', '0'):
            state, ball, settlement = deliver(state, outcome)
        self.assertEqual(state['legal_balls'], 6)
        self.assertEqual(state['runs'], 9)
        self.assertEqual(state['wickets'], 1)
        self.assertEqual(scoreboard(state)['overs'], '1.0')
        self.assertEqual(scoreboard(state)['run_rate'], 9)
        self.assertEqual(settlement['runs'], 9)
        self.assertEqual(next_prediction(state), {'innings': 1, 'over': 2})

    def test_wide_locks_before_legal_ball(self):
        state, _, _ = deliver(new_innings(2), 'WD')
        self.assertEqual(scoreboard(state)['overs'], '0.0')
        self.assertEqual(next_prediction(state), {'innings': 1, 'over': 2})

    def test_over_and_match_loop(self):
        state = new_innings(1)
        for _ in range(6):
            state, _, _ = deliver(state, '0')
        self.assertTrue(state['completed'])
        state, ball, _ = deliver(state, '1')
        self.assertEqual(ball['innings'], 2)
        self.assertEqual(ball['scoreboard']['target'], 1)
        self.assertTrue(state['completed'])
        state, ball, _ = deliver(state, '4')
        self.assertEqual(ball['innings'], 3)
        self.assertEqual(ball['match_number'], 2)

    def test_bucket_points(self):
        self.assertEqual(prediction_points('0-5', '0-5'), 10)
        self.assertEqual(prediction_points('6-10', '0-5'), 3)
        self.assertEqual(prediction_points('11+', '0-5'), 0)

    def test_database_persistence_and_prediction_scoring(self):
        with tempfile.TemporaryDirectory() as directory:
            filename = str(Path(directory) / 'test.sqlite3')
            db = Database(filename, 1)
            user = db.create_user('fan@example.com', 'Fan', 'hash')
            db.create_prediction('demo', user['id'], 1, 1, '6-10')
            for outcome in ('WD', '1', '2', '4', '0', '0', '0'):
                ball, _ = db.tick(outcome=outcome)
            self.assertEqual(db.leaderboard('demo')[0]['points'], 10)
            self.assertEqual(db.predictions('demo', user['id'])[0]['status'], 'scored')
            last = ball['seq']
            db.close()
            db = Database(filename, 1)
            self.assertEqual(db.match()['last_seq'], last)
            self.assertEqual([ball['seq'] for ball in db.balls('demo', last - 2)], [last - 1, last])
            self.assertGreater(db.tick(outcome='0')[0]['seq'], last)
            db.close()

    def test_authentication_crypto(self):
        encoded = hash_password('password123')
        self.assertTrue(verify_password('password123', encoded))
        self.assertFalse(verify_password('wrongpass', encoded))
        secret = 'a-random-test-secret'
        token = issue_token(42, secret)
        self.assertEqual(verify_token(token, secret), 42)
        self.assertIsNone(verify_token(token, secret + 'x'))


if __name__ == '__main__':
    unittest.main()
