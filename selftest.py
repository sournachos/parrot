"""
selftest.py -- Unit and protocol-rule checks for parrot_sim/can_core.py.

Run from the repository root:
    python selftest.py
"""

from __future__ import annotations

from parrot_sim.can_core import (
    DOMINANT,
    RECESSIVE,
    ErrorState,
    Frame,
    NodeState,
    apply_collision_errors,
    encode,
    resolve_collision,
)


class _DummyNode:
    """Minimal node stand-in for testing can_core without the full bus scheduler."""

    def __init__(self, name: str, bus_off: bool = False):
        self.name = name
        self.estate = ErrorState()
        self.bus_off = bus_off


def _max_consecutive_run(bits: list[int]) -> int:
    """Return the longest run of identical consecutive bits in a sequence."""
    if not bits:
        return 0
    best = 1
    current = 1
    for prev, curr in zip(bits, bits[1:]):
        if curr == prev:
            current += 1
            if current > best:
                best = current
        else:
            current = 1
    return best


def test_frame_encoding_and_bit_stuffing() -> None:
    """Verify standard frame fields, stuffing limits, and unstuffed trailer."""
    frame = Frame(arb_id=0x00F, data=b"\x00" * 7)
    assert frame.dlc == 7

    stream = encode(frame)
    # Must start with dominant SOF (0) and end with 7 recessive EOF bits (1)
    assert stream[0] == (DOMINANT, "sof")
    assert stream[-7:] == [(RECESSIVE, "eof")] * 7

    # In the stuffed region (before crcdelim), no run of equal bits may exceed 5
    stuffed_prefix = [
        bit for (bit, field_name) in stream
        if field_name not in {"crcdelim", "ack", "ackdelim", "eof"}
    ]
    assert _max_consecutive_run(stuffed_prefix) <= 5


def test_arbitration_lower_id_wins_without_bit_error() -> None:
    """Verify dominant 0 wins wired-AND arbitration with no bit error."""
    high_prio = _DummyNode("HighPrio")   # ID 0x100 -> binary 001_0000_0000
    low_prio = _DummyNode("LowPrio")     # ID 0x200 -> binary 010_0000_0000
    observer = _DummyNode("Observer")

    s_high = encode(Frame(0x100, b"\xAA"))
    s_low = encode(Frame(0x200, b"\x55"))

    res = resolve_collision([(high_prio, s_high), (low_prio, s_low)])
    assert res.winner is high_prio
    assert res.arb_losers == [low_prio]
    assert res.bit_error_losers == []
    assert res.resolved_at_field == "id"

    res = apply_collision_errors([high_prio, low_prio], res, [observer])
    assert res.aborted_by_active_error is False
    assert high_prio.estate.tec == 0
    assert low_prio.estate.tec == 0
    assert observer.estate.rec == 0


def test_sixteen_active_collisions_reach_error_passive() -> None:
    """Verify 16 active-error collisions drive both colliding nodes to TEC=128."""
    alice = _DummyNode("Alice")
    eve = _DummyNode("Eve")
    bob = _DummyNode("Bob")

    alice_stream = encode(Frame(0x00F, b"\x00" * 7))
    eve_stream = encode(Frame(0x00F, b"\xFF" * 7))

    for step in range(1, 17):
        res = resolve_collision([(alice, alice_stream), (eve, eve_stream)])
        res = apply_collision_errors([alice, eve], res, [bob])
        assert res.aborted_by_active_error is True, f"Expected active abort at step {step}"
        assert res.winner is None
        assert alice.estate.tec == step * 8
        assert eve.estate.tec == step * 8
        assert bob.estate.rec == step

    assert alice.estate.tec == 128
    assert eve.estate.tec == 128
    assert alice.estate.state is NodeState.ERROR_PASSIVE
    assert eve.estate.state is NodeState.ERROR_PASSIVE


