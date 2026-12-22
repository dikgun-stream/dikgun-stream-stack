//! DikGun Display — monitor colour presets with global hotkeys.
//!
//!   dikgun-display                 open the window (UI + hotkeys)
//!   dikgun-display list            monitors with their real EDID names
//!   dikgun-display apply night     apply a preset (night | gamma1 | gamma2 | reset)
//!   dikgun-display apply night --monitor BNQ   pick a monitor by name/vendor/device
//!   dikgun-display status          current ramp per monitor
//!
//! A Rust replacement for RivaTuner's colour-scheme hotkeys.

pub mod catalog;
pub mod display;
pub mod presets;
pub mod ui;

fn print_help() {
    println!(
        "DikGun Display — monitor colour presets\n\
         \n\
         USAGE:\n\
         \x20 dikgun-display                      open the window (UI + global hotkeys)\n\
         \x20 dikgun-display list                 list monitors (EDID names) and presets\n\
         \x20 dikgun-display apply <preset>         night | gamma1 | gamma2 | reset\n\
         \x20      [--monitor <text>]             name / vendor / device match (default: primary)\n\
         \x20 dikgun-display status               which preset each monitor is showing\n\
         \x20 dikgun-display help\n\
         \n\
         HOTKEYS (window open): Ctrl+PageUp Night · Ctrl+PageDown Gamma 2 · Ctrl+End Gamma 1"
    );
}

fn pick_monitor(monitors: &[display::Monitor], want: Option<&str>) -> Option<display::Monitor> {
    match want {
        Some(text) => {
            let t = text.to_ascii_lowercase();
            monitors
                .iter()
                .find(|m| {
                    m.display_name().to_ascii_lowercase().contains(&t)
                        || m.code.to_ascii_lowercase().contains(&t)
                        || m.vendor.to_ascii_lowercase().contains(&t)
                        || m.device.to_ascii_lowercase().contains(&t)
                        || m.vendor_code.to_ascii_lowercase().contains(&t)
                })
                .cloned()
        }
        None => monitors.first().cloned(),
    }
}

fn print_list() {
    let monitors = display::enumerate();
    let ps = catalog::presets();
    println!("Monitors ({}):", monitors.len());
    for m in &monitors {
        let tag = if m.primary { "  [primary]" } else { "" };
        println!(
            "  {}. {}{}\n     {}  ·  {}  ·  device {}",
            m.index + 1,
            m.display_name(),
            tag,
            m.vendor,
            m.code,
            m.device
        );
    }
    println!("\nPresets:");
    for p in &ps {
        println!("  {:<8} {:<16} {}", p.id, p.name, p.hint);
    }
}

pub fn cli_main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.is_empty() {
        ui::run();
        return;
    }
    match args[0].as_str() {
        "list" => print_list(),
        "apply" => {
            if args.len() < 2 {
                eprintln!("usage: dikgun-display apply <night|gamma1|gamma2|reset> [--monitor <text>]");
                std::process::exit(2);
            }
            let Some(pi) = catalog::find(&args[1]) else {
                eprintln!(
                    "unknown preset '{}' — expected night | gamma1 | gamma2 | reset",
                    args[1]
                );
                std::process::exit(2);
            };
            let want = args
                .iter()
                .position(|a| a == "--monitor")
                .map(|i| args.get(i + 1).map(String::as_str).unwrap_or(""));
            let monitors = display::enumerate();
            let Some(mon) = pick_monitor(&monitors, want) else {
                eprintln!("no monitor matched");
                std::process::exit(3);
            };
            let p = &catalog::presets()[pi];
            match display::set_ramp(&mon.device, &p.ramp) {
                Ok(()) => println!(
                    "{} → {} ({})",
                    p.name,
                    mon.display_name(),
                    mon.device
                ),
                Err(e) => {
                    eprintln!("could not apply {} to {}: {e}", p.name, mon.display_name());
                    std::process::exit(1);
                }
            }
        }
        "status" => {
            let monitors = display::enumerate();
            let ps = catalog::presets();
            for m in &monitors {
                let which = display::get_ramp(&m.device)
                    .and_then(|r| catalog::detect(&r))
                    .map(|i| ps[i].name.to_string())
                    .unwrap_or_else(|| "custom / unknown".into());
                println!("  {:<16} {:<18} {}", m.display_name(), m.device, which);
            }
        }
        "ui" => ui::run(),
        "help" | "-h" | "--help" => print_help(),
        other => {
            eprintln!("unknown command '{other}'");
            print_help();
            std::process::exit(2);
        }
    }
}

