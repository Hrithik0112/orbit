"""Seed the isolated Compose demo and keep its owner key in a private local file."""

import argparse
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.request import Request, urlopen

CREDENTIALS = Path(".orbit-demo/access.json")
BASE = "http://127.0.0.1:8100/api/v1"


def request(path, *, key="", body=None):
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    data = json.dumps(body).encode() if body is not None else None
    with urlopen(Request(BASE + path, data=data, headers=headers), timeout=10) as response:
        return json.load(response)


def seed() -> None:
    if CREDENTIALS.is_file():
        access = json.loads(CREDENTIALS.read_text())
        try:
            request("/workspaces/current", key=access["access_key"])
        except HTTPError as exc:
            if exc.code != 401:
                raise
        else:
            return
    workspace = request(
        "/workspaces",
        body={
            "name": "Archflow demo",
            "owner_name": "Demo operator",
            "demo": True,
        },
    )
    CREDENTIALS.parent.mkdir(mode=0o700, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=CREDENTIALS.parent, delete=False) as temp:
        json.dump(
            {"workspace_id": workspace["workspace"]["id"], "access_key": workspace["access_key"]},
            temp,
        )
    os.replace(temp.name, CREDENTIALS)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--forget", action="store_true")
    args = parser.parse_args()
    if args.forget:
        CREDENTIALS.unlink(missing_ok=True)
    else:
        seed()
        print("Open http://127.0.0.1:3100 and use the access key in .orbit-demo/access.json.")
        print("Mailpit: http://127.0.0.1:8125")


if __name__ == "__main__":
    main()
