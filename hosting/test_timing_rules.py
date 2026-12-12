#!/usr/bin/env python3
"""Self-test of the timing rules and the clue-led rescue rule in the referee core (no simulator, no ROS).

  python3 hosting/test_timing_rules.py

Drives a simulated rover pose through the referee of THIS stack on a practice world and checks the
report window, the idle limit and the clue bonus, including the cases that must NOT be penalised
or paid.
"""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.join(os.path.dirname(HERE), 'sparkx_ws')
for pkg in ('sparkx_worlds', 'sparkx_referee'):
    sys.path.insert(0, os.path.join(WS, 'src', pkg))
from sparkx_referee import core, rules as R  # noqa: E402

WORLD = os.path.join(WS, 'src', 'sparkx_worlds', 'worlds', 'practice_small_day')
FAILED = []


def fresh():
    ref = core.Referee(WORLD)
    ref.state = core.RUNNING
    ref.t = 0.0
    return ref


def hold(ref, x, y, seconds, yaw=0.0, wiggle=0.0):
    """Keep the rover at (x, y) for `seconds` of mission time; returns the timing events raised.
    wiggle > 0 moves it back and forth by that much every 20 s (it is 'moving' but stays put)."""
    out = []
    for k in range(int(seconds / 0.05)):
        ref.t += 0.05
        dx = wiggle if wiggle and int(ref.t / 20) % 2 else 0.0
        late = ref.late_reports
        ev = ref.update(ref.t, (x + dx, y, 0.13, 0.0, 0.0, math.sin(yaw / 2), math.cos(yaw / 2)), (0.0, 0.0))
        out += [e['type'] for e in ev if e['type'] in ('LATE_REPORT', 'IDLE')]
        out += ['LATE_REPORT'] * (ref.late_reports - late)      # rules v1.5: charged at the end, counted now
    return out


def approach_point(ref, s, dist):
    """A point `dist` m from survivor s with a clear line of sight, or None."""
    for k in range(72):
        a = 2 * math.pi * k / 72
        x, y = s['x'] + dist * math.cos(a), s['y'] + dist * math.sin(a)
        if ref.los((x, y, core.CAMERA_Z), (s['x'], s['y'], s['z']), s['body']):
            return x, y
    return None


def expect(name, got, want):
    ok = got == want
    print(f'  {"ok  " if ok else "FAIL"} {name}: {got}' + ('' if ok else f'   (wanted {want})'))
    if not ok:
        FAILED.append(name)


def main():
    print(f'rules {R.RULES_VERSION}: report window {R.REPORT_WINDOW_S} s, idle limit {R.IDLE_LIMIT_S} s / {R.IDLE_MOVE_M} m')
    ref = fresh()
    s = next(v for v in ref.survivors.values() if approach_point(ref, v, 1.5))
    near, far = approach_point(ref, s, 1.5), approach_point(ref, s, 1.5)
    far = (s['x'] + (near[0] - s['x']) * 3.0, s['y'] + (near[1] - s['y']) * 3.0)      # 4.5 m away, same direction

    ref = fresh()
    expect('9 s at a survivor, then leave for 6 s, back for 0.5 s: no penalty (time outside does not count, v1.5)',
           hold(ref, *near, 9.0) + hold(ref, *far, 6.0) + hold(ref, *near, 0.5), [])
    expect('1 s more inside (10.5 s inside in all): one LATE_REPORT', hold(ref, *near, 1.0), ['LATE_REPORT'])
    expect('stay 30 s more: not charged twice for the same survivor', hold(ref, *near, 30.0, wiggle=0.6), [])
    expect('live score after one late report: 0 (charged at the end, v1.5)', ref.score, 0)
    ref.state = core.FINISHED
    ev = ref.settle()
    expect('at the end: the late report is charged', ([e['type'] for e in ev], ref.score),
           (['LATE_REPORT'], R.SCORING['late_report']))

    ref = fresh()
    expect('9 s at a survivor, 31 s away (clock reset), 9 s back: no penalty',
           hold(ref, *near, 9.0) + hold(ref, *far, 31.0) + hold(ref, *near, 9.0), [])
    expect('stay to 11 s after coming back: one LATE_REPORT', hold(ref, *near, 2.0), ['LATE_REPORT'])

    ref = fresh()
    cycle = []
    for _ in range(5):
        cycle += hold(ref, *near, 9.0) + hold(ref, *far, 6.0)
    expect('in 9 s / out 6 s, repeated: charged once the inside time passes 10 s (dodge closed, v1.5)',
           cycle, ['LATE_REPORT'])

    ref = fresh()
    expect('hop out for 0.5 s every 9 s: the clock keeps running (v1.4, v1.5)',
           hold(ref, *near, 9.0) + hold(ref, *far, 0.5) + hold(ref, *near, 3.0), ['LATE_REPORT'])

    ref = fresh()
    hold(ref, *near, 4.0)
    ref.still_since = ref.elapsed - 3.0
    code = ref.report('base_link', *ref.pose['p'].inverse_apply(s['x'], s['y']))[0]
    expect('report after 4 s is confirmed', code, 'CONFIRMED')
    expect('staying 30 s beside a rescued survivor: no LATE_REPORT', hold(ref, *near, 30.0, wiggle=0.6), [])

    ref = fresh()
    expect('2.5 m away for 30 s (outside the zone): no penalty',
           hold(ref, s['x'] + (near[0] - s['x']) * 2.5 / 1.5, s['y'] + (near[1] - s['y']) * 2.5 / 1.5, 30.0, wiggle=0.6), [])

    ref = fresh()
    expect('standing 59 s: no IDLE', hold(ref, *far, 59.0), [])
    expect('standing to 61 s: one IDLE', hold(ref, *far, 2.0), ['IDLE'])
    expect('standing 60 s more: a second IDLE', hold(ref, *far, 60.0), ['IDLE'])
    expect('moving 0.6 m every 20 s for 3 min: no IDLE', hold(ref, far[0] + 5.0, far[1], 180.0, wiggle=0.6), [])
    expect('score after two idle penalties', ref.score, 2 * R.SCORING['idle'])

    ref = fresh()
    ref.state = core.PAUSED
    expect('paused for 5 min: nothing is charged', hold(ref, *near, 300.0), [])
    clue_tests()
    v15_tests()
    v16_tests()
    print('ALL PASSED' if not FAILED else f'{len(FAILED)} FAILED: {FAILED}')
    return 1 if FAILED else 0


