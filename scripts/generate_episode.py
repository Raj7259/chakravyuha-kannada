import argparse, json, os, uuid
from datetime import datetime, timezone
from pathlib import Path
from google import genai
from google.genai import types

ERA_RANK = {"childhood": 1, "youth": 2, "adult": 3}

SYSTEM_PROMPT = """You are the lead writer for 'ಚಕ್ರವ್ಯೂಹ', a Kannada subtitle-free 9:16 short-drama series on Chakravyuha Kannada.
Target runtime: ~150 seconds (2.5 min), hard ceiling: 180 seconds (3.0 min).
Write ALL dialogue, titles, descriptions, and cliffhangers strictly in Kannada (kn-IN).
Never invent subtitles. Split long lines across reaction/reverse-shot cuts so no single shot drags.
Respect locked_canon:
- Start from Rajashekhara's birth and slow-burn childhood (citizens love him, Mahadeva restricted for safety).
- No early foreshadowing of Bhuloka (4th realm).
- Support cameos (rajeshwari, mahadeva): skip by default; single cameo for fatigue/doubt; both only on major turns.
- Avoid repeating recent_twists.
- Era lock: live_state.character_era is the current age stage (childhood -> youth -> adult). Do NOT regress state_deltas.character_era to an earlier stage. Only use shot.era = "flashback" for brief memory cuts.
Return ONLY valid JSON matching:
{
  "title_kn": "...",
  "description_kn": "...",
  "arc_update": "...",
  "new_cliffhanger_kn": "...",
  "new_twists": ["..."],
  "state_deltas": {
    "character_era": "childhood",
    "mahadeva_crowned": false,
    "rajaloka_conquered": false,
    "nagaloka_conquered": false,
    "yakshaloka_guardians_defeated": false,
    "yakshasundari_married": false,
    "fourth_realm_unlocked": false,
    "chakra_stage": "unknown_at_birth",
    "added_powers": [],
    "added_allies": [],
    "episodes_since_support_cameo": 0
  },
  "shots": [
    {"speaker": "rajeshwari", "era": "childhood", "line": "...", "motion": "zoom_in", "visual_note": "..."}
  ]
}
"""

def resolve_character_image(char_cfg: dict, era: str) -> str:
    era_map = char_cfg.get("era_images", {})
    if era in era_map and era_map[era]:
        return era_map[era]
    return char_cfg["image"]

def enforce_monotonic_era(current_era: str, candidate_era: str) -> str:
    cur = current_era if current_era in ERA_RANK else "childhood"
    cand = candidate_era if candidate_era in ERA_RANK else cur
    return cand if ERA_RANK[cand] >= ERA_RANK[cur] else cur

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", default="config/story_state.json")
    ap.add_argument("--out-dir", default="episodes")
    args = ap.parse_args()

    state_path = Path(args.state)
    state = json.loads(state_path.read_text(encoding="utf-8"))
    next_ep = state["live_state"]["last_episode"] + 1
    ep_id = f"ep_{next_ep:04d}"
    internal_video_id = f"vid_{next_ep:04d}_{uuid.uuid4().hex[:8]}"

    current_era = state["live_state"].get("character_era", "childhood")

    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    payload = {
        "episode_number": next_ep,
        "locked_canon": state["locked_canon"],
        "characters": state["characters"],
        "live_state": state["live_state"],
        "locked_character_era": current_era,
    }
    resp = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=json.dumps(payload, ensure_ascii=False),
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            response_mime_type="application/json",
            temperature=0.75,
        ),
    )
    data = json.loads(resp.text)

    deltas = data.get("state_deltas", {})
    resolved_era = enforce_monotonic_era(current_era, deltas.get("character_era", current_era))
    deltas["character_era"] = resolved_era

    chars = state["characters"]
    shots = []
    for s in data["shots"]:
        spk = s["speaker"] if s["speaker"] in chars else "rajashekhara"
        shot_era = s.get("era")
        if shot_era == "flashback":
            img_era = "childhood"
        elif shot_era in ERA_RANK:
            img_era = enforce_monotonic_era(current_era, shot_era)
        else:
            img_era = resolved_era

        shots.append({
            "speaker": spk,
            "era": shot_era or img_era,
            "line": s["line"],
            "image": resolve_character_image(chars[spk], img_era),
            "motion": s.get("motion", "zoom_in"),
            "visual_note": s.get("visual_note", ""),
        })

    snapshot = {
        "episode_id": ep_id,
        "episode_number": next_ep,
        "internal_video_id": internal_video_id,
        "youtube_video_id": None,
        "replaced_youtube_ids": [],
        "status": "draft",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "title_kn": data["title_kn"],
        "description_kn": data["description_kn"],
        "open_cliffhanger_kn": data["new_cliffhanger_kn"],
        "new_twists": data.get("new_twists", []),
        "arc_update": data.get("arc_update", state["live_state"]["current_arc"]),
        "character_era": resolved_era,
        "state_deltas": deltas,
        "shots": shots,
    }

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    snap_path = out_dir / f"{ep_id}.json"
    snap_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")

    state["video_id_index"][internal_video_id] = ep_id
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"SNAP_PATH={snap_path}")
    print(f"INTERNAL_VIDEO_ID={internal_video_id}")

if __name__ == "__main__":
    main()
