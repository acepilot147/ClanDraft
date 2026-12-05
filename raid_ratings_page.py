"""Feed the STATS ELO tab of index.html (and the Avian bot) from raids.sqlite.

  python -I raid_ratings_page.py

Reads the latest non-retired scoring run per label and writes:
  index.html        the two marked blocks the STATS ELO tab reads: STATS_ELO (one row per run and player: OVR, games,
                    standard error, clan, per-map OVR and games, first / last game, the event counter, win-loss, led
                    events) and STATS_META (per run: scale and shrinkage constants, dates, totals, the single-game
                    percentile breakpoints). generate.js rewrites PLAYERS / ROWS and leaves these blocks alone.
  stats_detail.js   loaded by the tab on the first profile click: GAMES (per player: every scored game [game id, z, kills,
                    dmg, role, lobby z, discarded flag]), GAMEMETA (per game: date, map, type, opponent, result, scores,
                    banner, match time, source url, status, ref, leader) and BOARDS (every printed row with its z / flag).
  predict_data.json the compact bundle the Avian bot's !predict / !ovr read (players, handle map, baselines, outcome fits).
  ratings.html      a redirect to index.html#stats (the old page's address).

Tier letters use the OVR thresholds from generate.js. The Clan column is a label only (CombinedLists.csv clan for matched
names, VAK for regular Docks defenders); no hand rating enters any number. There is no board scanner on the site any more:
the Avian bot's !predict is the only reader, with its own key.
"""
import os, sys, csv, json, re, collections, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # survives python -I
import raid_db

ROOT = raid_db.ROOT
OUT = os.path.join(ROOT, 'ratings.html')


def tier(ovr):
    return 'X' if ovr >= 97 else 'S+' if ovr >= 93 else 'S' if ovr >= 89 else 'A' if ovr >= 80 else 'B' if ovr >= 70 else 'C' if ovr >= 65 else 'D'


def latest_runs(con):
    runs = {}
    for r in con.execute("SELECT * FROM runs WHERE kind='score' ORDER BY run_id").fetchall():
        s = json.loads(r['summary_json'] or '{}')
        if 'retired' in s or not s:
            continue
        p = json.loads(r['params_json'])
        runs[p.get('label') or f"run{r['run_id']}"] = (r, p, s)
    return runs


def clan_labels(con):
    latest = {}
    for r in csv.DictReader(open(os.path.join(ROOT, 'CombinedLists.csv'), newline='', encoding='utf-8-sig')):
        y = int(r['Year'] or 0)
        if r['Clan'] and (r['LegacyName'] not in latest or y > latest[r['LegacyName']][0]):
            latest[r['LegacyName']] = (y, r['Clan'])
    docks = collections.defaultdict(lambda: [0, 0])
    for r in con.execute('''SELECT z.player_key, t.role FROM z_scores z JOIN player_games pg USING(pg_id) JOIN teams t ON t.team_id=pg.team_id
                            JOIN games g ON g.game_id=z.game_id WHERE z.flag IS NULL AND g.map='Docks' ''').fetchall():
        docks[r['player_key']][0 if r['role'] == 'defender' else 1] += 1
    sky = collections.defaultdict(lambda: [0, 0])
    for r in con.execute('''SELECT z.player_key, t.role FROM z_scores z JOIN player_games pg USING(pg_id) JOIN teams t ON t.team_id=pg.team_id
                            JOIN games g ON g.game_id=z.game_id WHERE z.flag IS NULL AND g.map='Skydock' ''').fetchall():
        sky[r['player_key']][0 if r['role'] == 'defender' else 1] += 1
    for r in []:
        docks[r['player_key']][0 if r['role'] == 'defender' else 1] += 1
    return latest, docks, sky


