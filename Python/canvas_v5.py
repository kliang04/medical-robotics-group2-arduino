"""V5 paper coordinates, measured workspace and mechanism overlay."""
from math import cos, radians, sqrt

from kinematics import forward


def workspace(model):
    (a0, a1), (b0, b1) = model.shaft_bounds
    sweep = [b0 + (b1-b0)*i/128 for i in range(129)]
    lower = [forward((a0, b), model) for b in sweep]
    upper = [forward((a1, b), model) for b in reversed(sweep)]
    return lower + upper, (lower[-1][0], max(y for x, y in lower), min(y for x, y in upper))


def pivot(tip, model):
    dx = tip[0] + model.x_offset
    return -model.x_offset, tip[1] - model.arm_sign * sqrt(max(0, model.arm_mm**2 - dx**2))


def travel_end(plan, rows, preview, experiment, points):
    if not preview:
        marked = [r.get("reason") for r in rows if r["row_kind"] == "PLAN"]
        return max((i for i, reason in enumerate(marked)
                    if reason in ("RETURN_TO_ZERO", "APPROACH")), default=0)
    if experiment == "Return to Origin":
        return max(0, len(plan)-1)
    return sum(segment.approach for segment in preview[2])


def render(c, geometry, size, model, tip, plan, split, pending, paths, extent, mode, turns=0, travel=None):
    boundary, (pw, py0, py1) = workspace(model)
    width, height = size
    c.place_configure(width=width, height=height)
    c.delete("all")
    beam_y = -model.arm_sign * model.arm_mm * cos(radians(model.b_start_deg))
    extent = [*extent, *boundary]
    extent.extend((0, beam_y + model.joints((a, 0))[0]) for a in model.shaft_bounds[0])
    # Encoder samples must never move the camera, including before zeroing.
    outer_x = max(x for x, y in extent)
    lower_y = min(y for x, y in extent)
    xs, ys = zip(*(geometry.rotate(x,y,turns) for x,y in extent))
    left, right, low, high = min(xs), max(xs), min(ys), max(ys)
    sidebar = width >= 600 and height >= 245 and width > height * 1.1
    side = 206 if sidebar else 0
    header = 0 if sidebar else 38
    # Leave room on the physical +X edge for the top-bar direction key.
    margins = [36, 36, 36, 36]  # right, bottom, left, top
    margins[turns] = 64
    margins[(turns+1)%4] = 46
    mr, mb, ml, mt = margins
    mt += header
    scale = min(max(1, width-side-ml-mr)/max(1, right-left),
                max(1, height-mt-mb)/max(1, high-low))
    ox = (width-side+ml-mr-(left+right)*scale)/2
    oy = (height+mt-mb+(high+low)*scale)/2
    m = geometry(ox, oy, scale, turns)
    xy = m.to_pixels
    def coords(line):
        return [v for point in line for v in xy(*point)]
    def label(x, y, text, color="#475569", anchor="w", bold=False):
        c.create_text(x, y, text=text, fill=color, anchor=anchor,
                      font=("Segoe UI", 9, "bold" if bold else "normal"))
    def dot(x, y, r, color, tag):
        c.create_oval(x-r, y-r, x+r, y+r, fill=color, outline="white", width=2, tags=tag)
    ink, teal, blue, amber, red = "#33465c", "#047c73", "#195bc4", "#c45a06", "#dc2626"
    c.create_polygon(*coords(boundary), fill="#edf1f5", outline="#94a3b8", tags="workspace")
    def offset(x, y, dx, dy):
        # Offset in screen pixels along the rotated physical axes.
        u, v = xy(x,y)
        du, dv = m.rotate(dx,dy,turns)
        return u+du, v-dv

    if py1 > py0:
        rect = (*xy(0,py0), *xy(pw,py1))
        c.create_rectangle(*rect, fill="white", outline="")
        for axis, limit in enumerate((pw, py1)):
            step = 10 if scale >= 3.5 else 20
            for mm in range(step, int(limit)+1, step):
                if axis:
                    start, end = (0,mm), (pw,mm)
                    pos = offset(*start,-14,0)
                else:
                    start, end = (mm,py0), (mm,py1)
                    pos = offset(mm,0,0,-13)
                if not axis or mm >= py0:
                    c.create_line(*xy(*start), *xy(*end), fill="#e5edf1", tags="grid")
                tick = (0, mm) if axis else (mm, 0)
                delta = (-4, 0) if axis else (0, -4)
                c.create_line(*xy(*tick), *offset(*tick, *delta), fill=teal)
                label(*pos, str(mm), anchor="center")
        c.create_rectangle(*rect, outline=teal, dash=(6,4), width=2, tags="paper")
    c.create_line(ox, oy, *offset(pw,0,16,0), arrow="last", fill=teal, tags="axis_x")
    c.create_line(ox, oy, *offset(0,py1,0,16), arrow="last", fill=teal, tags="axis_y")
    label(*offset(pw,0,24,10), "+X", teal, "center", True)
    label(*offset(0,py1,0,26), "+Y", teal, "center", True)
    label(*offset(0,0,-12,-12), "0", anchor="center")
    if tip:
        # An unreferenced arm can swing past 90 degrees. Its tip alone
        # cannot determine which side of the pivot the arm is on.
        joint = (-model.x_offset, beam_y+travel) if travel is not None else pivot(tip, model)
        px, py = xy(*joint)
        tx, ty = xy(*tip)
        c.create_line(*xy(0,joint[1]), *xy(pw,joint[1]), fill="#889db2", width=5, tags="beam")
        c.create_line(px, py, tx, ty, fill=ink, width=4, tags="arm")
        dot(px, py, 6, ink, "pivot")
    if split and len(plan)>1:
        c.create_line(*coords(plan[:split+1]), fill=blue, width=2, dash=(7,4),
                      tags=("plan","approach"))
    for line, color, tag in [(plan[split:], blue, ("plan","drawing")),
                             (pending, blue, "waypoint"),
                             *((path, amber, "actual") for path in paths)]:
        if len(line)>1:
            c.create_line(*coords(line), width=3 if color==blue else 2, fill=color, tags=tag)
        elif line and tag=="actual":
            dot(*xy(*line[0]), 3, color, tag)
    for point in pending:
        dot(*xy(*point), 4, blue, "waypoint")
    if tip:
        dot(tx, ty, 7, red, "pen")
    # Attach the keys to the fixed workspace, not to the moving mechanism.
    def direction(axis, x, y, dx, dy, color):
        half = min(52, max(18, scale*pw*0.22))
        def at(distance):
            return offset(x, y, dx + (distance if axis=="B" else 0),
                          dy + (distance if axis=="A" else 0))
        c.create_line(*at(-half), *at(half), arrow="both", width=2, fill=color,
                      tags="direction_"+axis)
        for sign, suffix in ((-1,"−"), (1,"+")):
            c.create_text(*at(sign*(half+16)), text=axis+suffix, fill=color,
                          font=("Segoe UI", 9, "bold"), tags="direction_label_"+axis)

    mid_y = (lower_y + max(y for x,y in extent))/2
    direction("A", outer_x, mid_y, 26, 0, ink)
    direction("B", pw/2, lower_y, 0, -21, teal)
    c.create_text(*offset(outer_x, mid_y, 46, 0), text="Top bar (A)", fill=ink,
                  angle=90 if turns%2==0 else 0, font=("Segoe UI", 9, "bold"), tags="top_bar_label")
    if sidebar:
        x = width-side+10
        y = max(20, height/2-102)
        c.create_line(x-18, y-12, x-18, y+212, fill="#dbe3eb")
        label(x, y, f"{mode}   ·   {turns*90}°", ink, bold=True)
        label(x, y+23, f"X {tip[0]:.1f}   Y {tip[1]:.1f} mm" if tip else "Waiting for feedback")
        for i, (name, color, dash) in enumerate((
                ("Reachable workspace", "#94a3b8", ()), ("Paper  +X / +Y", teal, (6,4)),
                ("Travel", blue, (7,4)), ("Drawing", blue, ()), ("Measured", amber, ()),
                (f"{model.arm_mm:g} mm arm", ink, ()))):
            yy = y+56+i*24
            c.create_line(x, yy, x+30, yy, width=3, fill=color, dash=dash)
            label(x+39, yy, name)
        dot(x+15, y+200, 6, red, "legend_tip")
        label(x+39, y+200, "Pen tip")
    else:
        label(width/2, 10, "Reachable workspace   ·   Paper +X / +Y", anchor="center")
        label(width/2, 29, f"– – Travel    ━ Drawing    ·    {model.arm_mm:g} mm arm", ink, "center")
    return m

