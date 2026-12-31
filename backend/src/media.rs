// Exact legacy AJ159 APEX N2 picture protocol, not a firmware updater.
// The wire packets are generated here from validated RGB565 data.
// The CLI never accepts a raw HID report or arbitrary opcode.
use crate::protocol::{Block, Result, Transport, packet};
use std::io::Read;
const LIMIT: usize = 13 + 20 * 128 * 128 * 2;
pub struct Picture {
    slot:u8, count:u8, delay:u8, rect:[u8;4], data:Vec<u8>,
}
fn checksum(b:&mut Block) {
    b[7]=255u8.wrapping_sub(b[..7].iter().fold(0u8, |a,b|a.wrapping_add(*b)));
}
impl Picture {
    pub fn parse(data: Vec<u8>) -> Result<Self> {
        if data.len()<13 || data.len()>LIMIT || &data[..6]!=b"AJ159P" {return Err("invalid picture envelope".into())}
        let slot=data[6];let count=data[7];let delay=data[8];let rect=[data[9],data[10],data[11],data[12]];
        let [l,t,r,b]=rect;
        if slot>=5 || !(1..=20).contains(&count) || (count==1 && delay!=0) ||
            (count>1 && (slot!=0 || delay<10)) || l>=r || t>=b || r>128 || b>128 {
            return Err("invalid screen rectangle, frame count, delay or slot".into())
        }
        let size=2usize*(r-l) as usize*(b-t) as usize*count as usize;
        if data.len()!=13+size {return Err("picture length mismatch".into())}
        Ok(Self{slot,count,delay,rect,data:data[13..].to_vec()})
    }
    pub fn stdin()->Result<Self>{
        let mut data=vec![];
        std::io::stdin().lock().take((LIMIT+1) as u64).read_to_end(&mut data).map_err(|e|e.to_string())?;
        Self::parse(data)
    }
    fn size(&self)->usize{self.data.len()/self.count as usize}
    fn header(&self)->Block{
        let mut b=packet(&[0xa5,self.slot,self.count,self.delay]);
        let n=(self.size() as u32).to_le_bytes();
        b[4..6].copy_from_slice(&n[..2]);b[8..12].copy_from_slice(&self.rect);b[16..18].copy_from_slice(&n[2..]);checksum(&mut b);b
    }
    fn chunks(&self)->impl Iterator<Item=Block>+'_{
        self.data.chunks(self.size()).enumerate().flat_map(move |(fi,frame)|{
            frame.chunks(56).enumerate().map(move |(ci,p)|{
                let index=if self.count==1{self.slot}else{fi as u8};
                let mut b=packet(&[0x25,index,self.count,self.delay]);
                b[4..6].copy_from_slice(&(ci as u16).to_le_bytes());b[6]=p.len() as u8;
                b[8..8+p.len()].copy_from_slice(p);checksum(&mut b);b
            })
        })
    }
    pub fn frames(&self)->u8{self.count}
    pub fn packets(&self)->usize{self.size().div_ceil(56)*self.count as usize}
}
pub trait DockTransport:Transport {
    // Only reachable after Picture::parse and a new identity read.
    fn picture_set(&mut self,p:&Block)->Result<()>;
    fn still_connected(&self)->Result<()>;
}
pub fn identity<T:Transport>(io:&mut T)->Result<u16>{
    io.set(&packet(&[0xf1]))?;io.wait(10);
    let id=io.get()?;
    if id[0]!=0xf1{return Err("unexpected reply to dock identity".into())}
    let n=u16::from_le_bytes([id[1],id[2]]);
    if ![1759,2350].contains(&n){return Err(format!("unsupported dock model {n}"))}
    Ok(n)
}
pub fn send<T:DockTransport>(io:&mut T,p:&Picture,expected:u16)->Result<usize>{
    io.still_connected()?;
    if identity(io)?!=expected{return Err("dock identity changed; no picture sent".into())}
    let mut ready=false;
    for _ in 0..10{
        io.still_connected()?;
        io.picture_set(&p.header())?;
        io.wait(100);
        let ack=io.get()?;
        if ack[0]!=0xa5 || ack[1]>1 {
            return Err("unexpected dock picture acknowledgement; stopped before image bytes".into())
        }
        if ack[1]==1{ready=true;break}
        io.wait(100);
    }
    if !ready{return Err("dock did not acknowledge READY; no picture bytes sent".into())}
    io.wait(100);
    let mut sent=0;
    for b in p.chunks(){
        io.still_connected().map_err(|e|format!("picture interrupted after {sent} packets: {e}; no retry"))?;
        io.wait(3);
        io.picture_set(&b).map_err(|e|format!("picture interrupted after {sent} packets: {e}; no retry"))?;
        sent+=1;
    }
    // Vendor legacy UI waits 500 ms but does not read-back installed picture.
    io.wait(500);
    io.still_connected().map_err(|e|format!("transfer completed but dock disconnected: {e}"))?;
    Ok(sent)
}
pub struct Fixture {pub dock:u16,pub calls:Vec<Block>,pub ack:u8,pub echo:u8,pub fail_at:Option<usize>,pub chunks:usize,out:Block}
impl Default for Fixture{fn default()->Self{Self{dock:1759,calls:vec![],ack:1,echo:0xa5,fail_at:None,chunks:0,out:[0;64]}}}
impl Transport for Fixture{
    fn set(&mut self,p:&Block)->Result<()>{if p!=&packet(&[0xf1]){return Err("fixture illegal setting".into())}self.calls.push(*p);self.out=packet(&[0xf1]);self.out[1..3].copy_from_slice(&self.dock.to_le_bytes());Ok(())}
    fn get(&mut self)->Result<Block>{Ok(self.out)}
    fn wait(&mut self,_:u64){}
}
impl DockTransport for Fixture{
    fn still_connected(&self)->Result<()>{Ok(())}
    fn picture_set(&mut self,p:&Block)->Result<()>{if p[0]==0xa5{self.out=packet(&[self.echo,self.ack])}else if p[0]==0x25{if self.fail_at==Some(self.chunks){return Err("disconnected".into())}self.chunks+=1;}else{return Err("not picture".into())}self.calls.push(*p);Ok(())}
}
#[cfg(test)]
mod tests{
    use super::*;
    fn picture(count:u8,slot:u8)->Picture{let mut b=b"AJ159P".to_vec();b.extend([slot,count,if count==1{0}else{50},1,2,5,10]);b.extend(vec![0xab;64*count as usize]);Picture::parse(b).unwrap()}
    #[test] fn exact_header_chunks(){
        let p=picture(2,0);let h=p.header();
        assert_eq!(&h[..18],&[0xa5,0,2,50,64,0,0,230,1,2,5,10,0,0,0,0,0,0]); // checksum asserted below
        let c:Vec<_>=p.chunks().collect();assert_eq!(c.len(),4);assert_eq!((c[0][1],c[1][4],c[1][6],c[2][1]),(0,1,8,1));
        assert_eq!(&c[1][8..16],&[0xab;8]);assert!(c[1][16..].iter().all(|v|*v==0));
    }
    #[test]fn identity_and_failure(){
        let p=picture(2,0);let mut f=Fixture::default();
        assert_eq!(send(&mut f,&p,1759).unwrap(),4);
        for (model,expected) in [(1770,1759),(1759,2350)]{
            let mut f=Fixture{dock:model,..Default::default()};assert!(send(&mut f,&p,expected).is_err());assert_eq!(f.calls.len(),1)
        }
        let mut f=Fixture{ack:0,..Default::default()};assert!(send(&mut f,&p,1759).is_err());assert_eq!(f.calls.len(),11);assert_eq!(f.chunks,0);
        let mut f=Fixture{echo:0xff,..Default::default()};assert!(send(&mut f,&p,1759).is_err());assert_eq!(f.chunks,0);
        let mut f=Fixture{fail_at:Some(1),..Default::default()};assert!(send(&mut f,&p,1759).is_err());assert_eq!(f.chunks,1);
    }
    #[test]fn bounds(){for b in [vec![],b"AJ159P".to_vec(),vec![0;LIMIT+1]]{assert!(Picture::parse(b).is_err());}}
}
