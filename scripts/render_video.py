import argparse, asyncio, hashlib, json, subprocess, sys
from pathlib import Path
import edge_tts

W, H, FPS = 1080, 1920, 30
MAX_DURATION_SEC = 180.0

def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()

def probe_duration(p: Path) -> float:
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(p)
    ]).decode().strip()
    return float(out)

async def tts_line(text: str, vcfg: dict, out_mp3: Path):
    comm = edge_tts.Communicate(text, vcfg["voice_id"], rate=vcfg["rate"], pitch=vcfg["pitch"])
    await comm.save(str(out_mp3))
    if not out_mp3.exists() or out_mp3.stat().st_size < 1024:
        raise RuntimeError(f"TTS empty/corrupt: {out_mp3}")

def resolve_existing_image(raw_path: str) -> Path:
    img = Path(raw_path)
    if img.exists():
        return img
    fallback = Path(raw_path.replace("childhood/", ""))
    if fallback.exists():
        return fallback
    raise FileNotFoundError(f"Missing character image: {img}")

def make_clip(img: Path, audio: Path, out_mp4: Path, motion: str, af_chain: str):
    dur = max(1.6, probe_duration(audio) + 0.35)
    frames = int(dur * FPS)
    if motion == "zoom_out":
        zp = f"zoompan=z='if(lte(zoom,1.0),1.15,max(1.001,zoom-0.0011))':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS}"
    elif motion == "pan_left":
        zp = f"zoompan=z='1.12':x='if(eq(on,1),iw*0.07,max(0,x-0.55))':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS}"
    else:
        zp = f"zoompan=z='min(zoom+0.0011,1.15)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS}"

    vf = f"scale={W*2}:{H*2}:force_original_aspect_ratio=increase,crop={W*2}:{H*2},{zp},format=yuv420p"
    subprocess.run([
        "ffmpeg", "-y", "-loop", "1", "-i", str(img), "-i", str(audio),
        "-vf", vf, "-af", af_chain, "-t", f"{dur:.2f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        str(out_mp4)
    ], check=True)

async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    snap_path = Path(args.snapshot)
    snap = json.loads(snap_path.read_text(encoding="utf-8"))
    vlock = json.loads(Path("config/voice_lock.json").read_text(encoding="utf-8"))
    base_filter = vlock["defaults"]["base_filter"]

    tmp_dir = Path("build/tmp") / snap["internal_video_id"]
    tmp_dir.mkdir(parents=True, exist_ok=True)

    clips = []
    audio_hashes = {}
    running_dur = 0.0
    for i, shot in enumerate(snap["shots"], start=1):
        vcfg = vlock["voices"].get(shot["speaker"], vlock["voices"]["rajashekhara"])
        af_chain = f"{vcfg['eq_filter']},{base_filter}"
        mp3 = tmp_dir / f"s_{i:02d}.mp3"
        mp4 = tmp_dir / f"s_{i:02d}.mp4"
        img = resolve_existing_image(shot["image"])

        await tts_line(shot["line"], vcfg, mp3)
        line_dur = max(1.6, probe_duration(mp3) + 0.35)
        if running_dur + line_dur > MAX_DURATION_SEC and i > 4:
            break
        running_dur += line_dur
        audio_hashes[f"s_{i:02d}"] = sha256_file(mp3)
        make_clip(img, mp3, mp4, shot.get("motion", "zoom_in"), af_chain)
        clips.append(mp4)

    concat_txt = tmp_dir / "concat.txt"
    concat_txt.write_text("\n".join(f"file '{c.resolve()}'" for c in clips), encoding="utf-8")

    raw_mp4 = tmp_dir / "raw.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
        "-c:v", "libx264", "-crf", "20", "-c:a", "aac", "-b:a", "192k", str(raw_mp4)
    ], check=True)

    total_dur = probe_duration(raw_mp4)
    silence_start = max(0.0, total_dur - 12.0)
    silence_end = max(silence_start, total_dur - 4.0)
    boom_delay_ms = int(max(0.0, total_dur - 4.0) * 1000)

    out_mp4 = Path(args.out)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    boom = Path("assets/audio/boom_hit.wav")

    if boom.exists():
        fc = (
            f"[0:a]volume=enable='between(t,{silence_start:.2f},{silence_end:.2f})':volume=0[a0];"
            f"[1:a]adelay={boom_delay_ms}|{boom_delay_ms},volume=0.85[a1];"
            f"[a0][a1]amix=inputs=2:duration=first:dropout_transition=0[aout]"
        )
        subprocess.run([
            "ffmpeg", "-y", "-i", str(raw_mp4), "-i", str(boom),
            "-filter_complex", fc, "-map", "0:v", "-map", "[aout]",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", str(out_mp4)
        ], check=True)
    else:
        subprocess.run([
            "ffmpeg", "-y", "-i", str(raw_mp4),
            "-af", f"volume=enable='between(t,{silence_start:.2f},{silence_end:.2f})':volume=0",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", str(out_mp4)
        ], check=True)

    final_dur = probe_duration(out_mp4)
    if final_dur < 10.0 or final_dur > MAX_DURATION_SEC + 1.0:
        sys.exit(f"QC FAIL: duration={final_dur:.2f}s")

    snap["render_meta"] = {
        "duration_sec": round(final_dur, 2),
        "silence_window_sec": [round(silence_start, 2), round(silence_end, 2)],
        "audio_hashes": audio_hashes,
        "video_sha256": sha256_file(out_mp4),
    }
    snap_path.write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"RENDERED={out_mp4} ({final_dur:.2f}s)")

if __name__ == "__main__":
    asyncio.run(main())