def test_seventeenth_collision_breaks_symmetry() -> None:
    """Verify passive error flags let dominant Alice complete while Eve hits TEC=136."""
    alice = _DummyNode("Alice")
    eve = _DummyNode("Eve")
    bob = _DummyNode("Bob")

    # Bring both nodes to TEC=128 (ERROR_PASSIVE)
    alice.estate.tec = 128
    alice.estate._reclassify()
    eve.estate.tec = 128
    eve.estate._reclassify()
    assert alice.estate.state is NodeState.ERROR_PASSIVE
    assert eve.estate.state is NodeState.ERROR_PASSIVE

    alice_stream = encode(Frame(0x00F, b"\x00" * 7))
    eve_stream = encode(Frame(0x00F, b"\xFF" * 7))

    res17 = resolve_collision([(alice, alice_stream), (eve, eve_stream)])
    res17 = apply_collision_errors([alice, eve], res17, [bob])

    assert res17.aborted_by_active_error is False
    assert res17.winner is alice
    assert alice.estate.tec == 127
    assert alice.estate.state is NodeState.ERROR_ACTIVE
    assert eve.estate.tec == 136
    assert eve.estate.state is NodeState.ERROR_PASSIVE
    assert eve.estate.pending_passive_flag is True


def test_short_gaps_drive_bus_off_and_long_gap_escapes() -> None:
    """Verify <14 recessive bits cause form errors to bus-off, while >=14 clears flag."""
    # Case A: 15 consecutive short gaps (11 recessive bits < 14) -> 136 + 15*8 = 256 (BUS_OFF)
    eve_trapped = _DummyNode("EveTrapped")
    eve_trapped.estate.tec = 136
    eve_trapped.estate._reclassify()
    eve_trapped.estate.arm_passive_error_flag()

    for _ in range(15):
        form_err = eve_trapped.estate.consume_interframe_recessive_bits(11)
        assert form_err is True

    assert eve_trapped.estate.tec == 256
    assert eve_trapped.estate.state is NodeState.BUS_OFF
    assert eve_trapped.estate.pending_passive_flag is False

    # Case B: Wide gap (39 recessive bits >= 14, e.g. slow controller) -> flag completes & escapes
    eve_escaped = _DummyNode("EveEscaped")
    eve_escaped.estate.tec = 136
    eve_escaped.estate._reclassify()
    eve_escaped.estate.arm_passive_error_flag()

    form_err_long = eve_escaped.estate.consume_interframe_recessive_bits(39)
    assert form_err_long is False
    assert eve_escaped.estate.pending_passive_flag is False
    assert eve_escaped.estate.tec == 136
    assert eve_escaped.estate.state is NodeState.ERROR_PASSIVE


def test_collision_counter_edge_cases() -> None:
    """Verify arb-only losers, observers, and already bus-off nodes."""
    winner = _DummyNode("Winner")        # ID 0x00F, data 0x00
    bit_loser = _DummyNode("BitLoser")   # ID 0x00F, data 0xFF
    arb_loser = _DummyNode("ArbLoser")   # ID 0x200 (loses in ID field)
    observer = _DummyNode("Observer")
    dead_node = _DummyNode("DeadNode", bus_off=True)
    dead_node.estate.tec = 256
    dead_node.estate._reclassify()

    s_win = encode(Frame(0x00F, b"\x00"))
    s_bit = encode(Frame(0x00F, b"\xFF"))
    s_arb = encode(Frame(0x200, b"\x55"))

    contenders = [winner, bit_loser, arb_loser]
    res = resolve_collision([(winner, s_win), (bit_loser, s_bit), (arb_loser, s_arb)])
    res = apply_collision_errors(contenders, res, [observer, dead_node])

    assert res.aborted_by_active_error is True
    assert winner.estate.tec == 8
    assert bit_loser.estate.tec == 8
    assert arb_loser.estate.tec == 0     # arbitration loser takes no error
    assert observer.estate.rec == 1      # active observer increments REC
    assert dead_node.estate.rec == 0     # bus-off node does not update counters


def test_bus_integration_smoke() -> None:
    """Verify Bus, EcuNode, and Attacker integrate cleanly without CollisionModel."""
    from parrot_sim.simulator import Attacker, Bus, EcuNode

    owner = EcuNode("ECU_0x120", 0x120, period_bits=2000, parrot=True)
    atk = Attacker("ATTACKER", 0x120, inject_period_bits=1500, phase=500)
    bus = Bus([owner, atk])
    log = bus.run(duration_bits=50_000)

    assert len(log) > 0
    assert atk.estate.tec > 0

