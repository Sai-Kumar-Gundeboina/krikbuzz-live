import random
from copy import deepcopy
from datetime import datetime, timezone


TEAMS = {
    'IND': {'name': 'India', 'players': ['Rohit Sharma', 'Shubman Gill', 'Virat Kohli', 'Suryakumar Yadav', 'Hardik Pandya', 'Rishabh Pant', 'Ravindra Jadeja', 'Axar Patel', 'Kuldeep Yadav', 'Jasprit Bumrah', 'Arshdeep Singh'], 'bowlers': ['Jasprit Bumrah', 'Arshdeep Singh', 'Hardik Pandya', 'Kuldeep Yadav', 'Ravindra Jadeja']},
    'AUS': {'name': 'Australia', 'players': ['Travis Head', 'Mitchell Marsh', 'Steven Smith', 'Glenn Maxwell', 'Marcus Stoinis', 'Josh Inglis', 'Tim David', 'Pat Cummins', 'Mitchell Starc', 'Adam Zampa', 'Josh Hazlewood'], 'bowlers': ['Mitchell Starc', 'Josh Hazlewood', 'Pat Cummins', 'Adam Zampa', 'Glenn Maxwell']},
}
BUCKETS = ('0-5', '6-10', '11+')


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def over_notation(legal_balls: int) -> str:
    return f'{legal_balls // 6}.{legal_balls % 6}'


def bucket_for(runs: int) -> str:
    return BUCKETS[0 if runs <= 5 else 1 if runs <= 10 else 2]


def prediction_points(predicted: str, actual: str) -> int:
    distance = abs(BUCKETS.index(predicted) - BUCKETS.index(actual))
    return 10 if distance == 0 else 3 if distance == 1 else 0


def new_innings(overs: int, innings: int = 1, match_number: int = 1,
                prior: dict | None = None, last_seq: int = 0) -> dict:
    batting, bowling = ('IND', 'AUS') if innings % 2 else ('AUS', 'IND')
    return {
        'innings': innings, 'innings_number': 1 if innings % 2 else 2,
        'match_number': match_number, 'batting': batting, 'bowling': bowling,
        'max_overs': overs, 'runs': 0, 'wickets': 0, 'legal_balls': 0,
        'extras': 0, 'striker': 0, 'non_striker': 1, 'next_batter': 2,
        'batters': [{'name': name, 'runs': 0, 'balls': 0, 'fours': 0, 'sixes': 0,
                     'dismissed': False} for name in TEAMS[batting]['players']],
        'bowlers': [{'name': name, 'legal_balls': 0, 'runs': 0, 'wickets': 0}
                    for name in TEAMS[bowling]['bowlers']],
        'over_runs': 0, 'over_deliveries': [], 'previous_over': [],
        'completed': False, 'prior': prior, 'last_seq': last_seq,
    }


def next_prediction(state: dict) -> dict:
    over = state['legal_balls'] // 6 + 1
    if state['completed'] or (state['over_deliveries'] and over >= state['max_overs']):
        return {'innings': state['innings'] + 1, 'over': 1}
    if state['over_deliveries']:
        over += 1
    return {'innings': state['innings'], 'over': over}


