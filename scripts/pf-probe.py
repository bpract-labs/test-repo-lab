#!/usr/bin/env python3
"""Probe the live site BY VALUE (rule M-08: a 200 status proves nothing). Run from the TRUSTED checkout only.

  pf-probe.py --config .pf/probe.json --sha SHA [--deploy-id ID] [--artifact-digest D] [--attempts 10] [--wait 6]

.pf/probe.json: {"url": "https://...", "expect_path": "build.sha", "expect_value": "{sha}"}
  expect_path   dotted path into the JSON answer; "" means the plain text of the page must contain expect_value
  expect_value  the value the live site must show; {sha}, {artifact_digest} and {deploy_id} are replaced
Prints one JSON line {ok, url, http_status, ms, detail} and exits 0 when the value is shown, 1 when not, 3 on a bad config.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pf_lib as L  # noqa: E402


def main(argv=None):
    p = argparse.ArgumentParser(prog="pf-probe")
    p.add_argument("--config", required=True)
    p.add_argument("--sha", required=True)
    p.add_argument("--deploy-id", default="")
    p.add_argument("--artifact-digest", default="")
    p.add_argument("--attempts", type=int, default=10)
    p.add_argument("--wait", type=float, default=6.0)
    args = p.parse_args(argv)
    try:
        cfg = L.load_probe_config(args.config)
    except L.Refuse as r:
        print("REFUSED %s: %s" % (r.code, L.reason_text(r.code)), file=sys.stderr)
        return L.EXIT_REFUSED
    res = L.probe(cfg, {"sha": args.sha, "deploy_id": args.deploy_id, "artifact_digest": args.artifact_digest},
                  attempts=args.attempts, wait=args.wait)
    print(json.dumps(res, sort_keys=True))
    return 0 if res["ok"] else L.EXIT_FAILED


if __name__ == "__main__":
    sys.exit(main())
