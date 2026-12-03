# Report draft — maps to "Project Template.docx"

Fill the template's four sections with the text below. Keep the whole thing
≤10 pages. Replace the bracketed notes before final submission.

---

## Title of the reference paper
Parrot, a software-only anti-spoofing defense system for the CAN bus.

## Name of who is involved in the project
Jose Rivera and Daniel Carrasco Moreno.

## Objectives
We implement and evaluate **Parrot**, a software-only defense that ejects a
spoofing node from the CAN bus by exploiting CAN's own error-handling. Because
the defense lives entirely in the data-link layer (arbitration, bit monitoring,
error flags, error counters, bus-off) — which SocketCAN's `vcan0` does not
model — we built a **bit-level CAN simulator** as our testbed. Concretely we
set out to:
1. reproduce a CAN masquerade/spoofing attack on an unauthenticated bus;
2. implement Parrot's Algorithm 1 (Second-Strike) and the assisting node
   Chester;
3. measure whether and how fast it forces the attacker to **bus-off**, at what
   cost to the defender, how sensitive it is to its parameters, and with what
   false-positive behaviour.

## System Setup
Custom-built, so described here (per the template's instructions).

- **Simulator (`can_core.py`, `simulator.py`).** A discrete, bit-time model of a
  single CAN segment at 500 kbit/s, standard 11-bit data frames. It implements:
  the wired-AND bus (dominant `0` wins over recessive `1`); full frame encoding
  (SOF, ID, RTR, control, data, CRC-15 poly `0x4599`, delimiters, ACK, EOF) with
  **bit stuffing**; **bit-wise arbitration**; **bit monitoring** (a transmitter
  that drives recessive but reads dominant loses arbitration in the arbitration
  field, or takes a **bit error** after it); ISO 11898-1 **active and passive
  error flags** (an error-active node's flag aborts the frame and charges every
  transmitter; an error-passive node's flag is recessive and needs 14 free
  recessive bits to complete, otherwise a form error); **automatic
  retransmission**, interframe space and suspend-transmission timing; and the
  per-node counters — `TEC += 8` on transmit error, `TEC -= 1` on success,
  `TEC>127 → error-passive`, `TEC>255 → bus-off`.
- **Nodes.** `Attacker` injects spoofed frames with a victim's ID at a fixed
  rate. `EcuNode` owns an ID and transmits periodically; with `parrot=True` it
  runs Algorithm 1. `Chester` is the assisting neighbour.
- **Parrot Algorithm 1 (Second-Strike).** The owner only uses what a real
  controller observes: completed frames and its own counters.
  *Detection* — a completed frame with the owner's ID that it did not send
  raises `suspectFound`. *Burst* — the owner sends up to ND = 100 back-to-back
  Dmessages (own ID, all-`0x00` data) so the attacker's next spoof collides
  with one; if none does, it stands down. *Final strike* — once the owner sees
  its own TEC reach error-passive (the attacker, charged symmetrically, is
  there too) and then wins a collision, it sends 15 final Dmessages.
- **Chester.** After observing error-aborted frames on a protected ID
  followed by a completed Dmessage, Chester sends 15 ADmessages (ID `0x022`,
  DLC 7, data `0x00`) back-to-back.
- **Validation.** `selftest.py` runs 13 tests (bit stuffing never allows 6
  equal bits; lower ID wins arbitration; 16 active-error collisions drive both
  nodes to TEC=128; the 17th collision breaks the symmetry; short gaps drive a
  pending passive flag to bus-off; detection only on foreign frames with the
  owner's ID; burst → final → monitor with exactly 15 final Dmessages; the
  burst stands down after ND; Chester's frame format and activation). All pass.
- Well-known tools: Python 3 + `matplotlib` (plots only).

## Experiments
Code: https://github.com/sournachos/parrot — `experiments.py` runs every
scenario and writes `out/*.csv` + `out/summary.json`; `make_plots.py` renders
the figures.

- **E1 — Baseline, no defense.** Owner `0x120` periodic; attacker spoofs `0x120`.
- **E2 — Parrot ON.** Same, Algorithm 1 enabled.
- **E3 — Defender cost.** From the E2 run, the owner's own TEC: peak, when it
  peaks, whether it leaves error-active, and where it ends.
- **E4 — Injection-rate sweep.** Time-to-bus-off vs attacker rate (83–1250 fps).
- **E5 — False positives.** Three legitimate ECUs, Parrot ON, no attacker.
- **E6 — Chester.** E2 repeated with and without the assisting node.
- **E7 — Burst length.** ND ∈ {16, 32, 64, 100, 128} × attack period
  ∈ {0.8, 3, 8, 12, 20} ms.

## Results and Discussion
*(insert fig1–fig5 from `out/`)*

- **Attack works without the defense (E1).** 121 spoofed frames reach the bus.
  The attacker is only removed after ~364 ms, by chance collisions with the
  owner's own frames on the same ID, which also push the owner to TEC 128.
  This is the expected consequence of CAN having no source authentication —
  the ICSim replay lab is the same property seen as replay.
- **Parrot ejects the attacker after one spoof (E2, fig1, fig4).** The first
  spoof lands at 1.0 ms and triggers detection. The burst then collides with
  the next spoof: 16 aborted collisions take both nodes to TEC 128; the owner
  wins the 17th at 4.7 ms (127 vs 136) and its 15 final Dmessages each cut
  the attacker's Passive Error Flag short (136 + 15 × 8 = 256). The attacker
  is bus-off at **6.4 ms**; the owner returns to monitoring at 7.3 ms after
  33 Dmessages. Spoofs delivered: 121 → **1**.
- **Parrot is not free for the defender (E3, fig2).** Under ISO 11898-1 rules
  the owner is charged for every aborted collision, so it reaches TEC 128 —
  briefly error-passive — before the symmetry breaks, then recovers to 14.
  A defender that already carried errors would spend longer error-passive.
- **Rate scaling (E4, fig3).** Bus-off takes 3.6 ms at 1250 Hz and 14.9 ms at
  83 Hz, always after exactly one landed spoof. The time is dominated by
  waiting for the attacker's *next* spoof; the collision-and-strike phase
  itself is constant (~2.4 ms after the second spoof).
- **No false positives (E5).** With legitimate-only traffic and Parrot active
  on every ECU there are 0 detections, no bus-off and all TECs stay 0.
- **Chester does not change the outcome here (E6).** Chester activates once
  and sends its 15 ADmessages, but the attacker is bus-off either way; with
  Chester it takes 8.1 ms instead of 6.4 ms, because Chester's ID `0x022`
  wins arbitration and its 7-byte frames are longer than the Dmessages they
  displace. In our timing model the owner's own back-to-back Dmessages and
  the attacker's retransmissions already deliver every remaining error.
- **ND must outlast the attack period (E7, fig5).** A burst of ND Dmessages
  covers ~ND × 87 bit-times. When that is shorter than the attacker's period,
  the burst ends before the next spoof, nothing collides, and *every* spoof
  lands (e.g. ND = 16 vs a 3 ms attacker: 400 spoofs). ND = 100 covers
  attackers down to ~57 Hz; ND = 128 covers 20 ms.

**Why replay/spoofing worked at all:** no authentication, no source address, no
freshness — identical to the discussion questions in the ICSim lab. A MAC with a
freshness value (AUTOSAR SecOC) would defeat the spoof outright but adds per-frame
computation and payload overhead; Parrot instead needs no bus changes, which is
its appeal and the reason it is "software-only."

**Limitations / critical evaluation (the graded part).**
- Parrot is a second-strike defense: one spoofed frame always lands.
- ND is a real trade-off: a longer burst catches slower attackers but floods
  the bus with Dmessages for longer after each detection.
- The defender must send Dmessages back-to-back. In additional runs, a
  defender whose controller needs 10 µs between its own frames (5 bit-times
  instead of the 3-bit interframe space) lost every race
  to the attacker's queued spoof and never collided with it; Chester, which
  only joins after the first aborted collisions, could not rescue it.
- [Compare against the paper: whether Chester's benefit there comes from a
  timing condition our model does not capture.]
- Error frames are modelled by their counter effect and duration, not emitted
  bit-for-bit; event-level timing, not analog waveforms.
- Per the course FAQ, these are testbed-quality limitations, not bugs: the
  mechanism, thresholds, and scaling all match first-principles CAN behaviour.
