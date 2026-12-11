#!/usr/bin/env python
"""Put the screened wildfire-recovery papers into the evidence service, ready for its `process` job.

Through the service's own routes, as a signed-in user (a portals Tapis token in a 0600 file):
1. `--create`: create the project and the domain (both are skipped if they already exist).
2. Set the domain's reference list to the screened "include" papers (key = OpenAlex id), with no base review. The
   route replaces the whole list, so pass every round's screened file (`--screened a.json b.json`); a paper found in
   more than one round is listed once.
3. Upload each downloaded PDF with its reference key, skipping papers already uploaded.
4. Keep a local copy of each uploaded PDF at <mirror>/<project>/<domain>/<upload id>.pdf, the layout the worker reads
   (DSS_UPLOAD_DIR), so `python -m scientific_dss_kag.worker --attach-env ...` can run from this machine.

It starts no job, and it never prints a token, a response body or paper text. Without --apply it sends nothing and prints
what it would do.

Usage:
  python scripts/upload_wildfire_domain.py --token-file ~/.tapis/portals-token --project idss-wildfire \
      --domain wildfire-recovery [--create] [--mirror work/uploads] [--apply]
"""
import argparse
import json
import shutil
import stat
import sys
import time
from collections import Counter
from pathlib import Path
from urllib.parse import quote

import httpx

ROOT = Path(__file__).resolve().parents[1]
API = "https://dsskagapi.pods.portals.tapis.io"
MAX_JSON_BYTES = 64 * 1024  # the service's limit on a JSON request (service_api.MAX_JSON_BYTES)
TITLES = {"project": "iDSS wildfire recovery", "domain": "Wildfire recovery literature"}


class UploadError(RuntimeError):
    """A safe message: never a response body or a token."""


def read_token(path):
    path = Path(path).expanduser()
    if path.is_symlink() or not path.is_file() or stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise UploadError("the token file must be a regular 0600 file, not a symlink")
    return path.read_text().strip()


def references(screened):
    out, seen = [], set()
    for paper in screened["candidates"]:
        if (paper.get("screen") or {}).get("decision") != "include":
            continue
        key = paper["openalex_id"].rsplit("/", 1)[-1]
        if key in seen:
            continue
        seen.add(key)
        ref = {"key": key, "title": (paper.get("title") or "")[:500] or None,
               "doi": (paper.get("doi") or "").replace("https://doi.org/", "")[:200] or None}
        if isinstance(paper.get("year"), int) and 1800 <= paper["year"] <= 2100:
            ref["year"] = paper["year"]
        out.append({k: v for k, v in ref.items() if v is not None})
    return out


def safe_filename(title, key):
    words = "".join(c if c.isalnum() or c in " -" else " " for c in (title or ""))
    return ("-".join(words.split())[:120] or key) + ".pdf"


class Service:
    def __init__(self, token, client=None, pause=0.5, sleep=time.sleep):
        self.client = client or httpx.Client(base_url=API, timeout=120, follow_redirects=False, trust_env=False)
        self.headers = {"Authorization": "Bearer " + token, "Accept": "application/json"}
        self.pause, self.sleep = pause, sleep

    def call(self, method, route, ok=(200, 201), **kwargs):
        try:
            response = self.client.request(method, route, headers={**self.headers, **kwargs.pop("headers", {})}, **kwargs)
        except httpx.HTTPError as exc:
            raise UploadError(f"{method} {route.split('?')[0]}: {type(exc).__name__}") from None
        if response.status_code not in ok:
            code = ""
            try:
                code = (response.json().get("detail") or {}).get("code", "")
            except (ValueError, AttributeError):
                pass
            raise UploadError(f"{method} {route.split('?')[0]}: HTTP {response.status_code} {code}".strip())
        return response


