#!/usr/bin/env python3
"""Post a round-up draft from docs/drafts/ to smtop100.blog on Micro.blog as a DRAFT.

    python3 scripts/post_roundup_draft.py docs/drafts/s29-roundup-2026-12-21.md
    python3 scripts/post_roundup_draft.py <file> --dry-run   # print what would be sent

What it sends:
  - name: the first "# " heading
  - content: everything after that heading, minus <!-- ... --> comments (the notes
    for David) and minus the "> **Draft:** ..." blockquote at the top of the file
  - category: "Back Pages" (like earlier round-ups), post-status: draft
  - mp-destination: https://smtop100.micro.blog/

It never publishes and never touches a published post. If a post with the same title
already exists as a draft, that draft is updated in place instead of creating a second
one; if one exists and is published, the script stops without changing anything.

Auth: MICROBLOG_TOKEN if set (Bearer token from Micro.blog > Account > App tokens).
In Claude Code cloud sessions where micro.blog is a connected service, the proxy adds
credentials, so the token can be left unset.
"""
import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

MICROPUB_ENDPOINT = "https://micro.blog/micropub"
MICROPUB_DESTINATION = "https://smtop100.micro.blog/"
BLOG_HOSTS = {"smtop100.blog", "smtop100.micro.blog"}
DEFAULT_CATEGORY = "Back Pages"


def parse_draft(path: Path) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    lines = text.splitlines()
    title_at = next((i for i, line in enumerate(lines) if line.startswith("# ")), None)
    if title_at is None:
        raise SystemExit(f"{path}: no '# ' title line")
    title = lines[title_at][2:].strip()
    # Anything before the title (the Draft blockquote) is dropped.
    body = "\n".join(lines[title_at + 1 :]).strip() + "\n"
    if re.search(r"^>\s*\*\*Draft", body, flags=re.M):
        raise SystemExit(f"{path}: a 'Draft' blockquote is still in the body")
    if "NOTES FOR DAVID" in body:
        raise SystemExit(f"{path}: notes for David are still in the body")
    return title, body


def headers(json_body: bool = False) -> dict[str, str]:
    h = {"Accept": "application/json", "User-Agent": "smtop100-roundup-draft/1.0"}
    token = os.environ.get("MICROBLOG_TOKEN", "").strip()
    if token:
        h["Authorization"] = f"Bearer {token}"
    if json_body:
        h["Content-Type"] = "application/json; charset=utf-8"
    return h


def call(url: str, data: dict | None = None, form: bytes | None = None) -> tuple[int, dict, str]:
    req = urllib.request.Request(
        url,
        data=form if data is None else json.dumps(data).encode("utf-8"),
        method="GET" if data is None and form is None else "POST",
        headers=headers(json_body=data is not None),
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            body = res.read().decode("utf-8", errors="replace")
            return res.status, dict(res.headers), body
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace").strip()
        raise SystemExit(f"Micro.blog refused the request ({exc.code}): {body or exc.reason}")


def find_existing(title: str) -> dict | None:
    params = urllib.parse.urlencode(
        {"q": "source", "mp-destination": MICROPUB_DESTINATION, "limit": 100}
    )
    _, _, body = call(f"{MICROPUB_ENDPOINT}?{params}")
    for item in json.loads(body).get("items", []):
        props = item.get("properties", {})
        if (props.get("name") or [""])[0].strip() == title:
            return {
                "url": (props.get("url") or [""])[0],
                "status": (props.get("post-status") or ["published"])[0],
            }
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("file", type=Path)
    ap.add_argument("--category", default=DEFAULT_CATEGORY)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    title, content = parse_draft(args.file)
    if args.dry_run:
        print(f"DRY RUN: draft {title!r} ({len(content)} chars, category {args.category!r})")
        print(content[:400])
        return 0

    existing = find_existing(title)
    if existing and existing["status"] != "draft":
        print(f"A published post with this title already exists, not touching it: {existing['url']}")
        return 1

    if existing:
        call(
            f"{MICROPUB_ENDPOINT}?" + urllib.parse.urlencode({"mp-destination": MICROPUB_DESTINATION}),
            {
                "action": "update",
                "url": existing["url"],
                "mp-destination": MICROPUB_DESTINATION,
                "replace": {"name": [title], "content": [content], "category": [args.category]},
            },
        )
        print(f"Updated Micro.blog draft: {existing['url']}")
        return 0

    # Form-encoded, with the destination in the query string too: a JSON create with
    # mp-destination inside "properties" went to the account's default blog instead.
    form = urllib.parse.urlencode(
        {
            "h": "entry",
            "name": title,
            "content": content,
            "category[]": args.category,
            "post-status": "draft",
            "mp-destination": MICROPUB_DESTINATION,
        }
    ).encode("utf-8")
    status, res_headers, _ = call(
        f"{MICROPUB_ENDPOINT}?" + urllib.parse.urlencode({"mp-destination": MICROPUB_DESTINATION}),
        form=form,
    )
    location = res_headers.get("Location", "")
    host = urllib.parse.urlparse(location).hostname
    if host not in BLOG_HOSTS:
        print(f"Draft created (HTTP {status}) but NOT on smtop100.blog: {location or '(no location returned)'}")
        return 1
    print(f"Created Micro.blog draft (HTTP {status}): {location}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
