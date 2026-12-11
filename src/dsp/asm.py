# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Assembler: scheduled Program -> 16-bit microcode word stream.

Phase 1 is single-unit-per-packet. Registers are 0..7 (one hex nibble;
store/wrap address them as 8+reg). The stream is padded with 0x0001 NOP
filler to the full install window (no terminator word).
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raw import raw32, unraw32  # noqa: E402
from slots import SlotArray, SlotError, imm_bits_from_raw  # noqa: E402
from primitives import SHIFT_MODE  # noqa: E402

WINDOW_WORDS = 1378
NOP = 0x0001
MAX_REGS = 8


def _fuse_words(dst, acc, opbits, x, y):
    # Fused multiply-add (A.macD/fmaD/fmsD): the accumulator operand is read AND
    # written as rD, so copy acc->dst first (the scheduler keeps dst != every src),
    # then the in-place fused packet. opbits selects macD/fmaD/fmsD.
    words = []
    if dst != acc:
        # The copy clobbers dst before the fuse reads x and y; if dst aliased x or y the
        # multiply would use the copied accumulator, not the intended operand. The
        # scheduler never allocates such a dst, so this is a guard against a bad caller.
        if dst == x or dst == y:
            raise ValueError('fused op: dst aliases a multiply operand while differing from '
                             'the accumulator; the copy would clobber it')
        words += [0x0902, (dst << 12) | 0x0040 | acc]   # A.mov.r dst <- acc
    words += [0x0902, (dst << 12) | opbits | (x << 6) | y]
    return words


def _shape_words(dst, src, base, yb3):
    # Unary B-class shape op, folded in place; copy src->dst first if they differ.
    # Selector = 2*mY + yb3 (mY lives in `base`'s bits 5-4); yb3 is Y-nibble bit 3.
    words = []
    if dst != src:
        words += [0x0902, (dst << 12) | 0x0040 | src]   # A.mov.r
    words += [0x0a02, ((8 + dst) << 12) | base | ((8 if yb3 else 0) | dst)]
    return words


# --- Multi-unit packet packing (opt-in) -----------------------------------
# The single-word A-class ALU ops (add/rsub/mul/sum3) each lower to one 16-bit
# core word inside a header-0x0902 packet. Two such INDEPENDENT ops can ride one
# AA packet (header 0x1503 = (cls 0xa8 'AA')<<5 | len 3; two A-class core words,
# verified against the sister bmc_isa.py decoder). Packing is opt-in and off by
# default: it changes density only, never results, and only for register-
# independent pairs, so the emulator's sequential execution stays bit-identical to
# a parallel commit (no op in the pair reads or overwrites the other's register).
#
# HARDWARE-CONFIRMED (controller live measurement, v3.00): a two-op AA packet
# commits in PARALLEL -- each op reads the PRE-packet register file and the writes
# land after, with no intra-packet forwarding. So for a register-independent pair
# the emulator's sequential tick is bit-identical to silicon. Measured: an add+add
# packet (the second op read the first's OLD destination), and an independent
# mul+mul packet (both products matched their stand-alone values, so two multiplies
# in one packet do not perturb each other through a shared datapath). `_packable_pair`
# reasons about the register file only; that is the sufficient condition confirmed
# here. Packing is still opt-in and the scheduler leaves it off by default (density
# is a later concern); the codec is proven by the seal, the model by hardware.
_A_CORE_OPBITS = {'add': 0x0c00, 'rsub': 0x0e00, 'mul': 0x0400}
AA_HEADER = 0x1503

# A single-word B-class ALU op (min/max) can share a packet with an independent A-class op
# as an "AB" packet. HARDWARE-CONFIRMED on v3.00 (measure_ab --sweep2, result routed through
# the reliable 0x100 cell): [AB_HEADER, A core word, B core word] dispatches BOTH units in
# parallel, with the B operand as an inline register -- no slot array is needed for register
# operands. (The slot-array bit-stream is only needed for *immediate* B/M/C/T operands, a
# separate later increment.) Both measured AB class headers (0x1603 = cls 0x0b0, 0x6303 =
# cls 0x318) dispatch identically; 0x1603 is used. Only min/max pack here: the shape ops
# (wrap/tri/abs/clamp) emit an in-place A.mov first, so they are not single-word.
_B_CORE_OPBITS = {'min': 0x0000, 'max': 0x0400}
AB_HEADER = 0x1603


