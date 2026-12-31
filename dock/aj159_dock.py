#!/usr/bin/env python3
"""Offline AJ159 Apex dock media preparation and normal-operation report codecs.

Physical upload delegates a bounded typed media transaction to aj159ctl, only on explicit apply. See EVIDENCE.md.
"""
import argparse
import json
import os
import stat
import sys
import tempfile
from datetime import datetime
from pathlib import Path

SIZE = (128, 128)
MAX_FILE = 32 << 20
MAX_PIXELS = 12_000_000
MAX_TOTAL_PIXELS = 64_000_000
MAX_FRAMES = 120
# Generic QMK web driver defaults to 20 if model-specific maxFrames is missing.
MAX_TRACE_FRAMES = 20

def clock_report(moment):
    """65-byte HID feature report, local wall time. No transport side effects."""
    if not isinstance(moment, datetime):
        raise ValueError("Expected a datetime in dock local time")
    if moment.tzinfo is not None:
        moment = moment.astimezone()
    if not 2000 <= moment.year <= 2099:
        raise ValueError("Supported year range is 2000..2099")
    buf = bytearray(65)
    buf[1], buf[8] = 0x28, 0xd7
    buf[9:16] = moment.year.to_bytes(2, 'big') + bytes((moment.month, moment.day, moment.hour, moment.minute, moment.second))
    return bytes(buf)

def battery_poll_report():
    return bytes((0,0xf7)) + bytes(63)

def battery_percent(report, *, normalized=False):
    """For exact 0x05 status reports. Set normalized=True only if transport strips report ID."""
    data = bytes(report)
    if not normalized:
        if len(data) < 8 or data[0] != 5:
            return None
        data = data[1:]
    if len(data) < 7 or data[0:2] != bytes(2) or data[2] > 100:
        return None
    if data[2] == 0 and not any(data[3:7]):
        return None
    return data[2]

def capabilities():
    return {"panel":{"width":128,"height":128,"colors":"RGB565","static_slots":5},
        "preview":True, "animation_simulation":True, "live_upload":"experimental-explicit",
        "clock_codec":True, "battery_codec":True, "live_io_in_this_module":False,"native_hardware_delegate":True,
        "dock_rgb_control":False,
        "reason":"Physical upload requires exact supported dock ID and explicit apply. Experimental; visually verify screen afterward."}

