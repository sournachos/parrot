"""
experiments.py -- replicates the Parrot paper's experiments on the bit-level
simulator and writes CSV/JSON into out/.

Run:  python3 experiments.py          (PARROT_TRIALS=5 for a quick run)

Setup shared by every experiment (the paper's testbed parameters):
  * 1 Mbit/s CAN, defended ID 0x00F, DLC = 7.
  * Owner ECU sends its normal 0x00F frame every 10 ms and runs Parrot
    Algorithm 1 (Second-Strike).
  * Attacker spoofs 0x00F (DLC 7) at 200 Hz with +/-10 % timing jitter
    (software-timed injector; the jitter also prevents artificial phase
    locking with Chester's period).
  * Each trial = 1 s of bus time with a seeded random phase. "Bus-off %" is
    the share of trials in which the attacker reaches bus-off within 1 s.
  * Controller speed is modelled by the minimum turnaround between a node's
    own back-to-back frames: SJA1000 ~ 31 us, FPGA ~ 3 us (= the 3-bit
    interframe space at 1 Mbit/s).

Experiments
  X1 slow defender  : Parrot on an SJA1000-class controller       (paper: 0 %)
  X2 fast defender  : Parrot on an FPGA-class controller          (paper: 100 %)
  X3 Chester sweep  : SJA1000 defender + Chester at 0.5 - 8 kHz   (paper exp. 3)
  X4 latency        : queuing delay of lower-priority ECUs during attack and
                      defense (custom critical-analysis experiment)
Supplementary
  S0 sanity         : no defense (spoofs land) / no attacker (no detections)
  S1 burst length   : Algorithm 1 burst size ND vs attack period
"""
import csv
import json
import os
import random
import statistics as st

from parrot_sim.can_core import NodeState
from parrot_sim.simulator import Attacker, Bus, Chester, EcuNode

OUT = os.path.join(os.path.dirname(__file__), "out")
os.makedirs(OUT, exist_ok=True)

BITRATE = 1_000_000
BIT_US = 1e6 / BITRATE
DEFENDED_ID = 0x00F
DLC = 7
OWNER_PAYLOAD = bytes([0x11] * DLC)
SPOOF_PAYLOAD = bytes([0xDE] * DLC)
OWNER_PERIOD_BITS = 10_000          # 10 ms
ATTACK_PERIOD_BITS = 5_000          # 5 ms -> 200 Hz
ATTACK_JITTER = 0.10
TRIAL_BITS = 1_000_000              # 1 s
N_TRIALS = int(os.environ.get("PARROT_TRIALS", "20"))

CONTROLLERS = {"SJA1000": 31.0, "FPGA": 3.0}      # min turnaround, us
CHESTER_FREQS_HZ = [500, 1000, 2000, 3000, 3500, 3750, 3900, 4000, 5000, 6000, 8000]
BACKGROUND = [("ECU_0x100", 0x100, 2_000), ("ECU_0x200", 0x200, 5_000),
              ("ECU_0x300", 0x300, 10_000)]      # name, ID, period (bits)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def write_csv(path, rows, header):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=header)
        w.writeheader()
        w.writerows(rows)


def ms(bits):
    return round(bits * BIT_US / 1000, 3)


def median(xs):
    return round(st.median(xs), 3) if xs else None


def busoff_t_ms(bus, name):
    for s in bus.log:
        if s.counters[name][2] == NodeState.BUS_OFF.value:
            return s.t_ms
    return None


def build(seed, controller=None, chester_hz=None, attacker=True,
          background=False, burst_nd=None, jitter=ATTACK_JITTER,
          attack_period=ATTACK_PERIOD_BITS):
    """One scenario. controller=None means the owner runs no defense."""
    rng = random.Random(seed)
    kw = {} if burst_nd is None else {"burst_nd": burst_nd}
    owner = EcuNode("OWNER", DEFENDED_ID, payload=OWNER_PAYLOAD,
                    period_bits=OWNER_PERIOD_BITS,
                    phase=rng.randrange(OWNER_PERIOD_BITS),
                    parrot=controller is not None,
                    min_tx_gap_us=CONTROLLERS.get(controller, 3.0), **kw)
    nodes = [owner]
    atk = None
    if attacker:
        atk = Attacker("ATTACKER", DEFENDED_ID, spoof_payload=SPOOF_PAYLOAD,
                       inject_period_bits=attack_period,
                       phase=rng.randrange(attack_period),
                       jitter=jitter, seed=seed + 1000)
        nodes.append(atk)
    chester = None
    if chester_hz:
        chester = Chester.at_frequency(chester_hz, BITRATE,
                                       protected_ids=(DEFENDED_ID,))
        nodes.append(chester)
    bg = []
    if background:
        for name, arb_id, period in BACKGROUND:
            bg.append(EcuNode(name, arb_id, payload=bytes([0x5A] * 8),
                              period_bits=period, phase=rng.randrange(period)))
        nodes += bg
    return Bus(nodes, BITRATE), owner, atk, chester, bg


