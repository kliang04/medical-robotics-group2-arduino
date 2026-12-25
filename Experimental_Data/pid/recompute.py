"""Rebuild the measured window tables and offline PID simulations from public data."""
import argparse
import csv
import itertools
import math
from pathlib import Path

import numpy as np

BASE = Path(__file__).resolve().parent

RUNS = {
    "Square": ("R070", "C18", "drawing", "DONE", 2171),
    "Polyline": ("R071", "C18", "drawing", "DONE", 599),
    "Polyline hold": ("R071", "C18", 71, "DONE", 5),
    "Tracking STOP": ("R084", "C19", 19, "TRACKING", 80),
    "Long polyline hold": ("R080", "C19", 44, "DONE", 59),
    "Early point hold": ("R002", "C01", 1, "DONE", 7),
    "Prestart STOP": ("R001", "C01", None, "PRESTART_MOTION", 4),
}
FIELDS = ("board_ms", "sample_n", "seg_i", "m_a_count", "m_b_count",
          "target_a_deg", "target_b_deg", "actual_a_deg", "actual_b_deg", "pwm_a", "pwm_b")
AXES = {
    "A": dict(kp=6.5, ki=.20, kd=.08, band=2.10, quantum=2., low=78, high=95,
              speed=.9, tau=.06, friction=45., start=40., target=65.),
    "B": dict(kp=7., ki=.25, kd=.02, band=.60, quantum=360/1494, low=60, high=85,
              speed=3., tau=.045, friction=20., start=20*360/1494, target=19.8),
}
VARIANTS = ("Half Kp", "Release", "Double Kp")


def read(path):
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def write(output, name, rows):
    with (output / name).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def extract(directory, output):
    excerpts, sources = [], []
    for label, (run_id, config, section, status, expected) in RUNS.items():
        rows = read(directory / f"{run_id}.csv")
        assert {row["Config"] for row in rows} == {config}
        terminals = [r for r in rows if r["event"] in ("DONE", "STOP")]
        assert (terminals[-1]["reason"] or terminals[-1]["event"]) == status
        plans = {r["seg_i"]: r["reason"] for r in rows if r["row_kind"] == "PLAN" and r["seg_i"]}
        samples = [r for r in rows if r["row_kind"] == "SAMPLE" and r["mode"] == "RUN"]
        if section == "drawing":
            samples = [r for r in samples if plans.get(r["seg_i"]) == ""]
        elif section is not None:
            samples = [r for r in samples if r["seg_i"] == str(section)]
            groups = itertools.groupby(samples, lambda r: (r["target_a_deg"], r["target_b_deg"]))
            samples = max((list(group) for _, group in groups), key=len)
        assert len(samples) == expected
        excerpts.extend(dict(window=label, run_id=run_id, **{key: r[key] for key in FIELDS}) for r in samples)
        sources.append(dict(window=label, run_id=run_id, config_alias=config, outcome=status,
                            sample_n_first=samples[0]["sample_n"], sample_n_last=samples[-1]["sample_n"],
                            run_seconds_before_window=(int(samples[0]["board_ms"]) -
                                int(next(r for r in rows if r["mode"] == "RUN")["board_ms"]))/1000))
    write(output, "measured_samples.csv", excerpts)
    write(output, "measured_sources.csv", sources)


def settling(t, error, band, min_dwell):
    """First recorded entry after last excursion, only if enough tail is observed."""
    outside = np.flatnonzero(np.abs(error) > band + 1e-10)
    first = int(outside[-1] + 1) if len(outside) else 0
    if first >= len(t) or t[-1] - t[first] < min_dwell - 1e-10:
        return None
    return float(t[first])