# --- Conditional select (C.cond) -----------------------------------------
# A dataflow select (a != b) ? t : f lowers to three real packets, HW-confirmed:
#   cmp packet:   [0x1b03, cmp_core(a, b), flagword(group=1, unit=1)]   (flags of a - b)
#   latch packet: a real no-op packet -- the 2-step flag latch needs exactly one packet
#                 between the compare and the condition (a NOP-pad word is not counted).
#                 We emit the measured filler `mov r7, #0`, so r7 is reserved as latch scratch.
#   cond packet:  [0x2d04, copy(dst<-f), copy(dst<-t), condword(cc=4 !Z, skip_true=1, skip_false=2)]
# cc=4 is group-1 !Z (a - b non-zero). Unit 1 = the first move (dst<-f), unit 2 = the second (dst<-t).
# skip_true=1, skip_false=2: when !Z is TRUE (a != b) unit 1 is suppressed, leaving dst<-t; when FALSE
# (a == b) unit 2 is suppressed, leaving dst<-f. That is exactly the emulator's (a != b) ? t : f, and
# matches the HW-confirmed reg-move select (fact 3967: !Z true took the second move's source).
SELECT_GROUP = 1
SELECT_UNIT = 1
SELECT_CC = 4          # group-1 !Z (result of a - b non-zero)
LATCH_PACKET = [0x0903, 0x7050, 0x0000]   # mov r7, #0 -- the measured 2-step-latch filler
CMP_HEADER = 0x1b03
COND_HEADER = 0x2d04   # cls 0x168 'AAC', len 4 (header + 3 core words, no slot pool)


def _cmp_core(ra, rb):
    """B.cmp core word for `cmp ra, ra, -rb` (compute ra - rb, write only flags).
    Derived from the plugout assembler over all 64 (ra, rb) pairs."""
    return ((8 + ra) << 12) | 0x0E00 | ((ra & 4) << 6) | 8 | rb


def _flagword(group, unit):
    """T.flags word: latch `unit`'s flags into condition `group` (1..5)."""
    return ((group + 8) << 12) | 0x09B0 | unit


def _condword(cc, skip_true, skip_false, neg=0):
    """C.cond word: cc<<9 | neg<<8 | skip_true<<4 | skip_false (unit 0 = suppress nothing)."""
    return ((cc & 31) << 9) | ((neg & 1) << 8) | ((skip_true & 15) << 4) | (skip_false & 15)


def _select_words(dst, a, b, t, f):
    """Lower (a != b) ? t : f to the measured cmp + latch + predicated-move packet sequence."""
    cmp_pkt = [CMP_HEADER, _cmp_core(a, b), _flagword(SELECT_GROUP, SELECT_UNIT)]
    # Two moves into dst: unit 1 = copy dst<-f, unit 2 = copy dst<-t. !Z true (a != b) suppresses
    # skip_true=unit 1 (dst<-f), leaving dst<-t; !Z false suppresses unit 2 (dst<-t), leaving dst<-f.
    mov_f = (dst << 12) | 0x0040 | f
    mov_t = (dst << 12) | 0x0040 | t
    cond_pkt = [COND_HEADER, mov_f, mov_t, _condword(SELECT_CC, 1, 2)]
    return cmp_pkt + LATCH_PACKET + cond_pkt


def _a_core(op):
    """The single A-class core word for a packable op, or None if not packable."""
    if op.prim in _A_CORE_OPBITS:
        x, y = op.src
        return (op.dst << 12) | _A_CORE_OPBITS[op.prim] | (x << 6) | y
    if op.prim == 'sum3':            # rX + rY + rZ, writes r(dst); D>=8 form
        x, y, z = op.src
        return ((8 + op.dst) << 12) | (z << 9) | (x << 6) | y
    return None


def _b_core(op):
    """The single B-class core word for a packable min/max op (register operands), or None.

    Only min/max lower to one bare B word with two register operands. The shape ops
    (wrap/tri/abs/clamp) emit an in-place A.mov before the B word, so they are not
    single-word and are not packed.
    """
    if op.prim in _B_CORE_OPBITS:
        x, y = op.src
        return ((8 + op.dst) << 12) | _B_CORE_OPBITS[op.prim] | (x << 6) | y
    return None


