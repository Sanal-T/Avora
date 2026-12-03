"""Authorize the Google account that owns the AVORA feedback form."""

import argparse
from pathlib import Path

from app.sync.google_feedback import SCOPES


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client_json", type=Path, help="Downloaded Google Desktop OAuth client JSON")
    parser.add_argument("output", type=Path, help="New credentials file, stored outside the repository")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new credentials file; the output already exists.")

    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file(
        str(args.client_json), SCOPES, autogenerate_code_verifier=True,
    )
    credentials = flow.run_local_server(host="127.0.0.1", port=0, prompt="consent")
    if not credentials.refresh_token:
        parser.error("Google did not issue a refresh token.")
    with args.output.open("x", encoding="utf-8") as output:
        output.write(credentials.to_json())
    print("Authorization saved. Set GOOGLE_FEEDBACK_CREDENTIALS_FILE to the output path.")


if __name__ == "__main__":
    main()