def test_bus_retransmission_and_interframe_gap_timing() -> None:
    """Verify fast gap (3 us) drives pending passive flag to BUS_OFF while slow gap (31 us) escapes."""
    from parrot_sim.simulator import Bus, EcuNode

    # Fast sender (3 us @ 1 Mbps -> 8 + 3 = 11 recessive bits < 14) -> Form Error -> BUS_OFF
    fast_alice = EcuNode("FastAlice", 0x00F, b"\x00" * 7, period_bits=1, phase=0, min_tx_gap_us=3.0)
    eve_trapped = EcuNode("Eve", 0x010, b"\xFF" * 7, period_bits=100_000, phase=100_000)
    eve_trapped.estate.tec = 136
    eve_trapped.estate._reclassify()
    eve_trapped.estate.arm_passive_error_flag()

    bus_fast = Bus([fast_alice, eve_trapped], bitrate=1_000_000)
    bus_fast.run(duration_bits=5_000)
    assert eve_trapped.estate.state is NodeState.BUS_OFF

    # Slow sender (31 us @ 1 Mbps -> 8 + 31 = 39 recessive bits >= 14) -> Escapes
    slow_alice = EcuNode("SlowAlice", 0x00F, b"\x00" * 7, period_bits=1, phase=0, min_tx_gap_us=31.0)
    eve_escaped = EcuNode("Eve", 0x010, b"\xFF" * 7, period_bits=100_000, phase=100_000)
    eve_escaped.estate.tec = 136
    eve_escaped.estate._reclassify()
    eve_escaped.estate.arm_passive_error_flag()

    bus_slow = Bus([slow_alice, eve_escaped], bitrate=1_000_000)
    bus_slow.run(duration_bits=5_000)
    assert eve_escaped.estate.state is NodeState.ERROR_PASSIVE
    assert eve_escaped.estate.pending_passive_flag is False

def test_parrot_defender_stays_error_active() -> None:
    """Under Parrot the first spoof lands (it is what triggers detection), the
    attacker then reaches bus-off while the owner peaks at TEC=128 during the
    16 active collisions and recovers to ERROR_ACTIVE afterward."""
    from parrot_sim.simulator import Attacker, Bus, EcuNode

    owner = EcuNode("ECU_0x120", 0x120, period_bits=2000, parrot=True)
    atk = Attacker("ATTACKER", 0x120, inject_period_bits=1500, phase=500)
    bus = Bus([owner, atk])
    log = bus.run(duration_bits=200_000)

    owner_tec = [s.counters[owner.name][0] for s in log if owner.name in s.counters]

    assert atk.bus_off
    assert bus.spoof_success == 1        # Second-Strike: the first spoof lands
    assert max(owner_tec) == 128
    assert owner.estate.state is NodeState.ERROR_ACTIVE
    assert owner.estate.tec < 128


def test_parrot_detection_requires_foreign_frame_with_own_id() -> None:
    """suspectFound is raised only by a completed frame carrying the owner's
    ID that the owner did not send -- not by its own traffic or other IDs."""
    from parrot_sim.simulator import Attacker, Bus, EcuNode

    owner = EcuNode("ECU_0x120", 0x120, period_bits=2000, parrot=True)
    other = EcuNode("ECU_0x200", 0x200, period_bits=2600, phase=300, parrot=True)
    Bus([owner, other]).run(duration_bits=50_000)
    assert owner.detections == 0 and other.detections == 0
    assert owner.mode == EcuNode.MONITOR

    owner = EcuNode("ECU_0x120", 0x120, period_bits=2000, parrot=True)
    atk = Attacker("ATTACKER", 0x120, inject_period_bits=10**9, phase=500,
                   max_injections=1)
    Bus([owner, atk]).run(duration_bits=600)
    assert owner.suspect_found and owner.detections == 1
    assert owner.mode == EcuNode.BURST


