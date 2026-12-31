#[cfg(not(all(target_os = "linux", target_arch = "x86_64")))]
compile_error!("This hidraw ABI has only been implemented for x86_64 GNU/Linux");
mod linux;
mod protocol;
use protocol::*;
const HELP:&str="aj159ctl discover                             enumerate guarded receivers (sysfs only)\naj159ctl [--simulate] [--device /dev/hidrawN] status\naj159ctl [--simulate] [--device /dev/hidrawN] set dpi 1600 [--apply]\naj159ctl [--simulate] [--device /dev/hidrawN] set rate 1000 [--apply]\naj159ctl [--simulate] [--device /dev/hidrawN] set clock YYYY-MM-DDTHH:MM:SS [--apply]\nClock writes require visual verification on the dock; no RTC readback is available.\nPreview by default. --apply explicitly changes the current onboard setting and performs readback.\nNo firmware, reset, raw HID or bootloader operations.";
fn quote(s: &str) -> String {
    let mut t = String::from("\"");
    for c in s.chars() {
        match c {
            '"' => t.push_str("\\\""),
            '\\' => t.push_str("\\\\"),
            c if c.is_control() => {
                use std::fmt::Write;
                let _ = write!(t, "\\u{:04x}", c as u32);
            }
            _ => t.push(c),
        }
    }
    t.push('"');
    t
}
#[derive(Default)]
struct Args {
    sim: bool,
    apply: bool,
    device: Option<String>,
    args: Vec<String>,
}
fn parse(args: impl IntoIterator<Item = String>) -> Result<Args> {
    let mut a = Args::default();
    let mut it = args.into_iter();
    while let Some(v) = it.next() {
        match v.as_ref() {
            "--simulate" if !a.sim => a.sim = true,
            "--apply" if !a.apply => a.apply = true,
            "--device" if a.device.is_none() => {
                let p = it.next().ok_or("--device needs /dev/hidrawN")?;
                if !p.strip_prefix("/dev/").is_some_and(linux::node) {
                    return Err("invalid device path".into());
                };
                a.device = Some(p)
            }
            s if s.starts_with('-') => return Err("unknown flag or duplicate option".into()),
            _ => a.args.push(v),
        }
    }
    if a.device.is_some() && a.sim {
        return Err("--simulate cannot select hardware by path".into());
    }
    Ok(a)
}
fn render(s: &State, mode: &str, operation: &str, change: Option<Change>) -> String {
    let extra = match change {
        Some(Change::Dpi(v)) => format!(",\"requested_dpi\":{v}"),
        Some(Change::Rate(v)) => format!(",\"requested_rate_hz\":{v}"),
        _ => String::new(),
    };
    format!("{{\"ok\":true,\"mode\":\"{mode}\",\"operation\":\"{operation}\",\"transport\":\"receiver\",\"model_id\":{},\"dock_model_id\":{},\"clock_write\":{},\"battery_pct\":{},\"profile\":{},\"active_slot\":{},\"dpi\":{},\"dpi_y\":{},\"rate_hz\":{}{extra}}}",s.model_id,s.dock_id,s.clock_write(),s.battery.map_or("null".to_string(),|n|n.to_string()),s.profile,s.slot,s.dpi,s.dpi_y,s.rate)
}
fn run<T: Transport>(
    io: T,
    mode: &str,
    chg: Option<Change>,
    clock: Option<Clock>,
    apply: bool,
) -> Result<String> {
    let mut link = Link { io };
    let s = link.read()?;
    if let Some(t) = clock {
        if apply {
            link.clock(&s, t)?;
            return Ok(render(&s, mode, "sent_unverified", None));
        }
        return Ok(render(&s, mode, "preview", None));
    }
    if let Some(c) = chg {
        if apply {
            let after = link.apply(&s, c)?;
            return Ok(render(&after, mode, "applied", Some(c)));
        } else {
            return Ok(render(&s, mode, "preview", Some(c)));
        }
    }
    Ok(render(&s, mode, "status", None))
}
fn execute(args: Vec<String>) -> Result<String> {
    if args == ["--help"] || args == ["-h"] {
        return Ok(HELP.into());
    }
    let a = parse(args)?;
    let p: Vec<_> = a.args.iter().map(String::as_str).collect();
    let mut clock = None;
    let change = match p.as_slice() {
        ["discover"] if !a.apply && !a.sim && a.device.is_none() => {
            let arr=linux::discover()?.into_iter().map(|c|format!("{{\"path\":{},\"transport\":\"receiver\",\"vid\":\"3151\",\"pid\":\"5007\",\"interface\":\"02\",\"revision\":\"0300\"}}",quote(&c.path()))).collect::<Vec<_>>().join(",");
            return Ok(format!("{{\"ok\":true,\"devices\":[{arr}]}}"));
        }
        ["status"] if !a.apply => None,
        ["set", "clock", v] => {
            clock = Some(Clock::parse(v)?);
            None
        }
        ["set", k, v] => Some(Change::parse(k, v)?),
        [] if !a.apply => None,
        _ => return Err("invalid or conflicting command; use --help".into()),
    };
    if a.sim {
        return run(Sim::default(), "simulated", change, clock, a.apply);
    }
    let d = linux::select(linux::discover()?, a.device.as_deref())?;
    run(linux::Linux::open(&d)?, "hardware", change, clock, a.apply)
}
fn main() {
    match execute(std::env::args().skip(1).collect()) {
        Ok(s) => println!("{s}"),
        Err(e) => {
            println!("{{\"ok\":false,\"error\":{}}}", quote(&e));
            std::process::exit(1)
        }
    }
}
