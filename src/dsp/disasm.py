# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Independent word-stream decoder for the Phase-1 op set.

Derived from the ISA field layouts only (core word: D=w>>12, op=(w>>9)&7,
X=(w>>6)&7, mY=(w>>4)&3, Y=w&15); deliberately shares nothing with asm.py.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raw import raw32, unraw32  # noqa: E402
from schedule import Program, ScheduledOp  # noqa: E402
from emu import Emulator  # noqa: E402


def _decode_a_core(core):
    """Decode one A-class core word (header 0x0902 family) to a ScheduledOp."""
    d = core >> 12
    x, y = (core >> 6) & 7, core & 15
    if d >= 8:
        # A.sum8 (D>=8): rX + rY + rZ, Z = the op field, writes r(d-8).
        z = (core >> 9) & 7
        return ScheduledOp("sum3", d - 8, (x, y, z), None)
    op = (core >> 9) & 7
    # Fused ops read the dst as the accumulator operand (in-place form).
    if op == 0:
        # op 0 is X-dispatched: X=1 is A.mov.r (copy), X=2 is A.newton (reciprocal step).
        x = (core >> 6) & 7
        if x == 1:
            return ScheduledOp("copy", d, (core & 15,), None)
        if x == 2:
            return ScheduledOp("newton", d, (d, d + 1, core & 15), None)   # src = (D, D+1, Y)
        raise ValueError(f"unsupported op0 sub-op X={x} in A-class core 0x{core:04x}")
    if op == 2:
        return ScheduledOp("mul", d, (x, y), None)
    if op == 3:
        return ScheduledOp("macd", d, (x, y, d), None)   # rX*rY + rD
    if op == 4:
        return ScheduledOp("fmad", d, (x, d, y), None)   # rX*rD + rY
    if op == 5:
        return ScheduledOp("fmsd", d, (x, d, y), None)   # -rX*rD + rY
    if op == 6:
        return ScheduledOp("add", d, (x, y), None)
    if op == 7:
        return ScheduledOp("rsub", d, (x, y), None)
    raise ValueError(f"unsupported ALU op {op} in A-class core 0x{core:04x}")


def _decode_b_core(core):
    """Decode one B-class core word (min/max/shape, header 0x0a02 family) to a ScheduledOp."""
    op = (core >> 9) & 7
    d = (core >> 12) - 8
    if (core & 0x0FFF) == 0x0F6C:
        # f6c ring-address companion: rD <- (rD + h4) mod 512 (silicon-measured). Its low 12 bits
        # are a distinct pattern (0xF6C), checked before the op==7 shape family it would alias.
        return ScheduledOp("f6c", d, (d,), None)
    if op == 0:
        return ScheduledOp("min", d, ((core >> 6) & 7, core & 7), None)
    if op == 2:
        return ScheduledOp("max", d, ((core >> 6) & 7, core & 7), None)
    if op == 7:
        # Unary shape family: selector 2*mY + (Y>>3).
        sel = 2 * ((core >> 4) & 3) + ((core >> 3) & 1)
        name = {4: "wrap", 5: "tri", 2: "abs", 3: "clamp"}.get(sel)
        if name is None:
            raise ValueError(f"unsupported B-shape selector {sel} in 0x{core:04x}")
        return ScheduledOp(name, d, (d,), None)
    if op == 6:
        # SFU family: mode (bits 5-4). mode 0 = frexp (rD=mantissa, rY=exponent, rX=input, Y=exp reg);
        # modes 1/2/3 = shl/shr/shrn with Y (bits 3-0) the shift amount (in-place form, src==dst).
        mode = (core >> 4) & 3
        if mode == 0:
            return ScheduledOp("frexp", d, ((core >> 6) & 7,), None, y=core & 0xF)
        name = {1: "shl", 2: "shr", 3: "shrn"}[mode]
        return ScheduledOp(name, d, ((core >> 6) & 7,), None, y=core & 0xF)
    raise ValueError(f"unsupported B op {op} in core 0x{core:04x}")


def _decode_transfer(w, slots):
    """Decode one slot-addressed transfer word (class 0xFE port) against a slot array.

    Same field split as the single-transfer 0x0c03 packet; the address word comes from
    slots[Y>>1]. An odd Y has no slot meaning and is rejected, never guessed.
    """
    y = w & 0xF
    if y & 1:
        raise ValueError(f"transfer word 0x{w:04x}: odd Y nibble {y} has no slot")
    idx = y >> 1
    if idx >= len(slots):
        raise ValueError(f"transfer word 0x{w:04x}: slot {idx} outside slot array of {len(slots)}")
    d = w >> 12
    k = slots[idx] & 0x0FFF
    port = w & 0x0FF0
    if d >= 8:
        prim = "store" if port == 0x0FE0 else "store_state"
        return ScheduledOp(prim, k, (d - 8,), None)
    prim = "load" if port == 0x0FE0 else "load_state"
    return ScheduledOp(prim, d, (), None, cell=k)


