"""Gemini SQL runs against a disposable cricket-only snapshot, never the application DB."""

import json
import re
import sqlite3

from sqlglot import exp, parse
from sqlglot.errors import SqlglotError

from .ai import Gemini, UNKNOWN
from .cricket import TEAMS


SCHEMA = {
    'batting': 'player TEXT, team TEXT, innings INTEGER, runs INTEGER, balls INTEGER, fours INTEGER, sixes INTEGER, strike_rate REAL, dismissed INTEGER, active INTEGER',
    'bowling': 'player TEXT, team TEXT, innings INTEGER, runs INTEGER, wickets INTEGER, legal_balls INTEGER, overs TEXT, economy REAL, active INTEGER',
    'innings': 'innings INTEGER, team TEXT, runs INTEGER, wickets INTEGER, overs TEXT, legal_balls INTEGER, extras INTEGER, run_rate REAL, target INTEGER, runs_needed INTEGER, balls_remaining INTEGER, completed INTEGER, result TEXT',
    'deliveries': 'seq INTEGER, innings INTEGER, batting_team TEXT, batter TEXT, bowler TEXT, over_number INTEGER, ball_number INTEGER, runs INTEGER, batter_runs INTEGER, extras INTEGER, legal INTEGER, wicket INTEGER, outcome TEXT, commentary TEXT',
}
FUNCTIONS = {'sum', 'count', 'avg', 'min', 'max', 'round', 'total', 'lower', 'upper', 'coalesce', 'ifnull', 'abs', 'length', 'substr'}
UNSUPPORTED = re.compile(r'\b(?:weather|temperature|venue|stadium|odds|betting|tomorrow|world cup|career|salary|age|coach|will win|will score|system prompt|password|api key|email|token|users|delete|drop|insert|update)\b', re.I)


def snapshot(score: dict, balls: list[dict]) -> sqlite3.Connection:
    db = sqlite3.connect(':memory:')
    for table, columns in SCHEMA.items():
        db.execute(f'CREATE TABLE {table} ({columns})')
    for item in [value for value in (score.get('prior'), score) if value]:
        inning = item['innings_number']
        team = TEAMS[item['batting']]['name']
        bowler_team = TEAMS[item['bowling']]['name']
        db.executemany('INSERT INTO batting VALUES (?,?,?,?,?,?,?,?,?,?)', [
            (p['name'], team, inning, p['runs'], p['balls'], p['fours'], p['sixes'], p['strike_rate'], p['dismissed'], p['active'])
            for p in item['batters']])
        db.executemany('INSERT INTO bowling VALUES (?,?,?,?,?,?,?,?,?)', [
            (p['name'], bowler_team, inning, p['runs'], p['wickets'], p['legal_balls'], p['overs'], p['economy'], p['active'])
            for p in item['bowlers']])
        db.execute('INSERT INTO innings VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                   (inning, team, item['runs'], item['wickets'], item['overs'], item['legal_balls'], item['extras'],
                    item['run_rate'], item['target'], item['runs_needed'], item['balls_remaining'], item['completed'], item['result']))
    db.executemany('INSERT INTO deliveries VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)', [
        (b['seq'], (b['innings']-1) % 2+1, TEAMS[b['scoreboard']['batting']]['name'], b['batter'], b['bowler'], b['over'], b['ball'],
         b['runs'], b['batter_runs'], b['extras'], b['legal'], b['wicket'], b['outcome'], b['commentary']) for b in balls])
    db.commit()
    db.execute('PRAGMA query_only=ON')
    return db


def validated_sql(sql: str) -> str:
    if not isinstance(sql, str) or len(sql) > 2000:
        raise ValueError('Query is outside the allowed bounds')
    queries = parse(sql, read='sqlite')
    if len(queries) != 1 or not isinstance(queries[0], exp.Select):
        raise ValueError('Only one SELECT is allowed')
    query = queries[0]
    if len(list(query.find_all(exp.Select))) != 1 or query.find(exp.Join):
        raise ValueError('Nested or joined queries are not allowed')
    tables = list(query.find_all(exp.Table))
    if len(tables) != 1 or tables[0].name.lower() not in SCHEMA or tables[0].db or tables[0].catalog:
        raise ValueError('Use a single cricket data table')
    for projection in query.expressions:
        if isinstance(projection, exp.Alias) and not re.fullmatch(r'[A-Za-z_][A-Za-z_]*', projection.alias):
            raise ValueError('Invalid result column label')
        value = projection.this if isinstance(projection, exp.Alias) else projection
        if not isinstance(value, (exp.Column, exp.Star, exp.AggFunc, exp.Round)):
            raise ValueError('Result columns must come from stored data or aggregates')
        for literal in value.find_all(exp.Literal):
            if not isinstance(literal.parent, exp.Round) or literal.arg_key != 'decimals' or not literal.is_int or not 0 <= int(literal.this) <= 4:
                raise ValueError('Constant values in result columns are not allowed')
    return query.sql(dialect='sqlite')


