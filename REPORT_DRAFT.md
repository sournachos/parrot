# Report draft — maps to "Project Template.docx"

Text for the template's sections. `Parrot_Report.docx` is built from the same
content by `build_report.js` (`npm install && npm run build-report`). Keep the
whole thing ≤10 pages. Bracketed notes are for the authors to resolve before
submission.

---

## Title of the reference paper
Parrot, a software-only anti-spoofing defense system for the CAN bus.

## Name of who is involved in the project
Jose Rivera and Daniel Carrasco Moreno.

## Objectives
We implement and evaluate **Parrot**, a software-only defense that ejects a
spoofing node from the CAN bus by turning CAN's own error handling against it.
The defense lives entirely in the data-link layer (arbitration, bit
monitoring, error flags, error counters, bus-off), which SocketCAN's `vcan0`
does not model, so we built a **bit-level CAN simulator** as our testbed.
We set out to:
1. implement Parrot's Algorithm 1 (Second-Strike) and the assisting node
   Chester exactly as described (Dmessages, ADmessages with ID `0x022`,
   DLC 7, data `0x00`);
2. replicate the paper's three experiments at 1 Mbit/s with ID `0x00F`,
   DLC 7: a slow SJA1000 defender (0 % bus-off), a fast FPGA defender (100 %
   bus-off), and Chester's assistance over a frequency sweep;
3. add a fourth, critical experiment of our own — the latency Parrot imposes
   on lower-priority traffic — and evaluate honestly where the simulator and
   the defense fall short.

## System Setup
Custom-built, so described here.

- **Simulator (`parrot_sim/can_core.py`, `parrot_sim/simulator.py`).** A
  discrete bit-time model of one CAN segment with standard 11-bit data
  frames. It implements the wired-AND bus (dominant `0` beats recessive `1`);
  full frame encoding (SOF, ID, RTR, control, data, CRC-15 `0x4599`,
  delimiters, ACK, EOF) with **bit stuffing**; **bit-wise arbitration** and
  **bit monitoring** (driving recessive but reading dominant loses
  arbitration inside the arbitration field, and is a **bit error** after it);
  ISO 11898-1 **error flags** — an error-active node's 6 dominant bits abort
  the frame and charge every transmitter, an error-passive node's flag is
  recessive and needs 14 undisturbed recessive bits or it suffers a form
  error; **automatic retransmission**, the 3-bit interframe space and the
  8-bit suspend-transmission penalty for error-passive transmitters; and the
  counters — `TEC += 8` per transmit error, `−1` per success,
  `TEC > 127 → error-passive`, `TEC > 255 → bus-off`.
- **Controller speed.** Each node has a minimum turnaround between its own
  back-to-back frames: **31 µs for an SJA1000-class** controller (driver
  reloads the single TX buffer) and **3 µs for an FPGA**, i.e. just the
  interframe space at 1 Mbit/s.
- **Parrot Algorithm 1 (Second-Strike)** runs in the owner and uses only what
  a real controller observes — completed frames and its own error counters.
  *Detection:* a completed frame with the owner's ID that it did not send
  raises `suspectFound`. *Burst:* the owner sends up to ND = 100 back-to-back
  Dmessages (own ID, all-`0x00` payload) so the attacker's next spoof starts
  in the same bit slot and collides; 16 collisions take both to TEC 128.
  *Final strike:* seeing its own TEC turn error-passive, the owner knows the
  attacker is there too; it wins the 17th collision (127 vs 136) and sends
  15 final Dmessages whose start-of-frames cut the attacker's passive flags
  short (136 + 15 × 8 = 256).
- **Chester** is a neighbour with a fast controller. A Dmessage or an
  error-aborted frame on the protected ID activates it for 20 ms (renewed on
  every further sign of the defense); while active it sends ADmessages
  (`0x022`, DLC 7, `0x00`) at a chosen frequency. Because `0x022` loses
  arbitration to `0x00F`, ADmessages only fill idle time.
- **Scenario.** Owner sends its normal `0x00F` frame every 10 ms. The
  attacker spoofs `0x00F` (DLC 7) at 200 Hz with ±10 % timing jitter — a
  software-timed injector; the jitter also avoids artificial phase-locking
  with Chester's period. Each trial is 1 s of bus time with a seeded random
  phase; each data point is **20 trials**.