def run_trial(seed, controller, chester_hz=None, stop_early=True):
    bus, owner, atk, ch, _ = build(seed, controller, chester_hz)
    bus.run(TRIAL_BITS, stop_when=(lambda: atk.bus_off) if stop_early else None)
    owner_tecs = [s.counters["OWNER"][0] for s in bus.log]
    return {
        "seed": seed,
        "controller": controller,
        "chester_hz": chester_hz or 0,
        "attacker_busoff": atk.bus_off,
        "time_to_busoff_ms": round(busoff_t_ms(bus, "ATTACKER") or -1, 3),
        "spoofs_landed": bus.spoof_success,
        "detections": owner.detections,
        "owner_peak_tec": max(owner_tecs) if owner_tecs else 0,
        "owner_busoff": owner.bus_off,
        "chester_admessages": ch.admessages_sent if ch else 0,
    }


def aggregate(rows):
    t = [r["time_to_busoff_ms"] for r in rows if r["attacker_busoff"]]
    return {
        "trials": len(rows),
        "busoff_pct": round(100.0 * len(t) / len(rows), 1),
        "time_to_busoff_ms": {"min": min(t) if t else None, "median": median(t),
                              "max": max(t) if t else None},
        "spoofs_landed_median": median([r["spoofs_landed"] for r in rows]),
        "detections_median": median([r["detections"] for r in rows]),
        "owner_peak_tec_max": max(r["owner_peak_tec"] for r in rows),
        "owner_busoff_trials": sum(r["owner_busoff"] for r in rows),
        "chester_admessages_median": median([r["chester_admessages"] for r in rows]),
    }


def trace_rows(bus):
    return [{"t_ms": round(s.t_ms, 4),
             "owner_tec": s.counters["OWNER"][0],
             "owner_state": s.counters["OWNER"][2],
             "attacker_tec": s.counters["ATTACKER"][0],
             "attacker_state": s.counters["ATTACKER"][2],
             "event": s.event, "winner": s.winner}
            for s in bus.log]


TRACE_HEADER = ["t_ms", "owner_tec", "owner_state", "attacker_tec",
                "attacker_state", "event", "winner"]
TRIAL_HEADER = ["seed", "controller", "chester_hz", "attacker_busoff",
                "time_to_busoff_ms", "spoofs_landed", "detections",
                "owner_peak_tec", "owner_busoff", "chester_admessages"]

summary = {
    "setup": {
        "bitrate_bps": BITRATE, "defended_id": hex(DEFENDED_ID), "dlc": DLC,
        "attack_rate_hz": BITRATE / ATTACK_PERIOD_BITS,
        "attack_jitter": ATTACK_JITTER, "trial_ms": ms(TRIAL_BITS),
        "trials": N_TRIALS, "controller_turnaround_us": CONTROLLERS,
    }
}
seeds = range(N_TRIALS)

# ---- S0 sanity: no defense / no attacker -----------------------------------
bus, owner, atk, _, _ = build(0, controller=None)
bus.run(TRIAL_BITS)
nodef = {"spoofs_landed": bus.spoof_success, "attacker_busoff": atk.bus_off,
         "attacker_busoff_ms": round(busoff_t_ms(bus, "ATTACKER") or -1, 3)}
bus, owner, _, _, bg = build(0, controller="FPGA", attacker=False, background=True)
for n in bg:
    n.parrot = True
bus.run(TRIAL_BITS)
legit = [owner] + bg
summary["S0_sanity"] = {
    "no_defense": nodef,
    "no_attacker": {"detections": sum(n.detections for n in legit),
                    "any_busoff": any(n.bus_off for n in legit),
                    "max_tec": max(n.estate.tec for n in legit)},
}

