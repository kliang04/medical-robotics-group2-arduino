"""Plot completed, read-only Fusion configuration samples; never imports adsk.

Input: setup.json, axial_scan.json, angular_scan.json, grid_00..07.json,
       boundaries.json. Optional recommended_domain.json schema:
       {"s_mm": [low, high], "theta_deg": [low, high], "label": "..."}
All output and matplotlib caches stay beside this script.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
from collections import Counter
from pathlib import Path

OUT = Path(__file__).resolve().parent
os.environ["MPLCONFIGDIR"] = str(OUT / ".mplconfig")

STATUS = [
    "carriage collision", "internal rotation collision", "external collision",
    "outside conservative engagement", "clear sampled pose",
]
LABEL = {
    STATUS[0]: "直线运动组碰撞",
    STATUS[1]: "旋转组内部碰撞",
    STATUS[2]: "旋转组与固定件碰撞",
    STATUS[3]: "超出保守啮合范围",
    STATUS[4]: "该样点通过已执行检查",
}
COLOR = {
    STATUS[0]: "#B64C50", STATUS[1]: "#8365A7", STATUS[2]: "#DD9B20",
    STATUS[3]: "#9099A4", STATUS[4]: "#23866D",
}


def read(name):
    return json.loads((OUT / name).read_text(encoding="utf-8-sig"))


def signature(contacts):
    return sorted((x["a"], x["b"], round(x["volume_mm3"], 7)) for x in contacts)


def load_and_validate():
    names = ["setup.json", "axial_scan.json", "angular_scan.json", "boundaries.json"]
    names += [f"grid_{i:02d}.json" for i in range(8)]
    missing = [name for name in names if not (OUT / name).is_file()]
    if missing:
        raise SystemExit("Waiting for completed input files: " + ", ".join(missing))
    setup, boundaries = read("setup.json"), read("boundaries.json")
    assert setup["file"]["version"] == 7, "Unexpected assembly version"
    svals, angles = list(range(-70, 61, 5)), list(range(-180, 181, 5))
    axial = {r["s_mm"]: r["contacts"] for r in read("axial_scan.json")}
    angular = {r["theta_deg"]: r["contacts"] for r in read("angular_scan.json")}
    assert set(axial) == set(range(-80, 81))
    assert set(angular) == set(range(-180, 181))
    rows, seen = [], set()
    for chunk in range(8):
        items = read(f"grid_{chunk:02d}.json")
        expected = {(s, a) for a in angles[chunk*10:(chunk+1)*10] for s in svals}
        assert len(items) == len(expected), (chunk, "incomplete chunk")
        keys = {(r["s_mm"], r["theta_deg"]) for r in items}
        assert keys == expected and not (keys & seen), (chunk, "coordinate mismatch")
        seen |= keys
        rows.extend(items)
    assert len(rows) == 1971 and len(seen) == 1971
    lo, hi = setup["conservative_engagement_s_mm"]
    for row in rows:
        sv, angle, status = row["s_mm"], row["theta_deg"], row["status"]
        assert status in STATUS
        assert all(math.isfinite(c["volume_mm3"]) and c["volume_mm3"] > 0.001 for c in row["contacts"])
        lc, ac = axial[sv], angular[angle]
        if lc:
            assert status == STATUS[0]
            assert signature(row["contacts"]) == signature(lc + ac)
        elif ac:
            assert status == STATUS[1]
            assert signature(row["contacts"]) == signature(ac)
        elif row["contacts"]:
            assert status == STATUS[2]
        else:
            assert status == (STATUS[4] if lo <= sv <= hi else STATUS[3])
    assert set(boundaries) >= {"linear", "internal_rotation", "external_by_angle"}
    assert {x["theta_deg"] for x in boundaries["external_by_angle"]} == set(range(-60, 61, 5))
    brackets = boundaries["linear"] + boundaries["internal_rotation"]
    brackets += [b for r in boundaries["external_by_angle"] for b in r["changes"]]
    for b in brackets:
        assert 0 <= b["high"] - b["low"] <= 0.00500001
        assert b["low_colliding"] != b["high_colliding"]
        assert bool(b["low_contacts"]) == b["low_colliding"]
        assert bool(b["high_contacts"]) == b["high_colliding"]
    domain = read("recommended_domain.json") if (OUT / "recommended_domain.json").is_file() else None
    domain_report = None
    if domain:
        if "s_mm" not in domain:
            domain = dict(domain, s_mm=[domain["s_min_mm"], domain["s_max_mm"]],
                          theta_deg=[domain["theta_min_deg"], domain["theta_max_deg"]])
        if "verified" in domain:
            assert domain["verified"], "Candidate envelope has not passed; do not publish final plot"
            envelope = read("conservative_domain.json")
            assert envelope["verified"]
            assert envelope["travel_mm"] == domain["s_mm"]
            assert envelope["angle_deg"] == domain["theta_deg"]
            names.append("conservative_domain.json")
            domain.setdefault("label", "几何包络检查域＊")
        sl, sh = domain["s_mm"]
        al, ah = domain["theta_deg"]
        assert -70 <= sl <= sh <= 60 and -180 <= al <= ah <= 180
        selected = [r for r in rows if sl <= r["s_mm"] <= sh and al <= r["theta_deg"] <= ah]
        assert selected, "Recommended region contains no grid samples"
        domain_report = dict(domain=domain, sampled_points=len(selected),
                             statuses=dict(Counter(r["status"] for r in selected)))
        assert all(r["status"] == STATUS[4] for r in selected), "Recommended region includes a failed grid sample"
        names.append("recommended_domain.json")
    report = dict(
        verified=True, assembly=setup["file"], count=len(rows),
        theta_deg=dict(min=-180, max=180, step=5, count=73),
        s_mm=dict(min=-70, max=60, step=5, count=27),
        statuses=dict(Counter(r["status"] for r in rows)),
        independent_crosschecks=["unique complete 73 x 27 grid", "axial and angular scan coverage",
            "status precedence and contact consistency", "engagement-only labels", "boundary bracket width"],
        conservative_engagement_s_mm=[lo, hi], recommended_region=domain_report,
        scope="Discrete samples only. Not a continuous or complete mechanism safety certification.",
        notes=["Grid status uses first applicable category; simultaneous causes can be hidden by precedence.",
               "External checks are skipped when a carriage or internal-rotation collision is already present.",
               "Height is saved model tip Z=0. Manual lifting is not included in this grid.",
               "Negative and positive 180 degrees are equivalent orientations, shown at both ends."],
        sha256={name: hashlib.sha256((OUT / name).read_bytes()).hexdigest() for name in names},
    )
    return setup, rows, domain, report


def render(setup, rows, domain, report):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.patches import Rectangle
    from matplotlib.font_manager import FontProperties

    font = Path("C:/Windows/Fonts/msyh.ttc")
    assert font.is_file(), "Chinese plot font unavailable"
    fp = FontProperties(fname=str(font))
    plt.rcParams.update({"font.family": fp.get_name(), "axes.unicode_minus": False,
        "font.size": 10, "axes.titlesize": 15, "axes.labelsize": 11,
        "svg.fonttype": "path", "pdf.fonttype": 42})
    fig = plt.figure(figsize=(13.8, 8.4), facecolor="white")
    ax = fig.add_axes([0.075, 0.235, 0.69, 0.62])
    fig.text(0.075, 0.935, "V7 配置空间：直线行程与摆臂角度", fontsize=19, weight="bold")
    fig.text(0.075, 0.895, "5 mm × 5° 离散网格 · 1,971 个配置样点 · 保存姿态为 s=0、θ=0", color="#444444")
    for status in STATUS:
        chosen = [r for r in rows if r["status"] == status]
        if chosen:
            ax.scatter([r["theta_deg"] for r in chosen], [r["s_mm"] for r in chosen],
                       s=21, marker="s", c=COLOR[status], linewidths=0, zorder=3)
    lo, hi = setup["conservative_engagement_s_mm"]
    for value in [lo, hi]:
        ax.axhline(value, color="#414B55", linewidth=0.9, linestyle=(0, (4, 4)), zorder=2)
    ax.plot([0], [0], marker="o", markersize=9, markerfacecolor="none", markeredgecolor="#121820",
            markeredgewidth=1.4, zorder=7)
    if domain:
        sl, sh = domain["s_mm"]
        al, ah = domain["theta_deg"]
        ax.add_patch(Rectangle((al, sl), ah-al, sh-sl, fill=False, edgecolor="#1460BC",
                               linewidth=2.0, zorder=6))
    ax.set(xlim=(-182.8, 182.8), ylim=(-72.5, 62.5),
           xlabel="摆臂角度 θ (°) · 绕世界 +Z；保存姿态指向 −Y",
           ylabel="直线行程 s (mm) · 相对保存姿态，世界 +Y")
    ax.set_xticks(range(-180, 181, 30))
    ax.set_yticks(range(-70, 61, 10))
    ax.grid(color="#E9ECEF", linewidth=0.65, zorder=0)
    ax.spines[["top", "right"]].set_visible(False)
    handles = [Line2D([], [], marker="s", markersize=8, color=COLOR[k], linestyle="None",
               label=f"{LABEL[k]}\n{report['statuses'].get(k, 0):,} 个样点") for k in STATUS]
    handles += [Line2D([], [], color="#414B55", linestyle="--", linewidth=1,
                     label="保守啮合行程界限"),
                Line2D([], [], color="#121820", marker="o", markerfacecolor="none", linestyle="None",
                     label="保存姿态 (0, 0)")]
    if domain:
        sl, sh = domain["s_mm"]
        al, ah = domain["theta_deg"]
        handles.append(Line2D([], [], color="#1460BC", linewidth=2,
                      label=domain.get("label", "建议进一步验证域") +
                            f"\n{sl:g} ≤ s ≤ {sh:g} mm\n{al:g}° ≤ θ ≤ {ah:g}°"))
    legend = fig.legend(handles=handles, loc="upper left", bbox_to_anchor=(0.785, 0.866),
                        frameon=False, fontsize=9.3, handletextpad=0.8, labelspacing=1.15)
    for text in legend.get_texts():
        text.set_linespacing(1.55)
    fig.text(0.797, 0.225, f"保守啮合范围\n{lo:.3f} ≤ s ≤ {hi:.3f} mm\n\n布尔相交体积阈值\n> 0.001 mm³", fontsize=9.2,
             linespacing=1.6, color="#46515C")
    fig.text(0.075, 0.145, "每个方点只代表一个配置；绿色本身不能证明点间连续安全，也不等于实物全机构安全。",
             fontsize=11, weight="bold", color="#303A43")
    fig.text(0.075, 0.105, "分类优先级：直线运动碰撞 → 内部旋转碰撞 → 外部碰撞 → 超出保守啮合 → 样点通过；优先显示一种原因。",
             fontsize=9.1, color="#5C6670")
    foot = "网格笔尖高度 Z=0；未包含手动抬笔工况。±180° 是同一姿态。"
    if domain and domain.get("verified"):
        foot += " ＊蓝框通过指定实体包络检查；不含连续齿面接触、未建模附件或实物停止余量。"
    else:
        foot += " 碰撞与啮合条件来自本次扫描定义，未作连续全机构安全验证。"
    fig.text(0.075, 0.072, foot,
             fontsize=9.1, color="#5C6670")
    for ext in ["png", "pdf", "svg"]:
        fig.savefig(OUT / f"configuration_space_v7.{ext}", dpi=190, facecolor="white")
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    setup, rows, domain, report = load_and_validate()
    if not args.validate_only:
        render(setup, rows, domain, report)
        with (OUT / "configuration_samples.csv").open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["theta_deg", "s_mm", "status", "contact_pairs"])
            w.writeheader()
            for r in sorted(rows, key=lambda x: (x["theta_deg"], x["s_mm"])):
                w.writerow({k: r[k] for k in ["theta_deg", "s_mm", "status"]} |
                           {"contact_pairs": " | ".join(f"{c['a']} / {c['b']}: {c['volume_mm3']:.6g} mm3" for c in r["contacts"])})
        (OUT / "plot_verification.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"verified": True, "points": report["count"], "statuses": report["statuses"],
                      "recommended_region": report["recommended_region"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
