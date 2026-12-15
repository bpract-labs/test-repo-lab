#!/usr/bin/env python3
"""Reports from the project repo to One, with a deploy key (CONTRACT 5.C). Run from the TRUSTED checkout only.

  pf-report.py backup         --config .pf/backup.json [--hook scripts/pf-backup-run.sh] [--reference TEXT] [--unset-ok]
  pf-report.py review-heads   --repo-dir DIR --sha SHA            (prints how many accepted review heads the build contains)
  pf-report.py build-evidence --repo-dir DIR --sha SHA --run-id ID   (a FINISHED build run; the digest is computed from its artifact here)
  pf-report.py refused        --deploy-id ID --code CODE [--message TEXT]   (a refusal on the repo side, reported at once)
  pf-report.py live-check     --deploy-id ID --verify-result R --deploy-result R --probe-config FILE --sha SHA [--artifact-digest D]

The key is read from the environment (PF_DEPLOY_KEY), sent in one header and never printed: every line goes through redact().
Exit 0 = reported, 1 = could not report, 3 = refused (a code with an English and a Malayalam text).
backup, build-evidence and live-check send the same body again after a network error or a 5xx (CONTRACT 5.C); a 409 state_conflict on a later
try means an earlier try landed.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pf_lib as L  # noqa: E402

BACKUP_KINDS = ("db_dump", "files", "none_static")


def run_backup_hook(hook, target, env, out):
    """Run the project's backup command WITHOUT the deploy key in its environment. A failing hook means nothing is reported (the
    24 hour freshness then lapses, which is the honest state). -> the `reference=` line it printed, or ''."""
    import subprocess
    child = {k: v for k, v in env.items() if k not in ("PF_DEPLOY_KEY", "GITHUB_TOKEN")}
    p = subprocess.run(["bash", hook, target], capture_output=True, text=True, env=child, timeout=3600)
    for line in (p.stdout or "").splitlines()[-20:]:
        out.line("backup hook: " + line)
    if p.returncode != 0:
        out.error("backup hook failed (exit %d); nothing reported" % p.returncode)
        raise L.Refuse("backup_kind_invalid", "the backup command failed")
    refs = [ln[len("reference="):] for ln in (p.stdout or "").splitlines() if ln.startswith("reference=")]
    return refs[-1].strip() if refs else ""


def backup_unset(path):
    """True when the backup config says kind "unset" (the template's default: the owner has not promised a backup yet)."""
    try:
        with open(path, "rb") as f:
            cfg = json.loads(f.read(1 << 16).decode("utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(cfg, dict) and cfg.get("kind") == "unset"


def cmd_backup(args, env, out, one, now, sleep=time.sleep):
    try:
        with open(args.config, "rb") as f:
            cfg = json.loads(f.read(1 << 16).decode("utf-8"))
    except (OSError, ValueError):
        raise L.Refuse("backup_kind_invalid", "config not readable")
    kind, target = (cfg.get("kind"), cfg.get("target")) if isinstance(cfg, dict) else (None, None)
    if kind not in BACKUP_KINDS or target not in L.DEPLOY_TARGETS:
        raise L.Refuse("backup_kind_invalid")
    reference = args.reference
    if args.hook and kind != "none_static":
        reference = run_backup_hook(args.hook, target, env, out) or reference
    body = {"kind": kind, "target": target}
    if reference:
        body["reference"] = reference[:200]
    data, already = one.post_retry("/flow/deployer/backup", body, sleep=sleep)
    if already:
        out.line("backup already reported (409 after a retry); nothing more to do")
        return 0
    if not isinstance(data, dict) or data.get("ok") is not True or data.get("kind") != kind:
        raise L.Refuse("one_answer_invalid", "backup answer")
    out.line("backup reported: kind=%s target=%s at=%s (1 of 1 reports accepted)" % (kind, target, data.get("backup_at", "")))
    return 0


def prove_heads(repo_dir, sha, heads, out):
    """Which of the accepted review heads does `sha` contain? -> (proven list, total)."""
    proven = []
    for h in heads:
        if L.is_sha(h) and L.is_ancestor(repo_dir, h, sha):
            proven.append(h)
    out.line("review heads contained in the build: %d of %d" % (len(proven), len(heads)))
    if not heads:
        out.line("note: One lists no accepted review heads; a deploy request will be refused until a review is accepted")
    return proven


def fetch_heads(one):
    status, data = one.call("GET", "/flow/deployer/review-heads")
    if status != 200 or not isinstance(data, dict) or not isinstance(data.get("heads"), list):
        raise L.Refuse("one_refused", "review-heads answered %d" % status)
    heads = data["heads"]
    if not all(L.is_sha(h) for h in heads):
        raise L.Refuse("one_answer_invalid", "heads")
    return heads


def cmd_review_heads(args, env, out, one, now):
    prove_heads(args.repo_dir, args.sha, fetch_heads(one), out)
    return 0


def cmd_build_evidence(args, env, out, one, now, sleep=time.sleep):
    """I40: runs in its own workflow (workflow_run of the build workflow, from the default branch), after the build run FINISHED. The run is
    read as data: its artifact is hashed here and the digest comes from that file, never from the run's own output."""
    if not L.is_sha(args.sha) or not str(args.run_id).isdigit():
        raise L.Refuse("inputs_malformed")
    repo = env.get("GITHUB_REPOSITORY", "")
    server = (env.get("GITHUB_SERVER_URL") or "https://github.com").rstrip("/")
    if not repo:
        raise L.Refuse("inputs_malformed", "GITHUB_REPOSITORY")
    digest = L.run_artifact_digest(env, args.run_id, out)
    out.line("artifact of run %s hashed here: %s" % (args.run_id, digest[:19]))
    proven = prove_heads(args.repo_dir, args.sha, fetch_heads(one), out)
    body = {"repo": repo, "commit_sha": args.sha, "artifact_digest": digest, "includes_heads": proven,
            "ci_run_url": "%s/%s/actions/runs/%s" % (server, repo, args.run_id)}
    data, already = one.post_retry("/flow/deployer/build-evidence", body, refuse_code="evidence_failed", sleep=sleep)
    if already:
        out.line("build evidence already reported (409 after a retry) for %s" % args.sha[:12])
        return 0
    if not isinstance(data, dict) or data.get("ok") is not True:
        raise L.Refuse("evidence_failed", "answer")
    out.line("build evidence reported for %s (1 of 1 reports accepted)" % args.sha[:12])
    return 0


def cmd_refused(args, env, out, one, now):
    """Tell One at once that this side refused the deploy (CONTRACT 5.C, I28). Best effort by design: the workflow runs it from a failure
    step and its own failure never replaces the job's. It is for a refusal BEFORE One answered verify (I41): the deploy id is a dispatch input,
    so it is known from the first step. After the verify answer a failure goes through the red live-check instead. A 409 means the deploy
    already settled or was already verified; that is fine."""
    code = args.code if args.code in L.REFUSED_CODES else "other"
    if not args.deploy_id:
        out.line("refusal not reported: no deploy id came in (0 of 0 reports needed); One's watchdog times that deploy out")
        return 0
    if not L.is_uuid(args.deploy_id):
        raise L.Refuse("inputs_malformed")
    message = " ".join(str(args.message or "").split())[:200]
    status, data = one.call("POST", "/flow/deployer/refused", {"deploy_id": args.deploy_id, "code": code, "message": message})
    if status == 409:
        out.line("refusal already settled in One (409); nothing more to do")
        return 0
    if status < 200 or status >= 300:
        detail = str(data["detail"].get("code", ""))[:60] if isinstance(data, dict) and isinstance(data.get("detail"), dict) else ""
        raise L.Refuse("one_refused", "http %d %s" % (status, detail))
    out.line("refusal reported: code=%s (1 of 1 reports accepted)" % code)
    L.write_github_output(env, reported="true")
    return 0


def cmd_live_check(args, env, out, one, now, sleep=time.sleep):
    """green only when verify and deploy both succeeded AND the live site shows the expected value; anything else is red."""
    if not L.is_uuid(args.deploy_id):
        raise L.Refuse("inputs_malformed")
    steps_ok = args.verify_result == "success" and args.deploy_result == "success"
    result = {"ok": False, "url": "https://unknown.invalid/", "http_status": 0, "ms": 0, "detail": ""}
    try:
        cfg = L.load_probe_config(args.probe_config)
        result["url"] = cfg["url"]
        if steps_ok:
            subst = {"sha": args.sha, "artifact_digest": args.artifact_digest or "", "deploy_id": args.deploy_id}
            result = L.probe(cfg, subst, attempts=args.attempts, wait=args.wait, sleep=sleep)
        else:
            result["detail"] = "an earlier step did not succeed (verify=%s deploy=%s)" % (args.verify_result, args.deploy_result)
    except L.Refuse as r:
        result["detail"] = r.code
    green = bool(result["ok"]) and steps_ok
    out.line("probe: %s http=%s ms=%s %s" % ("shows the expected value" if result["ok"] else "failed", result["http_status"], result["ms"], result["detail"]))
    body = {"deploy_id": args.deploy_id, "status": "green" if green else "red",
            "probe": {"url": result["url"], "http_status": int(result["http_status"]), "ms": int(result["ms"])}}
    _, already = one.post_retry("/flow/deployer/live-check", body, sleep=sleep)
    out.line("live-check %s: %s (1 of 1 reports accepted)" % ("already reported (409 after a retry)" if already else "reported", body["status"]))
    return 0 if green else L.EXIT_FAILED


def run(argv, env=None, out=None, now=None, one=None, sleep=time.sleep):
    p = argparse.ArgumentParser(prog="pf-report")
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backup")
    b.add_argument("--config", required=True)
    b.add_argument("--hook", default="")
    b.add_argument("--reference", default="")
    b.add_argument("--unset-ok", action="store_true", help="the daily run: kind unset prints a notice and reports nothing (exit 0)")
    h = sub.add_parser("review-heads")
    h.add_argument("--repo-dir", required=True)
    h.add_argument("--sha", required=True)
    e = sub.add_parser("build-evidence")
    e.add_argument("--repo-dir", required=True)
    e.add_argument("--sha", required=True)
    e.add_argument("--run-id", required=True)
    rf = sub.add_parser("refused")
    rf.add_argument("--deploy-id", default="")
    rf.add_argument("--code", default="other")
    rf.add_argument("--message", default="")
    lc = sub.add_parser("live-check")
    lc.add_argument("--deploy-id", required=True)
    lc.add_argument("--verify-result", required=True)
    lc.add_argument("--deploy-result", required=True)
    lc.add_argument("--probe-config", required=True)
    lc.add_argument("--sha", required=True)
    lc.add_argument("--artifact-digest", default="")
    lc.add_argument("--attempts", type=int, default=10)
    lc.add_argument("--wait", type=float, default=6.0)
    args = p.parse_args(argv)
    env = dict(os.environ) if env is None else env
    out = out or L.Out()
    if args.cmd == "backup" and args.unset_ok and backup_unset(args.config):
        # Nothing is reported, so One has no backup of the target and keeps refusing a deploy request (backup_missing): the daily run is not
        # red for a project that has not promised a backup yet, and nothing is loosened. A manual run (no --unset-ok) still refuses.
        out.line("::notice::backup skipped: .pf/backup.json kind is unset, nothing was reported. Set the kind (db_dump, files or none_static) "
                 "before the first deploy; One refuses a deploy until a backup is reported / ബാക്കപ്പ് തരം സജ്ജമാക്കിയിട്ടില്ല; ഒന്നും "
                 "റിപ്പോർട്ട് ചെയ്തില്ല. ഡിപ്ലോയ്ക്ക് മുമ്പ് .pf/backup.json ൽ തരം സജ്ജമാക്കുക.")
        return 0
    try:
        one = one or L.One(env, out)
        if args.cmd == "backup":
            return cmd_backup(args, env, out, one, now, sleep=sleep)
        if args.cmd == "review-heads":
            return cmd_review_heads(args, env, out, one, now)
        if args.cmd == "build-evidence":
            return cmd_build_evidence(args, env, out, one, now, sleep=sleep)
        if args.cmd == "refused":
            return cmd_refused(args, env, out, one, now)
        return cmd_live_check(args, env, out, one, now, sleep=sleep)
    except L.Refuse as r:
        out.error("REFUSED %s: %s%s" % (r.code, L.reason_text(r.code), (" (%s)" % r.detail) if r.detail else ""))
        return L.EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