- **Validation.** `selftest.py` runs 15 tests before any result is trusted:
  stuffing, arbitration, the 16-collision / 17th-collision symmetry
  breaking, passive-flag form errors, detection only on foreign frames,
  burst → final → monitor with exactly 15 final Dmessages, the burst
  standing down after ND, Chester's frame and activation, the
  SJA1000/FPGA/Chester outcomes in miniature, and jitter/latency telemetry.
  CI re-runs every experiment and checks the outcomes below.
- Well-known tools: Python 3, `matplotlib` (figures), `docx` (report build).

## Experiments
Code: https://github.com/sournachos/parrot — `experiments.py` writes
`out/summary.json` and CSVs, `make_plots.py` renders `out/fig1–5.png`.

- **X1 — Slow defender (paper exp. 1).** Parrot on an SJA1000-class owner.
- **X2 — Fast defender (paper exp. 2).** Parrot on an FPGA-class owner.
- **X3 — Chester sweep (paper exp. 3).** SJA1000 owner plus Chester at
  0.5–8 kHz.
- **X4 — Latency of lower-priority traffic (ours).** Three background ECUs
  (`0x100` every 2 ms, `0x200` every 5 ms, `0x300` every 10 ms, DLC 8);
  worst-case queuing delay and missed periods under: no attack, attack
  without defense, Parrot (FPGA), and SJA1000 + Chester at 4 and 8 kHz.
- **Sanity / supplementary.** No defense (spoofs land), no attacker (no
  detections), and burst length ND ∈ {16, 32, 64, 100, 256} against attack
  periods of 1–25 ms.

## Results and Discussion

| Experiment | Configuration | Attacker bus-off (20 trials) | Notes |
|---|---|---|---|
| Sanity | no defense | — | 200 of 200 spoofs land in 1 s |
| Sanity | Parrot, no attacker | — | 0 detections, all TEC 0 |
| X1 | Parrot, SJA1000 | **0 %** | every spoof lands (200/s); median 63 detections, never a collision |
| X2 | Parrot, FPGA | **100 %** in 6.2–11.4 ms (median 9.4) | exactly 1 spoof lands; owner peaks at TEC 128, never bus-off |
| X3 | SJA1000 + Chester ≤ 3.75 kHz | **0 %** | |
| X3 | SJA1000 + Chester ≥ 3.9 kHz | **100 %** | median 620 ms at 3.9 kHz, 266 ms at 8 kHz; 52–124 spoofs land first |
| X4 | worst-case delay of `0x100`–`0x300` | — | no attack ≤ 0.09 ms; Parrot FPGA 5.1–7.8 ms; Chester 4 kHz 0.9–1.5 ms; Chester 8 kHz 46–69 ms, 3 477 missed periods |

- **The defender's controller decides everything (X1, X2, fig1).** With an
  FPGA the owner's Dmessages go out every 3 µs, so whenever the attacker's
  next spoof becomes ready it starts in the same bit as a Dmessage and they
  collide. The attacker is bus-off within ~10 ms after exactly one landed
  spoof, in all 20 trials. With an SJA1000 the owner needs 31 µs between its
  own frames; the attacker's queued spoof starts after the 3-bit interframe
  space, alone, and lands. No collision ever happens: **0 %**, as in the
  paper. Parrot keeps re-detecting (median 63 bursts per second) to no
  effect. The margin is a single bit: in extra runs a 4 µs turnaround —
  one bit-time above the interframe space — already gives 0 % (20/20).
- **Parrot is not free for the defender (fig2).** Every aborted collision
  charges the owner too, so it reaches TEC 128 — briefly error-passive —
  before winning the 17th collision. It then recovers by only 1 per
  successful frame: at a 10 ms period it is still at TEC ≈ 109 ~25 ms later
  and needs ~1 s to return to 0. A second attack inside that window would
  find the owner much closer to error-passive.
- **Chester rescues a slow defender above a sharp threshold (X3, fig3).**
  Chester's frames give the slow owner and the attacker's queued spoof a
  common start instant: both wait out an ADmessage, then start together and
  collide. A spoof that becomes ready just after a Dmessage still slips into
  the owner's 31 µs turnaround and lands. Chester must therefore fit one
  ADmessage into every Dmessage cycle: 113 (Dmessage) + 31 (turnaround) +
  113 (ADmessage) + 3 (IFS) = 260 bit-times → **≈ 3 846 Hz**. We measure
  0 % at 3.75 kHz and 100 % at 3.9 kHz. Above it the attacker nets roughly
  +7 TEC per collision (+8, then its retransmission lands alone, −1) until
  error-passive. From there the owner/Chester interleave cuts its passive
  flags short: at 8 kHz it is bus-off 1.3 ms later, but at 3.9 kHz, where
  Chester barely covers every gap, that phase alone takes ~255 ms. The rescue
  is slow overall — median 266–620 ms and 52–124 landed spoofs, versus 9 ms
  and one spoof for an FPGA defender. [Compare with the paper's Chester curve:
  threshold position and whether its bus-off times are of the same order.]
