import argparse, json, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video-id", required=True, help="Internal primary key video_id from story_state.json")
    ap.add_argument("--state", default="config/story_state.json")
    ap.add_argument("--out", default="build/repair_output.mp4")
    ap.add_argument("--privacy", default="private")
    args = ap.parse_args()

    state_path = Path(args.state)
    state = json.loads(state_path.read_text(encoding="utf-8"))
    idx = state.get("video_id_index", {})
    if args.video_id not in idx:
        sys.exit(f"ERROR: internal video_id '{args.video_id}' not found")

    ep_id = idx[args.video_id]
    snap_path = Path("episodes") / f"{ep_id}.json"
    if not snap_path.exists():
        sys.exit(f"ERROR: snapshot missing for {ep_id}")

    # Rebuild strictly from saved snapshot (NO AI story regeneration)
    subprocess.run([
        sys.executable, "scripts/render_video.py",
        "--snapshot", str(snap_path), "--out", args.out
    ], check=True)

    new_yt_id = subprocess.check_output([
        sys.executable, "scripts/youtube_upload.py",
        "--file", args.out, "--snapshot", str(snap_path), "--privacy", args.privacy
    ]).decode().strip().splitlines()[-1]

    snap = json.loads(snap_path.read_text(encoding="utf-8"))
    if snap.get("youtube_video_id"):
        snap.setdefault("replaced_youtube_ids", []).append({
            "old_youtube_video_id": snap["youtube_video_id"],
            "new_youtube_video_id": new_yt_id,
            "repaired_at": datetime.now(timezone.utc).isoformat(),
        })
    snap["youtube_video_id"] = new_yt_id
    snap["status"] = "repaired"
    snap_path.write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"REPAIRED {ep_id} ({args.video_id}) -> new YouTube ID: {new_yt_id}")

if __name__ == "__main__":
    main()