def rescue(ref, s):
    """Drive next to survivor s, stand still and report it. Returns (code, points)."""
    hold(ref, *approach_point(ref, s, 1.5), 2.5)
    ref.still_since, ref.last_report = ref.elapsed - 3.0, -1e9
    r = ref.report('base_link', *ref.pose['p'].inverse_apply(s['x'], s['y']))
    return r[0], r[3]


def clue_tests():
    """Rules v1.3: +50 only if the team's own search area for the clue held the person before the rover
    could see them. The practice world: rescuing S03 releases clue H01, which points at S01."""
    print(f'clue rule: search radius <= {R.CLUE_MAX_SEARCH_RADIUS_M} m, seen = line of sight within {R.CLUE_SEEN_RANGE_M} m')
    base = R.SCORING['rescue']

    ref_now = [None]

    def setup():
        ref = fresh()
        ref_now[0] = ref
        s1, s3 = ref.survivors['S01'], ref.survivors['S03']
        code, _ = rescue(ref, s3)
        assert code == 'CONFIRMED' and 'H01' in ref.released, 'setup: S03 rescue must release H01'
        return ref, s1

    def area(ref, s, off=2.0, r=4.0, hid='H01', status='SEARCHING'):
        mx, my = ref.world_to_map(s['x'] + off, s['y'])
        ref.team_clues([(hid, status, mx, my, r)])

    def bonus(pts):
        # rules v1.5: the +50 is never in the live answer; it waits, as CLUE_BONUS, for the end of the mission
        assert pts - base < R.SCORING['rescue_via_hint'], 'the live answer must not include the clue bonus'
        return any(p[0] == 'CLUE_BONUS' for p in ref_now[0].pending)

    ref, s1 = setup()
    area(ref, s1)
    code, pts = rescue(ref, s1)
    expect('clue area placed on the person before seeing them: +50', (code, bonus(pts)), ('CONFIRMED', True))

    ref, s1 = setup()
    code, pts = rescue(ref, s1)
    expect('clue released, person found without publishing a search area: no +50', bonus(pts), False)

    ref, s1 = setup()
    hold(ref, *approach_point(ref, s1, 5.0), 1.0)
    area(ref, s1)
    code, pts = rescue(ref, s1)
    expect('search area published only after the rover saw the person: no +50', bonus(pts), False)

    ref, s1 = setup()
    area(ref, s1, off=20.0)
    code, pts = rescue(ref, s1)
    expect('search area 20 m off: no +50', bonus(pts), False)

    ref, s1 = setup()
    area(ref, s1, r=40.0)
    code, pts = rescue(ref, s1)
    expect('search radius 40 m (covers half the map): no +50', bonus(pts), False)

    ref, s1 = setup()
    area(ref, s1, status='LANDMARK_UNKNOWN')
    code, pts = rescue(ref, s1)
    expect('area sent with a status other than SEARCHING: no +50', bonus(pts), False)

    ref, s1 = setup()
    area(ref, s1, off=30.0)
    hold(ref, *approach_point(ref, s1, 5.0), 1.0)
    area(ref, s1)
    code, pts = rescue(ref, s1)
    expect('wrong area, then moved onto the person once in sight: no +50', bonus(pts), False)

    ref, s1 = setup()
    mx, my = ref.world_to_map(s1['x'], s1['y'])
    ref.team_clues([('H01', 'SEARCHING', mx + 30.0, my, 4.0), ('H01', 'SEARCHING', mx, my, 4.0)])
    code, pts = rescue(ref, s1)
    expect('two areas for the same clue in one message: only the first counts', bonus(pts), False)

    ref = fresh()
    ref_now[0] = ref
    rescue(ref, ref.survivors['S01'])
    code, pts = rescue(ref, ref.survivors['S03'])
    expect('person rescued before their clue was released: no +50', bonus(pts), False)

    # rules v1.5
    ref, s1 = setup()
    mx, my = ref.world_to_map(s1['x'] + 40.0, s1['y'] + 40.0)
    ref.team_clues([('H01', 'SEARCHING', mx, my, 4.0)])            # an area nowhere near the person
    ax, ay = approach_point(ref, s1, 1.5)
    hold(ref, ax, ay, 2.5)
    ref.still_since, ref.last_report = ref.elapsed - 3.0, -1e9
    rel = ref.pose['p'].inverse_apply(s1['x'], s1['y'])
    fake = (mx - rel[0], my - rel[1], 0.0)                         # a map->base_link that puts the area on the person
    ref.report('base_link', *rel, fake)
    expect('area far away + a faked map->base_link at the report: no +50 (v1.5)', any(p[0] == 'CLUE_BONUS' for p in ref.pending), False)

    ref = fresh()
    ref_now[0] = ref
    s1, s3 = ref.survivors['S01'], ref.survivors['S03']
    hold(ref, *approach_point(ref, s1, 5.0), 1.0)                  # the rover finds S01 up close, leaves it
    rescue(ref, s3)                                                # ... rescues S03, which releases H01 -> S01
    hold(ref, ref.start.x, ref.start.y, 1.0)
    area(ref, s1)
    code, pts = rescue(ref, s1)
    expect('person seen within 8 m before the clue was released (held back): no +50 (v1.5)', bonus(pts), False)

    ref, s1 = setup()
    area(ref, s1)
    code, pts = rescue(ref, s1)
    ref.state = core.FINISHED
    ev = ref.settle()
    expect('the clue bonus is paid at the end as CLUE_BONUS (v1.5)', [e['type'] for e in ev], ['CLUE_BONUS'])