- **The defense costs other ECUs (X4, fig4).** Dmessages carry the
  highest-priority ID on the bus, so a burst holds off all lower-priority
  traffic: with an FPGA defender the worst-case delay grows from 0.09 ms to
  5.1–7.8 ms, and `0x100` (2 ms period) misses 34 periods across 20 runs.
  Chester trades speed for load: at 4 kHz it leaves gaps (worst case
  0.9–1.5 ms, no missed periods) but takes ~600 ms; at 8 kHz it fills every
  idle slot with `0x022`, which outranks all three background IDs, for the
  ~270 ms the slow defense takes — worst-case delays of 46–69 ms and 3 477
  missed periods. A real vehicle network would see this as a bus-wide
  denial of service by the defender.
- **Burst length (supplementary, fig5).** A burst of ND Dmessages covers
  ≈ ND × 116 µs. If the attacker's period is longer, the burst ends first,
  nothing collides and every spoof lands; ND = 100 covers 10 ms, ND = 256
  covers 25 ms. Larger ND catches slower attackers but lengthens the
  blackout of X4 after every detection.

**Why spoofing works at all:** no authentication, no source address, no
freshness — the ICSim lab's discussion questions. A MAC with freshness
(AUTOSAR SecOC) stops the spoof outright but costs computation and payload;
Parrot needs no protocol change, which is its appeal.

### Critical evaluation — simulator simplifications
- **Controller timing is one number per node.** A real SJA1000's turnaround
  depends on the host's interrupt latency and varies frame to frame; we use
  a constant 31 µs (and 3 µs for the FPGA). The 0 %/100 % split is robust to
  that — 4 µs already loses every race — but Chester's exact threshold
  (≈ 3.85 kHz) moves with the turnaround.
- **Error frames are modelled by effect and duration**, not emitted bit by
  bit: no superposed flags, overload frames, error-delimiter details or REC
  subtleties beyond ±1.
- **No physical layer:** no bit timing/sample point, propagation delay,
  noise, CRC or stuff errors from interference, or transceiver effects.
- **Bus-off is permanent.** Real controllers may auto-recover after 128 × 11
  recessive bits (~1.4 ms at 1 Mbit/s); a recovering attacker would resume
  and Parrot would have to repeat the whole cycle, including its cost to the
  owner and to other traffic.
- **Simple attacker:** fixed rate with ±10 % jitter, standard controller with
  automatic retransmission, no reaction to Dmessages. An adaptive attacker
  that times spoofs into a slow defender's turnaround would do at least as
  well as ours.
- **Deterministic model:** apart from phase and jitter, runs are
  deterministic, so every point is 0 % or 100 %. Real hardware noise would
  smear the Chester threshold into a transition band.

### Critical evaluation — Parrot's limitations
- **Second strike only:** detection needs a completed spoofed frame, so at
  least one always reaches every receiver (52–124 with a slow defender).
- **Needs a fast controller or a helper:** with SJA1000-class hardware Parrot
  alone fails completely, and Chester is required.
- **Dmessages are frames too:** completed Dmessages deliver `0x00F` with an
  all-zero payload to every receiver, and the owner's normal traffic is
  suppressed during the defense — Parrot itself corrupts the signal it
  protects for the duration of the burst.
- **Bus load and latency:** bursts and Chester's ADmessages delay every
  lower-priority ID (X4); Chester's ID must also rank *below* the protected
  ID, or it starves the defender.
- **Defender wear:** the owner reaches TEC 128 and recovers slowly; repeated
  attacks erode its margin.
- **Tuning:** ND, Chester's frequency and its activation window all trade
  detection coverage against bus load.

Per the course FAQ, the simulator simplifications are testbed limitations,
not bugs: thresholds, counter dynamics and the measured outcomes follow from
first-principles CAN behaviour, and the self-tests confirm them.
