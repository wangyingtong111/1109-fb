"""Shared stimulus and cycle-accurate golden model for SamplePath.

Both the Migen simulator test and the generated-Verilog replay use the exact
same list of per-cycle input vectors, so the two replays cannot drift apart.
Each vector is a dict with the input values sampled on that rising edge:

    in_valid, in_data, in_tag, pause, flush, alarm_event, alarm_ack

``build_scenarios`` returns a list of (name, vectors, checkpoints) tuples.
Checkpoints are (cycle, signal_name, expected_value) assertions evaluated
after the rising edge of ``cycle`` (i.e. on the registered outputs).
"""


ALARM_WIDTH = 4
ALARM_MAX = (1 << ALARM_WIDTH) - 1


def vec(in_valid=0, in_data=0, in_tag=0, pause=0, flush=0,
        alarm_event=0, alarm_ack=0):
    return dict(in_valid=in_valid, in_data=in_data, in_tag=in_tag,
                pause=pause, flush=flush,
                alarm_event=alarm_event, alarm_ack=alarm_ack)


def golden_model(vectors):
    """Cycle-accurate software replica of the SamplePath RTL.

    Returns the per-cycle output state *after* each rising edge, one dict per
    input vector, with keys s1_valid, s2_valid/out_valid, out_data, out_tag,
    alarm and alarm_count.
    """
    s1_valid = 0
    s1_data = 0
    s1_tag = 0
    s2_valid = 0
    s2_data = 0
    s2_tag = 0
    alarm_count = 0
    trace = []
    for v in vectors:
        saturated = alarm_count == ALARM_MAX
        if v["flush"]:
            s1_valid = 0
            s2_valid = 0
        elif not v["pause"]:
            s2_valid, s2_data, s2_tag = s1_valid, s1_data, s1_tag
            s1_valid, s1_data, s1_tag = v["in_valid"], v["in_data"], v["in_tag"]
        if v["alarm_ack"]:
            alarm_count = 1 if (v["alarm_event"] and not saturated) else 0
        elif v["alarm_event"] and not saturated:
            alarm_count += 1
        trace.append(dict(
            s1_valid=s1_valid, s1_data=s1_data, s1_tag=s1_tag,
            out_valid=s2_valid, out_data=s2_data, out_tag=s2_tag,
            alarm=1 if alarm_count else 0, alarm_count=alarm_count))
    return trace


