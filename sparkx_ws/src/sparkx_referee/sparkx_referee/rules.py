"""SparkX scoring rules (public, see docs/RULES.md). All values are points."""

RULES_VERSION = '1.6'       # 1.2 timing rules; 1.3 clue area; 1.4 audit fixes (clue moves, map, record, contacts, watchdog);
                            # 1.5 deep audit 11 Dec 2026 (clue frame/range, hidden clue bonus and late reports, report price,
                            # figure contact, report timer, collision cap, object list, map visibility);
                            # 1.6 12 Dec 2026 (one clue-area move, 60 m sighting, one answer for a rejected report,
                            # leaderboard = average of all runs per world)

SCORING = dict(
    rescue=100,                 # confirmed rescue
    rescue_via_hint=50,         # extra: clue-led rescue (the team's /team/clues area held the person before the rover saw them)
    accuracy_bonus_max=20,      # linear from 20 (0 m error) to 0 (report tolerance)
    return_to_base=100,         # EndMission inside base zone
    return_requires_rescues=1,  # minimum rescues for the return bonus
    time_bonus_per_min=5,       # per full remaining minute at EndMission (only if all rescued + at base)
    false_report=-25,           # rejected report (NOT_STOPPED / no rescue confirmed here / ALREADY_RESCUED), the first 3
    false_report_after=-50,     # every rejected report from the 4th on (v1.5)
    late_report=-20,            # stayed at a survivor longer than REPORT_WINDOW_S without a confirmed rescue (once per survivor)
    idle=-10,                   # every full IDLE_LIMIT_S without moving IDLE_MOVE_M
    collision=-10,              # new contact with a solid object (1 s debounce), again per 10 s of contact
    collision_episode_max=-50,  # at most this much per contact episode with one model (v1.5)
    survivor_contact=-50,       # robot touches a human figure: a person OR a mannequin, same price and text (v1.5)
    fire_damage_per_s=-2,       # per second inside a fire hazard radius
    flip=-100,                  # robot rolled/pitched over (robot disabled)
    intervention=-75,           # manual intervention recorded by organizers
    map_quality_max=100,        # map IoU-based score, awarded at the end
    semantic_max=50,            # correctly mapped landmarks/survivors in the submitted record
)

HEALTH = dict(fire_hazard_per_s=4.0, fire_danger_per_s=15.0)
COLLISION_DEBOUNCE_S = 1.0
COLLISION_REPEAT_S = 10.0       # continuous contact with the same element counts again after this (v1.4)
SURVIVOR_CONTACT_DEBOUNCE_S = 10.0
FLIP_ANGLE_RAD = 1.0
REPORT_RATE_LIMIT_S = 3.0
FALSE_REPORTS_AT_BASE_PRICE = 3   # v1.5: the first 3 rejected reports cost false_report, later ones false_report_after
# Timing rules (rules v1.2). Mission time, i.e. simulation seconds while the mission is RUNNING. 0 switches a rule off.
REPORT_WINDOW_S = 10.0          # from "within the rescue radius with a clear line of sight" to the confirmed rescue
REPORT_RESET_S = 30.0           # time outside the zone before the report window starts again (v1.4: 5 s; v1.5: 30 s,
                                # and only time actually inside the zone counts)
IDLE_LIMIT_S = 60.0             # longest the rover may go without moving IDLE_MOVE_M
IDLE_MOVE_M = 0.5
TIME_WARNINGS_S = (300.0, 120.0, 60.0)
# Clue-led rescue (rules v1.3, v1.5). The +50 is paid only when the team's own /team/clues entry for the clue was
# SEARCHING with a search area that holds the clue's person, published while the rover could not see that
# person yet (radius <= 8 m; v1.6: at most 1 centre move per clue). The area that counts is the last one published before the rover first saw the person
# (clear line of sight within CLUE_SEEN_RANGE_M) after the clue was released.
CLUE_MAX_SEARCH_RADIUS_M = 8.0   # a larger search_radius_m does not count (a marker clue is good to ~2.5 m)
CLUE_MAX_MOVES = 1               # the centre may jump (> CLUE_MOVE_M) at most this often per clue; more forfeits the +50
                                 # (v1.6: one correction; it was 3, which let an area leapfrog ahead of the rover)
CLUE_MOVE_M = 3.0                # a centre change smaller than this is a refinement, not a move
CLUE_AREA_SLACK_M = 1.0          # the person may be this far outside the search circle
CLUE_SEEN_RANGE_M = 60.0         # "the rover could see the person": clear line of sight within this range, the sensors'
                                 # reach (v1.6; 30 m in v1.5, 15 m before: a far sighting could be posted as the area)
CLUE_SEEN_BEFORE_RELEASE_M = 8.0 # v1.5: in clear view this close BEFORE the clue's release = already found: no +50
# v1.5: the search area is read in the fixed start frame (map = start pose), like the map and the record; the
# team's own map->base_link is not used (it is published by the team). The +50 is added at the end of the
# mission (CLUE_BONUS), so the referee never tells live whether an area was right (RULES section 2).
MAP_SENSOR_RANGE_M = 60.0         # v1.5: map cells farther than this from the rover's true path, or never in its line of
MAP_VISIBLE_SLACK_M = 1.0        # sight (2-D, obstacles at lidar height 0.70-0.90 m), are left out of the map score
FIGURE_PREFIXES = ('survivor_', 'mannequin_')   # human figures: touching any of them is a SURVIVOR_CONTACT (v1.5)
# v1.6: a rejected report gets ONE answer whether nobody real is within reach, the view is blocked or the position
# is off: the reason told a team that a real person was within 2 m (a person detector for the price of a report). The
# reason stays in the organiser's reports.jsonl ("reason").
MERGED_REJECTIONS = ('NO_SURVIVOR_IN_RANGE', 'NO_LINE_OF_SIGHT', 'POSITION_MISMATCH')
MERGED_CODE = 'NO_SURVIVOR_IN_RANGE'