# ---- X1 / X2: controller speed (paper experiments 1 and 2) -----------------
all_trials = []
for key, controller in (("X1_sja1000", "SJA1000"), ("X2_fpga", "FPGA")):
    rows = [run_trial(s, controller) for s in seeds]
    all_trials += rows
    summary[key] = {"controller": controller,
                    "turnaround_us": CONTROLLERS[controller], **aggregate(rows)}
    # representative trace (seed 0, first 40 ms, no early stop)
    bus, *_ = build(0, controller)
    bus.run(40_000)
    write_csv(f"{OUT}/trace_{controller.lower()}.csv", trace_rows(bus), TRACE_HEADER)

# ---- X3: Chester frequency sweep with the slow defender (paper exp. 3) ------
sweep = []
for hz in CHESTER_FREQS_HZ:
    rows = [run_trial(s, "SJA1000", chester_hz=hz) for s in seeds]
    all_trials += rows
    agg = aggregate(rows)
    sweep.append({"chester_hz": hz,
                  "chester_period_us": round(BITRATE / hz * BIT_US, 1),
                  **{k: v for k, v in agg.items() if k != "time_to_busoff_ms"},
                  "time_to_busoff_ms_median": agg["time_to_busoff_ms"]["median"]})
write_csv(f"{OUT}/chester_sweep.csv", sweep, list(sweep[0].keys()))
summary["X3_chester_sweep"] = sweep
write_csv(f"{OUT}/trials.csv", all_trials, TRIAL_HEADER)

# ---- X4: latency of lower-priority traffic (custom experiment) -------------
LAT_SCENARIOS = [
    ("no_attack", dict(controller="FPGA", attacker=False)),
    ("attack_no_defense", dict(controller=None)),
    ("parrot_fpga", dict(controller="FPGA")),
    ("parrot_sja1000_chester_4khz", dict(controller="SJA1000", chester_hz=4000)),
    ("parrot_sja1000_chester_8khz", dict(controller="SJA1000", chester_hz=8000)),
]
lat_rows = []
latency = {}
for label, kw in LAT_SCENARIOS:
    per_ecu = {name: [] for name, _, _ in BACKGROUND}
    missed = {name: 0 for name, _, _ in BACKGROUND}
    for s in seeds:
        bus, owner, atk, ch, bg = build(s, background=True, **kw)
        bus.run(TRIAL_BITS)
        for n in bg:
            per_ecu[n.name] += [d * BIT_US for _, d in n.latencies]
            missed[n.name] += n.missed_periods
    latency[label] = {}
    for name, arb_id, period in BACKGROUND:
        d = sorted(per_ecu[name])
        row = {
            "scenario": label, "ecu": name, "period_ms": ms(period),
            "frames": len(d),
            "mean_us": round(st.fmean(d), 1),
            "p99_us": round(d[int(0.99 * (len(d) - 1))], 1),
            "max_us": round(d[-1], 1),
            "missed_periods": missed[name],
        }
        lat_rows.append(row)
        latency[label][name] = {k: row[k] for k in
                                ("mean_us", "p99_us", "max_us", "missed_periods")}
write_csv(f"{OUT}/latency.csv", lat_rows, list(lat_rows[0].keys()))
summary["X4_latency"] = latency

# ---- S1: burst length ND vs attack period (FPGA defender, no jitter) --------
nd_rows = []
for nd in [16, 32, 64, 100, 256]:
    for period_ms in [1, 5, 10, 15, 25]:
        bus, owner, atk, _, _ = build(0, "FPGA", burst_nd=nd, jitter=0.0,
                                      attack_period=int(period_ms * 1000 / BIT_US))
        bus.run(TRIAL_BITS, stop_when=lambda: atk.bus_off)
        nd_rows.append({"burst_nd": nd, "attack_period_ms": period_ms,
                        "attacker_busoff": atk.bus_off,
                        "time_to_busoff_ms": round(busoff_t_ms(bus, "ATTACKER") or -1, 3),
                        "spoofs_landed": bus.spoof_success})
write_csv(f"{OUT}/burst_nd.csv", nd_rows, list(nd_rows[0].keys()))
summary["S1_burst_nd"] = nd_rows

with open(f"{OUT}/summary.json", "w") as f:
    json.dump(summary, f, indent=2)

print(json.dumps({k: v for k, v in summary.items() if k != "S1_burst_nd"}, indent=2))