def _core_word(op):
    """('A', word) or ('B', word) for a single-word register-operand op, else None."""
    w = _a_core(op)
    if w is not None:
        return ('A', w)
    w = _b_core(op)
    if w is not None:
        return ('B', w)
    return None


def _packable_pair(a, b):
    """True if ops a,b can share one slot-free multi-op packet: each is a single-word
    register-operand op (A-class add/rsub/mul/sum3, or B-class min/max) and the pair is
    register-independent (no read-after-write, write-after-write, or write-after-read
    between them), so order of commit cannot matter. An A+A pair rides an AA packet and an
    A+B pair an AB packet; two B ops are never packed (BB is unmeasured).

    This check is the SOLE guard for the hardware's parallel-commit contract, and it is
    not covered by the assemble<->emulate seal: `run_words(assemble(...))` and the
    emulator both run sequentially, so a wrongly-packed *dependent* pair would still
    produce matching samples on both sides and pass every fuzz test while being wrong on
    silicon (where the ops read the pre-packet register file, with no intra-packet
    forwarding). Change this independence test only with hardware reasoning, never on the
    strength of green tests.
    """
    ca, cb = _core_word(a), _core_word(b)
    if ca is None or cb is None:
        return False
    if {ca[0], cb[0]} == {'B'}:      # two B ops: unmeasured as a packet, never pack
        return False
    return (a.dst != b.dst
            and a.dst not in b.src      # b does not read a's result (RAW)
            and b.dst not in a.src)      # a does not read b's result (WAR)


def _pack_words(a, b):
    """The packet words for a packable pair: AA (two A words, position order a then b) or
    AB (A word first, then B word -- the measured class layout)."""
    ca, cb = _core_word(a), _core_word(b)
    if ca[0] == 'A' and cb[0] == 'A':
        return [AA_HEADER, ca[1], cb[1]]
    aw = ca[1] if ca[0] == 'A' else cb[1]
    bw = cb[1] if cb[0] == 'B' else ca[1]
    return [AB_HEADER, aw, bw]


# Ops a packable A-op must never be hoisted across: `select` spans several packets and
# carries flag state and the r7 latch scratch, so reordering around it is not modelled.
_HOIST_BARRIERS = frozenset({'select'})


def _reg_rw(op):
    """Register (reads, writes) sets of a scheduled op, for hoist hazard analysis.

    A `store` writes a MEMORY word, not a register, so its write set is empty (it only
    reads a register); a pure A-op is never itself a store, so memory order is untouched
    when one is hoisted past a store. `newton` writes three registers; `select` also
    consumes the r7 latch scratch.
    """
    if op.prim in ('store', 'store_state'):
        return set(op.src), set()
    if op.prim in ('const', 'load_state', 'load'):
        return set(), {op.dst}
    if op.prim == 'newton':
        return set(op.src), set(op.src)              # reads and writes D, D+1, Y
    if op.prim == 'frexp':
        return set(op.src), {op.dst, op.y}           # reads input X, writes mantissa D and exponent Y
    if op.prim == 'select':
        return set(op.src), {op.dst, LATCH_SCRATCH_REG}
    if op.prim == 'hset':
        return set(op.src), set()                    # reads a data reg (register form), writes a hidden reg
    if op.prim == 'stidx':
        return set(op.src), set()                    # reads the stored data reg, writes a bank (not a reg)
    if op.prim == 'ldidx':
        return set(), {op.dst}                        # writes a data reg, reads a bank
    return set(op.src), {op.dst}                     # generic: reads src, writes dst


def _can_hoist(mover, spanned):
    """True if the single-word op `mover` (A- or B-class) may execute before each op in
    `spanned` without changing any value: no hazard in either direction across the
    registers it touches."""
    mr, mw = _reg_rw(mover)
    for op in spanned:
        kr, kw = _reg_rw(op)
        if (mw & kr) or (mw & kw) or (mr & kw):      # WAR, WAW, RAW across the move
            return False
    return True