def measured(output):
    rows = read(output / "measured_samples.csv")
    results, pwm_counts = [], []
    for label, (run_id, config, section, status, expected) in RUNS.items():
        data = [r for r in rows if r["window"] == label and r["run_id"] == run_id]
        t = np.array([int(r["board_ms"]) for r in data])
        dn = np.diff([int(r["sample_n"]) for r in data])
        assert len(t) == expected and np.all(dn == 1) and np.all(np.diff(t) > 0)
        t = (t - t[0])/1000
        for axis, spec in AXES.items():
            r, y, pwm = (np.array([float(d[key]) for d in data]) for key in
                         (f"target_{axis.lower()}_deg", f"actual_{axis.lower()}_deg", f"pwm_{axis.lower()}"))
            error = y - r
            if config in ("C18","C19"):
                for magnitude,count in zip(*np.unique(abs(pwm).astype(int), return_counts=True)):
                    pwm_counts.append(dict(window=label, config_alias=config, axis=axis,
                                           magnitude_pwm=magnitude, frames=count))
            fixed = section not in ("drawing", None)
            results.append(dict(window=label, config_alias=config, outcome=status, axis=axis,
                                n=len(t), span_s=t[-1], median_step_ms=np.median(np.diff(t))*1000,
                                max_step_ms=max(np.diff(t))*1000, target_min_deg=min(r), target_max_deg=max(r),
                                actual_min_deg=min(y), actual_max_deg=max(y),
                                rms_deg=np.sqrt(np.mean(error**2)), peak_abs_deg=max(abs(error)),
                                last_error_deg=error[-1], tail_mean_deg=np.mean(error[t >= t[-1]-.5]),
                                tail_pp_deg=np.ptp(error[t >= t[-1]-.5]),
                                outside_release_band_n=np.count_nonzero(abs(error)>spec["band"]+1e-10),
                                hold_band_time_s=settling(t,error,spec["band"],.5) if fixed else None,
                                zero_pwm_n=np.count_nonzero(pwm == 0), max_abs_pwm=max(abs(pwm))))
    write(output, "measured_summary.csv", results)
    write(output, "measured_pwm_distribution.csv", pwm_counts)


def bins(value, quantum):
    return math.floor(value/quantum + .5)*quantum


def plant_coefficients(dt, tau, speed):
    decay = math.exp(-dt/tau)
    pv = tau*(1-decay)
    return decay, pv, speed*(dt-pv), speed*(1-decay)


def poles(spec, kp, dt, tau, speed):
    # State [angle deviation, velocity, previous measured angle deviation, integral].
    a, b, c, d = plant_coefficients(dt, tau, speed)
    command = np.array([-kp-spec["ki"]*dt-spec["kd"]/dt, 0, spec["kd"]/dt, 1])
    matrix = np.array([[1,b,0,0], [0,a,0,0], [1,0,0,0], [-spec["ki"]*dt,0,0,1]])
    matrix += np.outer([c,d,0,0], command)
    return np.linalg.eigvals(matrix)


def simulate(axis, variant, dt=.005, speed_scale=1., tau_scale=1., friction_delta=0.):
    spec = AXES[axis]
    kp = spec["kp"] * (.5, 1., 2.)[variant]
    tau, speed = spec["tau"]*tau_scale, spec["speed"]*speed_scale
    friction = spec["friction"] + friction_delta
    a, b, c, d = plant_coefficients(dt,tau,speed)
    t = np.arange(round(4/dt)+1)*dt
    theta, velocity, integral = spec["start"], 0., 0.
    previous = bins(theta,spec["quantum"])
    target = spec["target"]
    last_a, stuck_ms, kick_ms = previous, 0, 0
    trace = []
    for seconds in t:
        now_ms = round(seconds*1000)
        y = bins(theta,spec["quantum"])
        error = target-y
        u, pwm = 0., 0
        if abs(error) > spec["band"]+1e-10:
            integral = min(10., max(-10., integral+spec["ki"]*dt*error))
            u = kp*error+integral-spec["kd"]*(y-previous)/dt
            if error*u > 0:
                pwm = int(math.copysign(min(spec["high"], max(spec["low"],int(abs(u)))),error))
        else:
            integral = 0.
        previous = y
        # Interior of assumed calibrated travel [0,120] deg; no case hits a limit.
        assert 0 < y < 120
        if axis == "A":
            if not pwm or y != last_a:
                last_a, stuck_ms, kick_ms = y, now_ms, 0
            else:
                if now_ms-stuck_ms >= 60:
                    stuck_ms, kick_ms = now_ms+80, now_ms+25
                if now_ms < stuck_ms and now_ms < kick_ms:
                    pwm = int(math.copysign(135,pwm))
        trace.append((seconds,y,theta,pwm,u))
        effective = math.copysign(max(0.,abs(pwm)-friction),pwm)
        theta, velocity = theta+b*velocity+c*effective, a*velocity+d*effective
    data = np.array(trace)
    t,y,theta,pwm,u = data.T
    error = y-target
    tail = t >= 3.5-1e-10
    eig = poles(spec,kp,dt,tau,speed)
    summary = dict(axis=axis, variant=VARIANTS[variant], kp=kp, ki=spec["ki"], kd=spec["kd"],
                   dt_s=dt, speed_deg_s_per_pwm=speed, tau_s=tau, friction_pwm=friction,
                   start_deg=spec["start"], target_deg=target, n=len(t), rms_deg=np.sqrt(np.mean(error**2)),
                   peak_abs_deg=max(abs(error)), overshoot_deg=max(0.,max(error)),
                   tail_mean_deg=np.mean(error[tail]), tail_max_abs_deg=max(abs(error[tail])),
                   tail_pp_deg=np.ptp(error[tail]), last_error_deg=error[-1],
                   tail_true_mean_deg=np.mean(theta[tail]-target), tail_true_pp_deg=np.ptp(theta[tail]),
                   settle_s=settling(t,error,spec["band"],.5), max_abs_pwm=max(abs(pwm)),
                   min_pwm_n=np.count_nonzero(abs(pwm)==spec["low"]),
                   max_pwm_n=np.count_nonzero(abs(pwm)==spec["high"]),
                   boost_n=np.count_nonzero(abs(pwm)==135),
                   ideal_rho=max(abs(eig)), ideal_poles=" ".join(str(z) for z in eig))
    return summary, data