def run(args, screened, service, out=print):
    refs = references(screened)
    downloads = json.loads((args.pdfs / "downloads.json").read_text())
    ready = {key: rec for key, rec in downloads.items() if rec.get("ok") and (args.pdfs / f"{key}.pdf").is_file()}
    if getattr(args, "only_downloaded", False):
        refs = [r for r in refs if r["key"] in ready]
    size = len(json.dumps({"review_upload": None, "references": refs}))
    if size > MAX_JSON_BYTES:
        raise UploadError(f"the reference list is {size} bytes, over the service's {MAX_JSON_BYTES}; "
                          "try --only-downloaded")
    wanted = {r["key"] for r in refs}
    ready = {k: v for k, v in ready.items() if k in wanted}
    if not args.apply:
        return {"mode": "dry run, nothing sent", "references": len(refs), "pdfs_ready": len(ready), "project": args.project,
                "domain": args.domain, "create": args.create}
    counts = Counter()
    if args.create:  # the service has no "already exists" answer, so look first
        me = service.call("GET", "/me").json()
        if args.project in (me.get("projects") or {}):
            counts["project_existed"] += 1
        elif me.get("can_create_projects"):
            service.call("POST", "/projects", ok=(201,), json={"id": args.project, "title": TITLES["project"]})
            counts["project_created"] += 1
        else:
            raise UploadError("this user may not create projects (DSS_PROJECT_CREATORS)")
        domains = service.call("GET", "/domains").json().get("domains", [])
        if any(d.get("id") == args.domain for d in domains):
            counts["domain_existed"] += 1
        else:
            service.call("POST", "/domains", ok=(201,),
                         json={"project_id": args.project, "id": args.domain, "title": TITLES["domain"], "layers": []})
            counts["domain_created"] += 1
    domain = quote(args.domain, safe="")
    service.call("PUT", f"/domains/{domain}/references", json={"review_upload": None, "references": refs})
    counts["references_set"] = len(refs)
    existing = service.call("GET", f"/domains/{domain}/uploads").json().get("uploads", [])
    by_key = {u.get("reference_key"): u for u in existing if u.get("reference_key")}
    mirror = args.mirror / args.project / args.domain
    mirror.mkdir(parents=True, exist_ok=True, mode=0o700)
    for key, rec in sorted(ready.items()):
        source = args.pdfs / f"{key}.pdf"
        upload = by_key.get(key)
        if upload is None:
            route = f"/domains/{domain}/uploads?filename={quote(safe_filename(rec.get('title'), key))}&reference_key={quote(key)}"
            upload = service.call("POST", route, ok=(201,), content=source.read_bytes(),
                                  headers={"Content-Type": "application/pdf"}).json()
            counts["uploaded"] += 1
            service.sleep(service.pause)
        else:
            counts["already_uploaded"] += 1
        target = mirror / f"{upload['id']}.pdf"
        if not target.exists():
            shutil.copyfile(source, target)
            target.chmod(0o600)
            counts["mirrored"] += 1
    return dict(counts)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--token-file", type=Path, required=True)
    parser.add_argument("--project", default="idss-wildfire")
    parser.add_argument("--domain", default="wildfire-recovery")
    parser.add_argument("--screened", type=Path, nargs="+", default=[ROOT / "data/candidates/wildfire-recovery/screened.json"],
                        help="every round's screened file; the reference list is replaced with all of them")
    parser.add_argument("--pdfs", type=Path, default=ROOT / "data/pdfs/wildfire-recovery")
    parser.add_argument("--mirror", type=Path, default=ROOT / "work/uploads")
    parser.add_argument("--create", action="store_true", help="create the project and domain first")
    parser.add_argument("--only-downloaded", action="store_true",
                        help="list only papers with a downloaded PDF (keeps a large list under the request limit)")
    parser.add_argument("--apply", action="store_true", help="send the requests (default: dry run)")
    args = parser.parse_args(argv)
    try:
        screened = {"candidates": [c for path in args.screened for c in json.loads(path.read_text())["candidates"]]}
        service = Service(read_token(args.token_file)) if args.apply else None
        print(json.dumps(run(args, screened, service)))
    except UploadError as exc:
        print(json.dumps({"status": "stopped", "reason": str(exc)}))
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