# --- Reference-slot transfer packing (opt-in) ------------------------------
# Slot-reference transfers (store/store_state/load_state) name their data address through
# a slot-array reference word (Y = slot<<1) instead of the single-transfer 0x0c03 layout, so
# two of them (TTRR) or one beside an A-class ALU op (AT) can share a packet. Indexed
# transfers (stidx/ldidx, mode 0x28) are never routed through a reference slot.
TTRR_HEADER = 0x1e05     # cls 0x0f0, len 5: header, 2 transfer words, 2 reference slots
AT_HEADER = 0x1804       # cls 0x0c0, len 4: header, A core word, transfer word, 1 reference slot
_MEM_PRIMS = frozenset({'store', 'store_state', 'load_state', 'load', 'stidx', 'ldidx'})

# HARDWARE-CONFIRMED (controller live measurement, v3.00, measure_slotpack): an AT packet
# [AT_HEADER, A_core, transfer, ref] dispatches BOTH units in parallel-commit -- the A-class op
# and the memory transfer each took effect, with results read bit-exact on the reliable 0x100 cell
# (A result 0.75 and the transfer's stored value, both matching their stand-alone values, chip-exact
# operands). So an independent A-op fused with a slot-reference transfer is sound on silicon, under
# the same register-independence guard as AA/AB. AT packing is therefore enabled.
#
# HARDWARE-CONFIRMED: the TWO-transfer form (TTRR). Two register- and alias-independent slot-reference
# transfers in one packet [TTRR_HEADER, 2x transfer, 2x ref] each commit to their own cell, measured on
# the unit (v3.00, measure_slotpack phases E+F, Dec 2026):
#   - Phase F (store form, port 0x0fe0 -- the exact words the packer emits, 0x8fe0/0x9fe2, the corpus
#     stereo-output form): a TTRR store r0->cellA, r1->cellB, read back through a 0x0fe0 memory load,
#     returned cellA=0.25 AND cellB=0.8 -- both transfers committed their own distinct value.
#   - Phase E (store_state form, port 0x0ff0) independently confirmed the same, read via load_state.
#   - Corpus corroboration: the sister SYSTEM-8 firmware (same BMC DSP family) uses distinct-register
#     store+store TTRR pervasively (201 instances; st r0+st r1 stereo output) -- which requires it to work.
# An earlier campaign appeared to show a "collapse" (both cells reading the second value); that was a
# PROBE BUG, not silicon: it wrote cells with `store` (port 0x0fe0) but read them with `load_state`
# (port 0x0ff0), and per schedule.py load_state only reads back a store_state (0x0ff0) write -- so the
# readback never observed the stored cells. Pairing the ports (write/read same port) resolved it.
# TTRR is therefore ENABLED by default, under the same _regs_independent + _mem_independent (distinct
# address, or two loads) guards as the other packed forms -- the SOLE guard the assemble<->emulate seal
# cannot provide (both sides run sequentially). The emulator models distinct per-transfer commit, which
# now matches hardware, so the seal is valid for TTRR too.
_TTRR_HW_CONFIRMED = True


def _transfer_core(op):
    """(kind, r_field, ref_word, port) of a slot-reference transfer op, else None.

    kind is 'store' or 'load'; r_field is the transfer word's top nibble (8+reg for a store,
    the destination register for a load); the transfer word is (r_field<<12)|port|Y."""
    if op.prim == 'store':
        return ('store', 8 + op.src[0], 0xa000 | op.dst, 0x0fe0)
    if op.prim == 'store_state':
        return ('store', 8 + op.src[0], 0xa000 | op.dst, 0x0ff0)
    if op.prim == 'load_state':
        return ('load', op.dst, 0xa000 | op.cell, 0x0ff0)
    if op.prim == 'load':
        return ('load', op.dst, 0xa000 | op.cell, 0x0fe0)   # data-port memory read (pairs with `store`)
    return None


def _transfer_cell(op):
    return op.dst if op.prim in ('store', 'store_state') else op.cell


def _mem_independent(a, b):
    """True if memory ops a,b cannot alias. Transfer cells are statically known: two ops
    conflict when they hit the same cell and either writes. Any indexed op (address not
    statically known) is conservatively treated as aliasing everything.

    SOLE guard for the hardware parallel-commit contract on transfer pairs, and NOT covered
    by the assemble<->emulate seal (both sides run sequentially, so a wrongly-packed aliasing
    pair would still match). Change only with hardware reasoning, never on green tests.
    """
    if a.prim in ('stidx', 'ldidx') or b.prim in ('stidx', 'ldidx'):
        return False
    if _transfer_cell(a) != _transfer_cell(b):
        return True
    # same cell index is safe only when BOTH ops are reads (two loads of one cell get the same value);
    # a store/store_state is a write, so any pair involving one is treated as aliasing.
    return a.prim in ('load_state', 'load') and b.prim in ('load_state', 'load')


