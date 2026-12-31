// AJ159 routing, option layouts, checksum and rate mapping derived from
// oma-ajazz-aj159-apex (MIT; see LICENSE.upstream and README).
pub type Result<T> = std::result::Result<T, String>;
pub type Block = [u8; 64];
pub const IDS: [u32; 2] = [2349, 1755];

pub fn packet(prefix: &[u8]) -> Block {
    let mut buf = [0; 64];
    buf[..prefix.len()].copy_from_slice(prefix);
    buf
}
fn checksum(buf: &mut Block) {
    buf[7] = 0xffu8.wrapping_sub(buf[..7].iter().fold(0u8, |n, v| n.wrapping_add(*v)));
}
fn option_req(cmd: u8, profile: u8) -> Block {
    let mut b = packet(&[cmd, profile]);
    checksum(&mut b);
    b
}
pub trait Transport {
    fn set(&mut self, data: &Block) -> Result<()>;
    fn get(&mut self) -> Result<Block>;
    fn wait(&mut self, ms: u64);
}
pub struct Link<T> {
    pub io: T,
}
impl<T: Transport> Link<T> {
    fn raw(&mut self, data: &Block) -> Result<Block> {
        self.io.set(data)?;
        self.io.wait(10);
        self.io.get()
    }
    fn receiver(&mut self) -> Result<Block> {
        let b = self.raw(&packet(&[0xf7]))?;
        if [0, 3, 4, 5].iter().any(|&i| b[i] > 1) {
            return Err("invalid receiver status flags".into());
        }
        if b[4] != 0 {
            return Err("mouse offline or sleeping; wake it and retry".into());
        }
        Ok(b)
    }
    fn wait_ready(&mut self, i: usize) -> Result<()> {
        for _ in 0..5 {
            self.io.wait(100);
            if self.receiver()?[i] == 1 {
                return Ok(());
            }
        }
        Err("mouse response timed out".into())
    }
    fn request(&mut self, data: &Block) -> Result<Block> {
        self.wait_ready(5)?;
        self.io.set(data)?;
        self.wait_ready(0)?;
        let b = self.raw(&packet(&[0xfc]))?;
        if b[0] != data[0] {
            return Err("unexpected command echo; no further commands".into());
        }
        Ok(b)
    }
    fn dock_id(&mut self) -> Result<u16> {
        // Manufacturer WebDriver ___getDongleID: direct F1 (not routed mouse 8F).
        let id = self.raw(&packet(&[0xf1]))?;
        if id[0] != 0xf1 {
            return Err("invalid dock identity echo".into());
        }
        let dock = u16::from_le_bytes([id[1], id[2]]);
        if ![1759, 2350].contains(&dock) {
            return Err(format!(
                "unsupported dock model {dock}; no settings transactions"
            ));
        }
        Ok(dock)
    }
    pub fn read(&mut self) -> Result<State> {
        let dock_id = self.dock_id()?;
        self.io.set(&packet(&[0xf6, 5]))?;
        self.io.wait(10);
        let status = self.receiver()?;
        let id = self.request(&option_req(0x8f, 0))?;
        let model_id = u32::from_le_bytes([id[1], id[2], id[3], id[4]]);
        if !IDS.contains(&model_id) {
            return Err(format!(
                "unsupported internal mouse model {model_id}; refusing setting operations"
            ));
        }
        let b0 = self.request(&option_req(0xd3, 0))?;
        let profile = b0[8];
        let b1 = self.request(&option_req(0xd4, profile))?;
        if b1[1] != profile {
            return Err("profile echo mismatch; refusing setting operation".into());
        }
        State::new(
            model_id,
            dock_id,
            (status[2] <= 100).then_some(status[2]),
            b0,
            b1,
        )
    }
    pub fn clock(&mut self, s: &State, clock: Clock) -> Result<()> {
        let latest = self.read()?;
        if latest.model_id != s.model_id
            || latest.dock_id != s.dock_id
            || !s.clock_write()
            || self.dock_id()? != s.dock_id
        {
            return Err(
                "cannot send clock: identity changed or dock RTC is not verified for this model"
                    .into(),
            );
        }
        // Local command for the dock itself, not a routed mouse option nor a bitmap upload.
        self.io.set(&clock.packet())
    }
    pub fn apply(&mut self, s: &State, change: Change) -> Result<State> {
        let modified = s.edited(change)?;
        // Re-read identity and the profile *immediately* before writing. A busy
        // second client or onboard profile switch is a reason to stop, not retry.
        let latest = self.read()?;
        if latest.model_id != s.model_id
            || latest.dock_id != s.dock_id
            || latest.b0 != s.b0
            || latest.b1 != s.b1
        {
            return Err("mouse or options changed since preview; refusing write".into());
        }
        self.wait_ready(5)?;
        self.io.set(&modified)?;
        self.io.wait(100);
        let after = self.read().map_err(|e| {
            format!("write sent but readback failed; do not resend automatically: {e}")
        })?;
        if !s.verified(&after, change) {
            return Err("write sent but readback did not confirm requested change; do not resend automatically".into());
        }
        Ok(after)
    }
}
fn rate(code: u8) -> Option<u32> {
    [
        (1, 1000),
        (2, 500),
        (4, 250),
        (8, 125),
        (129, 8000),
        (130, 4000),
        (132, 2000),
    ]
    .into_iter()
    .find(|v| v.0 == code)
    .map(|v| v.1)
}
fn code(rate: u32) -> Option<u8> {
    [
        (1000, 1),
        (500, 2),
        (250, 4),
        (125, 8),
        (8000, 129),
        (4000, 130),
        (2000, 132),
    ]
    .into_iter()
    .find(|v| v.0 == rate)
    .map(|v| v.1)
}
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Change {
    Dpi(u16),
    // Exact snapshot + requested axes; no implicit active-slot switch.
    DpiStage(DpiStage),
    Rate(u32),
    Lod(u8),
    Angle(u8),
    Debounce(u8),
    Ripple(u8),
}
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct DpiStage {
    pub mouse:u32,pub dock:u16,pub profile:u8,pub active:u8,pub count:u8,pub slot:u8,
    pub old_x:u16,pub old_y:u16,pub x:u16,pub y:u16,
}
fn valid_dpi(n:u16)->bool{(50..=42000).contains(&n) && n%50==0}
impl DpiStage {
  fn parse(value:&str)->Result<Self>{
    let fields:Vec<_>=value.split(':').collect();
    if fields.len()!=10 || fields.iter().any(|f|f.is_empty()||f.len()>6||!f.bytes().all(|c|c.is_ascii_digit())){
        return Err("dpi-stage expects mouse:dock:profile:active:count:slot:oldX:oldY:newX:newY".into());
    }
    let n:Vec<u32>=fields.iter().map(|f|f.parse::<u32>()).collect::<std::result::Result<_,_>>().map_err(|_|"bad stage fields")?;
    if !IDS.contains(&n[0])||![1759,2350].contains(&n[1])|| n[2]>255 || !(1..=8).contains(&n[4])||n[3]>=n[4]||n[5]>=n[4]||
       n[6..].iter().any(|&v|v>42000||!valid_dpi(v as u16)){
       return Err("invalid DPI stage target or value".into());
    }
    Ok(Self{mouse:n[0],dock:n[1] as u16,profile:n[2] as u8,active:n[3] as u8,count:n[4] as u8,slot:n[5] as u8,old_x:n[6] as u16,old_y:n[7] as u16,x:n[8] as u16,y:n[9] as u16})
  }
}
impl Change {
    pub fn parse(k: &str, v: &str) -> Result<Self> {
        match k {
            "dpi" => v
                .parse::<u16>()
                .ok()
                .filter(|n| (50..=42000).contains(n) && n % 50 == 0)
                .map(Self::Dpi)
                .ok_or_else(|| "DPI must be 50..42000 in steps of 50".into()),
            "dpi-stage" => DpiStage::parse(v).map(Self::DpiStage),
            "rate" => v
                .parse::<u32>()
                .ok()
                .filter(|n| code(*n).is_some())
                .map(Self::Rate)
                .ok_or_else(|| {
                    "unsupported rate; use 125, 250, 500, 1000, 2000, 4000 or 8000".into()
                }),
            "lod" => parse_bounded(v,0,2).map(Self::Lod),
            "angle" => parse_bounded(v,0,1).map(Self::Angle),
            "debounce" => parse_bounded(v,2,10).map(Self::Debounce),
            "ripple" => parse_bounded(v,0,1).map(Self::Ripple),
            _ => Err("unsupported sensor setting".into()),
        }
    }
}
fn parse_bounded(s:&str,min:u8,max:u8)->Result<u8>{
    s.parse::<u8>().ok().filter(|v|(*v>=min)&&(*v<=max))
        .ok_or_else(||format!("setting value outside {min}..{max}"))
}
#[derive(Clone, Debug)]
pub struct State {
    pub model_id: u32,
    pub dock_id: u16,
    pub battery: Option<u8>,
    pub profile: u8,
    pub slot: u8,
    pub dpi: u16,
    pub dpi_y: u16,
    pub rate: u32,
    b0: Block,
    b1: Block,
}
impl State {
    pub fn stages(&self)->Vec<(u16,u16)>{
        (0..self.b1[3] as usize).map(|i|{
            let at=8+2*i;
            (u16::from_le_bytes([self.b1[at],self.b1[at+1]]),u16::from_le_bytes([self.b1[at+16],self.b1[at+17]]))
        }).collect()
    }
    pub fn stage_write(&self)->bool{
        IDS.contains(&self.model_id)&&[1759,2350].contains(&self.dock_id)
            &&self.stages().iter().all(|&(x,y)|valid_dpi(x)&&valid_dpi(y))
    }
    pub fn clock_write(&self) -> bool {
        self.dock_id == 1759
    }
    pub fn lod(&self)->Option<u8>{(self.b0[52]<=2).then_some(self.b0[52])}
    pub fn angle(&self)->Option<u8>{(self.b0[53]<=1).then_some(self.b0[53])}
    pub fn debounce(&self)->Option<u8>{(2..=10).contains(&self.b0[10]).then_some(self.b0[10])}
    pub fn ripple(&self)->Option<u8>{Some((self.b0[12]>>2)&1)}
    fn new(model_id: u32, dock_id: u16, battery: Option<u8>, b0: Block, b1: Block) -> Result<Self> {
        let slot = b1[2];
        let count = b1[3];
        if count == 0 || count > 8 || slot >= count {
            return Err("invalid active slot or number of DPI slots".into());
        }
        let at = 8 + 2 * slot as usize;
        let dpi = u16::from_le_bytes([b1[at], b1[at + 1]]);
        let dpi_y = u16::from_le_bytes([b1[at + 16], b1[at + 17]]);
        let rate = rate(b0[9]).ok_or("unknown polling rate code")?;
        if !(50..=42000).contains(&dpi) {
            return Err("invalid DPI in option block".into());
        }
        Ok(Self {
            model_id,
            dock_id,
            battery,
            profile: b0[8],
            slot,
            dpi,
            dpi_y,
            rate,
            b0,
            b1,
        })
    }
    fn edited(&self, c: Change) -> Result<Block> {
        let mut b = match c {
            Change::Dpi(n) => {
                if n % 50 != 0 || !(50..=42000).contains(&n) {
                    return Err("invalid DPI".into());
                }
                let mut b = self.b1;
                b[0] = 0x54;
                b[1] = self.profile;
                let offset = 8 + self.slot as usize * 2;
                for p in [offset, offset + 16] {
                    b[p..p + 2].copy_from_slice(&n.to_le_bytes())
                }
                b
            }
            Change::DpiStage(t) => {
                if !self.stage_write() || t.mouse!=self.model_id || t.dock!=self.dock_id ||
                   t.profile!=self.profile || t.active!=self.slot || t.count!=self.b1[3] ||
                   self.stages().get(t.slot as usize)!=Some(&(t.old_x,t.old_y)) ||
                   !valid_dpi(t.x)||!valid_dpi(t.y) {
                   return Err("DPI stage no longer matches selected snapshot; re-read before applying".into());
                }
                let mut b=self.b1;
                b[0]=0x54;b[1]=self.profile;
                let offset=8+2*t.slot as usize;
                b[offset..offset+2].copy_from_slice(&t.x.to_le_bytes());
                b[offset+16..offset+18].copy_from_slice(&t.y.to_le_bytes());b
            }
            Change::Rate(n) => {
                let mut b = self.b0;
                b[0] = 0x53;
                b[9] = code(n).ok_or("invalid rate")?;
                b
            }
            Change::Lod(n) if n<=2 && self.lod().is_some() => {
                let mut b=self.b0;b[0]=0x53;b[52]=n;b
            }
            Change::Angle(n) if n<=1 && self.angle().is_some()=>{
                let mut b=self.b0;b[0]=0x53;b[53]=n;b
            }
            Change::Debounce(n) if (2..=10).contains(&n) && self.debounce().is_some()=>{
                let mut b=self.b0;b[0]=0x53;b[10]=n;b
            }
            Change::Ripple(n) if n<=1=>{
                let mut b=self.b0;b[0]=0x53;b[12]=(b[12]&!4)|(n<<2);b
            }
            _=>return Err("unknown or out-of-range current sensor value; refusing write".into()),
        };
        checksum(&mut b);
        Ok(b)
    }
    fn verified(&self, after: &Self, c: Change) -> bool {
        let expected = match self.edited(c) {
            Ok(b) => b,
            Err(_) => return false,
        };
        let pages = match c {
            Change::Dpi(_) | Change::DpiStage(_) => {
                self.b0 == after.b0
                    && expected[1..7] == after.b1[1..7]
                    && expected[8..] == after.b1[8..]
            }
            _ => {
                self.b1 == after.b1
                    && expected[1..7] == after.b0[1..7]
                    && expected[8..] == after.b0[8..]
            }
        };
        pages
            && self.model_id == after.model_id
            && self.dock_id == after.dock_id
            && self.profile == after.profile
            && self.slot == after.slot
            && match c {
                Change::Dpi(n) => after.dpi == n && after.dpi_y == n && self.rate == after.rate,
                Change::DpiStage(t) => after.stages().get(t.slot as usize)==Some(&(t.x,t.y))&&after.rate==self.rate,
                Change::Rate(n) => {
                    after.rate == n && self.dpi == after.dpi && self.dpi_y == after.dpi_y
                }
                Change::Lod(n)=>after.lod()==Some(n),
                Change::Angle(n)=>after.angle()==Some(n),
                Change::Debounce(n)=>after.debounce()==Some(n),
                Change::Ripple(n)=>after.ripple()==Some(n),
            }
    }
}
// Offline receiver transport: no fd, filesystem or calls to an OS USB layer.
// Stores received option pages, retaining unrelated bytes. Recreated per CLI call.
pub struct Sim {
    pub model: u32,
    pub dock: u16,
    pub offline: bool,
    pub writes: usize,
    pub trace: Vec<u8>,
    b0: Block,
    b1: Block,
    out: Block,
    reply: Block,
}
impl Default for Sim {
    fn default() -> Self {
        let mut b0 = packet(&[0xd3]);
        b0[8] = 1;
        b0[9] = 1;
        b0[10]=5; b0[52]=1; b0[53]=0; b0[12]=0x19;
        b0[20] = 0xaa;
        let mut b1 = packet(&[0xd4, 1, 2, 6]);
        for i in 0..16 {
            b1[8 + i * 2..10 + i * 2]
                .copy_from_slice(&(if i % 8 == 2 { 1200u16 } else { 800u16 }).to_le_bytes());
        }
        b1[50] = 0x90;
        Self {
            model: 2349,
            dock: 1759,
            offline: false,
            writes: 0,
            trace: vec![],
            b0,
            b1,
            out: [0; 64],
            reply: [0; 64],
        }
    }
}
impl Transport for Sim {
    fn set(&mut self, d: &Block) -> Result<()> {
        self.trace.push(d[0]);
        match d[0] {
            0xf1 => {
                self.out = packet(&[0xf1]);
                self.out[1..3].copy_from_slice(&self.dock.to_le_bytes());
            }
            0x28 if d[7] == 0xd7 => {
                self.writes += 1;
            }
            0xf6 if d[1] == 5 => {}
            0xf7 => {
                self.out = packet(&[1, 0, 73, 0, self.offline as u8, 1]);
            }
            0xfc => {
                self.out = self.reply;
            }
            0x8f => {
                self.reply = packet(&[0x8f]);
                self.reply[1..5].copy_from_slice(&self.model.to_le_bytes());
            }
            0xd3 => self.reply = self.b0,
            0xd4 => self.reply = self.b1,
            0x53 => {
                self.writes += 1;
                self.b0 = *d;
                self.b0[0] = 0xd3;
                checksum(&mut self.b0);
            }
            0x54 => {
                self.writes += 1;
                self.b1 = *d;
                self.b1[0] = 0xd4;
                checksum(&mut self.b1);
            }
            _ => return Err("simulation rejected unknown command".into()),
        }
        Ok(())
    }
    fn get(&mut self) -> Result<Block> {
        Ok(self.out)
    }
    fn wait(&mut self, _: u64) {}
}

