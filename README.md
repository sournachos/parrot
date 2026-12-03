# Parrot — software-only anti-spoofing defense for the CAN bus (bit-level simulation)

Course project for **Cyber-Physical Systems and IoT Security**.
Reference paper: *Parrot, a software-only anti-spoofing defense system for the CAN bus.*
Authors: Jose Rivera and Daniel Carrasco Moreno.
Repo: <https://github.com/sournachos/parrot>

## What this is

A **bit-level, data-link-layer CAN simulator** written from scratch in Python,
used to implement Parrot and replicate the paper's experiments. It reproduces
the part of CAN the defense depends on and that the ICSim lab's `vcan0` does
**not** model: bit-wise arbitration, bit monitoring, bit stuffing,
active/passive error flags, automatic retransmission, interframe and
suspend-transmission timing, the TEC/REC counters and the
`error-active → error-passive → bus-off` state machine.

> Why not `vcan0`? SocketCAN's virtual bus only forwards frames. It has no
> arbitration, no error counters and no bus-off, so Parrot's mechanism is
> literally invisible on it.

## The mechanism: Algorithm 1 (Second-Strike) + Chester

Parrot runs on the legitimate owner of an ID and uses only what a real
controller can observe — completed frames on the bus and its own error
counters.

1. **Detect (`suspectFound`).** A completed frame carrying the owner's ID that
   the owner did not send. The first spoof always lands.
2. **Burst.** Up to **ND** back-to-back *Dmessages* (own ID, all-`0x00`
   payload), so the attacker's next spoof starts in the same bit slot and
   collides. Both are error-active: the attacker's Active Error Flag aborts
   the frame, **both** take `TEC += 8`, both retransmit and collide again.
   After 16 collisions both are at TEC 128.
3. **Second strike.** The owner sees its own TEC go error-passive, so the
   attacker is too. It wins the 17th collision (owner 127, attacker 136) and
   sends **15 final Dmessages** that cut the attacker's 14-bit Passive Error
   Flags short → `136 + 15 × 8 = 256` → **bus-off**.
4. **Chester** (fast neighbour). Seeing a Dmessage or an error-aborted frame
   on the protected ID, it sends *ADmessages* (ID `0x022`, DLC 7, data
   `0x00`) at a set frequency. `0x022` loses arbitration to `0x00F`, so
   ADmessages only fill idle time — giving a slow defender and the attacker
   common start instants, and starving the attacker's passive flags.

## Files

```
parrot_sim/
  can_core.py     bus wired-AND, frame encoding + CRC15 + bit stuffing,
                  TEC/REC state machine, active/passive error flags
  simulator.py    EcuNode (Parrot Algorithm 1), Chester, Attacker,
                  bus scheduler with retransmission and IFS timing
selftest.py       15 tests of the CAN layer, Algorithm 1 and Chester
experiments.py    paper experiments + custom latency experiment -> out/
make_plots.py     renders out/fig1..5.png
build_report.js   builds Parrot_Report.docx (npm install; npm run build-report)
REPORT_DRAFT.md   report text mapped to the course template
```

## Run it

```bash
python3 selftest.py       # all 15 must PASS before trusting any result
python3 experiments.py    # ~3 min; PARROT_TRIALS=5 for a quick run
python3 make_plots.py     # writes out/fig1..5.png
```
No third-party dependencies except `matplotlib` (plots only). Python 3.10+.

## Results (1 Mbit/s, ID 0x00F, DLC 7, 200 Hz attacker ±10 % jitter, 20 × 1 s trials)

| Experiment | Configuration | Attacker bus-off | Notes |
|---|---|---|---|
| X1 (paper exp. 1) | Parrot on SJA1000 (31 µs turnaround) | **0 %** | every spoof lands; 4 µs already fails |
| X2 (paper exp. 2) | Parrot on FPGA (3 µs) | **100 %**, median 9.4 ms | exactly 1 spoof lands; owner peaks at TEC 128 |
| X3 (paper exp. 3) | SJA1000 + Chester ≤ 3.75 kHz / ≥ 3.9 kHz | **0 % / 100 %** | threshold ≈ one ADmessage per Dmessage cycle (≈ 3 846 Hz); 266–620 ms |
| X4 (ours) | worst-case delay of lower-priority ECUs | — | 0.09 ms → 5–8 ms with Parrot (FPGA), 46–69 ms with Chester 8 kHz |
| Sanity | no defense / no attacker | — | 200/200 spoofs land / 0 detections |

- **fig1** bus-off % and attacker TEC: SJA1000 vs FPGA defender
- **fig2** cost to the defender: owner TEC reaches 128, recovers slowly
- **fig3** Chester frequency sweep with the predicted threshold
- **fig4** worst-case queuing delay of lower-priority traffic
- **fig5** burst length ND vs attack period

## Limitations (see REPORT_DRAFT.md for the full critical evaluation)

- **Simulator:** one constant turnaround per controller; error frames modelled
  by effect and duration; no physical layer or noise; bus-off is permanent
  (no auto-recovery); fixed-rate, non-adaptive attacker; deterministic apart
  from phase and jitter, so outcomes are 0 % or 100 %.
- **Parrot:** at least one spoof always lands; needs a controller within one
  bit-time of back-to-back transmission, or Chester; Dmessages deliver
  zero-payload frames on the protected ID; bursts and ADmessages delay all
  lower-priority traffic; the owner reaches TEC 128 and recovers slowly.