def _regs_independent(a, b):
    ar, aw = _reg_rw(a)
    br, bw = _reg_rw(b)
    return not ((aw & br) or (aw & bw) or (ar & bw))


def _packable_transfers(a, b):
    """True if a,b are both slot-reference transfers, register-independent, and
    memory-alias-safe (a store never packs with an equal-address load or store).

    SOLE guard for the hardware parallel-commit contract on transfer pairs, and NOT covered
    by the assemble<->emulate seal (both sides run sequentially, so a wrongly-packed aliasing
    pair would still match). Change only with hardware reasoning, never on green tests.
    """
    if _transfer_core(a) is None or _transfer_core(b) is None:
        return False
    return _regs_independent(a, b) and _mem_independent(a, b)


def _packable_at(alu, xfer):
    """True if an A-class ALU op (never B-class: the AT decoder has no B detection) and a
    slot-reference transfer are register-independent."""
    if _a_core(alu) is None or _transfer_core(xfer) is None:
        return False
    return _regs_independent(alu, xfer)


def _xfer_word(op, slot_array, slot):
    kind, r, ref, port = _transfer_core(op)
    slot_array.claim_reference(slot, ref)
    return (r << 12) | port | slot_array.transfer_y(slot)


def _ttrr_words(a, b):
    sa = SlotArray(0, 2)
    wa = _xfer_word(a, sa, 0)
    wb = _xfer_word(b, sa, 1)
    return [TTRR_HEADER, wa, wb] + sa.words()


def _at_words(alu, xfer):
    sa = SlotArray(0, 1)
    wx = _xfer_word(xfer, sa, 0)
    return [AT_HEADER, _a_core(alu), wx] + sa.words()


def _mem_can_hoist(mover, spanned):
    """True if memory op `mover` may move before every op in `spanned` without aliasing."""
    return all(_mem_independent(mover, op) for op in spanned if op.prim in _MEM_PRIMS)


# --- Immediate-overlay packing (opt-in) ------------------------------------
# A `const` (movi, imm32 at byte 0) co-packs with an independent single-word A-op in one
# AA-class slot packet: [header, movi unit, A unit, imm slot words]. The immediate lives in
# the shared slot array rather than in its own packet's trailing words.
AA_IMM_CLASS = 0xA8       # header = (class << 5) | length
_MOVI_CORE = 0x0070       # op bits (movi) | mY=3 (imm32) | Y=0 (byte 0)


def _imm_operand(op):
    """(byte, nbits, raw32) of an op carrying an immediate, else None. Only `const` today."""
    if op.prim == 'const':
        return (0, 32, raw32(op.imm))
    return None


def _imm_packet(const, alu):
    """Packet words for a const + A-op pair, or None if their immediates cannot share the
    slot array (SlotError)."""
    byte, nbits, r = _imm_operand(const)
    sa = SlotArray(0, 2)
    try:
        sa.overlay_immediate(imm_bits_from_raw(r, nbits), nbits, at_bit=8 * byte)
    except SlotError:
        return None
    body = [(const.dst << 12) | _MOVI_CORE, _a_core(alu)] + sa.words()
    return [(AA_IMM_CLASS << 5) | (len(body) + 1)] + body


def _packable_imm(a, b):
    """True if one of a,b is a `const` and the other a single-word register A-op (never B,
    AT or transfer), the pair is register-independent, and the const's immediate fits the
    shared slot array.

    SOLE guard for the hardware parallel-commit contract on immediate pairs, and NOT covered
    by the assemble<->emulate seal (both sides run sequentially, so a wrongly-packed dependent
    pair would still match). Change only with hardware reasoning, never on green tests.
    """
    if a.prim != 'const':
        a, b = b, a
    if a.prim != 'const' or _a_core(b) is None:
        return False
    if not _regs_independent(a, b):
        return False
    return _imm_packet(a, b) is not None