// The dock expects *local wall time*. Input is intentionally not a shell expression,
// UTC offset, epoch, or system clock adjustment.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Clock {
    year: u16,
    month: u8,
    day: u8,
    hour: u8,
    min: u8,
    sec: u8,
}
impl Clock {
    pub fn parse(s: &str) -> Result<Self> {
        let bad = "clock expects a valid local date/time: YYYY-MM-DDTHH:MM:SS (years 2000..2099)";
        let b = s.as_bytes();
        if b.len() != 19
            || !b.iter().enumerate().all(|(i, c)| match i {
                4 | 7 => *c == b'-',
                10 => *c == b'T',
                13 | 16 => *c == b':',
                _ => c.is_ascii_digit(),
            })
        {
            return Err(bad.into());
        }
        let n = |a: usize, z: usize| b[a..z].iter().fold(0u16, |x, d| x * 10 + (d - b'0') as u16);
        let (year, month, day, hour, min, sec) = (
            n(0, 4),
            n(5, 7) as u8,
            n(8, 10) as u8,
            n(11, 13) as u8,
            n(14, 16) as u8,
            n(17, 19) as u8,
        );
        let last = match month {
            1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
            4 | 6 | 9 | 11 => 30,
            2 if year % 4 == 0 => 29,
            2 => 28,
            _ => 0,
        };
        if !(2000..=2099).contains(&year)
            || day == 0
            || day > last
            || hour > 23
            || min > 59
            || sec > 59
        {
            return Err(bad.into());
        }
        Ok(Self {
            year,
            month,
            day,
            hour,
            min,
            sec,
        })
    }
    fn packet(self) -> Block {
        let [a, b] = self.year.to_be_bytes();
        packet(&[
            0x28, 0, 0, 0, 0, 0, 0, 0xd7, a, b, self.month, self.day, self.hour, self.min, self.sec,
        ])
    }
}
#[cfg(test)]
mod test {
    use super::*;
    #[test]
    fn getter_sends_only_documented_queries() {
        let mut l = Link { io: Sim::default() };
        let s = l.read().unwrap();
        assert_eq!(
            (s.model_id, s.battery, s.profile, s.slot, s.rate, s.dpi),
            (2349, Some(73), 1, 2, 1000, 1200)
        );
        assert_eq!(l.io.writes, 0);
        assert!(l
            .io
            .trace
            .iter()
            .all(|op| [0xf1, 0xf6, 0xf7, 0xfc, 0x8f, 0xd3, 0xd4].contains(op)));
    }
    #[test]
    fn second_identity_accepted() {
        let mut l = Link {
            io: Sim {
                model: 1755,
                ..Sim::default()
            },
        };
        assert_eq!(l.read().unwrap().model_id, 1755);
    }
    #[test]
    fn unrelated_sku_rejected_before_options() {
        let mut l = Link {
            io: Sim {
                model: 1754,
                ..Sim::default()
            },
        };
        assert!(l.read().is_err());
        assert!(!l.io.trace.iter().any(|c| *c == 0xd3 || *c == 0xd4));
        assert_eq!(l.io.writes, 0);
    }
    #[test]
    fn sleeper_aborts() {
        let mut l = Link {
            io: Sim {
                offline: true,
                ..Sim::default()
            },
        };
        assert!(l.read().is_err());
        assert!(!l.io.trace.contains(&0x8f));
    }
    #[test]
    fn preserves_unrelated_dpi_bytes() {
        let mut l = Link { io: Sim::default() };
        let s = l.read().unwrap();
        let b = s.edited(Change::Dpi(2400)).unwrap();
        let modified: Vec<_> = (0..64).filter(|&i| b[i] != s.b1[i]).collect();
        assert!(modified.iter().all(|i| [0, 7, 12, 13, 28, 29].contains(i)));
        assert_eq!(b[0], 0x54);
        assert_eq!(b[8..10], s.b1[8..10]);
        assert_eq!(b[50], 0x90);
        assert_eq!(b[..8].iter().fold(0u8, |s, v| s.wrapping_add(*v)), 0xff);
        let r = l.apply(&s, Change::Dpi(2400)).unwrap();
        assert_eq!((r.dpi, r.dpi_y, r.rate, l.io.writes), (2400, 2400, 1000, 1));
    }
    #[test]
    fn stage_roundtrip_preserves_unrelated_options_and_active_slot() {
        let mut l=Link{io:Sim::default()};
        let s=l.read().unwrap();
        let t=DpiStage{mouse:s.model_id,dock:s.dock_id,profile:s.profile,active:s.slot,count:6,slot:4,old_x:800,old_y:800,x:1600,y:2400};
        let a=l.apply(&s,Change::DpiStage(t)).unwrap();
        assert_eq!(l.io.writes,1);assert_eq!(a.stages()[4],(1600,2400));assert_eq!(a.slot,2);assert_eq!(a.dpi,1200);
        for i in [0,1,2,3,5]{assert_eq!(a.stages()[i],s.stages()[i]);}
        assert_eq!(a.b1[50],s.b1[50]);assert_eq!(a.b0,s.b0);
    }
    #[test]
    fn stage_target_snapshot_and_range_fail_closed() {
        let mut l=Link{io:Sim::default()};
        let s=l.read().unwrap();
        let t=DpiStage{mouse:s.model_id,dock:s.dock_id,profile:s.profile,active:s.slot,count:6,slot:4,old_x:800,old_y:800,x:1600,y:2400};
        for bad in [DpiStage{active:1,..t},DpiStage{slot:6,..t},DpiStage{count:7,..t},DpiStage{old_y:900,..t},DpiStage{profile:2,..t},DpiStage{x:123,..t},DpiStage{dock:2350,..t}]{assert!(l.apply(&s,Change::DpiStage(bad)).is_err());}
        assert_eq!(l.io.writes,0);
        assert!(Change::parse("dpi-stage","2349:1759:1:2:6:4:800:800:100:150").is_ok());
        assert!(Change::parse("dpi-stage","2349:1759:1:2:6:4:800:800:100:151").is_err());
        l.io.b1[24]=0;l.io.b1[25]=0;
        let changed=l.read().unwrap();assert!(!changed.stage_write());
        assert!(l.apply(&changed,Change::DpiStage(t)).is_err());assert_eq!(l.io.writes,0);
    }
    #[test]
    fn rate_roundtrip_preserves_options() {
        for hz in [125, 250, 500, 1000, 2000, 4000, 8000] {
            let mut l = Link { io: Sim::default() };
            let s = l.read().unwrap();
            let after = l.apply(&s, Change::Rate(hz)).unwrap();
            assert_eq!(after.rate, hz);
            assert_eq!(after.b1, s.b1);
            assert_eq!(after.b0[20], 0xaa);
            assert_eq!(l.io.writes, 1);
        }
    }
    #[test]
    fn changed_profile_model_and_pages_refused() {
        for i in 0..3 {
            let mut l = Link { io: Sim::default() };
            let s = l.read().unwrap();
            match i {
                0 => l.io.model = 1755,
                1 => l.io.b1[50] ^= 1,
                _ => l.io.b0[8] ^= 1,
            }
            assert!(l.apply(&s, Change::Dpi(1600)).is_err());
            assert_eq!(l.io.writes, 0);
        }
    }
    #[test]
    fn bad_slot_count_and_code_refused() {
        for i in 0..4 {
            let mut l = Link { io: Sim::default() };
            match i {
                0 => l.io.b1[3] = 9,
                1 => l.io.b1[2] = 6,
                2 => l.io.b0[9] = 0,
                _ => l.io.b1[3] = 0,
            }
            assert!(l.read().is_err());
            assert_eq!(l.io.writes, 0);
        }
    }
    #[test]
    fn no_implicit_rounding_clamping_or_arbitrary_reports() {
        for (k, v) in [
            ("dpi", "1"),
            ("dpi", "41999"),
            ("dpi", "42050"),
            ("rate", "6000"),
            ("lod", "3"),
            ("flash", "1"),
            ("rate", "-1"),
        ] {
            assert!(Change::parse(k, v).is_err());
        }
    }
    #[test]
    fn checked_readback_detects_unrelated_changes() {
        let mut l = Link { io: Sim::default() };
        let s = l.read().unwrap();
        let mut after = l.apply(&s, Change::Dpi(3200)).unwrap();
        after.b1[50] ^= 1;
        assert!(!s.verified(&after, Change::Dpi(3200)));
    }
    #[test]
    fn clock_golden_sample() {
        let t = Clock::parse("2028-02-29T23:47:08").unwrap();
        let b = t.packet();
        assert_eq!(
            &b[..15],
            &[40, 0, 0, 0, 0, 0, 0, 215, 7, 236, 2, 29, 23, 47, 8]
        );
        assert!(b[15..].iter().all(|&n| n == 0));
    }
    #[test]
    fn clock_checks_real_calendar() {
        for s in [
            "2026-02-29T01:01:01",
            "2026-00-01T01:00:00",
            "2025-04-31T00:00:00",
            "2025-12-12T24:00:00",
            "2025-12-12T21:60:00",
            "2025-12-12T21:59:60",
            "2025-12-12T21:59:59Z",
            "1900-02-29T12:00:00",
            "中文",
        ] {
            assert!(Clock::parse(s).is_err(), "{s}");
        }
    }
    #[test]
    fn clock_no_write_after_model_change() {
        let mut l = Link { io: Sim::default() };
        let s = l.read().unwrap();
        l.io.model = 1755;
        assert!(l
            .clock(&s, Clock::parse("2026-12-31T09:28:03").unwrap())
            .is_err());
        assert_eq!(l.io.writes, 0);
    }
    #[test]
    fn clock_one_write_no_claimed_readback() {
        let mut l = Link { io: Sim::default() };
        let s = l.read().unwrap();
        l.clock(&s, Clock::parse("2026-12-31T09:28:03").unwrap())
            .unwrap();
        assert_eq!(l.io.writes, 1);
        assert_eq!(l.io.trace.last(), Some(&0x28));
    }
}

