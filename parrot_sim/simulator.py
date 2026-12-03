"""
simulator.py -- nodes + bus scheduler built on can_core.

Models ISO 11898-1 timing and scheduling rules:
  * Automatic retransmission on arbitration loss or transmission error.
  * Interframe Space (IFS = 3 recessive bits).
  * Suspend Transmission (+8 recessive bits for Error-Passive transmitters).
  * Per-controller minimum inter-transmission gap (`min_tx_gap_us`) and
    interframe recessive bit accounting for pending Passive Error Flags.

Parrot (Dagan & Wool) is implemented inside the nodes, not the bus:
  * EcuNode(parrot=True) runs Algorithm 1 (Second-Strike). It only uses what
    a real controller can observe: completed frames on the bus and its own
    error counters. A completed frame carrying its own ID that it did not
    send raises `suspect_found`; it then sends a burst of up to ND Dmessages
    (own ID, all-0x00 data). Colliding with the attacker's next spoof drives
    both to ERROR_PASSIVE (16 active collisions); the defender sees this in
    its own TEC, wins the 17th collision, then sends 15 final Dmessages
    whose back-to-back SOFs cut the attacker's Passive Error Flag short
    (136 + 15 * 8 = 256 -> bus-off).
  * Chester is a cooperating neighbour with a fast controller. When it sees
    a Dmessage (or an error-aborted frame) on a protected ID it sends
    ADmessages (ID 0x022, DLC 7, data 0x00) at a configurable frequency for
    as long as the defense stays visible on the bus. Because 0x022 loses
    arbitration to the protected ID, ADmessages only fill idle time: they
    create common start-of-frame instants at which a slow defender and the
    attacker's queued spoof collide, and they cut the attacker's Passive
    Error Flags short once it is error-passive.
"""

from __future__ import annotations
import random
from dataclasses import dataclass
from typing import Callable

from .can_core import (
    Frame,
    ErrorState,
    NodeState,
    resolve_collision,
    apply_collision_errors,
    encode,
)

IFS_BITS = 3                   # Intermission (3 recessive bits)
SUSPEND_TX_BITS = 8            # Extra recessive bits for Error-Passive transmitters
FRAME_TAIL_RECESSIVE_BITS = 8  # ACK delimiter (1) + EOF (7)
ACTIVE_ERROR_OVERHEAD_BITS = 14  # 6 dominant Active Error Flag + 8 Error Delimiter
INF = float("inf")

# Parrot Algorithm 1 (Second-Strike) parameters
PARROT_BURST_ND = 100          # ND: max Dmessages in the burst before giving up;
                               # the burst must outlast the attacker's inter-arrival
                               # time (E7): 100 x ~87 bits ~ 17 ms at 500 kbit/s
PARROT_FINAL_DMESSAGES = 15    # final Dmessages after reaching ERROR_PASSIVE

# Chester (assisting node) parameters
CHESTER_ID = 0x022
CHESTER_DLC = 7
CHESTER_ACTIVE_WINDOW_BITS = 20_000   # stay active this long after the last
                                      # Dmessage / abort seen on a protected ID


@dataclass
class BusEvent:
    """What every node on the bus can observe about one bus slot."""
    t_bits: int
    kind: str                  # "tx" (frame completed) or "abort" (error frame)
    arb_id: int                # identifier that was on the bus
    frame: Frame | None        # completed frame (None when aborted)
    winner: "Node | None"      # transmitter of the completed frame
    transmitters: list         # nodes that transmitted in this slot


def is_dmessage(frame: Frame) -> bool:
    """A Parrot Dmessage carries an all-dominant (0x00) payload."""
    return frame.dlc > 0 and all(b == 0 for b in frame.data)