def _load_media(path):
    from PIL import Image, ImageOps
    path = Path(path)
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE:
        raise ValueError("Input must be a local regular file no larger than 32 MiB")
    frames, times = [], []
    with Image.open(path, formats=("PNG","GIF","JPEG","WEBP","BMP")) as im:
        source_format = im.format
        w,h = im.size
        if w*h>MAX_PIXELS:
            raise ValueError("Input exceeds 12 megapixels per frame")
        loop = im.info.get("loop")
        for i in range(MAX_FRAMES+1):
            try:
                im.seek(i)
            except EOFError:
                break
            if i==MAX_FRAMES or (i+1)*w*h > MAX_TOTAL_PIXELS or im.size != (w,h):
                raise ValueError("Animation exceeds local frame/pixel safety limits or changes canvas size; trim it before import")
            # seek/convert composites GIF disposal first; do not resize raw GIF rectangles.
            f = ImageOps.exif_transpose(im).convert("RGBA")
            new_size = (max(1,round(f.width*min(128/f.width,128/f.height))),
                        max(1,round(f.height*min(128/f.width,128/f.height))))
            f=f.resize(new_size, Image.Resampling.LANCZOS)
            out=Image.new("RGB",SIZE,(0,0,0))
            out.paste(f, ((128-f.width)//2,(128-f.height)//2), f.getchannel("A"))
            frames.append(out)
            duration=round(float(im.info.get("duration",100)))
            times.append(min(655350,max(10,duration)) if duration else 100)
    if not frames:
        raise ValueError("Image contains no frames")
    if loop is not None and (not isinstance(loop,int) or not 0<=loop<=65535):
        raise ValueError("Invalid loop count")
    return frames, {"format":source_format, "source_width":w,"source_height":h,"frames":len(frames),
        "width":128,"height":128,"durations_ms":times, "loop":loop,"live_upload":False}

def inspect_media(path):
    return _load_media(path)[1]

def prepare_media(path, output_path):
    """Create a new local GIF (not an on-device GIF). Never overwrite the source or an existing file."""
    output_path=Path(output_path)
    if output_path.suffix.lower() != ".gif":
        raise ValueError("Preview destination must end in .gif")
    frames,info=_load_media(path)
    # Hard-link publishes complete output atomically without overwriting existing files.
    tmp_name = None
    try:
        with tempfile.NamedTemporaryFile(mode="w+b",prefix=".aj159-",suffix=".gif",dir=output_path.parent,delete=False) as f:
            tmp_name=f.name
            opts={"loop":info["loop"]} if info["loop"] is not None else {}
            frames[0].save(f,format="GIF",save_all=True,append_images=frames[1:],
                duration=info["durations_ms"],disposal=1,**opts)
        os.link(tmp_name,output_path)
    finally:
        if tmp_name:
            os.unlink(tmp_name)
    return {**info, "preview_format":"GIF","path":str(output_path),"scope":"local-preview"}

def _feature(body):
    if len(body)!=64: raise ValueError("Expected 64-byte feature payload")
    body=bytearray(body)
    body[7]=255 - (sum(body[:7]) & 255)
    return bytes(1)+bytes(body)

def _frame_pixels(frame, rect):
    x0,y0,x1,y1=rect
    data=bytearray()
    p=frame.load()
    for x in range(x0,x1):
        for y in range(y0,y1):
            r,g,b=p[x,y]
            data.extend((((r & 0xf8) << 8) | ((g & 0xfc) << 3) | (b >> 3)).to_bytes(2,"big"))
    return data

def _plan(path, static_slot):
    frames,info=_load_media(path)
    count=len(frames)
    if not 1<=static_slot<=5 or (count>1 and static_slot!=1):
        raise ValueError("Static slots are 1..5; animations use only default layer (slot 1)")
    if count>MAX_TRACE_FRAMES:
        raise ValueError("Too many frames for conservative offline profile (max 20); trim first")
    delay=0 if count==1 else sum(info['durations_ms'])//count
    if delay>255:
        raise ValueError("Average GIF delay exceeds one-byte device field. Edit animation speed first; no silent wrap.")
    bounds=[im.getbbox() for im in frames]
    # Vendor's black-frame bounds are all zero, hence empty frames participate
    # in the union only when mixed with nonempty frames.
    boxes=[b or (0,0,0,0) for b in bounds]
    box=(min(b[0] for b in boxes),min(b[1] for b in boxes),max(b[2] for b in boxes),max(b[3] for b in boxes))
    if box[0]>=box[2] or box[1]>=box[3]:
        raise ValueError("Solid black media has no drawable region")
    size=(box[2]-box[0])*(box[3]-box[1])*2
    slot=static_slot-1
    start=bytearray(64)
    start[0:4]=bytes((0xa5,slot,count,delay))
    start[4:6]=(size&0xffff).to_bytes(2,"little")
    start[8:12]=bytes(box)
    start[16:18]=(size>>16).to_bytes(2,"little")
    # Original AJ159 WebDriver (N2) header is 18 payload bytes; no v5 target byte.
    def chunks():
        for i,frame in enumerate(frames):
            rgb=_frame_pixels(frame,box)
            for j in range(0,len(rgb),56):
                payload=rgb[j:j+56]
                raw=bytearray(64)
                raw[:4]=bytes((0x25,slot if count==1 else i,count,delay))
                raw[4:6]=(j//56).to_bytes(2,"little")
                raw[6]=len(payload)
                raw[8:8+len(payload)]=payload
                yield _feature(raw)
    return _feature(start),chunks,{**info,"rect":box,"bytes_per_frame":size,
        "mean_delay_ms":delay,"display_slot":static_slot,"transport":"simulation-only"}

class _DockFixture:
    """Memory-backed, exclusive test endpoint. Never accesses USB or sleeps."""
    def __init__(self, model, ready, *, fail_at=None, ack=None):
        import hashlib
        self.model, self.ready, self.fail_at = model, ready, fail_at
        self.target=(0x3151,0x5007,0x0300,2,0xffff,2,64)
        self.open_token=object()
        self.attempts=0; self.packets=0; self.elapsed=0
        self.ack=ack; self.digest=hashlib.sha256()
    def endpoint(self):
        return self.target,self.open_token
    def identify(self,request):
        if request!=bytes((0,0xf1))+bytes(63):
            raise ValueError("Unexpected simulated identity request")
        return bytes((0,0xf1))+self.model.to_bytes(2,"little")+bytes(61)
    def wait(self,ms):
        self.elapsed+=ms
    def announce(self,header):
        self.attempts+=1
        if self.attempts==1:
            self.digest.update(header)
        if self.ack is not None:
            return self.ack
        return bytes((0,0xa5,int(self.ready)))+bytes(62)
    def send_picture_chunk(self,chunk):
        if self.packets==self.fail_at:
            raise ConnectionError("simulated disconnect; transmission stopped without retry")
        self.digest.update(chunk)
        self.packets+=1

def _transfer(io, path, slot):
    """Identity-bound write state machine. No production transport ships.

    The object must represent ONE exclusively held endpoint; its stable token
    must change if transport disconnects or is reacquired. No resume after a
    partial write. Scope: static image or animation only, never firmware/erase.
    """
    header,chunks,meta=_plan(path,slot)
    fingerprint,token=io.endpoint()
    if fingerprint!=(0x3151,0x5007,0x0300,2,0xffff,2,64):
        raise ValueError("Dock endpoint is not the exact supported revision and HID collection")
    response=io.identify(bytes((0,0xf1))+bytes(63))
    if len(response)!=65 or response[:2]!=bytes((0,0xf1)):
        raise ValueError("Invalid dock identity response")
    dock_id=int.from_bytes(response[2:4],"little")
    if dock_id not in (1759,2350):
        raise ValueError("Internal dock identity is not a supported AJ159 APEX display")
    if header[1]!=0xa5 or len(header)!=65 or (sum(header[1:9])&255)!=255:
        raise ValueError("Malformed simulated frame header")
    def same():
        if io.endpoint()!=(fingerprint,token):
            raise ConnectionError("Dock endpoint changed; restart not attempted")
    for attempt in range(10):
        same()
        ack=io.announce(header)
        # Fail closed if echo absent even though upstream only tests ready bit.
        if len(ack)!=65 or ack[:2]!=bytes((0,0xa5)) or ack[2] not in (0,1):
            raise ValueError("Invalid or unsupported dock acknowledgement")
        if ack[2]==1:
            break
        io.wait(100)
    else:
        return {**meta,"model_id":dock_id,"status":"not-ready","data_packets":0,"attempts":10}
    io.wait(100)
    total=0
    for report in chunks():
        if len(report)!=65 or report[0:2]!=bytes((0,0x25)) or (sum(report[1:9]) & 255)!=255:
            raise ValueError("Invalid simulated chunk")
        if not (1<=report[7]<=56) or any(report[9+report[7]:]):
            raise ValueError("Chunk size or padding is invalid")
        same(); io.wait(3); io.send_picture_chunk(report)
        total+=1
    return {**meta,"model_id":dock_id,"status":"simulated","data_packets":total,"attempts":attempt+1}

def simulate_transfer(path, slot=1, *, ready=True, model=1759):
    """Run the exact legacy transaction through an in-memory fixture; no real bytes are sent."""
    io=_DockFixture(model,ready)
    summary=_transfer(io,path,slot)
    return {**summary,"report_stream_sha256":io.digest.hexdigest(),"real_bytes_sent":0}

def upload_media(receiver, image, dock_id, slot=1, *, simulate=False):
    """Prepare picture pixels and invoke typed backend. Does not pass raw reports.
    Caller must obtain user confirmation for a real upload; no automatic UI call.
    """
    import re,shutil,subprocess
    if type(dock_id) is not int or dock_id not in (1759,2350):
        raise ValueError("Unsupported physical dock model")
    if not simulate and not (isinstance(receiver,str) and re.fullmatch(r"/dev/hidraw[0-9]+",receiver)):
        raise ValueError("Explicit recognized receiver path required")
    h,chunks,meta=_plan(image,slot)
    count=meta["frames"]
    # Use exact decoded bytes from the validated plan. Only pixel contents cross
    # the process boundary; Rust independently validates fields and builds reports.
    body=b"AJ159P"+bytes((slot-1,count,meta["mean_delay_ms"],*meta["rect"]))+b"".join(c[9:9+c[7]] for c in chunks())
    exe=shutil.which("aj159ctl")
    if not exe:raise RuntimeError("AJ159 Studio backend aj159ctl is not installed")
    args=[exe]+(["--simulate"] if simulate else ["--device",receiver,"--apply"])+["upload-picture",str(dock_id)]
    # No forced subprocess timeout: interrupting a healthy long animation upload
    # can leave a partial picture. Each USB request is kernel-time-bounded.
    result=subprocess.run(args,input=body,capture_output=True,check=False)
    try:d=json.loads(result.stdout)
    except (ValueError,UnicodeError):raise RuntimeError("No valid picture transport reply; do not retry automatically")
    if result.returncode or d.get("ok") is not True or d.get("dock_model_id")!=dock_id or d.get("mode")!=("simulated" if simulate else "hardware"):
        raise RuntimeError(str(d.get("error","Picture upload unconfirmed; check the dock before retrying"))[:400])
    if d.get("operation")!=("simulated" if simulate else "sent_unverified") or d.get("frames")!=count or d.get("data_packets")!=d.get("expected_packets"):
        raise RuntimeError("Picture upload incomplete; check the dock")
    return d

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="cmd",required=True)
    sub.add_parser("capabilities"); clock=sub.add_parser("clock-preview"); clock.add_argument("--at",type=datetime.fromisoformat)
    for name in ("inspect","prepare","simulate","upload"):
        s=sub.add_parser(name); s.add_argument("image")
        if name=="prepare": s.add_argument("output")
        if name=="simulate": s.add_argument("--slot",type=int,default=1);s.add_argument("--not-ready",action="store_true");s.add_argument("--model",type=int,choices=(1759,2350),default=1759)
        if name=="upload":
            s.add_argument("--slot",type=int,default=1);s.add_argument("--model",type=int,required=True)
            s.add_argument("--device");s.add_argument("--apply",action="store_true");s.add_argument("--simulate",action="store_true")
    a=p.parse_args(argv)
    try:
        if a.cmd=="capabilities": result=capabilities()
        elif a.cmd=="clock-preview": result={"report_hex":clock_report(a.at or datetime.now()).hex(),"real_bytes_sent":0}
        elif a.cmd=="inspect": result=inspect_media(a.image)
        elif a.cmd=="simulate": result=simulate_transfer(a.image,a.slot,ready=not a.not_ready,model=a.model)
        elif a.cmd=="upload":
            if a.apply==a.simulate:raise ValueError("Choose explicit --apply (experimental physical write) OR --simulate")
            result=upload_media(a.device,a.image,a.model,a.slot,simulate=a.simulate)
        else: result=prepare_media(a.image,a.output)
        print(json.dumps(result,ensure_ascii=False))
        return 0
    except (ValueError, OSError, ImportError, RuntimeError, OverflowError) as error:
        print(json.dumps({"error":str(error)},ensure_ascii=False),file=sys.stderr); return 1

if __name__ == "__main__":
    sys.exit(main())
