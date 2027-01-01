//! `translates`: whether the main processors' code can be translated, as `src/arm.rs` does it.
fn main() {
    println!("cargo::rustc-check-cfg=cfg(translates)");
    println!("cargo::rerun-if-changed=build.rs");
    let is = |name: &str, v: &str| std::env::var(name).is_ok_and(|x| x == v);
    // Probes are to see every access, so they run the interpreter.
    if is("CARGO_CFG_TARGET_ARCH", "aarch64") && is("CARGO_CFG_TARGET_OS", "macos") && std::env::var_os("CARGO_FEATURE_PROBE").is_none() {
        println!("cargo::rustc-cfg=translates");
    }
}