def v15_tests():
    """Rules v1.5: wrong-report price, human-figure contact, collision cap."""
    print('rules v1.5: report price, figures, collisions')
    ref = fresh()
    pts = []
    for k in range(5):
        ref.still_since, ref.last_report = ref.elapsed - 3.0, -1e9
        hold(ref, ref.start.x, ref.start.y, 0.1)
        ref.still_since, ref.last_report = ref.elapsed - 3.0, -1e9
        pts.append(ref.report('base_link', 0.5, 0.0)[3])
    expect('5 wrong reports cost -25 x3, then -50', pts, [R.SCORING['false_report']] * 3 + [R.SCORING['false_report_after']] * 2)
    ref = fresh()
    a = ref.on_contact('survivor_s01::link::collision')
    b = ref.on_contact('mannequin_d01::link::c')
    expect('touching a person and a mannequin: same type, text and price',
           [(e['type'], e['description'], e['score_delta']) for e in a + b],
           [('SURVIVOR_CONTACT', 'Robot touched a person or a mannequin', R.SCORING['survivor_contact'])] * 2)
    ref = fresh()
    got = 0
    for k in range(1200):                                          # 120 s wedged on one model, touching 3 of its pieces
        ref.elapsed = k * 0.1
        for e in ref.on_contact(f'block_0_1::link::c{k % 3}'):
            got += e['score_delta']
    expect('120 s of contact with one model: at most -50', got, R.SCORING['collision_episode_max'])
    ref.elapsed += 2.0
    expect('a new bump after 1 s free is a new episode: -10', [e['score_delta'] for e in ref.on_contact('block_0_1::link::c0')],
           [R.SCORING['collision']])