def test_second_strike_burst_then_fifteen_final_dmessages() -> None:
    """Algorithm 1: burst until the owner sees itself ERROR_PASSIVE (both at
    TEC=128), win the 17th collision (127 vs 136), then 15 final Dmessages
    take the attacker to 136 + 15*8 = 256."""
    from parrot_sim.simulator import Attacker, Bus, EcuNode, is_dmessage

    owner = EcuNode("ECU_0x120", 0x120, period_bits=2000, parrot=True)
    atk = Attacker("ATTACKER", 0x120, inject_period_bits=1500, phase=500)
    bus = Bus([owner, atk])
    log = bus.run(duration_bits=20_000)

    assert [m for _, m in owner.defense_log] == ["burst", "final", "monitor"]
    aborts = [s for s in log if s.event.startswith("abort")]
    assert len(aborts) == 16
    assert aborts[-1].counters["ATTACKER"][0] == 128
    assert aborts[-1].counters["ECU_0x120"][0] == 128

    t_final = dict((m, t) for t, m in owner.defense_log)["final"]
    strike = next(s for s in log if s.t_bits == t_final)
    assert strike.winner == "ECU_0x120"
    assert strike.counters["ECU_0x120"][0] == 127
    assert strike.counters["ATTACKER"][0] == 136

    final_frames = [s for s in log if t_final < s.t_bits and s.winner == "ECU_0x120"]
    assert len(final_frames) >= owner.final_dmessages == 15
    assert atk.bus_off and atk.estate.tec == 256
    assert is_dmessage(owner.dmessage()) and owner.dmessage().arb_id == 0x120


def test_burst_stands_down_after_nd_dmessages() -> None:
    """With no further spoof to collide with, the burst ends after ND
    Dmessages and the owner returns to monitoring with clean counters."""
    from parrot_sim.simulator import Attacker, Bus, EcuNode

    owner = EcuNode("ECU_0x120", 0x120, period_bits=2000, parrot=True, burst_nd=10)
    atk = Attacker("ATTACKER", 0x120, inject_period_bits=1500, phase=500,
                   max_injections=1)
    Bus([owner, atk]).run(duration_bits=20_000)

    assert owner.detections == 1
    assert owner.dmessages_sent == 10
    assert owner.mode == EcuNode.MONITOR and not owner.suspect_found
    assert owner.estate.tec == 0 and not atk.bus_off


def test_chester_frame_and_activation() -> None:
    """Chester's ADmessage is ID 0x022, DLC 7, data 0x00; ordinary traffic on
    the protected ID never activates it, a Dmessage on it does."""
    from parrot_sim.simulator import Bus, Chester, EcuNode

    ch = Chester(protected_ids=(0x00F,))
    ad = ch.admessage()
    assert (ad.arb_id, ad.dlc, ad.data) == (0x022, 7, b"\x00" * 7)

    owner = EcuNode("OWNER", 0x00F, payload=b"\x11" * 7, period_bits=10_000, parrot=True)
    quiet = Chester.at_frequency(8000, 1_000_000, protected_ids=(0x00F,))
    Bus([owner, quiet], bitrate=1_000_000).run(duration_bits=100_000)
    assert quiet.activations == 0 and quiet.admessages_sent == 0

    # A fast owner's back-to-back Dmessages (0x00F) win every arbitration
    # against 0x022: Chester activates but only fills idle time, so it gets
    # on the bus only when the owner is slow (SJA1000-like turnaround).
    for turnaround_us, expect_frames in ((0.0, False), (31.0, True)):
        owner = EcuNode("OWNER", 0x00F, payload=b"\x11" * 7, period_bits=10_000,
                        parrot=True, min_tx_gap_us=turnaround_us)
        owner.mode = EcuNode.BURST        # defending: sends Dmessages
        helper = Chester.at_frequency(8000, 1_000_000, protected_ids=(0x00F,))
        Bus([owner, helper], bitrate=1_000_000).run(duration_bits=5_000)
        assert helper.activations == 1
        assert (helper.admessages_sent > 0) is expect_frames