def offline(output):
    nominal, series, sensitivity = [], [], []
    for axis in AXES:
        for variant in range(len(VARIANTS)):
            result, trace = simulate(axis, variant)
            nominal.append(result)
            prefix = dict(axis=axis, variant=VARIANTS[variant])
            series.extend(dict(**prefix,t_s=t,feedback_deg=y,model_angle_deg=theta,pwm=int(pwm),
                               raw_effort_pwm=u) for t,y,theta,pwm,u in trace)
            for dt,gain,lag,friction in itertools.product((.005,.010),(.6,1.,1.4),
                                                           (.5,1.,2.),(-10.,0.,10.)):
                sensitivity.append(simulate(axis,variant,dt,gain,lag,friction)[0])
    write(output, "offline_summary.csv",nominal)
    write(output, "offline_samples.csv",series)
    write(output, "offline_sensitivity.csv",sensitivity)
    aggregate = []
    for axis in AXES:
        for label in VARIANTS:
            cases = [r for r in sensitivity if r["axis"] == axis and r["variant"] == label]
            settled = [r["settle_s"] for r in cases if r["settle_s"] is not None]
            aggregate.append(dict(axis=axis, variant=label, cases=len(cases),
                                  in_band_with_dwell=len(settled),
                                  min_settle_s=min(settled), max_settle_s=max(settled),
                                  max_overshoot_deg=max(r["overshoot_deg"] for r in cases),
                                  max_tail_pp_deg=max(r["tail_pp_deg"] for r in cases)))
    write(output, "offline_sensitivity_summary.csv", aggregate)
    crossings = []
    for axis, spec in AXES.items():
        for dt, gain, lag in itertools.product((.005,.010),(.6,1.,1.4),(.5,1.,2.)):
            def radius(factor):
                return max(abs(poles(spec,spec["kp"]*factor,dt,spec["tau"]*lag,spec["speed"]*gain)))
            grid = np.geomspace(.25, 256, 280)
            transitions = [(lo,hi) for lo,hi in zip(grid[:-1],grid[1:]) if radius(lo)<1<=radius(hi)]
            assert len(transitions) == 1 and radius(.25) < 1
            lo, hi = transitions[0]
            for _ in range(40):
                mid = (lo+hi)/2
                if radius(mid) < 1:
                    lo = mid
                else:
                    hi = mid
            crossings.append(dict(axis=axis, dt_s=dt, speed_scale=gain, tau_scale=lag,
                                  first_crossing_kp_ratio=(lo+hi)/2))
    write(output, "ideal_pole_crossings.csv", crossings)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so validation remains enabled.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-runs", type=Path, default=BASE.parent / "raw")
    parser.add_argument("--output", type=Path, required=True, help="A new directory for nine CSVs")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    extract(args.raw_runs, args.output)
    measured(args.output)
    offline(args.output)