def blocked_point(ref, s, dist=1.5):
    """A point `dist` m from survivor s WITHOUT a clear line of sight (a wall between), or None."""
    for d in (dist, 1.8, 1.2, 1.9):
        for k in range(144):
            a = 2 * math.pi * k / 144
            x, y = s['x'] + d * math.cos(a), s['y'] + d * math.sin(a)
            if not ref.los((x, y, core.CAMERA_Z), (s['x'], s['y'], s['z']), s['body']):
                return x, y
    return None


def v16_tests():
    """Rules v1.6: one answer for a rejected report, one clue-area move, 60 m sighting."""
    print(f'rules v1.6: one answer for a rejected report; clue area moves <= {R.CLUE_MAX_MOVES}; sighting {R.CLUE_SEEN_RANGE_M:.0f} m')

    def report_at(ref, x, y, ex, ey):
        hold(ref, x, y, 2.5)
        ref.still_since, ref.last_report = ref.elapsed - 3.0, -1e9
        r = ref.report('base_link', *ref.pose['p'].inverse_apply(ex, ey))
        return (r[0], r[1], r[2], r[3], r[4], [(e['type'], e['description'], e['ref_id']) for e in r[6]]), ref.last_report_info.get('reason')

    answers, reasons = [], []
    ref = fresh()
    a, why = report_at(ref, ref.start.x, ref.start.y, ref.start.x + 1.0, ref.start.y)        # nobody within 2 m
    answers.append(a), reasons.append(why)
    ref = fresh()
    s = ref.survivors['S01']
    a, why = report_at(ref, *approach_point(ref, s, 1.5), s['x'] + 1.6, s['y'] + 1.6)        # a person, position 2.3 m off
    answers.append(a), reasons.append(why)
    found = None
    for sid in sorted(ref.survivors):                                                        # a person behind a wall
        ref = fresh()
        s = ref.survivors[sid]
        pt = blocked_point(ref, s)
        if pt:
            found = report_at(ref, *pt, s['x'], s['y'])
            break
    if found:
        answers.append(found[0]), reasons.append(found[1])
    expect('the organiser record keeps the real reasons', reasons[:2] + reasons[2:3],
           ['NO_SURVIVOR_IN_RANGE', 'POSITION_MISMATCH'] + (['NO_LINE_OF_SIGHT'] if found else []))
    expect('nobody near / position off / view blocked: the team gets ONE identical answer (code, text, points, events)',
           len({repr(a) for a in answers}), 1)
    expect('... and that answer is NO_SURVIVOR_IN_RANGE at the price of a wrong report',
           (answers[0][0], answers[0][3]), ('NO_SURVIVOR_IN_RANGE', R.SCORING['false_report']))
    expect('... and neither names the real reason', any(w in answers[1][1] + repr(answers[1][5]) for w in ('MISMATCH', 'LINE_OF_SIGHT')), False)

    # clue area: one correction is fine, a second jump forfeits the +50
    def setup():
        ref = fresh()
        s1, s3 = ref.survivors['S01'], ref.survivors['S03']
        code, _ = rescue(ref, s3)
        assert code == 'CONFIRMED' and 'H01' in ref.released
        return ref, s1

    def area(ref, s, off):
        mx, my = ref.world_to_map(s['x'] + off[0], s['y'] + off[1])
        ref.team_clues([('H01', 'SEARCHING', mx, my, 4.0)])

    ref, s1 = setup()
    area(ref, s1, (25.0, 0.0))            # wrong landmark first
    area(ref, s1, (1.0, 0.0))             # ... then corrected: 1 move
    rescue(ref, s1)
    expect('one correction of the search area: +50 kept', any(p[0] == 'CLUE_BONUS' for p in ref.pending), True)
    ref, s1 = setup()
    area(ref, s1, (25.0, 0.0))
    area(ref, s1, (12.0, 12.0))           # second guess
    area(ref, s1, (1.0, 0.0))             # third: 2 moves -> forfeit
    rescue(ref, s1)
    expect('two jumps of the search area: +50 forfeited (v1.6, it was three)', any(p[0] == 'CLUE_BONUS' for p in ref.pending), False)

    # sighting at 30-60 m after the release freezes the clue (before v1.6: only within 30 m)
    ref, s1 = setup()
    far = None
    for d in (35.0, 40.0, 45.0, 50.0, 55.0):
        far = far or approach_point(ref, s1, d)
    if far:
        hold(ref, *far, 1.0)
        area(ref, s1, (1.0, 0.0))
        rescue(ref, s1)
        expect('person in clear view 35-55 m away before the area was posted: no +50 (v1.6)',
               any(p[0] == 'CLUE_BONUS' for p in ref.pending), False)
    else:
        print('  skip person in clear view 35-55 m away: this world has no such line of sight to S01')


if __name__ == '__main__':
    sys.exit(main())