def _find_imm_partner(ops, i, consumed):
    """(index, packet words) for the nearest later op forming a const+A-op immediate packet
    with ops[i], hoist-safe past everything between; or None."""
    a = ops[i]
    if a.prim != 'const' and _a_core(a) is None:
        return None
    spanned = []
    for j in range(i + 1, len(ops)):
        if j in consumed:
            continue
        b = ops[j]
        if b.prim in _HOIST_BARRIERS:
            break
        if _packable_imm(a, b) and _can_hoist(b, spanned):
            const, alu = (a, b) if a.prim == 'const' else (b, a)
            return j, _imm_packet(const, alu)
        spanned.append(b)
    return None


def _emit_one(op) -> list:
    """Lower a single scheduled op to its own packet's words."""
    if op.prim == 'const':
        r = raw32(op.imm)
        return [0x0904, (op.dst << 12) | 0x0070, (r >> 16) & 0xffff, r & 0xffff]
    if op.prim == 'load_state':
        return [0x0c03, (op.dst << 12) | 0x0ff0, 0xa000 | op.cell]
    if op.prim == 'load':
        return [0x0c03, (op.dst << 12) | 0x0fe0, 0xa000 | op.cell]   # data-port memory read
    if op.prim in _A_CORE_OPBITS or op.prim == 'sum3':   # add/rsub/mul/sum3: one A-class core word
        return [0x0902, _a_core(op)]
    if op.prim == 'macd':             # rX*rY + rD ; args (x, y, d)
        x, y, d = op.src
        return _fuse_words(op.dst, d, 0x0600, x, y)
    if op.prim == 'fmad':             # rX*rD + rY ; args (x, d, y)
        x, d, y = op.src
        return _fuse_words(op.dst, d, 0x0800, x, y)
    if op.prim == 'fmsd':             # -rX*rD + rY ; args (x, d, y)
        x, d, y = op.src
        return _fuse_words(op.dst, d, 0x0a00, x, y)
    if op.prim in _B_CORE_OPBITS:         # min/max: one bare B-class word under its own header
        return [0x0a02, _b_core(op)]
    if op.prim == 'wrap':
        return _shape_words(op.dst, op.src[0], 0x0ee0, False)
    if op.prim == 'tri':
        return _shape_words(op.dst, op.src[0], 0x0ee0, True)
    if op.prim == 'abs':
        return _shape_words(op.dst, op.src[0], 0x0ed0, False)
    if op.prim == 'clamp':
        return _shape_words(op.dst, op.src[0], 0x0ed0, True)
    if op.prim == 'frexp':            # B-class split: rD=mantissa, rY=exponent, rX=input (mode 0)
        return [0x0a02, ((8 + op.dst) << 12) | 0x0c00 | ((op.src[0] & 7) << 6) | (op.y & 0xF)]
    if op.prim in SHIFT_MODE:         # B-class shift rD = rX*2^k; emit in-place (the measured form)
        words = []
        if op.dst != op.src[0]:
            words += [0x0902, (op.dst << 12) | 0x0040 | op.src[0]]   # A.mov.r src -> dst
        mode = SHIFT_MODE[op.prim]
        words += [0x0a02, ((8 + op.dst) << 12) | 0x0c00 | ((op.dst & 7) << 6) | (mode << 4) | (op.y & 0xF)]
        return words
    if op.prim == 'cmac':             # M-class x*y + c*z ; args (x, y, c, z) ; writes rD directly
        x, y, c, z = op.src
        w1 = (op.dst << 12) | 0x0800 | (x << 6) | y   # op1=4 (coeff-MAC), mY=0, Y=y
        w2 = (z << 12) | (c << 6)                     # Z=z, op2=0 (register C), C=c
        return [0x0803, w1, w2]
    if op.prim == 'newton':           # Newton reciprocal step, 3 writes to rD, r(D+1), rY
        d, d1, y = op.src             # src = (D, D+1, Y)
        if op.dst != d:
            raise ValueError('newton: dst must equal the first source register (D)')
        if d1 != d + 1:
            raise ValueError('newton: sources must be (D, D+1, Y) with D+1 consecutive to D')
        if d1 >= MAX_REGS:
            raise ValueError(f'newton: writes r{d1} (D+1) beyond the {MAX_REGS}-register file')
        if y >= MAX_REGS:
            raise ValueError(f'newton: rY (r{y}) beyond the {MAX_REGS}-register file')
        if y in (d, d1):
            # Y overlapping D or D+1 makes two of the three writes collide; the hardware's
            # behaviour for that is unmeasured, so refuse rather than emit an unverified packet.
            raise ValueError('newton: rY must differ from D and D+1 (overlap behaviour unmeasured)')
        return [0x0902, (d << 12) | 0x0080 | y]   # op=0, X=2 (newton), mY=0, Y = rY
    if op.prim == 'select':           # (a != b) ? t : f -> cmp + latch + predicated moves
        a, b, t, f = op.src
        return _select_words(op.dst, a, b, t, f)
    if op.prim == 'hset':             # set a hidden index register h4-h7 (op.dst = h). Base per h
        base = 0x4000 | ((op.dst - 4) << 6)   # h4=0x4000,h5=0x4040,h6=0x4080,h7=0x40c0
        if op.src:                            # register form: h <- rSRC (the runtime index/phase)
            return [0x0b02, base | op.src[0]]
        # immediate form: h <- scaled index K = floor(phase*16384), computed exactly as the
        # emulator derives it so the two agree (asm and emu share no code, only this formula).
        k = math.floor(unraw32(raw32(op.imm)) * 16384)
        return [0x0b03, base | 0x10, k & 0xffff]
    if op.prim == 'stidx':            # bank0[floor(h6*16384)+Y] <- rSRC  (R>=8 field = store)
        return [0x0c02, ((8 + op.src[0]) << 12) | 0x0280 | (op.y & 0xf)]
    if op.prim == 'ldidx':            # rDST <- bank0[floor(h6*16384)+Y]  (R<8 field = load)
        return [0x0c02, (op.dst << 12) | 0x0280 | (op.y & 0xf)]
    if op.prim == 'store':             # output / data RAM (host-peekable), port 0x0fe0
        return [0x0c03, ((8 + op.src[0]) << 12) | 0x0fe0, 0xa000 | op.dst]
    if op.prim == 'store_state':        # feedback state cell, port 0x0ff0 (HW-measured: a program
        # store on 0x0fe0 is NOT read back by load_state (0x0ff0); the state read/write share the
        # 0x0ff0 port -- see measure_scratch. Output store stays on 0x0fe0.)
        return [0x0c03, ((8 + op.src[0]) << 12) | 0x0ff0, 0xa000 | op.dst]
    if op.prim == 'f6c':               # B-class ring-address companion: rD <- (rD + h4) mod 512
        # Silicon-measured (local lab): the native tap's address prep. D in the top nibble as 8+D.
        return [0x0a02, ((8 + op.dst) << 12) | 0x0F6C]
    if op.prim == 'tapreq':            # native delay tap (mode 0xa9): fetch ring[floor(rR)] -> bank2[h5]
        # Silicon-measured: reads the hardware delay ring at floor(tap address), raw integer sample;
        # the destination word (h5) and ring base (h4) are hidden-register state set by hset/f6c.
        return [0x0c02, (op.src[0] << 12) | 0x0A90 | (op.y & 0xf)]
    raise ValueError(f'unsupported op {op.prim!r}')


