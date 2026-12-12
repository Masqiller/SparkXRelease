"""End-of-mission evaluation: map quality vs ground truth, semantic record accuracy, trajectory stats."""
import math

import numpy as np


def visible_mask(trajectory, rows, gt_origin, gt_res, shape, rmax=60.0, slack=1.0, rays=1440):
    """v1.5: ground-truth cells the rover could have sensed from its TRUE path: 2-D rays out to the
    lidar's range from a pose every 1 m of travel or 30 deg of turn, stopped by the first box at lidar height
    (0.70-0.90 m; the lidar sits at 0.78 m and sees over lower rubble), the obstacle cell included; grown by
    `slack` metres for a team's own position error."""
    from scipy.ndimage import distance_transform_edt
    from sparkx_worlds.geometry import rasterize_boxes
    block = rasterize_boxes(rows, gt_origin, gt_res, shape, 0.70, 0.90).astype(bool)
    ny, nx = shape
    vis = np.zeros(shape, bool)
    pts, last = [], None
    for _, x, y, yaw in trajectory:
        if last is None or math.hypot(x - last[0], y - last[1]) >= 1.0 or \
                abs((yaw - last[2] + math.pi) % (2 * math.pi) - math.pi) >= math.radians(30):
            pts.append((x, y))
            last = (x, y, yaw)
    ang = np.linspace(0, 2 * math.pi, rays, endpoint=False)
    rr = np.arange(0.0, rmax, gt_res)
    ca, sa = np.cos(ang)[:, None], np.sin(ang)[:, None]
    cols = np.arange(len(rr))[None, :]
    for x, y in pts:
        ii = np.floor((x + ca * rr[None, :] - gt_origin[0]) / gt_res).astype(int)
        jj = np.floor((y + sa * rr[None, :] - gt_origin[1]) / gt_res).astype(int)
        inside = (ii >= 0) & (jj >= 0) & (ii < nx) & (jj < ny)
        hit = np.zeros(ii.shape, bool)
        hit[inside] = block[jj[inside], ii[inside]]
        first = np.where(hit.any(axis=1), hit.argmax(axis=1), hit.shape[1] - 1)
        keep = (cols <= first[:, None]) & inside
        vis[jj[keep], ii[keep]] = True
    if not vis.any():
        return vis
    return distance_transform_edt(~vis) * gt_res <= slack


MAP_CHUNK_CELLS = 1_000_000      # team map cells handled at a time: scoring the largest allowed map
#                                  (16 million cells) then needs tens of MB instead of about 1.5 GB


