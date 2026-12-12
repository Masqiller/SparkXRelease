"""Aggregate referee summaries into a leaderboard.

usage: ros2 run sparkx_referee leaderboard [~/sparkx_logs] [--csv out.csv] [--require-integrity]
                                           [--dq-voids-world] [--runs N]

Rules v1.6 (docs/RULES.md section 3): a team's score for a world is the AVERAGE of all its runs on that world, and its
total is the sum of its world scores. Every team must have the same number of runs on every world:
  * a DISQUALIFIED run (rule violation) counts 0 in the average (or what it lost, if its score was negative);
  * a team with fewer runs on a world than the others (--runs N: fewer than N) is INCOMPLETE and listed after the
    complete teams: a missing run is never a free 0;
  * ties: higher total, then more people rescued, then less mission time; teams equal in all three share a rank;
  * --dq-voids-world: one disqualified run zeroes that world (when its average is above 0);
  * --require-integrity: runs made on a modified or unverified stack also count 0.
Before v1.6 the total was the best run per world: one lucky run decided, and the same code scored 166 and 403 on one
world. The INTEGRITY column is the worst stack-integrity status among a team's runs and DQ the number of disqualified
runs found in the logs. This file has no ROS imports: the evaluator tool (hosting/sparkx_host.py) ranks with it too."""
import csv
import glob
import json
import os
import sys

INTEGRITY_RANK = {'ok': 0, 'unverified': 1, 'modified': 2}


def official(run, require_integrity=False):
    """Score that counts for the ranking."""
    if run.get('disqualified'):          # a disqualified run never scores more than 0, and never less than it earned
        return min(0, int(run.get('final_score', 0)))
    if require_integrity and integrity_of(run) != 'ok':
        return 0
    return int(run.get('official_score', run.get('final_score', 0)))


def integrity_of(run):
    return (run.get('stack_integrity') or {}).get('status', 'unverified')


def world_scores(runs, require_integrity=False, dq_voids_world=False):
    """{(team, world): row} with the average over that team's runs on that world."""
    acc = {}
    for r in runs:
        acc.setdefault((r['team'], r['world']), []).append(r)
    out = {}
    for k, rs in acc.items():
        scores = [official(r, require_integrity) for r in rs]
        n = len(rs)
        dq = sum(1 for r in rs if r.get('disqualified'))
        score = sum(scores) / n
        if dq_voids_world and dq and score > 0:
            score = 0.0
        worst = max((integrity_of(r) for r in rs), key=lambda v: INTEGRITY_RANK.get(v, 1))
        out[k] = dict(score=score, runs=n, scores=scores, disqualified=dq, integrity=worst,
                      rescued=sum(0 if r.get('disqualified') else len(r.get('rescued', [])) for r in rs) / n,
                      survivors_total=max((r.get('survivors_total', 0) or 0) for r in rs),
                      elapsed=sum(float(r.get('elapsed_s', 0) or 0) for r in rs) / n,
                      collisions=sum(r.get('collisions', 0) or 0 for r in rs) / n,
                      review=any(r.get('needs_review') for r in rs), last=rs[-1])
    return out


def build(runs, require_integrity=False, dq_voids_world=False, runs_required=0):
    """Ranked team rows. runs_required: runs every team must have per world (0 = as many as the team with the most)."""
    ws = world_scores(runs, require_integrity, dq_voids_world)
    need = {}
    for (team, world), w in ws.items():
        need[world] = max(need.get(world, 0), w['runs'])
    if runs_required > 0:
        need = {world: runs_required for world in need}
    teams = {}
    for (team, world), w in ws.items():
        t = teams.setdefault(team, dict(team=team, total=0.0, rescued=0.0, worlds=0, runs=0, collisions=0.0,
                                        integrity='ok', disqualified=0, time=0.0, missing=0, status='complete',
                                        per_world={}))
        t['total'] += w['score']
        t['rescued'] += w['rescued']
        t['time'] += w['elapsed']
        t['collisions'] += w['collisions']
        t['worlds'] += 1
        t['runs'] += w['runs']
        t['disqualified'] += w['disqualified']
        t['per_world'][world] = w
        if INTEGRITY_RANK.get(w['integrity'], 1) > INTEGRITY_RANK[t['integrity']]:
            t['integrity'] = w['integrity']
    for t in teams.values():
        t['missing'] = sum(max(0, n - (t['per_world'][world]['runs'] if world in t['per_world'] else 0))
                           for world, n in need.items())
        if t['missing']:
            t['status'] = f'INCOMPLETE ({t["missing"]} run{"s" if t["missing"] != 1 else ""} missing)'
    key = lambda t: (t['missing'] > 0, -round(t['total'], 6), -round(t['rescued'], 6), round(t['time'], 3))  # noqa: E731
    rows = sorted(teams.values(), key=lambda t: key(t) + (t['team'],))
    for i, t in enumerate(rows):
        t['rank'] = rows[i - 1]['rank'] if i and key(rows[i - 1]) == key(t) else i + 1
    return rows


def main():
    flags = {a for a in sys.argv[1:] if a.startswith('--')}
    args, skip = [], False
    for a in sys.argv[1:]:
        if skip:
            skip = False
        elif a in ('--csv', '--runs'):
            skip = True
        elif not a.startswith('--'):
            args.append(a)
    root = os.path.expanduser(args[0] if args else '~/sparkx_logs')
    runs = []
    for f in sorted(glob.glob(os.path.join(root, '*', 'summary.json'))):
        try:
            with open(f) as fh:
                runs.append(json.load(fh))
        except (OSError, ValueError) as e:
            print(f'skipping {f}: {e}', file=sys.stderr)
    need = int(sys.argv[sys.argv.index('--runs') + 1]) if '--runs' in sys.argv else 0
    rows = build(runs, '--require-integrity' in flags, '--dq-voids-world' in flags, need)
    print(f'{"#":>2} {"team":20s} {"total":>7} {"rescued":>8} {"worlds":>6} {"runs":>4} {"collisions":>10} {"integrity":>10} '
          f'{"DQ":>3}  status')
    for t in rows:
        print(f'{t["rank"]:>2} {t["team"]:20s} {t["total"]:>7.1f} {t["rescued"]:>8.1f} {t["worlds"]:>6} {t["runs"]:>4} '
              f'{t["collisions"]:>10.1f} {t["integrity"]:>10} {t["disqualified"]:>3}  {t["status"]}')
    if '--csv' in sys.argv:
        out = sys.argv[sys.argv.index('--csv') + 1]
        cols = ['rank', 'team', 'total', 'rescued', 'worlds', 'collisions', 'integrity', 'disqualified', 'runs', 'time',
                'missing', 'status']
        with open(out, 'w', newline='') as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction='ignore')
            w.writeheader()
            w.writerows([dict(t, total=round(t['total'], 1), rescued=round(t['rescued'], 1), time=round(t['time'], 1),
                              collisions=round(t['collisions'], 1)) for t in rows])


if __name__ == '__main__':
    main()
