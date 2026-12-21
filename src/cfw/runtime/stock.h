/* stock.h — call stock firmware functions from an injected CFW body.
 *
 * Stock functions live at fixed addresses supplied by the target's symbols.ld
 * (name = addr | 1, Thumb). Call them through a *volatile* typed pointer so the
 * compiler emits a register-indirect bx/blx — hardware uses bit0 of the address
 * to stay in Thumb state — instead of a direct bl that the linker would route
 * through a (wrong) ARM interworking veneer.
 *
 * Usage (return type and parameter list are passed separately so the volatile
 * pointer declarator is well-formed):
 *   STOCK_DECL(some_stock_fn);               // name must match symbols.ld
 *   STOCK_CALL(some_stock_fn, void, (int), 42);
 *   int r = STOCK_CALL(other_fn, int, (const void *), buf);
 */
#ifndef CFW_STOCK_H
#define CFW_STOCK_H

/* Declare a stock symbol; we only ever take its address. */
#define STOCK_DECL(name) extern unsigned char name

/* Call a stock function `name` returning `ret` with parameter list `params`
 * (e.g. (void) or (int, const void *)). The volatile pointer defeats the
 * optimizer's direct-branch folding, forcing a register-indirect bx/blx.
 * Returns the callee's value (GCC statement expression). */
#define STOCK_CALL(name, ret, params, ...) \
    ({ ret (*volatile _cfw_fp) params = (ret (*) params)(void *)&name; \
       _cfw_fp(__VA_ARGS__); })

#endif /* CFW_STOCK_H */
