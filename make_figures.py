"""
Draw the figures from outputs/results.json and outputs/tables/ (run run_analysis.py first).

    python make_figures.py

Figure 1  (outputs/figures/figure1.*): percent change in penalty dollars by fifth
          of county SVI and by dual-share peer group, for the replacement and the
          supplement designs, with 95% county-bootstrap intervals.
Figure S1 (figure_s1.*): mean change in payment reduction for every combination
          of SVI fifth and dual-share peer group under the replacement design.
Figure S2 (figure_s2.*): distribution of hospital-level changes under the replacement design.
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "outputs"
TAB = OUT / "tables"
FIG = OUT / "figures"

BLUE, ORANGE = "#2a78d6", "#eb6834"         # categorical slots 1 and 2 (validated as a pair)
INK, MUTED, GRID = "#0b0b0b", "#52514e", "#dddcd6"

plt.rcParams.update({
    "font.family": "sans-serif", "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
    "font.size": 8, "axes.edgecolor": MUTED, "axes.labelcolor": INK, "axes.linewidth": 0.6,
    "xtick.color": INK, "ytick.color": INK, "xtick.major.width": 0.6, "ytick.major.width": 0.6,
    "pdf.fonttype": 42, "ps.fonttype": 42, "svg.fonttype": "none", "figure.dpi": 150,
})


def save(fig, name):
    FIG.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG / f"{name}.pdf", bbox_inches="tight")
    fig.savefig(FIG / f"{name}.png", dpi=300, bbox_inches="tight", facecolor="white")
    fig.savefig(FIG / f"{name}.tif", dpi=600, bbox_inches="tight", facecolor="white",
                pil_kwargs={"compression": "tiff_lzw"})
    from PIL import Image                                   # journals ask for RGB without an alpha channel
    with Image.open(FIG / f"{name}.tif") as im:
        rgb = im.convert("RGB")
    rgb.save(FIG / f"{name}.tif", compression="tiff_lzw", dpi=(600, 600))
    plt.close(fig)


def figure1(R):
    main_svi = pd.read_csv(TAB / "main_by_svi_fifth.csv", index_col=0)
    main_dual = pd.read_csv(TAB / "main_by_dual_peer_group.csv", index_col=0)
    sup_svi = pd.read_csv(TAB / "supplement_by_svi_fifth.csv", index_col=0)
    sup_dual = pd.read_csv(TAB / "supplement_by_dual_peer_group.csv", index_col=0)
    boot_main, boot_sup = R["main_fy2026"]["bootstrap"], R["bootstrap_supplement"]

    def ci(boot, key):
        b = boot[key]
        return (np.array([b[str(k)]["net_share_own"][0] for k in range(1, 6)]) * 100,
                np.array([b[str(k)]["net_share_own"][1] for k in range(1, 6)]) * 100)

    panels = [
        ("A", "Fifth of hospitals by county Social Vulnerability Index\n(1 = least vulnerable, 5 = most vulnerable)",
         main_svi, sup_svi, "by_index_fifth"),
        ("B", "Current peer group by share of dually eligible patients\n(1 = lowest share, 5 = highest share)",
         main_dual, sup_dual, "by_dual_group"),
    ]
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 3.5), sharey=True)
    x = np.arange(1, 6)
    ends = []                                   # every interval end and point, to size the axis
    for ax, (letter, xlabel, tm, ts, key) in zip(axes, panels):
        for off, tab, boot, color, marker, face, label in [
                (-0.12, tm, boot_main, BLUE, "o", BLUE, "Replacement: fifths of county SVI"),
                (0.12, ts, boot_sup, ORANGE, "s", "white", "Supplement: each dual-share group split at its median SVI")]:
            y = tab["net_pct_of_own"].to_numpy(float)
            lo, hi = ci(boot, key)
            ends += [lo, hi, y]
            ax.vlines(x + off, lo, hi, color=color, linewidth=1.3, zorder=2)
            ax.plot(x + off, y, marker=marker, markersize=5.5, markerfacecolor=face, markeredgecolor=color,
                    markeredgewidth=1.3, linestyle="none", color=color, label=label, zorder=3)
        ax.axhline(0, color=MUTED, linewidth=0.8, zorder=1)
        ax.set_xticks(x)
        ax.set_xlim(0.5, 5.5)
        ax.set_xlabel(xlabel, fontsize=8)
        ax.yaxis.grid(True, color=GRID, linewidth=0.5)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.text(0.0, 1.03, letter, transform=ax.transAxes, fontsize=10, fontweight="bold", color=INK, va="bottom")
    axes[0].set_ylabel("Change in total penalty dollars\nfor hospitals in the group, %", fontsize=8)
    ends = np.concatenate(ends)
    y_lo = 5 * np.floor((ends.min() - 0.5) / 5)     # nearest multiples of 5 that contain every interval
    y_hi = 5 * np.ceil((ends.max() + 0.5) / 5)
    axes[0].set_ylim(y_lo - 1, y_hi + 1)
    axes[0].set_yticks(np.arange(y_lo, y_hi + 1, 5))
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", ncol=2, frameon=False, fontsize=8, bbox_to_anchor=(0.52, 1.04),
               handletextpad=0.4, columnspacing=1.6)
    fig.tight_layout(rect=(0, 0, 1, 0.95), w_pad=1.6)
    save(fig, "figure1")


def figure_s1(R):
    c = pd.read_csv(TAB / "main_cross_svi_by_dual.csv")
    val = c.pivot(index="svi_q", columns="dual_pg", values="mean_delta_pp")
    n = c.pivot(index="svi_q", columns="dual_pg", values="n")
    cmap = LinearSegmentedColormap.from_list("div", [BLUE, "#f0efec", ORANGE])
    lim = float(np.abs(val.to_numpy()).max())
    fig, ax = plt.subplots(figsize=(4.6, 3.6))
    im = ax.imshow(val.to_numpy(), cmap=cmap, norm=TwoSlopeNorm(0, -lim, lim), origin="lower", aspect="auto")
    for i in range(5):
        for j in range(5):
            label = f"{val.iloc[i, j]:+.3f}".replace("-", "−")        # true minus sign, as on the colour bar
            ax.text(j, i, f"{label}\n(n = {int(n.iloc[i, j])})", ha="center", va="center", fontsize=7, color=INK)
    ax.set_xticks(range(5), [str(k) for k in val.columns])
    ax.set_yticks(range(5), [str(k) for k in val.index])
    ax.set_xlabel("Current peer group by share of dually eligible patients\n(1 = lowest share, 5 = highest share)")
    ax.set_ylabel("Fifth of hospitals by county SVI\n(1 = least vulnerable, 5 = most vulnerable)")
    for s in ax.spines.values():
        s.set_visible(False)
    for edge in np.arange(0.5, 4, 1):          # 2-px white gaps between cells (interior edges only)
        ax.axhline(edge, color="white", linewidth=2)
        ax.axvline(edge, color="white", linewidth=2)
    ax.tick_params(which="both", length=0)
    cb = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.03)
    cb.set_label("Mean change in payment reduction, percentage points", fontsize=7)
    cb.outline.set_visible(False)
    fig.tight_layout()
    save(fig, "figure_s1")


def figure_s2(R):
    h = pd.read_csv(TAB / "hospital_level_results.csv")
    fig, ax = plt.subplots(figsize=(5.2, 3.0))
    w = 0.02                                     # bin width; edges at odd multiples of w/2, so zero is mid-bin
    lo = w * np.floor((h["delta_pp"].min() + w / 2) / w) - w / 2
    hi = w * np.ceil((h["delta_pp"].max() - w / 2) / w) + w / 2
    bins = np.arange(lo, hi + w / 4, w)
    ax.hist(h["delta_pp"], bins=bins, color=BLUE, edgecolor="white", linewidth=0.4)
    ax.axvline(0, color=MUTED, linewidth=0.8)
    ax.set_xlabel("Change in payment reduction under the replacement design, percentage points")
    ax.set_ylabel("Number of hospitals")
    ax.yaxis.grid(True, color=GRID, linewidth=0.5)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.tight_layout()
    save(fig, "figure_s2")


if __name__ == "__main__":
    R = json.loads((OUT / "results.json").read_text(encoding="utf-8"))
    figure1(R)
    figure_s1(R)
    figure_s2(R)
    print("figures written to", FIG)