def build(con):
    runs = latest_runs(con)
    latest, docks, sky = clan_labels(con)
    rows = []; meta = {}
    for label, (run, params, summ) in runs.items():
        k = summ.get('shrink_k', 1.0)
        # per-side ratings: a raider and a defender on Docks / Skydock are drawn from different populations, so a player's
        # record in each role is shrunk toward that side's average appearance (not toward the global 0), and an unknown
        # player on a side counts as that side's average
        role_y = collections.defaultdict(list)                     # (player, map, role) -> lobby-adjusted game values
        for rr in con.execute('''SELECT z.player_key, g.map, t.role, z.z_comp, z.lobby_z FROM z_scores z JOIN player_games pg USING(pg_id)
                                 JOIN teams t ON t.team_id=pg.team_id JOIN games g ON g.game_id=z.game_id
                                 WHERE z.run_id=? AND z.flag IS NULL AND g.map IN ('Docks','Skydock') AND t.role IN ('attacker','defender')''', (run['run_id'],)).fetchall():
            role_y[(rr['player_key'], rr['map'], rr['role'])].append(rr['z_comp'] + (rr['lobby_z'] or 0.0))
        role_mean = {}
        for m_ in ('Docks', 'Skydock'):
            for role_ in ('defender', 'attacker'):
                allv = [v for (pk_, mm, ro), vs in role_y.items() if mm == m_ and ro == role_ for v in vs]
                role_mean[m_ + '/' + role_] = round(sum(allv) / len(allv), 4) if allv else 0.0
        sd_b_run = math.sqrt(summ.get('var_between', 0.44)); cap_run = params['ovr_clamp'][1]
        ovr_mean_run = params.get('ovr_mean', 80.0); ovr_sd_run = params.get('ovr_sd', 6.0)
        meta[label] = {'run_id': run['run_id'], 'created': run['created_at'][:10], 'git': run['git_rev'], 'games': summ.get('games_scored'),
                       'player_games': summ.get('player_games_scored'), 'players': summ.get('players_rated'), 'ge5': summ.get('players_ge5'),
                       'icc': summ.get('icc_1game'), 'ovr_mean': params.get('ovr_mean'), 'ovr_sd': params.get('ovr_sd'), 'ovr_cap': params['ovr_clamp'][1], 'outlier_gap': params.get('outlier_gap'), 'discarded': summ.get('discarded_outliers'),
                       'k': k, 'var_w': summ.get('var_within'), 'sd_b': round(math.sqrt(summ.get('var_between', 0.44)), 4),
                       'since': params.get('since') or '', 'until': params.get('until') or '', 'role_mean': role_mean}
        for r in con.execute('SELECT * FROM ratings WHERE run_id=? ORDER BY ovr DESC, n_games DESC', (run['run_id'],)).fetchall():
            d = docks.get(r['player_key'], [0, 0])
            clan = latest.get(r['canonical'], (0, ''))[1] if r['canonical'] else ''
            if not clan and d[0] + d[1] >= 2 and d[0] > d[1]:
                clan = 'VAK'
            sk = sky.get(r['player_key'], [0, 0])
            if not clan and sk[0] + sk[1] >= 2 and sk[0] > sk[1]:
                clan = 'RoA'
            row = {'run': label, 'name': r['player_key'], 'ovr': round(r['ovr'], 1), 'tier': tier(r['ovr']), 'games': r['n_games'],
                   'z': round(r['z_mean'], 2), 'zs': round(r['z_sos'] if r['z_sos'] is not None else r['z_shrunk'], 3), 'sigma': round(r['ovr_sigma'], 2),
                   'zsd': round(r['z_sd'], 3) if r['z_sd'] is not None else None, 'ovr_unadj': round(r['ovr_unadj'], 1) if r['ovr_unadj'] is not None else None,
                   'last': (r['last_date'] or '')[:10], 'first': (r['first_date'] or '')[:10], 'clan': clan,
                   'id': {'MATCH': 'match', 'CANDIDATE': 'candidate', 'repo': 'match'}.get(r['resolution'], 'unknown')}
            for key, m in (('d', 'docks'), ('w', 'warehouse'), ('o', 'ordana'), ('s', 'skydock')):
                n_m = r['n_' + m]
                row[key] = n_m
                row['ovr_' + key] = round(r['ovr_' + m], 1) if r['ovr_' + m] is not None else None
                zs_m = r['zs_' + m] if r['zs_' + m] is not None else (r['z_' + m] * n_m / (n_m + k) if r['z_' + m] is not None else None)
                row['z_' + key] = round(zs_m, 3) if zs_m is not None else None
            for key, m in (('d', 'Docks'), ('s', 'Skydock')):
                for role_, suf in (('attacker', 'a'), ('defender', 'd')):
                    vs = role_y.get((r['player_key'], m, role_)); rk_ = key + suf; mu = role_mean[m + '/' + role_]
                    row['n_' + rk_] = len(vs) if vs else 0
                    if vs:
                        zs_r = mu + (sum(vs) / len(vs) - mu) * len(vs) / (len(vs) + k)
                        row['z_' + rk_] = round(zs_r, 3); row['ovr_' + rk_] = round(min(cap_run, ovr_mean_run + ovr_sd_run * zs_r / sd_b_run), 1)
                    else:
                        row['z_' + rk_] = None; row['ovr_' + rk_] = None
            rows.append(row)
    base = runs['all-years'][0]['run_id'] if 'all-years' in runs else max(v[0]['run_id'] for v in runs.values())
    # games + full boards (every printed row, scored or not) for eligible, non-duplicate games
    gmeta = {}; boards = {}
    keyed = {r['handle_key']: (r['canonical'] or r['handle']) for r in con.execute('SELECT handle_key, handle, canonical FROM handle_resolutions').fetchall()}
    zmap = {r['pg_id']: (r['z_comp'], r['flag'], r['player_key'], r['lobby_z']) for r in con.execute('SELECT pg_id, z_comp, flag, player_key, lobby_z FROM z_scores WHERE run_id=?', (base,)).fetchall()}
    gq = '''SELECT g.*, i.audit_result res, i.url src FROM games g LEFT JOIN images i ON i.image_id=g.image_id
            WHERE g.duplicate_of IS NULL AND g.verified_status IN ('verified','kd_verified','consensus','partial') ORDER BY g.date, g.game_id'''
    games = collections.defaultdict(list)
    for g in con.execute(gq).fetchall():
        gid = g['game_id']
        gmeta[gid] = [g['date'] or '', g['map'] or '', g['event_type'] or '', raid_db.clean_clan(g['opp_clan']) or '', g['res'] or '', g['score_left'], g['score_right'],
                      g['banner'] or '', g['match_time'] or '', g['src'] or '', g['verified_status'], g['ext_id'] or '', g['leader_key'] or g['leader'] or '']
        teams = con.execute('SELECT * FROM teams WHERE game_id=? ORDER BY team_id', (gid,)).fetchall()
        tidx = {t['team_id']: i for i, t in enumerate(teams)}
        b = {'t': [[t['label'] or '', t['role'] or '', t['side'] or '', t['declared_size'], t['tot_kills'], t['tot_deaths'], t['tot_dmg'], t['tot_heals'], t['tot_caps'], t['truncated']] for t in teams], 'p': []}
        for r in con.execute('SELECT * FROM player_games WHERE game_id=? ORDER BY pg_id', (gid,)).fetchall():
            if r['obscured']:
                continue                                    # a_cemaster: unreadable names are neither tracked nor shown
            z, flag, pk, lz = zmap.get(r['pg_id'], (None, 'unscored', None, None))
            if pk is None and not r['obscured']:
                note = r['note'] or ''
                pk = note[len('canonical='):] if note.startswith('canonical=') else keyed.get(r['handle'].strip().lower(), r['handle'])
            b['p'].append([tidx[r['team_id']], r['handle'], pk or '', r['kills'], r['deaths'], r['dmg'], r['heals'], r['caps'],
                           round(z, 3) if z is not None else None, flag or ''])
            if z is not None and pk and (not flag or flag == 'late_join_suspect'):
                games[pk].append([gid, round(z, 3), r['kills'], r['dmg'], teams[tidx[r['team_id']]]['role'] or '', round(lz, 3) if lz is not None else 0.0, 1 if flag else 0])
        boards[gid] = b
    # per-game values of every other era's own run, so a profile opened in that era recomputes from the numbers its rating used
    GX.clear()
    for label, (rr_, _p, _s) in runs.items():
        if rr_['run_id'] == base or label in SITE_HIDE:
            continue
        d = collections.defaultdict(dict)
        for z in con.execute("SELECT game_id, player_key, z_comp, lobby_z, flag FROM z_scores WHERE run_id=? AND z_comp IS NOT NULL AND (flag IS NULL OR flag='late_join_suspect')", (rr_['run_id'],)).fetchall():
            if z['player_key'] and z['game_id'] in gmeta:
                d[z['player_key']][z['game_id']] = [round(z['z_comp'], 3), round(z['lobby_z'] or 0.0, 3), 1 if z['flag'] else 0]
        GX[label] = d
    resolve = dict(keyed)
    for name in set(keyed.values()):               # a player's current (canonical) name resolves to them even when no board printed it (an identity refresh renamed the account)
        k = (name or '').strip().lower()
        if k and k not in resolve:
            resolve[k] = name
    by = collections.defaultdict(lambda: {'k': [], 'd': []})
    for r in con.execute('''SELECT g.map, t.role, pg.kills, pg.dmg FROM z_scores z JOIN player_games pg USING(pg_id) JOIN teams t ON t.team_id=pg.team_id
                            JOIN games g ON g.game_id=z.game_id WHERE z.run_id=? AND z.flag IS NULL AND g.map IS NOT NULL''', (base,)).fetchall():
        key = r['map'] + ('/' + r['role'] if r['map'] in ('Docks', 'Skydock') and r['role'] in ('attacker', 'defender') else '')
        by[key]['k'].append(r['kills']); by[key]['d'].append(r['dmg'])
    def ms(x):
        m = sum(x) / len(x); return [round(m, 1), round(math.sqrt(sum((v - m) ** 2 for v in x) / len(x)), 1)]
    mapstats = {key: {'k': ms(v['k']), 'd': ms(v['d']), 'n': len(v['k'])} for key, v in by.items()}
    # pace: Warehouse / Ordana output scales with the end score total (points, finished games only), Docks with the match timer (minutes)
    CAP = {'Warehouse': 1200, 'Ordana': 1000}      # finished hardpoint / foundry games: a side reached the cap
    def clock(g):
        if g['map'] in CAP and g['score_left'] is not None and g['score_right'] is not None and max(g['score_left'], g['score_right']) >= CAP[g['map']] and g['score_left'] + g['score_right'] > 0:
            return (g['score_left'] + g['score_right']) / 1000.0, 'per 1000 pts'
        if g['map'] == 'Docks':
            m = re.match(r'^(\d{1,2}):(\d{2})', g['match_time'] or '')
            if m and int(m.group(1)) >= 5:
                return int(m.group(1)) + int(m.group(2)) / 60.0, 'per minute'
        return None, None
    rate = collections.defaultdict(lambda: {'k': [], 'd': [], 'len': []}); seen_len = set()
    for r in con.execute('''SELECT g.game_id, g.map, g.score_left, g.score_right, g.match_time, t.role, pg.kills, pg.dmg FROM z_scores z JOIN player_games pg USING(pg_id)
                            JOIN teams t ON t.team_id=pg.team_id JOIN games g ON g.game_id=z.game_id WHERE z.run_id=? AND z.flag IS NULL AND g.map IS NOT NULL''', (base,)).fetchall():
        L, unit = clock(r)
        if not L:
            continue
        key = r['map'] + ('/' + r['role'] if r['map'] in ('Docks', 'Skydock') and r['role'] in ('attacker', 'defender') else '')
        rate[key]['k'].append(r['kills'] / L); rate[key]['d'].append(r['dmg'] / L); rate[key]['unit'] = unit
        if (key, r['game_id']) not in seen_len:
            seen_len.add((key, r['game_id'])); rate[key]['len'].append(L)
    for key, v in rate.items():
        ln = sorted(v['len'])
        mapstats.setdefault(key, {})['rate'] = {'k': ms(v['k']), 'd': ms(v['d']), 'unit': v['unit'], 'len': round(ln[len(ln) // 2], 2),
                                                'len_p10': round(ln[len(ln) // 10], 2), 'len_p90': round(ln[9 * len(ln) // 10], 2), 'n': len(v['k'])}
    base_label = next(l for l, v in runs.items() if v[0]['run_id'] == base)
    byname = {row['name']: row for row in rows if row['run'] == base_label}
    outcome = outcome_models(con, base, resolve, lambda pk, mp, role: rating_for(byname.get(pk), mp, role, meta[base_label]['role_mean']))
    # single-game scale: percentile breakpoints (0..100) of lobby-adjusted game values per era, so a game reads as "P97"
    for label, (run, params, summ) in runs.items():
        ys = []
        for pk, gs in games.items():
            for g in gs:
                if g[6]:
                    continue
                dt = gmeta[g[0]][0]
                if (not params.get('since') or dt >= params['since']) and (not params.get('until') or dt <= params['until']):
                    ys.append(g[1] + g[5])
        ys.sort()
        meta[label]['gameq'] = [round(ys[min(len(ys) - 1, int(round(q / 100 * (len(ys) - 1))))], 3) for q in range(101)] if ys else []
        meta[label]['n_game_values'] = len(ys)
    return rows, meta, dict(games), gmeta, boards, resolve, mapstats, outcome


CAPS = {'Warehouse': 1200, 'Ordana': 1000, 'Docks': 1800, 'Skydock': 900}


MK = {'Docks': 'd', 'Warehouse': 'w', 'Ordana': 'o', 'Skydock': 's'}


def rating_for(p, mp, role, role_mean):
    """The rating a scan (and the outcome fit) uses for a player row p on map mp: on Docks / Skydock the record in this
    role, else on this map, else overall; an unknown player is the average of that side (0 on symmetric maps). Same rule
    as the scan tab and the bot."""
    sided = mp in ('Docks', 'Skydock') and role in ('attacker', 'defender')
    if sided and p and p.get('z_' + MK[mp] + role[0]) is not None and p.get('n_' + MK[mp] + role[0], 0) > 0:
        return p['z_' + MK[mp] + role[0]]
    mk = MK.get(mp)
    if p and mk and p.get('z_' + mk) is not None and p.get(mk, 0) > 0:
        return p['z_' + mk]
    if p:
        return p['zs']
    return role_mean.get(mp + '/' + role, 0.0) if sided else 0.0


def mat_inv(M):
    """Inverse of a small square matrix by Gauss-Jordan (None when singular)."""
    n = len(M); A = [list(map(float, M[i])) + [1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    for i in range(n):
        piv = max(range(i, n), key=lambda r: abs(A[r][i])); A[i], A[piv] = A[piv], A[i]
        if abs(A[i][i]) < 1e-12:
            return None
        f = A[i][i]; A[i] = [v / f for v in A[i]]
        for r in range(n):
            if r != i and A[r][i]:
                g = A[r][i]; A[r] = [a - g * b for a, b in zip(A[r], A[i])]
    return [row[n:] for row in A]


def logit_cov(X, w, beta, ridge=0.05):
    """Covariance of the logistic coefficients: inverse of the ridged Hessian logit_fit converged on."""
    k = len(beta); rows = [[1.0] + list(x) for x in X]
    H = [[0.0] * k for _ in range(k)]
    for x in rows:
        eta = sum(b * v for b, v in zip(beta, x)); pr = 1 / (1 + math.exp(-eta)); v = pr * (1 - pr)
        for i in range(k):
            for j in range(k):
                H[i][j] += v * x[i] * x[j]
    for i in range(1, k):
        H[i][i] += ridge
    return mat_inv(H) or [[0.0] * k for _ in range(k)]


def side_of(t, mp):
    lab = ((t['label'] or '') + ' ' + (t['sublabel'] or '')).upper()
    if mp == 'Ordana':
        return 'A' if ('ASTARTES' in lab or 'IMPERIALIS' in lab) else ('B' if ('XENOS' in lab or 'INSURGENT' in lab) else None)
    if mp in ('Docks', 'Skydock'):
        return 'A' if t['role'] == 'defender' else ('B' if t['role'] == 'attacker' else None)
    return 'A' if t['side'] == 'left' else 'B'


def logit_fit(X, w, ridge=0.05):
    """Logistic regression by Newton steps on columns X (list of feature lists, no intercept column) with a small ridge
    on the slopes so a sparse home-clan indicator cannot run away. Returns [intercept, coef...]."""
    k = len(X[0]) + 1
    beta = [0.0] * k
    rows = [[1.0] + list(x) for x in X]
    for _ in range(100):
        grad = [0.0] * k; H = [[0.0] * k for _ in range(k)]
        for x, y in zip(rows, w):
            eta = sum(b * v for b, v in zip(beta, x)); pr = 1 / (1 + math.exp(-eta)); v = pr * (1 - pr)
            for i in range(k):
                grad[i] += (y - pr) * x[i]
                for j in range(k):
                    H[i][j] += v * x[i] * x[j]
        for i in range(1, k):
            grad[i] -= ridge * beta[i]; H[i][i] += ridge
        # solve H d = grad (Gaussian elimination)
        A = [H[i][:] + [grad[i]] for i in range(k)]
        for i in range(k):
            piv = max(range(i, k), key=lambda r: abs(A[r][i])); A[i], A[piv] = A[piv], A[i]
            if abs(A[i][i]) < 1e-12:
                return beta
            for r in range(k):
                if r != i:
                    f = A[r][i] / A[i][i]
                    for cidx in range(i, k + 1):
                        A[r][cidx] -= f * A[i][cidx]
        d = [A[i][k] / A[i][i] for i in range(k)]
        beta = [b + dd for b, dd in zip(beta, d)]
        if sum(abs(dd) for dd in d) < 1e-9:
            break
    return beta


HOME = {'Docks': ('VAK', ('VAKTOVIAN',)), 'Ordana': ('SOL', ('SOL IMPERIALIS', 'IMPERIALIS'))}   # home clan on side A, by label


def outcome_models(con, run_id, resolve, rating_for_pk):
    """Per map: P(side A wins) as a logistic in the team-strength difference (mean rating of A minus B, each player's
    rating as the scan would use it: per-side record on Docks / Skydock, else per map, else overall), the loser's
    expected score (linear in |diff|), the game length, and the strength-difference clusters behind them. Coefficient
    covariances and the loser-score residual spread are kept so a consumer can put error bars on a projection.
    Side A = left panel on Warehouse, the Astartes faction on Ordana, the defenders on Docks. Finished games on the
    capped scoring system only, both panels complete, and only sources that record losses as well as wins: a victory
    channel (sources.result_selected) is a win-only sample and says nothing about win probability."""
    selected = raid_db.result_selected(con)
    rows = []
    for g in con.execute('''SELECT * FROM games WHERE duplicate_of IS NULL AND verified_status IN ('verified','kd_verified','consensus','partial')
                            AND map IS NOT NULL AND score_left IS NOT NULL AND score_right IS NOT NULL''').fetchall():
        if g['source_id'] in selected:
            continue
        mp = g['map']; cap = CAPS.get(mp)
        teams = con.execute('SELECT * FROM teams WHERE game_id=? ORDER BY team_id', (g['game_id'],)).fetchall()
        sc = [g['score_left'], g['score_right']]
        if not cap or len(teams) != 2 or any(t['truncated'] for t in teams) or max(sc) != cap or min(sc) >= cap:
            continue
        info = []
        for t, s_ in zip(teams, sc):
            pl = con.execute('SELECT handle, obscured FROM player_games WHERE team_id=?', (t['team_id'],)).fetchall()
            zs = [rating_for_pk(resolve.get(x['handle'].strip().lower(), x['handle']), mp, t['role']) for x in pl if not x['obscured']]
            if len(zs) < 5:
                break
            info.append((side_of(t, mp), sum(zs) / len(zs), s_))
        if len(info) != 2 or None in [i[0] for i in info] or info[0][0] == info[1][0]:
            continue
        a, b = (info if info[0][0] == 'A' else info[::-1])
        m = re.match(r'^(\d{1,2}):(\d{2})', g['match_time'] or '')
        ta = [t for t in teams if side_of(t, mp) == 'A'][0]; lab = ((ta['label'] or '') + ' ' + (ta['sublabel'] or '')).upper()
        # home clan on side A: VAK defending its own base (a real Defense, not VAK-vs-VAK training), Sol as the Astartes on Ordana
        home = 1.0 if (mp in HOME and any(k in lab for k in HOME[mp][1]) and not (mp == 'Docks' and (g['event_type'] or '') == 'Defense Training')) else 0.0
        rows.append(dict(diff=a[1] - b[1], a_win=a[2] > b[2], loser=min(a[2], b[2]), total=a[2] + b[2], home=home,
                         mins=(int(m.group(1)) + int(m.group(2)) / 60.0) if m and int(m.group(1)) >= 5 else None, map=mp))
    out = {}
    for mp, cap in CAPS.items():
        R = [r for r in rows if r['map'] == mp]
        if len(R) < 20:
            continue
        d = [r['diff'] for r in R]; w = [1.0 if r['a_win'] else 0.0 for r in R]; hm = [r['home'] for r in R]
        if mp in HOME and 0 < sum(hm) < len(hm):
            la, lb, lh = logit_fit([[x, h] for x, h in zip(d, hm)], w)      # [intercept, strength slope, home-clan effect]
            lcov = logit_cov([[x, h] for x, h in zip(d, hm)], w, [la, lb, lh])
        else:
            la, lb = logit_fit([[x] for x in d], w); lh = 0.0
            c2 = logit_cov([[x] for x in d], w, [la, lb])
            lcov = [[c2[0][0], c2[0][1], 0.0], [c2[1][0], c2[1][1], 0.0], [0.0, 0.0, 0.0]]
        n_home = int(sum(hm)); home_rate = (sum(y for y, h in zip(w, hm) if h) / n_home) if n_home else None
        away_rate = (sum(y for y, h in zip(w, hm) if not h) / (len(hm) - n_home)) if len(hm) - n_home else None
        ad = [abs(x) for x in d]; ls = [r['loser'] for r in R]; ma = sum(ad) / len(ad); ml = sum(ls) / len(ls)
        sxx = sum((x - ma) ** 2 for x in ad); slope = sum((x - ma) * (y - ml) for x, y in zip(ad, ls)) / sxx if sxx else 0.0
        icpt = ml - slope * ma; n_r = len(R)
        rse = math.sqrt(sum((y - icpt - slope * x) ** 2 for x, y in zip(ad, ls)) / max(n_r - 2, 1))
        lxx = mat_inv([[n_r, sum(ad)], [sum(ad), sum(x * x for x in ad)]]) or [[0.0, 0.0], [0.0, 0.0]]
        lcov_loser = [[rse * rse * v for v in row] for row in lxx]
        qs = sorted(d); edges = [qs[int(len(qs) * q)] for q in (0.2, 0.4, 0.6, 0.8)]
        bins = collections.defaultdict(list)
        for r in R:
            bins[sum(r['diff'] > e for e in edges)].append(r)
        mins = [r['mins'] for r in R if r['mins']]
        out[mp] = {'cap': cap, 'n': len(R), 'side_a': {'Warehouse': 'left panel', 'Ordana': 'Astartes', 'Docks': 'defenders', 'Skydock': 'Avians'}.get(mp, 'left panel'),
                   'logit': [round(la, 4), round(lb, 4)], 'home_logit': round(lh, 4), 'home_clan': HOME[mp][0] if mp in HOME else None,
                   'home_labels': list(HOME[mp][1]) if mp in HOME else [], 'n_home': n_home,
                   'home_rate': round(home_rate, 3) if home_rate is not None else None, 'away_rate': round(away_rate, 3) if away_rate is not None else None,
                   'sources': 'two-sided sources only (victory channels left out)', 'base_rate': round(sum(w) / len(w), 3),
                   'loser': [round(ml - slope * ma, 1), round(slope, 1)], 'loser_sd': round(math.sqrt(sum((y - ml) ** 2 for y in ls) / len(ls)), 1),
                   'logit_cov': [[round(v, 5) for v in row] for row in lcov], 'loser_rse': round(rse, 1),
                   'loser_cov': [[round(v, 4) for v in row] for row in lcov_loser],
                   'minutes': round(sum(mins) / len(mins), 2) if mins else None,
                   'bins': [{'lo': round(min(r['diff'] for r in B), 2), 'hi': round(max(r['diff'] for r in B), 2), 'n': len(B),
                             'win': round(sum(r['a_win'] for r in B) / len(B), 2), 'loser': round(sum(r['loser'] for r in B) / len(B)),
                             'total': round(sum(r['total'] for r in B) / len(B))} for k, B in sorted(bins.items())]}
    return out





SITE_HIDE = set()                # era labels scored but not listed on the site (none now: the bot and the site both use year eras)
GX = {}      # era label -> player -> game id -> [z, lobby, discarded] from that era's own run (filled by build)


def export_stats_detail(meta, games, gmeta, boards):
    """stats_detail.js: what the profile and board modals need, loaded by index.html on first use (a <script> tag, so it
    works from file:// as well as the site); the tab itself stays light."""
    path = os.path.join(ROOT, 'stats_detail.js')
    j = lambda x: json.dumps(x, ensure_ascii=False, separators=(',', ':'))
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write('window.STATS_DETAIL={"games":' + j(games) + ',"gmeta":' + j(gmeta) + ',"boards":' + j(boards) + ',"gx":' + j(GX) + '};\n')
    print(f'wrote stats_detail.js: {len(games)} players with games, {len(gmeta)} games, {sum(len(b["p"]) for b in boards.values())} board rows ({os.path.getsize(path)//1024} KB)')
    return path


def write_redirect():
    """ratings.html used to be the ratings page; keep the address working."""
    path = os.path.join(ROOT, 'ratings.html')
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write('<!DOCTYPE html>\n<html lang="en"><head><meta charset="UTF-8"><title>Raid Ratings</title>\n'
                '<link rel="canonical" href="/statelo">\n'
                # the tab has its own address on the site (/statelo); a file:// copy has no such path, so it uses the hash
                '<script>location.replace(location.protocol === "http:" || location.protocol === "https:" ? "/statelo" : "index.html#statelo");</script>\n'
                '<noscript><meta http-equiv="refresh" content="0; url=index.html#statelo"></noscript></head>\n'
                '<body style="background:#05060b;color:#8496ad;font-family:sans-serif;padding:40px">The ratings moved to the '
                '<a href="index.html#statelo" style="color:#64d1c1">STATS ELO tab</a>.</body></html>\n')
    return path

# ------------------------------------------------------------------ STATS ELO tab of index.html
STATS_KEYS = ['run', 'name', 'ovr', 'games', 'sigma', 'clan', 'ovr_d', 'd', 'ovr_w', 'w', 'ovr_o', 'o', 'ovr_s', 's', 'first', 'last',
              'ev', 'evD', 'evR', 'evS', 'evT', 'evO', 'wins', 'losses', 'zs', 'ovr_unadj', 'id', 'led']
EVENT_CLASS = {'Defense': 'D', 'Raid': 'R', 'Khritus raid': 'R', 'Scrimmage': 'S', 'Defense Training': 'T'}


def event_counts(gmeta, boards, since='', until=''):
    """The event counter: per canonical player, the boards they stand on in the era (scored or not) by event class, and
    their win / loss record on two-sided boards that carry both scores; plus the era's totals per class."""
    per = collections.defaultdict(lambda: {'ev': 0, 'D': 0, 'R': 0, 'S': 0, 'T': 0, 'O': 0, 'wins': 0, 'losses': 0, 'led': 0})
    tot = {'games': 0, 'D': 0, 'R': 0, 'S': 0, 'T': 0, 'O': 0}
    for gid, b in boards.items():
        m = gmeta[gid]
        if (since and m[0] < since) or (until and m[0] > until):
            continue
        cls = EVENT_CLASS.get(m[2] or '', 'O')
        tot['games'] += 1
        tot[cls] += 1
        sides = [t[2] for t in b['t']]
        winner = None
        if len(sides) == 2 and set(sides) == {'left', 'right'} and m[5] is not None and m[6] is not None and m[5] != m[6]:
            winner = 'left' if m[5] > m[6] else 'right'
        if len(m) > 12 and m[12]:
            per[m[12]]['led'] += 1
        seen = set()
        for r in b['p']:
            pk = r[2]
            if not pk or pk in seen:
                continue
            seen.add(pk)
            e = per[pk]
            e['ev'] += 1
            e[cls] += 1
            if winner:
                e['wins' if sides[r[0]] == winner else 'losses'] += 1
    return per, tot


def export_stats_elo(rows, meta, gmeta, boards):
    """Write the STATS ELO tab's data into index.html: the data-only ratings per era and the event counter, between the
    markers `var STATS_ELO = ...; /* /STATS_ELO */` and `var STATS_META = ...; /* /STATS_META */`. generate.js rewrites
    PLAYERS / ROWS and leaves these blocks alone; this never touches anything else. No boards, no scan: the tab is static."""
    path = os.path.join(ROOT, 'index.html')
    raw = open(path, 'rb').read()
    crlf = b'\r\n' in raw
    html = raw.decode('utf-8').replace('\r\n', '\n')
    marks = (('var STATS_ELO = ', '; /* /STATS_ELO */'), ('var STATS_META = ', '; /* /STATS_META */'), ('var EXPLAINER = ', '; /* /EXPLAINER */'))
    if any(a not in html or b not in html for a, b in marks):
        print('index.html has no STATS ELO block; tab data not written')
        return None
    out, smeta = [], {}
    site = [l for l in meta if l not in SITE_HIDE]
    site.sort(key=lambda l: (0, -int(l)) if l.isdigit() else (1, 0))      # years, newest first, then all-years
    for label in site:
        mt = meta[label]
        per, tot = event_counts(gmeta, boards, mt['since'], mt['until'])
        smeta[label] = {'since': mt['since'], 'until': mt['until'], 'created': mt['created'], 'games_scored': mt['games'],
                        'players': mt['players'], 'ge5': mt['ge5'], 'ovr_mean': mt['ovr_mean'], 'ovr_sd': mt['ovr_sd'], 'ovr_cap': mt['ovr_cap'],
                        'sd_b': mt['sd_b'], 'var_w': mt['var_w'], 'k': mt['k'], 'outlier_gap': mt['outlier_gap'], 'gameq': mt.get('gameq', []),
                        'n_game_values': mt.get('n_game_values', 0), 'events': tot}
        for p in rows:
            if p['run'] != label:
                continue
            e = per.get(p['name'], {})
            out.append([label, p['name'], p['ovr'], p['games'], p['sigma'], p['clan'], p['ovr_d'], p['d'], p['ovr_w'], p['w'], p['ovr_o'], p['o'],
                        p['ovr_s'], p['s'], p['first'], p['last'], e.get('ev', 0), e.get('D', 0), e.get('R', 0), e.get('S', 0), e.get('T', 0),
                        e.get('O', 0), e.get('wins', 0), e.get('losses', 0), p['zs'], p['ovr_unadj'], p['id'], e.get('led', 0)])
    j = lambda x: json.dumps(x, ensure_ascii=False, separators=(',', ':'))
    ep = os.path.join(ROOT, 'explainer.json')
    explainer = json.load(open(ep, encoding='utf-8')) if os.path.exists(ep) else {}
    for (a, b), payload in zip(marks, (j({'keys': STATS_KEYS, 'rows': out}), j(smeta), j(explainer))):
        i = html.index(a) + len(a)
        html = html[:i] + payload + html[html.index(b, i):]
    open(path, 'wb').write(html.replace('\n', '\r\n' if crlf else '\n').encode('utf-8'))
    print(f'wrote index.html STATS ELO block: {len(out)} rating rows over {len(smeta)} eras; index.html is {os.path.getsize(path)//1024} KB')
    return path


def main():
    con = raid_db.connect()
    rows, meta, games, gmeta, boards, resolve, mapstats, outcome = build(con)
    export_stats_elo(rows, meta, gmeta, boards)
    export_stats_detail(meta, games, gmeta, boards)
    p = export_predict(rows, meta, resolve, mapstats, outcome)
    print(f'wrote {os.path.basename(p)}: {os.path.getsize(p)//1024} KB (the Avian bot\'s !predict reads it)')
    write_redirect()



PREDICT_OUT = os.path.join(ROOT, 'predict_data.json')
UNRATED_DEFAULT = 74   # OVR assumed for a player with no rating. a_cemaster 2026-10-24: an unknown name is usually a less experienced
                       # player, not an average one; 74 is the 25th percentile of rated players (16th of appearances) in 2025-26


def export_predict(rows, meta, resolve, mapstats, outcome):
    """Compact bundle of what the scan tab needs, for consumers outside the page (the Avian Discord bot's !predict is a
    port of renderScan over this file): per-era player rows (OVR, rating z, per-map ratings, game counts, own spread, clan),
    the handle -> canonical-name map, per-map kill/damage baselines and the fitted outcome models. Same numbers as the page."""
    import datetime
    keep = ('name', 'ovr', 'zs', 'games', 'zsd', 'clan', 'd', 'w', 'o', 's', 'ovr_d', 'ovr_w', 'ovr_o', 'ovr_s', 'z_d', 'z_w', 'z_o', 'z_s',
            'n_da', 'n_dd', 'n_sa', 'n_sd', 'z_da', 'z_dd', 'z_sa', 'z_sd', 'ovr_da', 'ovr_dd', 'ovr_sa', 'ovr_sd')
    players = {}
    for r in rows:
        players.setdefault(r['run'], {})[r['name'].lower()] = {k: r[k] for k in keep}
    bundle = {'generated': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
              'default_run': max((l for l in meta if l.isdigit()), default=next(iter(meta))),      # the newest calendar year, as the site
              'runs': {label: {k: v for k, v in m.items() if k != 'gameq'} for label, m in meta.items()},
              'players': players, 'resolve': resolve, 'mapstats': mapstats, 'outcome': outcome, 'caps': CAPS, 'unrated_default': UNRATED_DEFAULT}
    with open(PREDICT_OUT, 'w', encoding='utf-8') as f:
        json.dump(bundle, f, ensure_ascii=False, separators=(',', ':'))
    return PREDICT_OUT


if __name__ == '__main__':
    main()