# r7 is reserved as the select latch scratch (the measured `mov r7, #0` filler), so a program
# that uses select may allocate at most registers 0..6.
LATCH_SCRATCH_REG = 7


def assemble(program, pack=False, allow_ttrr=_TTRR_HW_CONFIRMED) -> list:
    if program.n_regs > MAX_REGS:
        raise ValueError(f'program needs {program.n_regs} registers; max {MAX_REGS}')
    # The indexed transfer (stidx/ldidx) encodes no bank field: on silicon there is a single
    # indexed bank (bank0). The IR assigns one bank id per wavetable(), so a program with two or
    # more indexed banks cannot be encoded and would otherwise all read bank0 -- refuse it loudly
    # rather than miscompile. Packing several tables into bank0 at distinct offsets is a follow-up.
    idx_banks = {op.bank for op in program.ops if op.prim in ('stidx', 'ldidx')}
    idx_banks.discard(0)
    idx_banks.discard(None)
    if idx_banks:
        raise ValueError(
            'indexed memory currently supports a single bank (bank0); this program uses banks '
            f'{sorted(idx_banks)} -- pack tables into bank0 at distinct offsets, or use one wavetable')
    if any(op.prim == 'select' for op in program.ops):
        # r7 is the select latch scratch (`mov r7, #0`): no op may read or write it. Scan the
        # actual register operands, not just n_regs, so a hand-built Program cannot slip r7 in.
        used = set()
        for op in program.ops:
            if op.prim not in ('store', 'store_state'):   # a store's dst is a memory word, not a register
                used.add(op.dst)
            used.update(op.src)
        if LATCH_SCRATCH_REG in used:
            raise ValueError(
                f'program uses select, so r{LATCH_SCRATCH_REG} is reserved as the latch scratch, '
                f'but an op uses r{LATCH_SCRATCH_REG}')
    ops = program.ops
    words = []
    consumed = set()         # indices already emitted as a hoisted AA partner
    i = 0
    while i < len(ops):
        if i in consumed:
            i += 1
            continue
        partner = _find_partner(ops, i, consumed) if pack else None
        xpartner = _find_xfer_partner(ops, i, consumed, allow_ttrr) if (pack and partner is None) else None
        ipartner = _find_imm_partner(ops, i, consumed) if (pack and partner is None and xpartner is None) else None
        if xpartner is None and ipartner is not None:
            xpartner = ipartner
        if xpartner is not None:
            j, packet = xpartner
            words += packet
            consumed.add(j)
        elif partner is not None:
            # ops[i] and the (possibly non-adjacent) ops[partner] share one packet (AA or
            # AB); the partner is hoisted back to here, proven independent of all it crosses.
            words += _pack_words(ops[i], ops[partner])
            consumed.add(partner)
        else:
            words += _emit_one(ops[i])
        i += 1
    if len(words) > WINDOW_WORDS:
        raise ValueError('program exceeds install window')
    return words + [NOP] * (WINDOW_WORDS - len(words))


