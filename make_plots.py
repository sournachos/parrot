"""
make_plots.py -- renders the report figures from out/*.csv into out/*.png.
Run experiments.py first, then:  python3 make_plots.py
"""
import csv
import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from parrot_sim.can_core import Frame, encode

OUT = os.path.join(os.path.dirname(__file__), "out")

# colourblind-safe, consistent across every figure
C_ATK = "#D55E00"     # attacker (orange/red)
C_DEF = "#0072B2"     # defender / owner (blue)
C_SLOW = "#999999"    # slow SJA1000 defender (grey)
C_CHE = "#009E73"     # Chester (green)
C_THRESH = "#B00020"  # bus-off threshold

plt.rcParams.update({
    "figure.dpi": 130, "font.size": 11, "axes.grid": True,
    "grid.alpha": 0.3, "axes.spines.top": False, "axes.spines.right": False,
})


def load(name):
    with open(f"{OUT}/{name}") as f:
        return list(csv.DictReader(f))


def col(rows, key, cast=float):
    return [cast(r[key]) for r in rows]


summ = json.load(open(f"{OUT}/summary.json"))
setup = summ["setup"]
n_trials = setup["trials"]

# --- Fig 1: controller speed -- paper experiments 1 and 2 -------------------
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10, 4.2),
                               gridspec_kw={"width_ratios": [1, 2.2]})
pct = [summ["X1_sja1000"]["busoff_pct"], summ["X2_fpga"]["busoff_pct"]]
bars = ax1.bar(["SJA1000\n(31 µs)", "FPGA\n(3 µs)"], pct, color=[C_SLOW, C_DEF], width=0.6)
ax1.bar_label(bars, labels=[f"{p:.0f} %" for p in pct], padding=3)
ax1.set_ylim(0, 112)
ax1.set_ylabel(f"attacker bus-off within 1 s ({n_trials} trials)")
ax1.set_title("Defender controller speed")
for name, color, label in (("trace_sja1000.csv", C_SLOW, "SJA1000 defender"),
                           ("trace_fpga.csv", C_DEF, "FPGA defender")):
    r = load(name)
    ax2.step(col(r, "t_ms"), col(r, "attacker_tec"), where="post", color=color,
             lw=2.2, label=f"attacker TEC — {label}")
ax2.axhline(255, color=C_THRESH, ls="--", lw=1.2, label="bus-off (TEC > 255)")
ax2.axhline(127, color="#888", ls=":", lw=1, label="error-passive (TEC > 127)")
ax2.set_xlabel("time (ms)"); ax2.set_ylabel("attacker TEC")
ax2.set_title("Attacker TEC, one trial each (seed 0)")
ax2.legend(fontsize=8.5, loc="center right")
fig.tight_layout(); fig.savefig(f"{OUT}/fig1_controller_speed.png"); plt.close(fig)

# --- Fig 2: what Parrot costs the defender (FPGA trace) ----------------------
r = load("trace_fpga.csv")
fig, ax = plt.subplots(figsize=(7.2, 4.2))
ax.step(col(r, "t_ms"), col(r, "owner_tec"), where="post", color=C_DEF, lw=2.2,
        label="defender (owner) TEC")
ax.step(col(r, "t_ms"), col(r, "attacker_tec"), where="post", color=C_ATK, lw=1.4,
        alpha=0.6, label="attacker TEC")
ax.axhline(127, color="#888", ls=":", lw=1, label="error-passive (TEC > 127)")
ax.axhline(255, color=C_THRESH, ls="--", lw=1.2, label="bus-off (TEC > 255)")
ax.set_xlabel("time (ms)"); ax.set_ylabel("Transmit Error Counter")
ax.set_title("Cost to the defender (FPGA): owner hits 128, then recovers slowly")
ax.legend(fontsize=9, loc="lower right")
fig.tight_layout(); fig.savefig(f"{OUT}/fig2_defender_cost.png"); plt.close(fig)

# --- Fig 3: Chester frequency sweep -- paper experiment 3 --------------------
s = load("chester_sweep.csv")
hz = col(s, "chester_hz")
bo = col(s, "busoff_pct")
ttb = [float(x["time_to_busoff_ms_median"]) if x["time_to_busoff_ms_median"] else None for x in s]
d_len = len(encode(Frame(0x00F, b"\x00" * 7)))
a_len = len(encode(Frame(0x022, b"\x00" * 7)))
cycle_bits = d_len + 31 + a_len + 3           # Dmessage + SJA1000 turnaround + ADmessage + IFS
f_pred = setup["bitrate_bps"] / cycle_bits
fig, ax = plt.subplots(figsize=(7.6, 4.4))
ax.plot(hz, bo, "o-", color=C_CHE, lw=2.2, ms=6, label="attacker bus-off within 1 s")
ax.axvline(f_pred, color="#555", ls="--", lw=1.1)
ax.text(f_pred, 52, f"  one ADmessage per\n  Dmessage cycle\n  ≈ {f_pred:.0f} Hz", fontsize=8.5,
        color="#333", va="center")