def build_scenarios():
    scenarios = []

    # 1. Free-running link: one input per cycle, fixed two-cycle latency.
    vectors = [vec(in_valid=1, in_data=10 + i, in_tag=i & 0xF)
               for i in range(12)]
    checkpoints = [
        (1, "out_valid", 1),
        (1, "out_data", 10),
        (1, "out_tag", 0),
        (2, "out_data", 11),
        (11, "out_data", 20),
    ]
    scenarios.append(("free_run", vectors, checkpoints))

    # 2. Plain pause without flush: both stages hold and resume unchanged.
    vectors = []
    for i in range(4):
        vectors.append(vec(in_valid=1, in_data=20 + i, in_tag=i + 1))
    vectors += [
        vec(pause=1, in_valid=1, in_data=90, in_tag=9),
        vec(pause=1, in_valid=1, in_data=91, in_tag=9),
        vec(pause=1, in_valid=1, in_data=92, in_tag=9),
    ]
    held = golden_model(vectors)
    held_out = (held[-1]["out_valid"], held[-1]["out_data"], held[-1]["out_tag"])
    held_s1 = (held[-1]["s1_valid"], held[-1]["s1_data"], held[-1]["s1_tag"])
    for i in range(4):
        vectors.append(vec(in_valid=1, in_data=40 + i, in_tag=5 + i))
    checkpoints = [
        (4, "out_valid", held_out[0]),
        (4, "out_data", held_out[1]),
        (4, "out_tag", held_out[2]),
        (6, "out_data", held_out[1]),
        (7, "out_data", held_s1[1]),
        (7, "out_tag", held_s1[2]),
    ]
    scenarios.append(("pause_hold", vectors, checkpoints))

    # 3. The headline case: two pauses with one flush in between.
    #    Stale samples buffered before the flush must never reappear; after
    #    resume the observer first sees a sample accepted post-flush.
    vectors = []
    for i in range(4):
        vectors.append(vec(in_valid=1, in_data=30 + i, in_tag=i + 2))
    pre_flush = golden_model(vectors)
    buffered_s1 = (pre_flush[-1]["s1_data"], pre_flush[-1]["s1_tag"])
    buffered_s2 = (pre_flush[-1]["out_data"], pre_flush[-1]["out_tag"])
    vectors += [
        vec(pause=1, in_valid=1, in_data=93, in_tag=9),
        vec(pause=1, flush=1, in_valid=1, in_data=94, in_tag=9),
        vec(pause=1, in_valid=1, in_data=95, in_tag=9),
        vec(pause=1, in_valid=1, in_data=96, in_tag=9),
    ]
    flush_cycle = 5
    vectors += [
        vec(in_valid=1, in_data=50, in_tag=6),
        vec(in_valid=1, in_data=51, in_tag=7),
        vec(in_valid=1, in_data=52, in_tag=8),
    ]
    trace = golden_model(vectors)
    first_valid = next(c for c, t in enumerate(trace)
                       if c > flush_cycle and t["out_valid"])
    checkpoints = [
        (flush_cycle, "out_valid", 0),
        (flush_cycle + 1, "out_valid", 0),
        (first_valid, "out_data", 50),
        (first_valid, "out_tag", 6),
        (first_valid + 1, "out_data", 51),
    ]
    scenarios.append(("pause_flush_resume", vectors, checkpoints,
                      dict(buffered_s1=buffered_s1,
                           buffered_s2=buffered_s2,
                           flush_cycle=flush_cycle,
                           first_valid=first_valid)))

    # 4. Alarm accumulation survives flushes; ack clears only the alarm.
    vectors = [
        vec(alarm_event=1),
        vec(alarm_event=1),
        vec(pause=1, flush=1, alarm_event=1),
        vec(pause=1),
        vec(),
    ]
    checkpoints = [
        (2, "alarm_count", 3),
        (2, "alarm", 1),
        (4, "alarm_count", 3),
    ]
    vectors += [
        vec(alarm_ack=1),
        vec(),
        vec(alarm_event=1),
    ]
    checkpoints += [
        (5, "alarm_count", 0),
        (5, "alarm", 0),
        (7, "alarm_count", 1),
    ]
    scenarios.append(("alarm_independent", vectors, checkpoints))

    # 5. Flush and acknowledge on the same cycle: both results must land.
    vectors = [
        vec(alarm_event=1),
        vec(alarm_event=1),
        vec(in_valid=1, in_data=60, in_tag=3),
        vec(in_valid=1, in_data=61, in_tag=4),
    ]
    vectors += [
        vec(pause=1, flush=1, alarm_ack=1, in_valid=1, in_data=97, in_tag=9),
        vec(pause=1),
        vec(in_valid=1, in_data=70, in_tag=5),
        vec(in_valid=1, in_data=71, in_tag=6),
        vec(in_valid=1, in_data=72, in_tag=7),
    ]
    trace = golden_model(vectors)
    first_valid = next(c for c, t in enumerate(trace) if c > 4 and t["out_valid"])
    checkpoints = [
        (4, "out_valid", 0),
        (4, "alarm_count", 0),
        (4, "alarm", 0),
        (5, "alarm_count", 0),
        (first_valid, "out_data", 70),
    ]
    scenarios.append(("flush_and_ack_same_cycle", vectors, checkpoints))

    # 6. Same-cycle event while ack is also pulsed is still counted.
    vectors = [
        vec(alarm_event=1),
        vec(alarm_ack=1, alarm_event=1),
        vec(),
    ]
    checkpoints = [
        (1, "alarm_count", 1),
        (1, "alarm", 1),
        (2, "alarm_count", 1),
    ]
    scenarios.append(("ack_with_event", vectors, checkpoints))

    # 7. After a flush a brand-new sample carrying the same tag as a flushed
    #    one must be treated as fresh (no tag-based "already flushed" memory).
    vectors = []
    for i in range(4):
        vectors.append(vec(in_valid=1, in_data=80 + i, in_tag=0xA))
    vectors += [
        vec(pause=1, flush=1),
        vec(pause=1),
        vec(in_valid=1, in_data=88, in_tag=0xA),
        vec(in_valid=1, in_data=89, in_tag=0xB),
        vec(in_valid=1, in_data=90, in_tag=0xC),
    ]
    trace = golden_model(vectors)
    first_valid = next(c for c, t in enumerate(trace) if c > 4 and t["out_valid"])
    checkpoints = [
        (4, "out_valid", 0),
        (first_valid, "out_valid", 1),
        (first_valid, "out_data", 88),
        (first_valid, "out_tag", 0xA),
    ]
    scenarios.append(("same_tag_after_flush", vectors, checkpoints))

    # 8. Saturating alarm count never wraps.
    vectors = [vec(alarm_event=1) for _ in range(ALARM_MAX + 4)]
    checkpoints = [
        (ALARM_MAX + 3, "alarm_count", ALARM_MAX),
        (ALARM_MAX + 3, "alarm", 1),
    ]
    scenarios.append(("alarm_saturates", vectors, checkpoints))

    return scenarios
