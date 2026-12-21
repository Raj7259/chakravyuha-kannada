import argparse, json, os
from pathlib import Path
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

def get_service():
    token_info = json.loads(os.environ["YT_TOKEN_JSON"])
    creds = Credentials.from_authorized_user_info(token_info, SCOPES)
    return build("youtube", "v3", credentials=creds)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True)
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--privacy", default="private")
    args = ap.parse_args()

    snap = json.loads(Path(args.snapshot).read_text(encoding="utf-8"))
    title = f"{snap['title_kn']} | Ep {snap['episode_number']} #Shorts"[:100]
    desc = f"{snap['description_kn']}\n\n#KannadaShorts #ChakravyuhaKannada #Chakravyuha"

    youtube = get_service()
    body = {
        "snippet": {
            "title": title,
            "description": desc,
            "categoryId": "24",
            "defaultLanguage": "kn",
        },
        "status": {"privacyStatus": args.privacy, "selfDeclaredMadeForKids": False},
    }
    media = MediaFileUpload(args.file, mimetype="video/mp4", resumable=True)
    req = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    print(resp["id"])

if __name__ == "__main__":
    main()
