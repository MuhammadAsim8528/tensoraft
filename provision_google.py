"""Import an existing Google web OAuth client into Windows Credential Manager."""
import argparse
import json
from pathlib import Path
from modelbuilder.integrations import config_file, write_secret

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    cfg = json.loads(args.file.read_text(encoding="utf-8"))["web"]
    client, secret = cfg["client_id"], cfg["client_secret"]
    if not client.endswith(".apps.googleusercontent.com") or not secret:
        raise ValueError("Invalid Google web application client")
    p = config_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    write_secret("google-client-secret", secret)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"client_id": client}), encoding="utf-8")
    tmp.replace(p)
    print("Google client stored in Windows Credential Manager; redirect registration and consent still required.")

if __name__ == "__main__":
    main()