def evaluate_map(grid_msg, ref, map_to_world, visible=None):
    """grid_msg: nav_msgs/OccupancyGrid (team map frame). Returns dict with IoU/coverage and score 0..1.
    visible (v1.5): boolean ground-truth grid of cells the rover could have sensed; team cells outside it are left
    out of the score (no credit, no penalty). None = every cell counts (v1.4).
    The team's grid is read in bands of rows (MAP_CHUNK_CELLS): every number below is a count or a set of ground-truth
    cells, so the result is the same as for the whole grid at once, whatever the size of the map."""
    if grid_msg is None or grid_msg.info.width == 0:
        return dict(score=0.0, note='no map')
    from scipy.ndimage import binary_dilation
    info = grid_msg.info
    data = np.asarray(grid_msg.data, np.int16).reshape(info.height, info.width)
    oq = info.origin.orientation
    oyaw = math.atan2(2 * (oq.w * oq.z + oq.x * oq.y), 1 - 2 * (oq.y ** 2 + oq.z ** 2))
    c, s = math.cos(oyaw), math.sin(oyaw)
    gt_occ = ref.gt_occ.astype(bool)
    gt_occ_tol = binary_dilation(gt_occ, iterations=3)          # 0.3 m tolerance
    reach = ref.gt_reach.astype(bool)
    # free space is right where the rover could really go (reachable ground, grown by 0.5 m so free cells
    # next to walls still count); "free" inside buildings or outside the arena is wrong (v1.4)
    free_ok_grid = binary_dilation(reach, iterations=5) & ~binary_dilation(gt_occ, iterations=1)
    seen = np.zeros_like(reach)                # ground-truth cells the team mapped as free
    team_occ_grid = np.zeros_like(reach)       # ground-truth cells the team mapped as occupied
    known = dropped = outside_free = cells = tp = fp = free_ok = free_n = 0
    band = max(1, MAP_CHUNK_CELLS // info.width)
    for r0 in range(0, info.height, band):
        jj, ii = np.nonzero(data[r0:r0 + band] >= 0)
        if len(jj) == 0:
            continue
        jj += r0
        known += len(jj)
        lx = (ii + 0.5) * info.resolution
        ly = (jj + 0.5) * info.resolution
        mx = info.origin.position.x + c * lx - s * ly
        my = info.origin.position.y + s * lx + c * ly
        wx, wy = map_to_world(mx, my)
        occ_team = data[jj, ii] >= 65
        gi = np.floor((wx - ref.gt_origin[0]) / ref.gt_res).astype(int)
        gj = np.floor((wy - ref.gt_origin[1]) / ref.gt_res).astype(int)
        ok = (gi >= 0) & (gj >= 0) & (gi < ref.gt_occ.shape[1]) & (gj < ref.gt_occ.shape[0])
        if visible is not None:
            # v1.5: only what the rover could really have sensed counts; outside the arena it never could
            seen_ok = np.zeros_like(ok)
            seen_ok[ok] = visible[gj[ok], gi[ok]]
            dropped += int((~seen_ok).sum())
            ok = seen_ok
        else:
            outside_free += int((~occ_team & ~ok).sum())         # "free" claimed outside the arena: wrong (v1.4)
        gi, gj, occ_team = gi[ok], gj[ok], occ_team[ok]
        if len(gi) == 0:
            continue
        cells += len(gi)
        tp += int((occ_team & gt_occ_tol[gj, gi]).sum())
        fp += int((occ_team & ~gt_occ_tol[gj, gi]).sum())
        free_team = ~occ_team
        free_ok += int((free_team & free_ok_grid[gj, gi]).sum())
        free_n += int(free_team.sum())
        seen[gj[free_team], gi[free_team]] = True
        team_occ_grid[gj[occ_team], gi[occ_team]] = True
    if known == 0:
        return dict(score=0.0, note='empty map')
    if cells == 0:
        return dict(score=0.0, note='no map cell where the rover could have sensed', cells_dropped=dropped)
    precision_occ = tp / max(1, tp + fp)
    precision_free = free_ok / max(1, free_n + outside_free)
    seen_d = binary_dilation(seen, iterations=2)
    coverage = (seen_d & reach).sum() / max(1, reach.sum())
    # walls next to the space you mapped as free must be on your map too (v1.4): a map that is all
    # "free" plus one wall cell no longer scores
    border = gt_occ & binary_dilation(seen, iterations=3)
    recall_occ = (border & binary_dilation(team_occ_grid, iterations=3)).sum() / max(1, border.sum())
    f1_occ = 2 * precision_occ * recall_occ / max(1e-9, precision_occ + recall_occ)
    score = coverage * f1_occ * precision_free
    out = dict(score=float(score), coverage=float(coverage), precision_occupied=float(precision_occ),
               recall_occupied=float(recall_occ),
               precision_free=float(precision_free), cells=int(cells))
    if visible is not None:
        out.update(cells_dropped=dropped, visible_m2=round(float(visible.sum()) * ref.gt_res ** 2, 1))
    return out


def evaluate_semantics(objects, ref, map_to_world, tol=2.0):
    """objects: list of dicts(object_class, color, label, x, y, status). Returns score 0..1 and details.
    v1.4: an object that matches a real thing the clues do not use (another landmark, a numbered marker)
    is neutral instead of false, and false objects cost in full (score x precision).
    v1.5: each landmark is decided by the FIRST object of its class within reach: its colour (when
    the landmark has one) and its text (a sign's label) must be right, a wrong one is false, a missing one neutral;
    later objects at the same landmark are neutral. A real fire, or a person listed again near a person already
    counted, is neutral. Every object's verdict is returned in 'objects' for the evaluator (F4)."""
    lms = [lm for lm in ref.sc['landmarks'] if lm.get('unique')]
    others = [lm for lm in ref.sc['landmarks'] if not lm.get('unique')]
    markers = ref.sc.get('markers') or []
    fires = ref.sc.get('fires') or []
    surv = list(ref.survivors.values())
    hits_lm, hits_sv, false, neutral = 0, 0, 0, 0
    used = set()
    verdicts = []

    def near_lm(lm, o, wx, wy):
        return lm['cls'] == o['object_class'] and math.hypot(lm['x'] - wx, lm['y'] - wy) <= tol + 0.5 * max(lm['size'][:2])

    def attributes(lm, o):
        """'hit', 'false' (a wrong colour or text) or 'neutral' (one missing)."""
        out = 'hit'
        for want, got in ((lm.get('color') or '', (o.get('color') or '').strip().lower()),
                          ((lm.get('label') or '').upper(), (o.get('label') or '').strip().upper())):
            if not want:
                continue
            if not got:
                out = 'neutral'
            elif got != want.lower() and got != want:
                return 'false'
        return out

    for o in objects:
        wx, wy = map_to_world(o['x'], o['y'])
        cls = o['object_class']
        verdict, ref_id = 'false', ''
        if not (math.isfinite(wx) and math.isfinite(wy)):
            pass
        elif cls == 'survivor':
            m = [s for s in surv if math.hypot(s['x'] - wx, s['y'] - wy) <= tol and s['id'] not in used]
            if m:
                used.add(m[0]['id'])
                verdict, ref_id = 'hit', m[0]['id']
            elif any(math.hypot(s['x'] - wx, s['y'] - wy) <= tol for s in surv):
                verdict = 'neutral'          # the same person listed again (v1.5)
        elif cls == 'fire':
            f = [f for f in fires if math.hypot(f['x'] - wx, f['y'] - wy) <= tol + 1.0]
            if f:
                verdict, ref_id = 'neutral', f[0]['id']     # a real fire (v1.5)
        else:
            cand = sorted((lm for lm in lms if near_lm(lm, o, wx, wy)), key=lambda lm: math.hypot(lm['x'] - wx, lm['y'] - wy))
            new = [lm for lm in cand if lm['id'] not in used]
            if new:
                used.add(new[0]['id'])       # the first object at a landmark decides it
                verdict, ref_id = attributes(new[0], o), new[0]['id']
            elif cand or any(near_lm(lm, o, wx, wy) for lm in others) or \
                    (cls == 'marker' and any(math.hypot(k['x'] - wx, k['y'] - wy) <= tol for k in markers)):
                verdict = 'neutral'          # a later object at a counted landmark, or a real object no clue uses
        if verdict == 'hit':
            if cls == 'survivor':
                hits_sv += 1
            else:
                hits_lm += 1
        elif verdict == 'neutral':
            neutral += 1
        else:
            false += 1
        if len(verdicts) < 2000:
            verdicts.append(dict(cls=cls[:40], color=(o.get('color') or '')[:20], label=(o.get('label') or '')[:40],
                                 x=round(float(o['x']), 2) if math.isfinite(o['x']) else None,
                                 y=round(float(o['y']), 2) if math.isfinite(o['y']) else None,
                                 verdict=verdict, match=ref_id))
    recall_lm = hits_lm / max(1, len(lms))
    recall_sv = hits_sv / max(1, len(surv))
    precision = (hits_lm + hits_sv) / max(1, hits_lm + hits_sv + false)
    return dict(score=float((0.5 * recall_lm + 0.5 * recall_sv) * precision),
                landmarks_found=hits_lm, landmarks_total=len(lms), survivors_mapped=hits_sv,
                survivors_total=len(surv), false_objects=false, neutral_objects=neutral, objects=verdicts)


def localization_error(samples):
    """samples: (t, (wx, wy) gt world, (tx, ty) team pose converted to world). Returns RMSE / max in m."""
    if not samples:
        return dict(rmse=-1.0, max=-1.0, n=0)
    e = np.array([math.hypot(a[0] - b[0], a[1] - b[1]) for _, a, b in samples])
    e = e[np.isfinite(e)]
    if not len(e):
        return dict(rmse=-1.0, max=-1.0, n=0)
    return dict(rmse=float(np.sqrt((e ** 2).mean())), max=float(e.max()), n=int(len(e)))