def scoreboard(state: dict) -> dict:
    balls = state['legal_balls']
    target = state['prior']['runs'] + 1 if state['prior'] else None
    active = [state['striker'], state['non_striker']]
    batters = [dict(b, active=i in active and not b['dismissed'] and not state['completed'],
                    striker=i == state['striker'] and not state['completed'],
                    strike_rate=round(b['runs'] * 100 / b['balls'], 1) if b['balls'] else 0)
               for i, b in enumerate(state['batters']) if b['balls'] or b['runs'] or i in active or b['dismissed']]
    bowler_index = min(balls // 6, state['max_overs'] - 1) % len(state['bowlers'])
    bowlers = [dict(b, overs=over_notation(b['legal_balls']),
                    economy=round(b['runs'] * 6 / b['legal_balls'], 2) if b['legal_balls'] else 0,
                    active=i == bowler_index and not state['completed'])
               for i, b in enumerate(state['bowlers']) if b['legal_balls'] or b['runs'] or i == bowler_index]
    result = None
    if state['completed'] and target is not None:
        if state['runs'] >= target:
            result = f"{TEAMS[state['batting']]['name']} won by {10 - state['wickets']} wickets"
        elif state['runs'] == target - 1:
            result = 'Match tied'
        else:
            result = f"{TEAMS[state['bowling']]['name']} won by {target - 1 - state['runs']} runs"
    return {
        'innings': state['innings'], 'innings_number': state['innings_number'],
        'match_number': state['match_number'], 'batting': state['batting'], 'bowling': state['bowling'],
        'runs': state['runs'], 'wickets': state['wickets'], 'legal_balls': balls,
        'overs': over_notation(balls), 'max_overs': state['max_overs'],
        'run_rate': round(state['runs'] * 6 / balls, 2) if balls else 0,
        'extras': state['extras'], 'batters': batters, 'bowlers': bowlers,
        'this_over': state['over_deliveries'] or state['previous_over'],
        'target': target, 'prior': state['prior'], 'completed': state['completed'],
        'balls_remaining': max(0, state['max_overs'] * 6 - balls),
        'runs_needed': max(0, target - state['runs']) if target is not None else None,
        'result': result,
    }


def _fallback_commentary(ball: dict) -> str:
    batter = ball['batter']
    bowler = ball['bowler']
    if ball['wicket']:
        return f'WICKET! {bowler} gets {batter}.'
    if ball['extra_type'] == 'wide':
        return f'{bowler} bowls a wide. One extra run.'
    if ball['extra_type'] == 'no_ball':
        return f'No-ball from {bowler}. One extra run.'
    if ball['batter_runs'] == 4:
        return f'FOUR! {batter} adds a boundary.'
    if ball['batter_runs'] == 6:
        return f'SIX! {batter} adds a maximum.'
    if not ball['runs']:
        return f'Dot ball. {batter} gets no runs off {bowler}.'
    runs = ball['runs']
    return f'{batter} takes {runs} {"run" if runs == 1 else "runs"}.'


def deliver(previous: dict, outcome: str | None = None, rng=random) -> tuple[dict, dict, dict | None]:
    state = deepcopy(previous)
    if state['completed']:
        prior = None
        match_number = state['match_number']
        if state['innings_number'] == 1:
            prior = scoreboard(state)
        else:
            match_number += 1
        state = new_innings(state['max_overs'], state['innings'] + 1, match_number, prior, state['last_seq'])
    over_index = state['legal_balls'] // 6
    bowler = state['bowlers'][over_index % len(state['bowlers'])]
    batter = state['batters'][state['striker']]
    if outcome is None:
        outcome = rng.choices(['0', '1', '2', '3', '4', '6', 'W', 'WD', 'NB'],
                              weights=[26, 30, 10, 2, 15, 8, 6, 2, 1], k=1)[0]
    if outcome not in {'0', '1', '2', '3', '4', '6', 'W', 'WD', 'NB'}:
        raise ValueError('Invalid delivery outcome')
    legal = outcome not in ('WD', 'NB')
    wicket = outcome == 'W'
    extra_type = 'wide' if outcome == 'WD' else 'no_ball' if outcome == 'NB' else None
    batter_runs = int(outcome) if outcome.isdigit() else 0
    extras = int(not legal)
    runs = batter_runs + extras
    ball = {
        'type': 'ball', 'match_id': 'demo', 'match_number': state['match_number'],
        'innings': state['innings'], 'over': over_index + 1,
        'ball': state['legal_balls'] % 6 + 1, 'delivery': len(state['over_deliveries']) + 1,
        'legal': legal, 'is_legal': legal, 'wicket': wicket, 'runs': runs,
        'batter_runs': batter_runs, 'extras': extras, 'extra_type': extra_type,
        'batter': batter['name'], 'bowler': bowler['name'], 'outcome': outcome,
        'created_at': utc_now(),
    }
    state['runs'] += runs
    state['extras'] += extras
    state['over_runs'] += runs
    state['over_deliveries'].append(outcome)
    bowler['runs'] += runs
    batter['runs'] += batter_runs
    batter['fours'] += int(batter_runs == 4)
    batter['sixes'] += int(batter_runs == 6)
    if legal:
        state['legal_balls'] += 1
        batter['balls'] += 1
        bowler['legal_balls'] += 1
    if wicket:
        state['wickets'] += 1
        batter['dismissed'] = True
        bowler['wickets'] += 1
        if state['next_batter'] < len(state['batters']):
            state['striker'] = state['next_batter']
            state['next_batter'] += 1
    elif batter_runs % 2:
        state['striker'], state['non_striker'] = state['non_striker'], state['striker']
    target = state['prior']['runs'] + 1 if state['prior'] else None
    state['completed'] = (state['wickets'] == 10 or state['legal_balls'] >= state['max_overs'] * 6
                          or (target is not None and state['runs'] >= target))
    over_finished = legal and state['legal_balls'] % 6 == 0
    settlement = None
    if over_finished or state['completed']:
        settlement = {'innings': state['innings'], 'over': over_index + 1, 'runs': state['over_runs']}
        state['previous_over'] = state['over_deliveries']
        state['over_deliveries'] = []
        state['over_runs'] = 0
        if over_finished and not state['completed']:
            state['striker'], state['non_striker'] = state['non_striker'], state['striker']
    ball['scoreboard'] = scoreboard(state)
    ball['next_prediction'] = next_prediction(state)
    ball['commentary'] = _fallback_commentary(ball)
    ball['commentary_source'] = 'live'
    ball['over_complete'] = bool(settlement)
    return state, ball, settlement