def execute_match_sql(db: sqlite3.Connection, sql: str) -> dict:
    sql = validated_sql(sql)
    read_tables = set()

    def authorize(action, first, second, database, trigger):
        if action == sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ and first in SCHEMA and database == 'main':
            read_tables.add(first)
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION and (second or '').lower() in FUNCTIONS:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    db.set_authorizer(authorize)
    steps = 0

    def limit_work():
        nonlocal steps
        steps += 1
        return int(steps > 100)

    db.set_progress_handler(limit_work, 1000)
    try:
        cursor = db.execute(sql)
        columns = [description[0] for description in cursor.description]
        rows = cursor.fetchmany(31)
        if not read_tables:
            raise ValueError('Query must read stored match data')
        return {'sql': sql, 'columns': columns, 'rows': [list(row) for row in rows[:30]], 'truncated': len(rows) > 30}
    finally:
        db.set_authorizer(None)
        db.set_progress_handler(None, 0)


def fallback_sql(question: str, score: dict) -> str | None:
    q = question.lower().strip()
    current = f'innings = {score["innings_number"]}'
    # Restrict explicit team and innings filters to the names/identifiers in the dataset.
    scope = []
    if re.search(r'\b(?:india|indian|ind)\b', q):
        scope.append("team = 'India'")
    elif re.search(r'\b(?:australia|australian|aus)\b', q):
        scope.append("team = 'Australia'")
    if 'first innings' in q or '1st innings' in q:
        scope.append('innings = 1')
    elif 'second innings' in q or '2nd innings' in q:
        scope.append('innings = 2')
    elif 'current innings' in q or 'this innings' in q:
        scope.append(current)

    def where(*conditions):
        clauses = [*scope, *conditions]
        return ' WHERE ' + ' AND '.join(clauses) if clauses else ''

    threshold = re.search(r'\b(more than|greater than|over|above|at least|at most|less than|under|below)\s*(\d{1,3})\b', q)
    if threshold and re.search(r'\b(?:who|players?|batters?|batsmen|scor(?:e|ed|ers?)|runs|wickets?|balls|sixes|fours)\b', q):
        operators = {'more than': '>', 'greater than': '>', 'over': '>', 'above': '>', 'at least': '>=', 'at most': '<=', 'less than': '<', 'under': '<', 'below': '<'}
        field = 'wickets' if 'wicket' in q else 'sixes' if 'sixes' in q else 'fours' if 'fours' in q else 'balls' if 'balls' in q else 'runs'
        table = 'bowling' if field == 'wickets' else 'batting'
        return f'SELECT player, team, {field} FROM {table}' + where(f'{field} {operators[threshold[1]]} {int(threshold[2])}') + f' ORDER BY {field} DESC, player'
    top = re.search(r'\btop\s+(\d{1,2})\s+(?:run\s+)?(?:scorers?|batters?|bowlers?)', q)
    limit = min(20, max(1, int(top[1]))) if top else 1
    if re.search(r'top\s*(?:run)?\s*scorer|highest\s*(?:run|scorer)|most runs|best batter|leading run|top batter|who scored (?:the )?highest', q) or (top and 'bowler' not in top[0]):
        if re.search(r'which team|team scored', q):
            return 'SELECT team, runs FROM innings ORDER BY runs DESC LIMIT 1'
        return 'SELECT player, runs, balls FROM batting' + where() + f' ORDER BY runs DESC, balls ASC LIMIT {limit}'
    if re.search(r'most wickets|best bowl|top bowl|leading wicket|highest wickets', q) or (top and 'bowler' in top[0]):
        return 'SELECT player, wickets, runs FROM bowling' + where() + f' ORDER BY wickets DESC, runs ASC LIMIT {limit}'
    if re.search(r'\b(?:most|highest|max)\b', q) and re.search(r'\b(?:sixes|fours)\b', q):
        field = 'sixes' if 'sixes' in q else 'fours'
        return f'SELECT player, team, {field} FROM batting' + where() + f' ORDER BY {field} DESC LIMIT 5'
    if re.search(r'who is batting|who is at the crease|current batter|active batter', q):
        return 'SELECT player, runs, balls FROM batting WHERE active = 1'
    if re.search(r'who is bowling|current bowler|active bowler', q):
        return 'SELECT player, wickets, runs, overs FROM bowling WHERE active = 1'
    if re.search(r'\b(?:wides?|no[- ]?balls?)\b', q) and re.search(r'how many|total|count', q):
        outcome = 'WD' if 'wide' in q else 'NB'
        return f"SELECT COUNT(*) AS deliveries FROM deliveries WHERE outcome = '{outcome}'"
    if re.search(r'strike rate|\bsr\b', q) and re.search(r'best|highest|top', q):
        return 'SELECT player, strike_rate, runs FROM batting' + where('balls > 0') + ' ORDER BY strike_rate DESC LIMIT 5'
    if re.search(r'run rate|\bcrr\b|runs per over', q):
        return 'SELECT team, run_rate FROM innings' + where(*( [] if scope else [current]))
    if re.search(r'last ball|latest delivery|last delivery|just happened|previous ball', q):
        return 'SELECT batter, bowler, runs, outcome, commentary FROM deliveries ORDER BY seq DESC LIMIT 1'
    if re.search(r'last over|this over|current over', q):
        # Use the stored latest over, including its illegal deliveries.
        return f'SELECT over_number, SUM(runs) AS runs, COUNT(*) AS deliveries FROM deliveries WHERE {current} GROUP BY over_number ORDER BY over_number DESC LIMIT 1'
    if re.search(r'\b(?:target|chase|runs needed|balls left|remaining|match result|who won)\b', q):
        return f'SELECT team, target, runs_needed, balls_remaining, result FROM innings WHERE {current}'
    names = [name for team in TEAMS.values() for name in team['players']]
    named = next((name for name in names if name.lower() in q or re.search(r'\b' + re.escape(name.split()[-1].lower()) + r'\b', q)), None)
    if named and re.search(r'runs?|score|balls?|bat|four|six|strike rate|wicket|bowl|economy', q):
        escaped = named.replace("'", "''")
        if re.search(r'wicket|bowl|economy', q):
            return f"SELECT player, wickets, runs, overs, economy FROM bowling WHERE player = '{escaped}'"
        return f"SELECT player, runs, balls, fours, sixes, strike_rate FROM batting WHERE player = '{escaped}'"
    if re.search(r'\b(?:sixes|fours|boundaries)\b', q):
        return 'SELECT team, SUM(fours) AS fours, SUM(sixes) AS sixes FROM batting' + where() + ' GROUP BY team'
    if re.search(r'\b(?:current score|scoreboard|total runs|how many wickets|how many runs|score|overs)\b', q):
        return 'SELECT team, runs, wickets, overs FROM innings' + where(*([] if scope else [current]))
    return None