# ---------------------------------------------------------------------------
# Nodes
# ---------------------------------------------------------------------------
class Node:
    def __init__(self, name: str, min_tx_gap_us: float = 0.0):
        self.name = name
        self.estate = ErrorState()
        self.min_tx_gap_us = min_tx_gap_us
        self.earliest_tx_t = 0
        self.pending_frame: Frame | None = None

    @property
    def bus_off(self) -> bool:
        return self.estate.state is NodeState.BUS_OFF

    def _gap_bits(self, bitrate: int) -> int:
        gap = max(IFS_BITS, int(round(self.min_tx_gap_us * bitrate / 1e6)))
        if self.estate.state is NodeState.ERROR_PASSIVE:
            gap += SUSPEND_TX_BITS
        return gap

    def set_next_tx_cooldown(self, frame_end_t: int, bitrate: int) -> None:
        self.earliest_tx_t = max(self.earliest_tx_t, frame_end_t + self._gap_bits(bitrate))

    def observe(self, ev: BusEvent) -> None:
        """Called after every bus slot. Default: nothing to react to."""

    def next_wake(self, t: int) -> float:
        """Earliest time after t at which ready() can become True if nothing
        happens on the bus meanwhile (lets the bus skip idle bits)."""
        return t + 1


class EcuNode(Node):
    """Legitimate ECU that owns `owned_id`. With parrot=True it runs Parrot
    Algorithm 1 (Second-Strike) to defend that ID."""

    MONITOR, BURST, FINAL = "monitor", "burst", "final"

    def __init__(
        self,
        name: str,
        owned_id: int,
        payload: bytes = b"\x11\x22\x33\x44",
        period_bits: int = 2000,
        phase: int = 0,
        parrot: bool = False,
        min_tx_gap_us: float = 0.0,
        burst_nd: int = PARROT_BURST_ND,
        final_dmessages: int = PARROT_FINAL_DMESSAGES,
    ):
        super().__init__(name, min_tx_gap_us=min_tx_gap_us)
        self.owned_id = owned_id
        self.payload = payload
        self.period_bits = period_bits
        self.next_tx = phase
        self.parrot = parrot
        self.burst_nd = burst_nd
        self.final_dmessages = final_dmessages

        # Algorithm 1 state
        self.mode = self.MONITOR
        self.suspect_found = False
        self.reached_passive = False
        self.burst_sent = 0
        self.final_remaining = 0
        # Telemetry
        self.detections = 0
        self.dmessages_sent = 0
        self.defense_log: list[tuple[int, str]] = []
        # Normal-traffic queuing delay: (release_t, start_t - release_t) bits,
        # and periods skipped because the previous instance was still queued.
        self.latencies: list[tuple[int, int]] = []
        self.missed_periods = 0

    # -- scheduling ---------------------------------------------------------
    @property
    def defending(self) -> bool:
        return self.mode != self.MONITOR

    def ready(self, t: int) -> bool:
        if self.bus_off or t < self.earliest_tx_t:
            return False
        if self.pending_frame is not None or self.defending:
            return True        # Dmessages go out back-to-back
        return t >= self.next_tx

    def next_wake(self, t: int) -> float:
        if self.bus_off:
            return INF
        if self.pending_frame is not None or self.defending:
            return max(self.earliest_tx_t, t + 1)
        return max(self.earliest_tx_t, self.next_tx, t + 1)

    def dmessage(self) -> Frame:
        """Dmessage: own ID, same DLC as normal traffic, all-dominant data."""
        return Frame(self.owned_id, b"\x00" * max(1, len(self.payload)))

    def frame(self) -> Frame:
        if self.pending_frame is not None:
            return self.pending_frame
        if self.defending:
            return self.dmessage()
        return Frame(self.owned_id, self.payload)

    def scheduled_sent(self, t: int) -> None:
        sent = self.frame()
        self.pending_frame = None
        # A Dmessage is only one if we are defending: a normal frame may also
        # carry an all-zero payload.
        dmsg = self.defending and sent.arb_id == self.owned_id and is_dmessage(sent)
        if not dmsg and self.next_tx <= t:
            self.latencies.append((self.next_tx, t - self.next_tx))
        periods = 0
        while self.next_tx <= t:
            self.next_tx += self.period_bits
            periods += 1
        if not dmsg and periods > 1:
            self.missed_periods += periods - 1
        if dmsg:
            self._dmessage_completed(t)

    # -- Algorithm 1 (Second-Strike) ----------------------------------------
    def _set_mode(self, t: int, mode: str) -> None:
        self.mode = mode
        self.defense_log.append((t, mode))

    def _dmessage_completed(self, t: int) -> None:
        self.dmessages_sent += 1
        if self.mode == self.BURST:
            if self.reached_passive:
                # Won the symmetry-breaking collision: final strike.
                self.final_remaining = self.final_dmessages
                self._set_mode(t, self.FINAL)
                return
            self.burst_sent += 1
            if self.burst_sent >= self.burst_nd:
                # No collision during the burst: stand down.
                self._end_defense(t)
        elif self.mode == self.FINAL:
            self.final_remaining -= 1
            if self.final_remaining <= 0:
                self._end_defense(t)

    def _end_defense(self, t: int) -> None:
        self.suspect_found = False
        self.reached_passive = False
        self.burst_sent = 0
        self.final_remaining = 0
        self._set_mode(t, self.MONITOR)

    def observe(self, ev: BusEvent) -> None:
        if not self.parrot or self.bus_off:
            return
        # Burst phase: our own TEC tells us when the colliding pair (us and
        # the attacker, charged symmetrically) has reached ERROR_PASSIVE.
        if self.mode == self.BURST and self.estate.state is NodeState.ERROR_PASSIVE:
            self.reached_passive = True
        # Detection: a completed frame with our ID that we did not send.
        if (self.mode == self.MONITOR and ev.kind == "tx"
                and ev.arb_id == self.owned_id and ev.winner is not self):
            self.suspect_found = True
            self.detections += 1
            self.burst_sent = 0
            self.reached_passive = False
            self.pending_frame = None   # drop queued normal traffic
            self._set_mode(ev.t_bits, self.BURST)