_IMM_BITS = {1: 16, 2: 24, 3: 32}


def _read_imm(core, slots):
    """Read the immediate a unit word (mY != 0) carries from the slot stream.

    Width comes from mY, start bit is 8*Y, MSB-first; the value sits in the TOP nbits of a raw32.
    """
    nbits = _IMM_BITS[(core >> 4) & 3]
    start = 8 * (core & 15)
    stream = 0
    for w in slots:
        stream = (stream << 16) | w
    total = 16 * len(slots)
    if start + nbits > total:
        raise ValueError(f"unit 0x{core:04x}: immediate overruns the {len(slots)}-word slot array")
    val = (stream >> (total - start - nbits)) & ((1 << nbits) - 1)
    return unraw32(val << (32 - nbits))


def _decode_imm_unit(core, slots):
    """Decode a unit word whose mY != 0 (immediate-bearing). Only the movi form maps today."""
    if (core >> 12) < 8 and (core >> 9) & 7 == 0 and (core >> 6) & 7 == 1:
        return ScheduledOp("const", core >> 12, (), _read_imm(core, slots))
    raise ValueError(f"unsupported immediate-bearing unit 0x{core:04x}")


def _decode_aa_slots(body):
    """AA-class packet with a slot array: two A-class units then the slot stream."""
    if len(body) < 3:
        raise ValueError("AA slot packet: truncated")
    slots = body[2:]
    ops = []
    for core in body[:2]:
        if (core >> 4) & 3:
            ops.append(_decode_imm_unit(core, slots))
        else:
            ops.append(_decode_a_core(core))
    return ops