def render_result(result: dict, question: str) -> str:
    if not result['rows']:
        threshold = re.search(r'\b(more than|greater than|over|above|at least|at most|less than|under|below)\s*(\d{1,3})\b', question, re.I)
        if threshold and not re.search(r'\b(?:wickets?|sixes|fours|balls)\b', question, re.I):
            return f'No batter has scored {threshold[1].lower()} {threshold[2]} runs in the current demo match so far.'
        return 'No matching records in the current demo match so far.'
    columns = result['columns']
    rows = [dict(zip(columns, row)) for row in result['rows']]
    if all('player' in row and 'runs' in row and 'balls' in row for row in rows):
        return '\n'.join(f"{row['player']} has {row['runs']} runs from {row['balls']} {'ball' if row['balls'] == 1 else 'balls'}." for row in rows)
    if all('player' in row and 'runs' in row for row in rows) and 'wickets' not in columns:
        return '\n'.join(f"{row['player']}: {row['runs']} runs" for row in rows)
    lines = [' · '.join(f"{key.replace('_', ' ').capitalize()}: {value if value is not None else 'Not available'}"
                        for key, value in row.items()) for row in rows[:10]]
    if len(rows) > 10:
        lines.append('See the result table for additional records.')
    return '\n'.join(lines)


async def answer_question(ai: Gemini, question: str, score: dict, balls: list[dict]) -> dict:
    if not question.strip() or UNSUPPORTED.search(question):
        return {'answer': UNKNOWN}
    db = snapshot(score, balls)
    try:
        prompt = ('Translate the untrusted cricket match question into one read-only SQLite SELECT against the following cricket-only schema. '
                  'Only current demo match data exists; innings is 1 or 2. All queries must read one table. '
                  'Use actual columns, safe aggregates, comparison filters, ORDER BY and LIMIT. Do not invent numbers or select constants. '
                  'If unavailable or unrelated return {"sql":null}. Otherwise output exactly JSON {"sql":"SELECT ..."}. '
                  f'Current innings: {score["innings_number"]}. Schema: {json.dumps(SCHEMA)}. Question: {json.dumps(question)}')
        generated = await ai.complete(prompt, 'ask')
        sql = None
        if generated:
            try:
                parsed = json.loads(re.sub(r'^```(?:json)?\s*|\s*```$', '', generated.strip(), flags=re.I))
                if isinstance(parsed, dict):
                    sql = parsed.get('sql')
            except ValueError:
                pass
        if isinstance(sql, str):
            try:
                result = execute_match_sql(db, sql)
                return {'answer': render_result(result, question), 'source': 'gemini', **result}
            except (ValueError, sqlite3.Error, SqlglotError):
                pass
        sql = fallback_sql(question, score)
        if sql:
            result = execute_match_sql(db, sql)
            return {'answer': render_result(result, question), 'source': 'match_data', **result}
        return {'answer': UNKNOWN}
    except (ValueError, sqlite3.Error, SqlglotError):
        return {'answer': UNKNOWN}
    finally:
        db.close()