#[cfg(test)]
mod role_guards {
    use super::*;
    #[test]
    fn rejects_non_apex_dock_before_routing() {
        for id in [1770, 2349, 0, 65535] {
            let mut l = Link {
                io: Sim {
                    dock: id,
                    ..Sim::default()
                },
            };
            assert!(l.read().is_err());
            assert_eq!(l.io.trace, vec![0xf1]);
            assert_eq!(l.io.writes, 0);
        }
    }
    #[test]
    fn other_apex_dock_can_query_mouse_but_not_write_rtc() {
        let mut l = Link {
            io: Sim {
                dock: 2350,
                ..Sim::default()
            },
        };
        let s = l.read().unwrap();
        assert_eq!(s.dock_id, 2350);
        assert!(!s.clock_write());
        assert!(l
            .clock(&s, Clock::parse("2026-12-31T09:20:00").unwrap())
            .is_err());
        assert!(!l.io.trace.contains(&0x28));
        assert_eq!(l.io.writes, 0);
    }
    #[test]
    fn refuses_if_dock_replaced_after_preview() {
        let mut l = Link { io: Sim::default() };
        let s = l.read().unwrap();
        l.io.dock = 2350;
        assert!(l.apply(&s, Change::Dpi(1600)).is_err());
        assert_eq!(l.io.writes, 0);
    }
}