def _paper_setup(turnaround_us, chester_hz=None, seed=0):
    """1 Mbit/s, ID 0x00F, DLC 7, 200 Hz attacker with 10 % jitter."""
    import random
    from parrot_sim.simulator import Attacker, Bus, Chester, EcuNode

    rng = random.Random(seed)
    owner = EcuNode("OWNER", 0x00F, payload=b"\x11" * 7, period_bits=10_000,
                    phase=rng.randrange(10_000), parrot=True,
                    min_tx_gap_us=turnaround_us)
    atk = Attacker("ATTACKER", 0x00F, spoof_payload=b"\xDE" * 7,
                   inject_period_bits=5_000, phase=rng.randrange(5_000),
                   jitter=0.1, seed=seed + 1000)
    nodes = [owner, atk]
    ch = None
    if chester_hz:
        ch = Chester.at_frequency(chester_hz, 1_000_000, protected_ids=(0x00F,))
        nodes.append(ch)
    return Bus(nodes, bitrate=1_000_000), owner, atk, ch


def test_controller_speed_and_chester_rescue() -> None:
    """Paper experiments in miniature: an FPGA-speed defender ejects the
    attacker; an SJA1000-speed defender cannot (the attacker's queued spoof
    always starts during its 31 us turnaround); Chester at 8 kHz rescues it
    and stands down once the defense is over."""
    bus, owner, atk, _ = _paper_setup(3.0)
    bus.run(1_000_000, stop_when=lambda: atk.bus_off)
    assert atk.bus_off and bus.spoof_success == 1 and not owner.bus_off

    bus, owner, atk, _ = _paper_setup(31.0)
    bus.run(300_000)
    assert not atk.bus_off and bus.spoof_success > 50

    bus, owner, atk, ch = _paper_setup(31.0, chester_hz=8000)
    log = bus.run(1_000_000)
    assert atk.bus_off and not owner.bus_off and not ch.bus_off
    t_busoff = next(s.t_bits for s in log if s.counters["ATTACKER"][2] == "bus_off")
    last_chester = max(s.t_bits for s in log if s.winner == "CHESTER")
    assert last_chester <= t_busoff + 2 * ch.active_window_bits


def test_attacker_jitter_and_latency_telemetry() -> None:
    """Attacker jitter stays within +/- jitter * period, and EcuNode records
    the queuing delay of its normal frames."""
    from parrot_sim.simulator import Attacker, Bus, EcuNode

    atk = Attacker("A", 0x100, inject_period_bits=1_000, phase=0, jitter=0.1, seed=3)
    bus = Bus([atk], bitrate=1_000_000)
    log = bus.run(200_000)
    starts = [s.t_bits for s in log if s.winner == "A"]
    gaps = [b - a for a, b in zip(starts, starts[1:])]
    assert gaps and all(900 <= g <= 1_100 for g in gaps) and len(set(gaps)) > 1

    hi = EcuNode("HI", 0x010, payload=b"\x00" * 8, period_bits=1_000, phase=0)
    lo = EcuNode("LO", 0x200, payload=b"\x00" * 8, period_bits=1_000, phase=0)
    Bus([hi, lo], bitrate=1_000_000).run(10_000)
    assert all(d == 0 for _, d in hi.latencies)
    assert lo.latencies and all(d > 0 for _, d in lo.latencies)   # waits for HI


def run_all() -> None:
    tests = [
        test_frame_encoding_and_bit_stuffing,
        test_arbitration_lower_id_wins_without_bit_error,
        test_sixteen_active_collisions_reach_error_passive,
        test_seventeenth_collision_breaks_symmetry,
        test_short_gaps_drive_bus_off_and_long_gap_escapes,
        test_collision_counter_edge_cases,
        test_bus_integration_smoke,
        test_bus_retransmission_and_interframe_gap_timing,
        test_parrot_defender_stays_error_active,
        test_parrot_detection_requires_foreign_frame_with_own_id,
        test_second_strike_burst_then_fifteen_final_dmessages,
        test_burst_stands_down_after_nd_dmessages,
        test_chester_frame_and_activation,
        test_controller_speed_and_chester_rescue,
        test_attacker_jitter_and_latency_telemetry,
    ]
    for fn in tests:
        fn()
        print(f"[PASS] {fn.__name__}")
    print(f"\nAll {len(tests)} selftests passed.")


if __name__ == "__main__":
    run_all()