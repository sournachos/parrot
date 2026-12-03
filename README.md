# Parrot — software-only anti-spoofing defense for the CAN bus (bit-level simulation)

Course project for **Cyber-Physical Systems and IoT Security**.
Reference paper: *Parrot, a software-only anti-spoofing defense system for the CAN bus.*
Authors: Jose Rivera and Daniel Carrasco Moreno.
Repo: <https://github.com/sournachos/parrot>

## What this is

A **bit-level, data-link-layer CAN simulator** written from scratch in Python,
used to implement and evaluate the Parrot defense. It reproduces the part of CAN
that the defense actually depends on and that the ICSim lab's `vcan0` does **not**
model: bit-wise arbitration, bit monitoring, bit stuffing, active/passive error
flags, automatic retransmission, the Transmit/Receive Error Counters (TEC/REC)
and the `error-active → error-passive → bus-off` state machine.

> Why not `vcan0`? SocketCAN's virtual bus only forwards frames. It has no
> arbitration, no error counters and no bus-off, so Parrot's mechanism is
> literally invisible on it. Demonstrating Parrot requires simulating the
> data-link layer — which is what this project does.

## The mechanism: Algorithm 1 (Second-Strike) + Chester

CAN has no authentication: any node can inject a frame with another ECU's ID
(spoofing). Parrot runs on the legitimate owner of an ID and uses only what a
real controller can observe — completed frames on the bus and its own error
counters.

1. **Detect (`suspectFound`).** A completed frame carrying the owner's ID that
   the owner did not send. Parrot cannot stop this first spoof; it strikes on
   the *second* one.
2. **Burst.** The owner sends up to **ND** back-to-back *Dmessages* (its own
   ID, all-`0x00` payload) so the attacker's next spoof starts in the same bit
   slot and collides with one. Both are error-active, so the attacker's Active
   Error Flag aborts the frame and **both** take `TEC += 8`; both retransmit
   automatically and collide again. After 16 collisions both are at TEC 128.
3. **Second strike.** The owner sees its *own* TEC go error-passive, which
   tells it the attacker is there too. On the 17th collision the attacker's
   flag is recessive, the all-dominant Dmessage completes (owner 127, back to
   error-active; attacker 136), and the owner sends **15 final Dmessages**.
   Each one starts before the attacker's 14-bit Passive Error Flag can finish
   → form error → `136 + 15 × 8 = 256` → **bus-off**.
4. **Chester** (optional assisting neighbour). After seeing error-aborted
   frames on a protected ID followed by a completed Dmessage, it sends 15
   *ADmessages* (ID `0x022`, DLC 7, data `0x00`) back-to-back to keep the bus
   busy during the final strike.

## Files

```
parrot_sim/
  can_core.py     bus wired-AND, frame encoding + CRC15 + bit stuffing,
                  TEC/REC state machine, active/passive error flags
  simulator.py    EcuNode (Parrot Algorithm 1), Chester, Attacker,
                  bus scheduler with retransmission and IFS timing
selftest.py       13 tests of the CAN layer and of Algorithm 1 / Chester
experiments.py    runs all scenarios, writes out/*.csv and out/summary.json
make_plots.py     renders out/*.png from the CSVs
build_report.js   builds Parrot_Report.docx (npm install; npm run build-report)
out/              generated results (CSV, JSON, PNG)
```

## Run it

```bash
python3 selftest.py       # all 13 must PASS before trusting any result
python3 experiments.py    # writes out/summary.json + out/*.csv
python3 make_plots.py     # writes out/fig1..5.png
```
No third-party dependencies except `matplotlib` (plots only). Python 3.10+.

## Results (500 kbit/s, standard 11-bit frames)

| Scenario | Defense | Spoofs that reached the bus | Attacker | Defender |
|---|---|---|---|---|
| E1 baseline | none | **121** land | bus-off only after ~364 ms (chance collisions with the owner's own frames) | reaches TEC 128 too |
| E2 Parrot | Algorithm 1 | **1** lands (the one that triggers detection) | **bus-off @ 6.4 ms** | burst at 1.0 ms → final at 4.7 ms → monitor at 7.3 ms; 33 Dmessages |
| E3 defender cost | Parrot (E2 run) | — | — | **TEC 128 at 4.6 ms (briefly error-passive), recovers to 14** |
| E4 rate sweep | Parrot | 1 per run | bus-off in 3.6 ms (1250 Hz) … 14.9 ms (83 Hz) | — |
| E5 false-positive | Parrot, no attacker | — | — | 0 detections, no bus-off, max TEC 0 |
| E6 Chester | Parrot ± Chester | 1 in both | bus-off @ 6.4 ms without, 8.1 ms with | Chester sends 15 ADmessages, TEC 0 |
| E7 burst length | ND = 16 … 128 | 1 if ND covers the attack period, every spoof otherwise | see fig5 | — |

- **fig1** attacker TEC vs time — Parrot vs no defense
- **fig2** defender TEC vs time under Parrot — the cost of active error flags
- **fig3** time-to-bus-off vs injection rate
- **fig4** spoofed frames delivered: 121 → 1
- **fig5** burst length ND × attack period: ejected or never

## Honest limitations (discuss in the report)

1. **The first spoof always lands.** Detection needs a completed foreign frame
   on the owner's ID, so Parrot is a *second*-strike defense by design.
2. **ND must outlast the attacker's inter-arrival time** (E7, fig5). A burst
   of ND Dmessages covers ~ND × 87 bit-times; a slower attacker is never
   collided with and every spoof lands. The default `ND = 100` covers attackers
   down to ~57 Hz at 500 kbit/s.
3. **The defender must transmit back-to-back.** A queued spoof starts as soon
   as the bus is idle, so a defender whose controller needs even a few extra
   bit-times between its own frames (`min_tx_gap_us`) never collides with it.
4. **Chester is redundant in this model** (E6). Whenever the defender wins the
   burst race, its own 15 Dmessages and the attacker's retransmissions already
   deliver the remaining errors; Chester's higher-priority, longer ADmessages
   only delay bus-off by ~1.7 ms.
5. Error frames are modelled by their counter effect and duration, not emitted
   bit-for-bit; timing is event-level, not analog CAN-H/CAN-L waveforms.

See `REPORT_DRAFT.md` for text mapped to the course report template.