def disassemble(words):
    ops = []
    i = 0
    n = len(words)
    while i < n:
        h = words[i]
        if h < 32:
            i += 1
            continue
        length = h & 0x1F
        if h == 0x0904:
            core = words[i + 1]
            imm = unraw32((words[i + 2] << 16) | words[i + 3])
            ops.append(ScheduledOp("const", core >> 12, (), imm))
        elif h == 0x0902:
            ops.append(_decode_a_core(words[i + 1]))
        elif h == 0x1503:
            # AA packet: two independent A-class ops, position order preserved.
            ops.append(_decode_a_core(words[i + 1]))
            ops.append(_decode_a_core(words[i + 2]))
        elif (h >> 5) == 0x0A8 and length >= 4:
            body = words[i + 1:i + length]
            if len(body) != length - 1:
                raise ValueError("AA: truncated packet")
            ops.extend(_decode_aa_slots(body))
        elif h == 0x1603:
            # AB packet: an independent A-class op then a B-class op (min/max). The measured
            # class layout is A word first, then B word.
            ops.append(_decode_a_core(words[i + 1]))
            ops.append(_decode_b_core(words[i + 2]))
        elif h == 0x1b03:
            # Conditional select: cmp packet (3 words) + a latch packet + the cond packet
            # (0x2d04, two copy cores, condword). Recover one 'select' op (a != b) ? t : f.
            # Validate the shape so a malformed or foreign 0x1b03 stream is rejected, not
            # silently turned into a bogus select.
            cmp_core = words[i + 1]
            ra = (cmp_core >> 12) - 8
            rb = cmp_core & 7                     # Y nibble = 8 | rb
            latch_len = words[i + 3] & 0x1F       # the latch packet's own length
            j = i + 3 + latch_len                 # start of the cond packet
            if j + 3 >= n:
                raise ValueError("select: truncated cond packet")
            if words[j] != 0x2d04:               # AAC packet, len 4
                raise ValueError(f"select: expected cond header 0x2d04 at {j}, got 0x{words[j]:04x}")
            if words[j + 3] != 0x0812:           # C.cond cc=4 (!Z), skip_true=1, skip_false=2
                raise ValueError(f"select: expected !Z condword 0x0812, got 0x{words[j + 3]:04x}")
            mov_f, mov_t = words[j + 1], words[j + 2]
            dst = mov_f >> 12
            if mov_t >> 12 != dst:               # both moves must target the same register
                raise ValueError("select: the two conditional moves target different registers")
            f = mov_f & 15                        # unit 1 source (dst<-f)
            t = mov_t & 15                        # unit 2 source (dst<-t)
            ops.append(ScheduledOp("select", dst, (ra, rb, t, f), None))
            length = 3 + latch_len + (words[j] & 0x1F)   # span cmp + latch + cond
        elif h == 0x0A02:
            ops.append(_decode_b_core(words[i + 1]))
        elif h == 0x0B02:
            # hset register form: h <- rSRC. h in bits 6-7 of the second word (base 0x40h0), reg low.
            w2 = words[i + 1]
            ops.append(ScheduledOp("hset", 4 + ((w2 >> 6) & 3), (w2 & 0xF,), None))
        elif h == 0x0B03:
            # hset immediate form: h <- scaled index K (third word). Recover the phase K/16384.
            w2, k = words[i + 1], words[i + 2]
            ops.append(ScheduledOp("hset", 4 + ((w2 >> 6) & 3), (), k / 16384.0))
        elif h == 0x0C02:
            w2 = words[i + 1]
            r, y = w2 >> 12, w2 & 0xF
            if (w2 & 0x0FF0) == 0x0A90:
                # native delay tap (mode 0xa9): fetch ring[floor(rR)] -> bank2[h5]. R is the address
                # register (load direction, R<8); the dest/ring are hidden-register state (hset/f6c).
                ops.append(ScheduledOp("tapreq", r, (r,), None, y=y))
            elif r >= 8:
                # Indexed transfer on bank0: R>=8 field = store r(R-8); R<8 = load into rR.
                ops.append(ScheduledOp("stidx", 0, (r - 8,), None, bank=0, y=y))
            else:
                ops.append(ScheduledOp("ldidx", r, (), None, bank=0, y=y))
        elif h == 0x0C03:
            core = words[i + 1]
            k = words[i + 2] & 0x0FFF
            d = core >> 12
            port = core & 0x0FF0            # 0x0fe0 = data/output, 0x0ff0 = state
            if d >= 8:
                prim = "store" if port == 0x0FE0 else "store_state"
                ops.append(ScheduledOp(prim, k, (d - 8,), None))
            else:
                prim = "load" if port == 0x0FE0 else "load_state"
                ops.append(ScheduledOp(prim, d, (), None, cell=k))
        elif (h >> 5) == 0x0F0 and length == 5:
            # TTRR packet: two transfer words then a 2-entry slot array.
            body = words[i + 1:i + length]
            if len(body) != 4:
                raise ValueError("TTRR: truncated packet")
            slots = body[2:]
            ops.append(_decode_transfer(body[0], slots))
            ops.append(_decode_transfer(body[1], slots))
        elif (h >> 5) == 0x0C0 and length >= 4:
            # AT packet: an A-class ALU core word, one transfer word, then the slot array.
            # (A-class only: an A sum8 and a B word are not distinguishable by core alone.)
            body = words[i + 1:i + length]
            if len(body) != length - 1:
                raise ValueError("AT: truncated packet")
            slots = body[2:]
            ops.append(_decode_a_core(body[0]))
            ops.append(_decode_transfer(body[1], slots))
        elif h == 0x0803:
            # M-class coefficient MAC: x*y + c*z. w1 = D,op1,X,Y ; w2 = Z,op2,C.
            w1, w2 = words[i + 1], words[i + 2]
            d = w1 >> 12
            x, y = (w1 >> 6) & 7, w1 & 15
            z, c = w2 >> 12, (w2 >> 6) & 7
            ops.append(ScheduledOp("cmac", d, (x, y, c, z), None))
        else:
            raise ValueError(f"unknown packet header 0x{h:04x}")
        i += length
    return ops


def run_words(words, init, out_cell, ticks, banks=None, bank_sizes=None):
    ops = disassemble(words)
    # Size the register file from the highest register index used. A store's
    # dst is a MEMORY WORD, not a register, so skip it (but keep its src reg).
    # Seed with -1 so a program with no registers yields n_regs = 0.
    regs = [-1]
    for op in ops:
        # A store's dst is a memory word; hset's dst is a hidden register; stidx's dst is unused.
        # None of these is a data register, so they do not size the register file.
        if op.prim not in ("store", "store_state", "hset", "stidx"):
            regs.append(op.dst)
        regs.extend(op.src)
        if op.prim == "frexp":
            regs.append(op.y)        # frexp's Y is the exponent destination register (shift/stidx Y is not)
    # Bank table data and init memory are not encoded in the word stream (like init, they are
    # separate memory inputs), so the caller supplies them for the seal.
    prog = Program(ops=ops, state_cells={}, out_cell=out_cell,
                   n_regs=max(regs) + 1, init=init,
                   banks=banks or {}, bank_sizes=bank_sizes or {})
    return Emulator(prog).samples(ticks)