def _find_partner(ops, i, consumed):
    """Index of the nearest later op that can share ops[i]'s packet (AA or AB), or None.

    The partner must form a packable pair with ops[i] and be hoistable past every
    not-yet-consumed op between them. The scan stops at a hoist barrier (e.g. select).
    """
    if _core_word(ops[i]) is None:
        return None
    spanned = []
    for j in range(i + 1, len(ops)):
        if j in consumed:
            continue
        if ops[j].prim in _HOIST_BARRIERS:
            break
        if _core_word(ops[j]) is not None and _packable_pair(ops[i], ops[j]) \
                and _can_hoist(ops[j], spanned):
            return j
        spanned.append(ops[j])
    return None


def _find_xfer_partner(ops, i, consumed, allow_ttrr=_TTRR_HW_CONFIRMED):
    """(index, packet words) for the nearest later op that fuses with ops[i] as a TTRR
    (transfer+transfer) or AT (A-class ALU + transfer) packet, or None. Hoist safety reuses
    `_can_hoist` for registers plus a memory-alias check for transfers."""
    a = ops[i]
    a_xfer = _transfer_core(a) is not None
    if not a_xfer and _a_core(a) is None:
        return None
    spanned = []
    for j in range(i + 1, len(ops)):
        if j in consumed:
            continue
        b = ops[j]
        if b.prim in _HOIST_BARRIERS:
            break
        b_xfer = _transfer_core(b) is not None
        if a_xfer and b_xfer:
            # TTRR (two transfers) is hardware-confirmed and on by default (allow_ttrr defaults to
            # _TTRR_HW_CONFIRMED, True); pass allow_ttrr=False to force two single-transfer packets.
            # AT below is also confirmed and always on.
            ok = (allow_ttrr and _packable_transfers(a, b) and _mem_can_hoist(b, spanned))
            packet = _ttrr_words(a, b) if ok else None
        elif a_xfer and _a_core(b) is not None:
            ok = _packable_at(b, a)
            packet = _at_words(b, a) if ok else None
        elif b_xfer and _a_core(a) is not None:
            ok = _packable_at(a, b) and _mem_can_hoist(b, spanned)
            packet = _at_words(a, b) if ok else None
        else:
            ok, packet = False, None
        if ok and _can_hoist(b, spanned):
            return j, packet
        spanned.append(b)
    return None
