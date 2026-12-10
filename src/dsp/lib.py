# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Composable DSP blocks for the expression front end.

Each block takes a `Builder` and input `Node`(s) and returns an output `Node`, so
blocks chain with ordinary function calls and operators. Every block is built from
the hardware-confirmed ops only; the one-sample delay is a state cell (read gives
the previous tick's value, the assignment sets the next), which is the z^-1 these
filters are made of. No native delay-memory form is used, so everything here
emulates exactly offline.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dsl import Builder, Node  # noqa: E402


def negate(b: Builder, x: Node) -> Node:
    """-x, as a single reverse-subtract (rY - rX with rY = 0). Composes the measured A.rsub op;
    no bitwise sign-flip instruction is used. -(-1.0) is +1.0, which is outside the [-1, 1) grid
    and saturates like any other overflow (the emulator reports it rather than silently clipping)."""
    return b.rsub(x, b.const(0.0))


def scale_pow2(b: Builder, x: Node, k: int) -> Node:
    """x * 2**k for integer k, without a native barrel shifter. k <= 0 (attenuate) is one multiply
    by the exact constant 2**k (always inside [-1, 1)); k > 0 (amplify) is k successive self-adds
    (x+x doubles), each a measured A.add, so headroom is the caller's responsibility -- amplifying
    past the RAW range saturates and the emulator reports it. k == 0 returns x unchanged."""
    if k == 0:
        return x
    if k < 0:
        return x * b.const(2.0 ** k)
    y = x
    for _ in range(k):
        y = y + y
    return y


def delay1(b: Builder, x: Node, init: float = 0.0) -> Node:
    """One-sample delay (z^-1): returns x from the previous tick (init on tick 0)."""
    s = b.state(init)
    b.assign(s, x)
    return s


def delay(b: Builder, x: Node, delay_samples: int, max_delay: int | None = None) -> Node:
    """Ring-buffer delay: returns `x` delayed by `delay_samples` (>= 1) samples, in O(1) state.

    A single bank0 buffer, sized to the next power of two >= (max_delay or delay_samples) + 1, holds
    the history; a normalized write phase advances one slot per tick. The power-of-two size makes the
    phase step 1/N and the tap offset (N-D)/N exact in float32, so the pointer never drifts. The read
    happens before the write each tick, so the tap reads the sample stored D ticks ago (D >= 1 keeps
    the read and write slots distinct). Max buffer is 16384 slots (one bank0). `max_delay` sizes the
    buffer when you intend to modulate the tap later; today the tap is the fixed `delay_samples`.
    """
    D = int(delay_samples)
    if D < 1:
        raise ValueError("delay_samples must be >= 1")
    need = int(max_delay if max_delay is not None else D) + 1
    if need <= D:
        raise ValueError("max_delay must be >= delay_samples")
    n = 1
    while n < need:
        n <<= 1
    if n > 16384:
        raise ValueError(f"delay buffer of {n} slots exceeds bank0 (16384)")
    g = b.graph
    base = g.alloc_buffer(n, 0.0)
    # The pointer is a signed phasor in [-1, 1) (the DSP's native wrap folds to [-1, 1), not [0, 1)),
    # stepping 2/n per tick so one sweep of the range visits all n slots exactly once. The read tap
    # is a constant phase offset c = -D*(2/n) reduced into [-1, 1); wrap(p + c) lands D slots behind
    # (wrap folds the full [-2, 2) of p+c), i.e. the sample written D ticks ago. n a power of two keeps
    # the step and offset exact in f32. Read happens before the write each tick, and D >= 1 keeps the
    # read and write slots distinct.
    step = 2.0 / n
    p = b.state(0.0)
    g.idx_store(base, n, p._v, b._lift(x))             # write x at the pointer's slot (tick-end)
    c = ((-step * D) + 1.0) % 2.0 - 1.0                # read-tap offset, D slots back, folded to [-1,1)
    rp = b.wrap(p + b.const(c))
    y = b._wrap(g.idx_load(base, n, rp._v))            # read slot (write_ptr - D) mod n
    b.assign(p, b.wrap(p + b.const(step)))             # advance one slot
    return y


def delay_mod(b: Builder, x: Node, delay_signal: Node, max_delay: int) -> Node:
    """Modulated (runtime-variable) delay: like `delay`, but the tap moves with `delay_signal`.

    `delay_signal` is a node giving the delay in SAMPLES at each tick; keep it in [1, max_delay]
    (the caller owns that — `wrap` makes any value safe, it just wraps the ring). The tap snaps to
    the nearest whole slot (the silicon floors the ring index), so this is an *integer*-sample
    modulated delay: a complete variable-delay effect (chorus/flanger/pitch-mod), built only from
    already-sealed, hardware-confirmed ops (the same bank0 ring and `wrap`-folded phasor as `delay`,
    with the constant tap offset replaced by `delay_signal * step`). Sub-sample interpolation is a
    separate refinement. Buffer is the next power of two >= max_delay + 1 (<= 16384 slots).
    """
    M = int(max_delay)
    if M < 1:
        raise ValueError("max_delay must be >= 1")
    n = 1
    while n < M + 1:
        n <<= 1
    if n > 16384:
        raise ValueError(f"delay buffer of {n} slots exceeds bank0 (16384)")
    g = b.graph
    base = g.alloc_buffer(n, 0.0)
    step = 2.0 / n
    p = b.state(0.0)
    g.idx_store(base, n, p._v, b._lift(x))             # write x at the pointer's slot (tick-end)
    # read tap `delay_signal` slots back: phase = wrap(p - d*step). d in [1, max] keeps read != write.
    rp = b.wrap(p - delay_signal * b.const(step))
    y = b._wrap(g.idx_load(base, n, rp._v))            # read slot (write_ptr - d) mod n
    b.assign(p, b.wrap(p + b.const(step)))             # advance one slot
    return y


def delay_mod_frac(b: Builder, x: Node, delay_signal: Node, max_delay: int) -> Node:
    """Fractional (sub-sample) modulated delay: `delay_mod` with LINEAR interpolation between the two
    neighbouring slots, so the tap moves smoothly rather than snapping to the nearest whole sample.

    `delay_signal` is the delay in SAMPLES at each tick; keep it in [1, max_delay-1]. The read is
        y = x[n-floor(d)] + f * (x[n-floor(d)-1] - x[n-floor(d)]),   f = d - floor(d)
    i.e. a 2-tap linear blend [1-f, f] of the two integer taps straddling d. This is the composable
    construction a chorus/flanger/pitch-vibrato wants (continuous pitch shift from a moving tap), built
    only from already-sealed, hardware-confirmed ops, so it emulates bit-exactly offline and is
    independent of any native fractional-tap instruction.

    floor(d) is obtained in-graph with an identity ramp (ramp[k]=k) read through the *table* indexer,
    whose index is a true floor (no slot-centre bias); f is then d-floor(d), and the two taps are
    ordinary integer-delay ring reads. Buffer is the next power of two >= max_delay + 2 (<= 16384). The
    ramp stores the slot numbers 0..n-1 as values, so n must be <= 512 (the RAW range), bounding
    max_delay at ~510 samples -- ample for modulation effects.
    """
    M = int(max_delay)
    if M < 1:
        raise ValueError("max_delay must be >= 1")
    n = 1
    while n < M + 2:                                    # room for taps at floor(d) and floor(d)+1
        n <<= 1
    if n > 512:
        raise ValueError(f"fractional delay of {n} slots exceeds the RAW ramp range (512); "
                         f"max_delay must be <= 510")
    g = b.graph
    base = g.alloc_buffer(n, 0.0)
    step = 2.0 / n
    p = b.state(0.0)
    g.idx_store(base, n, p._v, b._lift(x))             # write x at the pointer's slot (tick-end)
    # floor(d): read an identity ramp at phase d/n through the table indexer (floor, no +0.5 bias).
    ramp = [float(k) for k in range(n)]
    floor_d = b.wavetable(ramp, delay_signal * b.const(1.0 / n))
    frac = delay_signal - floor_d                      # fractional part f in [0, 1)
    rp0 = b.wrap(p - floor_d * b.const(step))           # tap at floor(d): nearest-slot read is exact (D integer)
    rp1 = b.wrap(p - (floor_d + b.const(1.0)) * b.const(step))   # tap at floor(d)+1
    tap0 = b._wrap(g.idx_load(base, n, rp0._v))
    tap1 = b._wrap(g.idx_load(base, n, rp1._v))
    y = tap0 + (tap1 - tap0) * frac                     # linear interpolation
    b.assign(p, b.wrap(p + b.const(step)))             # advance one slot
    return y


def comb(b: Builder, x: Node, delay_samples: int, feedback: float, max_delay: int | None = None) -> Node:
    """Feedback comb filter: y[n] = x[n] + feedback * y[n - delay_samples]. The echo/reverb core.

    A bank0 ring holds the *output* history. Each tick it reads y delayed D samples (written on an
    earlier tick, so there is no same-tick loop), forms y = x + g*y_delayed, then writes y at the
    pointer. An impulse comes out as a train of echoes at D, 2D, 3D, … scaled by g, 2g², …; keep
    |feedback| < 1 for a decaying (stable) response. Built only from already-sealed ops (the same ring
    as `delay`), plus one multiply-add. D >= 1 keeps the read and write slots distinct.
    """
    D = int(delay_samples)
    if D < 1:
        raise ValueError("delay_samples must be >= 1")
    need = int(max_delay if max_delay is not None else D) + 1
    if need <= D:
        raise ValueError("max_delay must be >= delay_samples")
    n = 1
    while n < need:
        n <<= 1
    if n > 16384:
        raise ValueError(f"comb buffer of {n} slots exceeds bank0 (16384)")
    g = b.graph
    base = g.alloc_buffer(n, 0.0)
    step = 2.0 / n
    p = b.state(0.0)
    c = ((-step * D) + 1.0) % 2.0 - 1.0                # read-tap offset, D slots back, folded to [-1,1)
    y_del = b._wrap(g.idx_load(base, n, b.wrap(p + b.const(c))._v))   # y[n-D] (read before write)
    y = x + y_del * feedback
    g.idx_store(base, n, p._v, b._lift(y))             # write y at the pointer's slot (tick-end)
    b.assign(p, b.wrap(p + b.const(step)))             # advance one slot
    return y


def allpass(b: Builder, x: Node, delay_samples: int, feedback: float, max_delay: int | None = None) -> Node:
    """Schroeder allpass: flat magnitude, frequency-dependent phase -- the diffuser in a reverb.

    Single-buffer form on the bank0 ring: w[n] = x[n] + g*w[n-D]; y[n] = -g*w[n] + w[n-D]. The buffer
    holds w; each tick reads w[n-D] (an earlier tick, no same-tick loop), forms w and y, writes w.
    Pairs with `comb` to build a Schroeder/Freeverb network. Built only from already-sealed ops. Keep
    |feedback| < 1 for stability; D >= 1 keeps read and write slots distinct.
    """
    D = int(delay_samples)
    if D < 1:
        raise ValueError("delay_samples must be >= 1")
    need = int(max_delay if max_delay is not None else D) + 1
    if need <= D:
        raise ValueError("max_delay must be >= delay_samples")
    n = 1
    while n < need:
        n <<= 1
    if n > 16384:
        raise ValueError(f"allpass buffer of {n} slots exceeds bank0 (16384)")
    g = b.graph
    base = g.alloc_buffer(n, 0.0)
    step = 2.0 / n
    p = b.state(0.0)
    c = ((-step * D) + 1.0) % 2.0 - 1.0
    w_del = b._wrap(g.idx_load(base, n, b.wrap(p + b.const(c))._v))   # w[n-D] (read before write)
    w = x + w_del * feedback
    y = w_del - w * feedback                            # -g*w + w_del
    g.idx_store(base, n, p._v, b._lift(w))              # write w at the pointer's slot
    b.assign(p, b.wrap(p + b.const(step)))
    return y


def one_pole_lp(b: Builder, x: Node, k: float, init: float = 0.0) -> Node:
    """One-pole low-pass: y[n] = y[n-1] + k*(x[n] - y[n-1]), 0 < k <= 1.

    k is the smoothing coefficient (k=1 passes the input through; small k is slow).
    """
    if not 0.0 < k <= 1.0:
        raise ValueError("k must be in (0, 1]")
    y = b.state(init)
    nxt = y + (x - y) * k
    b.assign(y, nxt)
    return nxt


def one_pole_hp(b: Builder, x: Node, k: float, init: float = 0.0) -> Node:
    """One-pole high-pass: x minus its low-passed version."""
    return x - one_pole_lp(b, x, k, init)


def dc_block(b: Builder, x: Node, r: float = 0.995) -> Node:
    """DC blocker: y[n] = x[n] - x[n-1] + r*y[n-1], 0 < r < 1."""
    if not 0.0 < r < 1.0:
        raise ValueError("r must be in (0, 1)")
    xp = b.state(0.0)
    yp = b.state(0.0)
    y = (x - xp) + yp * r
    b.assign(xp, x)
    b.assign(yp, y)
    return y


def biquad(b: Builder, x: Node, b0, b1, b2, a1, a2) -> Node:
    """Direct-form-I biquad (two-pole, two-zero):

        y[n] = b0*x[n] + b1*x[n-1] + b2*x[n-2] - a1*y[n-1] - a2*y[n-2]

    The feed-forward delays come from `delay1`; the two feedback taps are state
    cells. Coefficients are the usual transfer-function constants (a0 normalised to
    1). Stability and headroom are the caller's responsibility -- a resonant setting
    can exceed the RAW range, which the emulator reports rather than silently clips.
    """
    x1 = delay1(b, x)
    x2 = delay1(b, x1)
    y1 = b.state(0.0)
    y2 = b.state(0.0)
    y = x * b0 + x1 * b1 + x2 * b2 - y1 * a1 - y2 * a2
    b.assign(y2, y1)     # y2 <- y[n-1] (the current y1) next tick
    b.assign(y1, y)      # y1 <- y[n]   next tick
    return y


def fir(b: Builder, x: Node, taps) -> Node:
    """Direct-form FIR: sum(taps[i] * x[n-i]). taps is a sequence of coefficients."""
    taps = list(taps)
    if not taps:
        raise ValueError("fir needs at least one tap")
    acc = x * taps[0]
    d = x
    for c in taps[1:]:
        d = delay1(b, d)
        acc = acc + d * c
    return acc