ax.set_xlabel("Chester ADmessage frequency (Hz)")
ax.set_ylabel(f"bus-off % ({n_trials} trials, SJA1000 defender)")
ax.set_ylim(-4, 108)
ax2 = ax.twinx()
pts = [(h, t) for h, t in zip(hz, ttb) if t is not None]
ax2.plot(*zip(*pts), "s:", color=C_ATK, ms=5, lw=1.4, label="median time to bus-off")
ax2.set_ylabel("median time to bus-off (ms)", color=C_ATK)
ax2.tick_params(axis="y", colors=C_ATK)
ax2.spines["right"].set_visible(True); ax2.grid(False)
ax2.set_ylim(0, max(t for _, t in pts) * 1.15)
h1, l1 = ax.get_legend_handles_labels(); h2, l2 = ax2.get_legend_handles_labels()
ax.legend(h1 + h2, l1 + l2, fontsize=9, loc="upper left")
ax.set_title("Chester rescues a slow defender above a sharp threshold")
fig.tight_layout(); fig.savefig(f"{OUT}/fig3_chester_sweep.png"); plt.close(fig)

# --- Fig 4: latency of lower-priority traffic (custom experiment) ------------
lat = load("latency.csv")
scen = list(dict.fromkeys(x["scenario"] for x in lat))
ecus = list(dict.fromkeys(x["ecu"] for x in lat))
labels = {"no_attack": "no attack", "attack_no_defense": "attack,\nno defense",
          "parrot_fpga": "Parrot\n(FPGA)",
          "parrot_sja1000_chester_4khz": "SJA1000 +\nChester 4 kHz",
          "parrot_sja1000_chester_8khz": "SJA1000 +\nChester 8 kHz"}
colors = ["#56B4E9", "#E69F00", "#CC79A7"]
fig, ax = plt.subplots(figsize=(8.6, 4.4))
w = 0.26
for k, ecu in enumerate(ecus):
    vals = [float(next(x for x in lat if x["scenario"] == sc and x["ecu"] == ecu)["max_us"]) / 1000
            for sc in scen]
    period = next(x for x in lat if x["ecu"] == ecu)["period_ms"]
    xs = [i + (k - 1) * w for i in range(len(scen))]
    ax.bar(xs, [v if v > 0 else float("nan") for v in vals], width=w, color=colors[k],
           label=f"{ecu} (period {float(period):g} ms)")
    for x, v in zip(xs, vals):
        if v == 0:                      # never queued: nothing to draw on a log axis
            ax.text(x, 0.012, "0", ha="center", va="bottom", fontsize=8.5, color="#444")
ax.set_yscale("log")
ax.set_ylim(0.01, 200)
ax.set_xticks(range(len(scen))); ax.set_xticklabels([labels[sc] for sc in scen], fontsize=9)
ax.set_ylabel("worst-case queuing delay (ms, log)")
ax.set_title("Parrot's bursts delay every lower-priority message")
ax.legend(fontsize=8.5, loc="upper left")
fig.tight_layout(); fig.savefig(f"{OUT}/fig4_latency.png"); plt.close(fig)

# --- Fig 5: Algorithm 1 burst length ND vs attack period --------------------
nd_rows = load("burst_nd.csv")
nds = sorted({int(x["burst_nd"]) for x in nd_rows})
periods = sorted({float(x["attack_period_ms"]) for x in nd_rows})
cell = {(int(x["burst_nd"]), float(x["attack_period_ms"])): x for x in nd_rows}
fig, ax = plt.subplots(figsize=(7.2, 3.9))
for i, nd in enumerate(nds):
    for j, per in enumerate(periods):
        x = cell[(nd, per)]
        ok = x["attacker_busoff"] == "True"
        ax.add_patch(plt.Rectangle((j, i), 0.96, 0.92,
                     color=C_DEF if ok else C_ATK, alpha=0.85 if ok else 0.25))
        txt = (f"bus-off\n{float(x['time_to_busoff_ms']):.1f} ms" if ok
               else f"never\n{x['spoofs_landed']} spoofs")
        ax.text(j + 0.48, i + 0.46, txt, ha="center", va="center", fontsize=8.5,
                color="white" if ok else "#7a2e00")
ax.set_xlim(0, len(periods)); ax.set_ylim(0, len(nds))
ax.set_xticks([j + 0.48 for j in range(len(periods))])
ax.set_xticklabels([f"{p:g} ms" for p in periods], fontsize=9)
ax.set_yticks([i + 0.46 for i in range(len(nds))])
ax.set_yticklabels([f"ND = {nd}" for nd in nds])
ax.set_xlabel("attacker injection period (FPGA defender, 1 Mbit/s, 1 s)")
ax.set_title("Burst length ND must outlast the attack period")
ax.grid(False)
for side in ("left", "bottom"):
    ax.spines[side].set_visible(False)
ax.tick_params(length=0)
fig.tight_layout(); fig.savefig(f"{OUT}/fig5_burst_nd.png"); plt.close(fig)

print("wrote:")
for f in sorted(os.listdir(OUT)):
    if f.endswith(".png"):
        print("  out/" + f)