class Chester(Node):
    """Assisting neighbour node (fast controller). Seeing a Dmessage or an
    error-aborted frame on a protected ID activates it; while active it
    sends an ADmessage every `period_bits` (None = back-to-back). It stands
    down `active_window_bits` after the last such sign of the defense."""

    def __init__(
        self,
        name: str = "CHESTER",
        protected_ids: tuple[int, ...] = (),
        assist_id: int = CHESTER_ID,
        dlc: int = CHESTER_DLC,
        period_bits: int | None = None,
        active_window_bits: int = CHESTER_ACTIVE_WINDOW_BITS,
        min_tx_gap_us: float = 0.0,
    ):
        super().__init__(name, min_tx_gap_us=min_tx_gap_us)
        self.protected_ids = set(protected_ids)
        self.assist_id = assist_id
        self.dlc = dlc
        self.period_bits = period_bits
        self.active_window_bits = active_window_bits
        self.active_until = -1
        self.next_tx = 0
        self.activations = 0
        self.admessages_sent = 0

    @classmethod
    def at_frequency(cls, hz: float, bitrate: int, **kw) -> "Chester":
        return cls(period_bits=max(1, int(round(bitrate / hz))), **kw)

    def admessage(self) -> Frame:
        return Frame(self.assist_id, b"\x00" * self.dlc)

    def active(self, t: int) -> bool:
        return t <= self.active_until

    def ready(self, t: int) -> bool:
        if self.bus_off or t < self.earliest_tx_t:
            return False
        if self.pending_frame is not None:
            return True
        return self.active(t) and t >= self.next_tx

    def next_wake(self, t: int) -> float:
        if self.bus_off:
            return INF
        if self.pending_frame is not None:
            return max(self.earliest_tx_t, t + 1)
        wake = max(self.earliest_tx_t, self.next_tx, t + 1)
        return wake if wake <= self.active_until else INF

    def frame(self) -> Frame:
        return self.pending_frame or self.admessage()

    def scheduled_sent(self, t: int) -> None:
        self.pending_frame = None
        self.admessages_sent += 1
        self.next_tx = t + (self.period_bits or 0)

    def observe(self, ev: BusEvent) -> None:
        if self.bus_off or ev.arb_id not in self.protected_ids:
            return
        if ev.kind == "abort" or (ev.frame is not None and is_dmessage(ev.frame)):
            if not self.active(ev.t_bits):
                self.activations += 1
                self.next_tx = ev.t_bits
            self.active_until = ev.t_bits + self.active_window_bits


