#!/usr/bin/env python3
"""Upload a static preview to the preview origin (CONTRACT 5.D). Run from the TRUSTED checkout or a branch build; the key it holds is
limited to the `preview` scope.

  pf-preview-upload.py --site-dir dist --branch BRANCH [--commit-sha SHA]

Steps: reserve (POST /flow/deployer/previews/reserve), pack the folder into a tar.gz whose root is the site root, PUT it to the upload URL
with the upload token (valid 15 minutes), then post the page URL (<origin>/p/<preview_id>/). Neither the deploy key nor the upload token is printed.
Exit 0 = live, 1 = failed, 3 = refused.
"""
from __future__ import annotations

import argparse
import io
import os
import re
import sys
import tarfile
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pf_lib as L  # noqa: E402

MAX_BYTES = 50 * 1024 * 1024     # PREVIEW_UPLOAD_MAX_BYTES
MAX_FILES = 5000                 # PREVIEW_UPLOAD_MAX_FILES
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def pack_site(site_dir):
    """-> (bytes of the tar.gz, number of files). Regular files only, sorted, fixed times; the archive root IS the site root."""
    if not os.path.isfile(os.path.join(site_dir, "index.html")):
        raise L.Refuse("preview_failed", "index.html is missing at the site root")
    import gzip
    raw = io.BytesIO()
    n = 0
    with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tf:
            for root, dirs, files in os.walk(site_dir):
                dirs.sort()
                for name in sorted(files):
                    full = os.path.join(root, name)
                    if os.path.islink(full):
                        continue
                    rel = os.path.relpath(full, site_dir).replace(os.sep, "/")
                    info = tarfile.TarInfo(rel)
                    info.size = os.path.getsize(full)
                    info.mtime, info.uid, info.gid, info.uname, info.gname, info.mode = 0, 0, 0, "", "", 0o644
                    with open(full, "rb") as f:
                        tf.addfile(info, f)
                    n += 1
                    if n > MAX_FILES:
                        raise L.Refuse("preview_failed", "more than %d files" % MAX_FILES)
    data = raw.getvalue()
    if len(data) > MAX_BYTES:
        raise L.Refuse("preview_failed", "larger than %d bytes" % MAX_BYTES)
    return data, n


def run(argv, env=None, out=None, one=None):
    p = argparse.ArgumentParser(prog="pf-preview-upload")
    p.add_argument("--site-dir", required=True)
    p.add_argument("--branch", required=True)
    p.add_argument("--commit-sha", default="")
    args = p.parse_args(argv)
    env = dict(os.environ) if env is None else env
    out = out or L.Out()
    try:
        one = one or L.One(env, out)
        if not args.branch or len(args.branch) > 200:
            raise L.Refuse("inputs_malformed", "branch")
        if args.commit_sha and not L.is_sha(args.commit_sha):
            raise L.Refuse("inputs_malformed", "commit sha")
        data, n = pack_site(args.site_dir)
        body = {"branch": args.branch}
        if args.commit_sha:
            body["commit_sha"] = args.commit_sha
        res = one.post_ok("/flow/deployer/previews/reserve", body, refuse_code="preview_failed")
        if not isinstance(res, dict) or not _UUID.match(str(res.get("preview_id", ""))) or not isinstance(res.get("upload_url"), str) \
                or not isinstance(res.get("upload_token"), str):
            raise L.Refuse("one_answer_invalid", "reserve answer")
        out.secrets.append(res["upload_token"])
        up = urllib.parse.urlsplit(L.check_url(res["upload_url"]))
        if up.path != "/_upload/" + res["preview_id"]:
            raise L.Refuse("one_answer_invalid", "upload path")
        status, _, _ = L.http("PUT", res["upload_url"], headers={"X-Upload-Token": res["upload_token"], "Content-Type": "application/gzip"},
                              body=data, timeout=120)
        if status != 200:
            raise L.Refuse("preview_failed", "the origin answered %d" % status)
        url = "%s://%s/p/%s/" % (up.scheme, up.netloc, res["preview_id"])
        post = {"url": url}
        if args.commit_sha:
            post["commit_sha"] = args.commit_sha
        one.post_ok("/flow/deployer/previews/%s/url" % res["preview_id"], post, refuse_code="preview_failed")
        out.line("preview live: %d of %d files uploaded, page %s" % (n, n, url))
        return 0
    except L.Refuse as r:
        out.error("REFUSED %s: %s%s" % (r.code, L.reason_text(r.code), (" (%s)" % r.detail) if r.detail else ""))
        return L.EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
