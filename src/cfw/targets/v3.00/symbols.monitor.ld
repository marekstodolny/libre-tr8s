/* symbols.monitor.ld — the only stock v3.00 addresses the monitor feature links
 * against. Addresses are facts (observed in the plaintext image); bit0 = 1 marks
 * Thumb so STOCK_CALL's register-indirect blx stays in Thumb state.
 *
 * This is deliberately NOT the full symbol map — a feature ships only the handful
 * of stock entry points it actually calls.
 *
 * All six host-path calls + the chain veneer form the CORE0 -> host reply route
 * (the Identity-reply path): msgblock_init -> host_ctorA(obj,buf,len) ->
 * record_init_from_msgblock -> host_dispatch(0x800,obj2) -> record_release ->
 * msgblock_release. sysex_dispatch_veneer is the displaced hook target (stock
 * SysEx dispatch), branched to when a frame is not ours.
 */
msgblock_init              = 0x60079906 | 1;
host_ctorA                 = 0x60079a14 | 1;
record_init_from_msgblock  = 0x60079a1e | 1;
host_dispatch              = 0x60003970 | 1;
record_release             = 0x6007994c | 1;
msgblock_release_079924    = 0x60079924 | 1;
sysex_dispatch_veneer      = 0x60079b72 | 1;