class Attacker(Node):
    def __init__(
        self,
        name: str,
        target_id: int,
        spoof_payload: bytes = b"\xDE\xAD\xBE\xEF",
        inject_period_bits: int = 1500,
        phase: int = 500,
        max_injections: int | None = None,
        min_tx_gap_us: float = 0.0,
        jitter: float = 0.0,
        seed: int = 0,
    ):
        super().__init__(name, min_tx_gap_us=min_tx_gap_us)
        self.jitter_bits = int(inject_period_bits * jitter)
        self.rng = random.Random(seed)
        self.target_id = target_id
        self.spoof_payload = spoof_payload
        self.inject_period_bits = inject_period_bits
        self.next_tx = phase
        self.injections = 0
        self.max_injections = max_injections

    def ready(self, t: int) -> bool:
        if self.bus_off or t < self.earliest_tx_t:
            return False
        if self.pending_frame is not None:
            return True
        if t < self.next_tx:
            return False
        if self.max_injections is not None and self.injections >= self.max_injections:
            return False
        return True

    def next_wake(self, t: int) -> float:
        if self.bus_off:
            return INF
        if self.pending_frame is not None:
            return max(self.earliest_tx_t, t + 1)
        if self.max_injections is not None and self.injections >= self.max_injections:
            return INF
        return max(self.earliest_tx_t, self.next_tx, t + 1)

    def frame(self) -> Frame:
        if self.pending_frame is not None:
            return self.pending_frame
        return Frame(self.target_id, self.spoof_payload)

    def scheduled_sent(self, t: int) -> None:
        self.pending_frame = None
        while self.next_tx <= t:
            jit = self.rng.randint(-self.jitter_bits, self.jitter_bits) if self.jitter_bits else 0
            self.next_tx += self.inject_period_bits + jit


# ---------------------------------------------------------------------------
# Bus
# ---------------------------------------------------------------------------
@dataclass
class Snapshot:
    t_bits: int
    t_ms: float
    event: str
    winner: str
    counters: dict          # name -> (tec, rec, state)
    spoof_landed: bool


