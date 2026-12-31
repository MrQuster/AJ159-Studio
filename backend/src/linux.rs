use crate::protocol::{Block, Result, Transport};
use std::{
    fs::{self, File, OpenOptions},
    io,
    os::{
        fd::AsRawFd,
        raw::{c_int, c_ulong},
        unix::fs::{FileTypeExt, MetadataExt, OpenOptionsExt},
    },
    path::{Path, PathBuf},
    thread,
    time::Duration,
};

const SYS: &str = "/sys/class/hidraw";
extern "C" {
    fn ioctl(fd: c_int, req: c_ulong, ...) -> c_int;
    fn flock(fd: c_int, op: c_int) -> c_int;
}
fn sys_text(p: &Path, k: &str) -> Option<String> {
    fs::read_to_string(p.join(k))
        .ok()
        .map(|s| s.trim().to_owned())
}
pub fn node(name: &str) -> bool {
    name.strip_prefix("hidraw")
        .is_some_and(|s| !s.is_empty() && s.bytes().all(|c| c.is_ascii_digit()))
}

// Parse the top-level application collection, not an arbitrary byte substring in
// another HID field. Require exactly 512 unnumbered feature bits for this interface.
// Unrecognised descriptors are intentionally not accepted.
pub fn vendor64(d: &[u8]) -> bool {
    let (mut ix, mut depth, mut top, mut bits) = (0usize, 0usize, 0usize, 0u32);
    let (mut page, mut usage, mut size, mut count) = (0u32, None, 0u32, 0u32);
    while ix < d.len() {
        let item = d[ix];
        ix += 1;
        if item == 0xfe {
            return false;
        };
        let n = [0, 1, 2, 4][(item & 3) as usize];
        if ix + n > d.len() {
            return false;
        };
        let mut buf = [0; 4];
        buf[..n].copy_from_slice(&d[ix..ix + n]);
        ix += n;
        let value = u32::from_le_bytes(buf);
        match item & 0xfc {
            0x04 => page = value,
            0x08 => usage = Some(value),
            0x74 => size = value,
            0x94 => count = value,
            0x84 | 0xa4 | 0xb4 => return false, // nonzero report IDs and push/pop not verified
            0xa0 => {
                if depth == 0 {
                    if value != 1 || page != 0xffff || usage != Some(2) || top != 0 {
                        return false;
                    };
                    top += 1
                };
                depth += 1;
                usage = None;
            }
            0xc0 => {
                if depth == 0 {
                    return false;
                };
                depth -= 1;
                usage = None;
            }
            0xb0 => {
                if depth == 0 {
                    return false;
                };
                bits = bits.saturating_add(size.saturating_mul(count));
                usage = None;
            }
            _ if (item >> 2) & 3 == 0 => usage = None,
            _ => (),
        }
    }
    depth == 0 && top == 1 && bits == 512
}
#[derive(Clone, PartialEq, Debug)]
pub struct Candidate {
    pub name: String,
    pub devno: u64,
    sys_device: PathBuf,
}
impl Candidate {
    pub fn path(&self) -> String {
        format!("/dev/{}", self.name)
    }
}
fn inspect(root: &Path, name: &str) -> Option<Candidate> {
    if !node(name) {
        return None;
    };
    let dir = root.join(name);
    let hid = fs::canonicalize(dir.join("device")).ok()?;
    let uevent = fs::read_to_string(hid.join("uevent")).ok()?;
    if !uevent.lines().any(|s| s == "HID_ID=0003:00003151:00005007") {
        return None;
    }
    let iface = hid.parent()?;
    let usb = iface.parent()?;
    if sys_text(iface, "bInterfaceNumber")?.as_str() != "02"
        || sys_text(usb, "idVendor")?.as_str() != "3151"
        || sys_text(usb, "idProduct")?.as_str() != "5007"
        || sys_text(usb, "bcdDevice")?.as_str() != "0300"
    {
        return None;
    }
    if !vendor64(&fs::read(hid.join("report_descriptor")).ok()?) {
        return None;
    }
    let dev = sys_text(&dir, "dev")?;
    let (major, minor) = dev.split_once(':')?;
    let a = major.parse::<u32>().ok()? as u64;
    let b = minor.parse::<u32>().ok()? as u64;
    let devno =
        ((a & 0xfff) << 8) | ((a & 0xfffff000) << 32) | (b & 0xff) | ((b & 0xffffff00) << 12);
    Some(Candidate {
        name: name.to_owned(),
        devno,
        sys_device: hid,
    })
}
pub fn discover() -> Result<Vec<Candidate>> {
    let root = Path::new(SYS);
    let files = match fs::read_dir(root) {
        Ok(fs) => fs,
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(vec![]),
        Err(e) => return Err(e.to_string()),
    };
    let mut devices: Vec<_> = files
        .filter_map(|e| e.ok())
        .filter_map(|e| inspect(root, e.file_name().to_str()?))
        .collect();
    devices.sort_by(|a, b| a.name.cmp(&b.name));
    Ok(devices)
}
pub fn select(mut devices: Vec<Candidate>, path: Option<&str>) -> Result<Candidate> {
    if let Some(p) = path {
        devices.retain(|d| d.path() == p)
    }
    match devices.len() {
        0 => Err("no matching 3151:5007 rev 0300 vendor interface 02; no device opened".into()),
        1 => Ok(devices.remove(0)),
        _ => Err("more than one matching receiver; specify --device /dev/hidrawN".into()),
    }
}
pub struct Linux {
    file: File,
    candidate: Candidate,
}
impl Linux {
    pub fn open(c: &Candidate) -> Result<Self> {
        let file=OpenOptions::new().read(true).write(true).custom_flags(0o400000).open(c.path()).map_err(|e|format!("cannot open guarded receiver: {e}; reconnect after installing the uaccess rule"))?; // O_NOFOLLOW
        let meta = file.metadata().map_err(|e| e.to_string())?;
        if !meta.file_type().is_char_device()
            || meta.rdev() != c.devno
            || inspect(Path::new(SYS), &c.name).as_ref() != Some(c)
        {
            return Err("receiver changed during open; no traffic sent".into());
        }
        // Valid fd; nonblocking advisory lock across cooperating setting clients.
        if unsafe { flock(file.as_raw_fd(), 2 | 4) } != 0 {
            return Err("another local client is using this receiver".into());
        }
        Ok(Self { file,candidate:c.clone() })
    }
}
impl Linux {
    fn send_feature(&mut self,b:&Block)->Result<()> {
        let mut data = [0u8; 65];
        data[1..].copy_from_slice(b);
        // Linux x86-64 HIDIOCSFEATURE(65), report ID zero followed by 64 bytes.
        let n = unsafe { ioctl(self.file.as_raw_fd(), 0xc0414806, data.as_mut_ptr()) };
        if n < 0 {
            return Err(format!("SET_FEATURE: {}", io::Error::last_os_error()));
        }
        if n != 65 {
            return Err(format!(
                "incomplete SET_FEATURE: {n}/65 bytes; not retrying"
            ));
        }
        Ok(())
    }
}
impl Transport for Linux {
    fn set(&mut self,b:&Block)->Result<()> {
        if !matches!(
            b[0],
            0x28 | 0xf1 | 0xf6 | 0xf7 | 0xfc | 0x8f | 0xd3 | 0xd4 | 0x53 | 0x54
        ) {
            return Err("not an allowed settings command".into());
        }
        self.send_feature(b)
    }
    fn get(&mut self) -> Result<Block> {
        let mut data = [0u8; 65];
        // Linux x86-64 HIDIOCGFEATURE(65); never accept truncated data as an option page.
        let n = unsafe { ioctl(self.file.as_raw_fd(), 0xc0414807, data.as_mut_ptr()) };
        if n < 0 {
            return Err(format!("GET_FEATURE: {}", io::Error::last_os_error()));
        }
        if n != 65 || data[0] != 0 {
            return Err(format!(
                "unexpected receiver reply length or report ID ({n} bytes)"
            ));
        }
        let mut b = [0; 64];
        b.copy_from_slice(&data[1..]);
        Ok(b)
    }
    fn wait(&mut self, ms: u64) {
        thread::sleep(Duration::from_millis(ms))
    }
}
#[cfg(test)]
mod test {
    use super::*;
    const VALID: &[u8] = &[6, 255, 255, 9, 2, 0xa1, 1, 0x75, 8, 0x95, 64, 0xb1, 2, 0xc0];
    #[test]
    fn exact_collection_supported() {
        assert!(vendor64(VALID));
    }
    #[test]
    fn malformed_unrelated_mixed_and_numbered_rejected() {
        for i in 0..VALID.len() {
            assert!(!vendor64(&VALID[..i]));
        }
        for (i, v) in [(1, 254), (4, 3), (6, 2), (8, 16), (10, 63), (11, 0x81)] {
            let mut b = VALID.to_vec();
            b[i] = v;
            assert!(!vendor64(&b));
        }
        let mut b = VALID.to_vec();
        b.splice(7..7, [0x85, 1]);
        assert!(!vendor64(&b));
        let joined = [VALID, VALID].concat();
        assert!(!vendor64(&joined));
    }
    #[test]
    fn exact_hidraw_paths_only() {
        for good in ["hidraw0", "hidraw126"] {
            assert!(node(good));
        }
        for bad in [
            "hidraw",
            "hidraw-1",
            "/dev/hidraw0",
            "hidraw0/../mem",
            "event2",
            "hidraw٠",
        ] {
            assert!(!node(bad));
        }
    }
    #[test]
    fn ambiguous_requires_selection() {
        let c = |n: &str| Candidate {
            name: n.to_owned(),
            devno: 1,
            sys_device: "/sys/test".into(),
        };
        assert!(select(vec![], None).is_err());
        assert!(select(vec![c("hidraw0"), c("hidraw1")], None).is_err());
        assert!(select(vec![c("hidraw0")], Some("/dev/hidraw1")).is_err());
        assert_eq!(
            select(vec![c("hidraw0"), c("hidraw1")], Some("/dev/hidraw1"))
                .unwrap()
                .name,
            "hidraw1"
        );
    }
}
#[cfg(test)]
mod sysfs_fixtures {
    use super::*;
    use std::os::unix::fs::symlink;
    #[test]
    fn matches_only_owner_usb_identity_even_in_composite_and_hotplug_cases() {
        let tmp = std::env::temp_dir().join(format!("aj159-sysfs-fixture-{}", std::process::id()));
        fs::create_dir(&tmp).unwrap();
        struct Cleanup(PathBuf);
        impl Drop for Cleanup {
            fn drop(&mut self) {
                let _ = fs::remove_dir_all(&self.0);
            }
        }
        let _cleanup = Cleanup(tmp.clone());
        let root = tmp.join("class/hidraw");
        let dir = root.join("hidraw21");
        let usb = tmp.join("usb/1-2");
        let iface = usb.join("1-2:1.2");
        let hid = iface.join("0003:3151:5007.1234");
        fs::create_dir_all(&dir).unwrap();
        fs::create_dir_all(&hid).unwrap();
        symlink(&hid, dir.join("device")).unwrap();
        fs::write(dir.join("dev"), "240:21\n").unwrap();
        fs::write(hid.join("uevent"), "HID_ID=0003:00003151:00005007\n").unwrap();
        fs::write(
            hid.join("report_descriptor"),
            [6, 255, 255, 9, 2, 0xa1, 1, 0x75, 8, 0x95, 64, 0xb1, 2, 0xc0],
        )
        .unwrap();
        let attrs = [
            (usb.join("idVendor"), "3151", "3150"),
            (usb.join("idProduct"), "5007", "5008"),
            (usb.join("bcdDevice"), "0300", "0301"),
            (iface.join("bInterfaceNumber"), "02", "01"),
        ];
        for (path, good, _) in &attrs {
            fs::write(path, good).unwrap()
        }
        assert_eq!(inspect(&root, "hidraw21").unwrap().devno, (240 << 8) | 21);
        for (path, good, bad) in &attrs {
            fs::write(path, bad).unwrap();
            assert!(inspect(&root, "hidraw21").is_none());
            fs::write(path, good).unwrap();
        }
        fs::write(hid.join("uevent"), "HID_ID=0005:00003151:00005007\n").unwrap();
        assert!(inspect(&root, "hidraw21").is_none());
    }
}

impl crate::media::DockTransport for Linux{
    fn still_connected(&self)->Result<()>{
        if inspect(Path::new(SYS),&self.candidate.name).as_ref()!=Some(&self.candidate) {
            return Err("receiver removed or changed".into())
        }
        Ok(())
    }
    fn picture_set(&mut self,p:&Block)->Result<()>{
        if !matches!(p[0],0xa5|0x25) {return Err("non-picture command forbidden".into())}
        self.still_connected()?;self.send_feature(p)
    }
}