#[cfg(test)]
mod sensor_tests {
    use super::*;
    #[test] fn new_fields_preserve_other_bytes_and_confirm(){
        let mut link=Link{io:Sim::default()};
        for (change,at,value) in [(Change::Lod(2),52,2),(Change::Angle(1),53,1),(Change::Debounce(8),10,8),(Change::Ripple(1),12,0x1d)]{
            let before=link.read().unwrap();
            let after=link.apply(&before,change).unwrap();
            assert_eq!(after.b0[at],value);
            for i in 0..64{if i!=at&&i!=7{assert_eq!(after.b0[i],before.b0[i]);}}
            assert_eq!(after.b1,before.b1);
        }
    }
    #[test] fn unknown_field_and_out_of_range_refused(){
        for (key,v) in [("lod","3"),("angle","2"),("debounce","1"),("debounce","11"),("ripple","2")] {
            assert!(Change::parse(key,v).is_err());
        }
        let mut sim=Sim::default();sim.b0[52]=9;sim.b0[53]=0xff;sim.b0[10]=20;
        let mut link=Link{io:sim};let before=link.read().unwrap();
        for c in [Change::Lod(1),Change::Angle(1),Change::Debounce(5)]{assert!(link.apply(&before,c).is_err());}
        assert_eq!(link.io.writes,0);
    }
}