class Bus:
    def __init__(self, nodes: list[Node], bitrate: int = 500_000):
        self.nodes = nodes
        self.bitrate = bitrate
        self.bit_period_s = 1.0 / bitrate
        self.log: list[Snapshot] = []
        self.spoof_success = 0
        self.spoof_suppressed = 0

    def _counters(self) -> dict:
        return {
            n.name: (n.estate.tec, n.estate.rec, n.estate.state.value)
            for n in self.nodes
        }

    def _record(self, t: int, event: str, winner: str, spoof_landed: bool) -> None:
        self.log.append(
            Snapshot(
                t_bits=t,
                t_ms=t * self.bit_period_s * 1000.0,
                event=event,
                winner=winner,
                counters=self._counters(),
                spoof_landed=spoof_landed,
            )
        )

    def _broadcast(self, ev: BusEvent) -> None:
        for n in self.nodes:
            if not n.bus_off:
                n.observe(ev)

    def _evaluate_interframe_gaps(self, available_recessive_bits: int) -> None:
        """Check pending Passive Error Flags against the recessive gap before SOF."""
        for n in self.nodes:
            if n.estate.pending_passive_flag and not n.bus_off:
                n.estate.consume_interframe_recessive_bits(available_recessive_bits)

    def run(
        self,
        duration_bits: int = 400_000,
        stop_when: Callable[[], bool] | None = None,
    ) -> list[Snapshot]:
        """Simulate up to duration_bits; stop early once stop_when() holds
        (checked after every bus event)."""
        t = 0
        last_frame_end_t: int | None = None

        while t < duration_bits:
            ready = [n for n in self.nodes if hasattr(n, "ready") and n.ready(t)]
            if not ready:
                # Jump over idle bits to the next instant any node can start.
                wake = min((n.next_wake(t) for n in self.nodes), default=INF)
                if wake == INF:
                    break
                t = int(wake)
                continue

            # Evaluate recessive gap since the previous frame ended
            if last_frame_end_t is not None:
                idle_bits = max(0, t - last_frame_end_t)
                self._evaluate_interframe_gaps(FRAME_TAIL_RECESSIVE_BITS + idle_bits)
                # Re-filter in case a Form Error drove a ready node to BUS_OFF
                ready = [n for n in ready if not n.bus_off]
                if not ready:
                    t += 1
                    continue

            contenders = [(n, n.frame()) for n in ready]

            # --- Resolve & apply CAN error rules ---------------------------
            if len(contenders) == 1:
                node, frame = contenders[0]
                winner, losers_bit, losers_arb = node, [], []
                result_field = "solo"
                node.estate.transmit_ok()
                for obs in self.nodes:
                    if obs is not node and not obs.bus_off:
                        obs.estate.receive_ok()
            else:
                entries = [(n, encode(f)) for (n, f) in contenders]
                contender_nodes = [n for n, _ in contenders]
                observers = [n for n in self.nodes if n not in contender_nodes]
                res = resolve_collision(entries)
                res = apply_collision_errors(contender_nodes, res, observers)
                winner = res.winner
                losers_bit = res.bit_error_losers
                losers_arb = res.arb_losers
                result_field = res.resolved_at_field

            # --- Case 1: Active Error Flag aborted the frame ---------------
            if winner is None:
                if any(isinstance(n, Attacker) for n, _ in contenders):
                    self.spoof_suppressed += 1

                frame_end_t = t + ACTIVE_ERROR_OVERHEAD_BITS
                for n, f in contenders:
                    if not n.bus_off:
                        # Automatic retransmission: keep frame pending
                        n.pending_frame = f
                        n.set_next_tx_cooldown(frame_end_t, self.bitrate)
                    else:
                        n.pending_frame = None

                self._record(t, f"abort({result_field})", "NONE", False)
                aborted_ids = {f.arb_id for n, f in contenders if n in losers_bit}
                self._broadcast(BusEvent(
                    t, "abort", min(aborted_ids or {contenders[0][1].arb_id}),
                    None, None, [n for n, _ in contenders]))
                last_frame_end_t = frame_end_t
                t = frame_end_t + IFS_BITS
                if stop_when is not None and stop_when():
                    break
                continue

            # --- Case 2: A winning frame completed -------------------------
            frame_by_node = {id(n): f for (n, f) in contenders}
            winning_frame = frame_by_node[id(winner)]
            frame_len = len(encode(winning_frame))
            frame_end_t = t + frame_len

            spoof_landed = isinstance(winner, Attacker)
            if any(isinstance(n, Attacker) for n, _ in contenders):
                if spoof_landed:
                    self.spoof_success += 1
                else:
                    self.spoof_suppressed += 1

            # Winner succeeded: clear pending frame and advance period
            winner.pending_frame = winning_frame
            winner.scheduled_sent(t)
            winner.set_next_tx_cooldown(frame_end_t, self.bitrate)
            if isinstance(winner, Attacker):
                winner.injections += 1

            # Arbitration losers & passive bit-error losers: auto-retransmit
            for ln in losers_arb:
                if not ln.bus_off:
                    ln.pending_frame = frame_by_node[id(ln)]
                    ln.earliest_tx_t = max(ln.earliest_tx_t, frame_end_t + IFS_BITS)
            for ln in losers_bit:
                if not ln.bus_off:
                    ln.pending_frame = frame_by_node[id(ln)]
                    ln.set_next_tx_cooldown(frame_end_t, self.bitrate)
                else:
                    ln.pending_frame = None

            self._record(t, f"tx({result_field})", winner.name, spoof_landed)
            self._broadcast(BusEvent(
                t, "tx", winning_frame.arb_id, winning_frame, winner,
                [n for n, _ in contenders]))
            last_frame_end_t = frame_end_t
            t = frame_end_t + IFS_BITS
            if stop_when is not None and stop_when():
                break

        return self.log