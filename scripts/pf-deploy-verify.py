#!/usr/bin/env python3
"""The deployer: verify a dispatch before anything is shipped (CONTRACT 5.B and 5.C). Run from the TRUSTED checkout only.

  pf-deploy-verify.py verify --trusted DIR --src DIR --sha S --approval-id A --approval-row-hash H --project-id P --deploy-id D --out-dir DIR
  pf-deploy-verify.py fetch  --artifact-digest D --out-dir DIR

`verify` does, in this order, and stops at the first refusal (exit 3, a code and an English and Malayalam text):
  0  the run is the first attempt (a GitHub re-run never ships; One refuses it too) and the deploy id came in as a dispatch input,
  1  the run is from the default branch; the checked out commit is the commit asked for and is on the default branch,
  2  One re-verifies the approval (POST /flow/deployer/verify, deploy key in a header),
  3  the dispatch is fresh (3600 s) and a deploy never goes back to an older commit,
  4  the build artifact is downloaded and its SHA-256 computed here,
  5  the passkey signature, whenever the REPO requires one (signers file with a signer, require_signature, or PF_REQUIRE_PASSKEY=1;
     One's passkey_required can only add to that, never relax it),
  6  the artifact digest equals the one One approved, and the tag pf-deployed-<approval_id> is claimed (one approval deploys once).
`fetch` (the deploy job, which has no key) downloads the same artifact again by digest, refuses on any difference and unpacks it.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
import tarfile
import time
import urllib.parse
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pf_lib as L  # noqa: E402

BASE_CHECKS = ("inputs_well_formed", "workflow_from_default_branch", "src_is_sha", "sha_on_default_branch", "one_verified",
               "answer_binds_inputs", "dispatch_fresh", "no_silent_downgrade", "artifact_downloaded", "artifact_digest_matches_one",
               "signature_requirement_decided", "deploy_tag_claimed")
SIG_CHECKS = ("signers_pinned_and_equal",) + tuple(c for c in L.SIGNATURE_CHECK_NAMES if c != "signers_pinned_and_equal")


# ------------------------------------------------------------------------------------------------ GitHub
MAX_ARTIFACT_TRIES = 8


class GitHub:
    def __init__(self, env):
        self.api = (env.get("GITHUB_API_URL") or "https://api.github.com").rstrip("/")
        self.token = env.get("GITHUB_TOKEN", "")
        self.repo = env.get("GITHUB_REPOSITORY", "")
        self.default_branch = env.get("PF_DEFAULT_BRANCH", "")
        if not self.token or not self.repo:
            raise L.Refuse("artifact_missing", "GITHUB_TOKEN or GITHUB_REPOSITORY is not set")
        L.check_url(self.api)

    def headers(self):
        return {"Authorization": "Bearer " + self.token, "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}

    def find_artifacts(self, name):
        """Every live artifact of this name, newest first. A branch workflow can upload a file under the same public name, so the caller
        must try each one against the approved digest; one built by another branch than the default branch is left out when the API says so."""
        q = urllib.parse.urlencode({"name": name, "per_page": "30"})
        status, raw, _ = L.http("GET", "%s/repos/%s/actions/artifacts?%s" % (self.api, self.repo, q), headers=self.headers())
        if status != 200:
            raise L.Refuse("artifact_missing", "list answered %d" % status)
        try:
            items = json.loads(raw.decode("utf-8")).get("artifacts", [])
        except (ValueError, AttributeError):
            raise L.Refuse("artifact_missing", "list not json")
        default = self.default_branch

        def from_default(a):
            run = a.get("workflow_run")
            br = run.get("head_branch") if isinstance(run, dict) else None
            return not (default and isinstance(br, str) and br != default)
        live = [a for a in items if isinstance(a, dict) and a.get("name") == name and not a.get("expired") and isinstance(a.get("id"), int)
                and from_default(a)]
        if not live:
            raise L.Refuse("artifact_missing", "no live artifact named " + name)
        return sorted(live, key=lambda a: a["id"], reverse=True)[:MAX_ARTIFACT_TRIES]

    def download_zip(self, art):
        want = "/repos/%s/actions/artifacts/%d/zip" % (self.repo, art["id"])
        status, raw, hdrs = L.http("GET", self.api + want, headers=self.headers())
        if status in (301, 302, 303, 307, 308):
            loc = {k.lower(): v for k, v in hdrs.items()}.get("location", "")
            L.check_url(loc)  # the blob host gets NO Authorization header
            status, raw, _ = L.http("GET", loc, follow_redirects=True, timeout=300)
        if status != 200:
            raise L.Refuse("artifact_missing", "download answered %d" % status)
        if len(raw) > L.MAX_ARTIFACT_BYTES:
            raise L.Refuse("artifact_invalid", "zip too large")
        return raw

    def create_tag(self, name, sha):
        body = json.dumps({"ref": "refs/tags/" + name, "sha": sha}).encode("utf-8")
        status, raw, _ = L.http("POST", "%s/repos/%s/git/refs" % (self.api, self.repo),
                                headers=dict(self.headers(), **{"Content-Type": "application/json"}), body=body)
        if status == 201:
            return
        if status == 422:
            if b"already exists" in (raw or b"").lower():
                raise L.Refuse("already_deployed")
            raise L.Refuse("tag_failed", "answered 422 (the sha or the tag name was refused)")
        raise L.Refuse("tag_failed", "answered %d" % status)


def artifact_name(digest):
    return "pf-artifact-" + digest.split(":", 1)[1]


def _download_one(gh, art, dest_dir):
    raw = gh.download_zip(art)
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
        infos = zf.infolist()
        if len(infos) != 1 or infos[0].filename != "artifact.tar.gz" or infos[0].file_size > L.MAX_ARTIFACT_BYTES:
            raise L.Refuse("artifact_invalid", "the zip must hold exactly artifact.tar.gz")
        os.makedirs(dest_dir, exist_ok=True)
        path = os.path.join(dest_dir, "artifact.tar.gz")
        n = 0
        with zf.open(infos[0]) as src, open(path, "wb") as dst:
            while True:
                chunk = src.read(1 << 20)
                if not chunk:
                    break
                n += len(chunk)
                if n > L.MAX_ARTIFACT_BYTES:
                    raise L.Refuse("artifact_invalid", "unpacked file too large")
                dst.write(chunk)
    except zipfile.BadZipFile:
        raise L.Refuse("artifact_invalid", "not a zip")
    return path, "sha256:" + L.sha256_file(path)


def download_artifact_file(gh, digest, dest_dir):
    """-> (path of artifact.tar.gz, 'sha256:<hex>' computed here). Tries the live artifacts of the name newest first and takes the first
    whose bytes hash to the approved digest; a poisoned newer file of the same name cannot block the deploy. When none matches, the
    error of the newest one is raised (artifact_invalid or artifact_digest_differs)."""
    first_err = None
    for art in gh.find_artifacts(artifact_name(digest)):
        try:
            path, computed = _download_one(gh, art, dest_dir)
        except L.Refuse as r:
            first_err = first_err or r
            continue
        if computed == digest:
            return path, computed
        first_err = first_err or L.Refuse("artifact_digest_differs")
    raise first_err or L.Refuse("artifact_missing")


def safe_extract(tar_path, dest):
    """Unpack artifact.tar.gz: regular files and folders only, no absolute path, no '..', limits on count and size."""
    dest = os.path.abspath(dest)
    os.makedirs(dest, exist_ok=True)
    n = total = 0
    try:
        with tarfile.open(tar_path, "r:gz") as tf:
            for m in tf:
                n += 1
                parts = [p for p in m.name.replace("\\", "/").split("/") if p not in ("", ".")]
                if n > L.MAX_ARTIFACT_FILES or m.name.startswith("/") or ".." in parts or not (m.isreg() or m.isdir()):
                    raise L.Refuse("artifact_invalid", "unsafe member")
                target = os.path.abspath(os.path.join(dest, *parts))
                if target != dest and not target.startswith(dest + os.sep):
                    raise L.Refuse("artifact_invalid", "path escapes")
                if m.isdir():
                    os.makedirs(target, exist_ok=True)
                    continue
                total += m.size
                if total > L.MAX_ARTIFACT_BYTES:
                    raise L.Refuse("artifact_invalid", "unpacked size")
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with tf.extractfile(m) as src, open(target, "wb") as dst:
                    while True:
                        chunk = src.read(1 << 20)
                        if not chunk:
                            break
                        dst.write(chunk)
    except (tarfile.TarError, EOFError, OSError):
        raise L.Refuse("artifact_invalid", "not a tar.gz")
    if n == 0:
        raise L.Refuse("artifact_invalid", "empty archive")
    return n


# ------------------------------------------------------------------------------------------------ the answer of One
def validate_answer(ans, inp, repo):
    if not isinstance(ans, dict) or ans.get("ok") is not True:
        raise L.Refuse("one_answer_invalid", "ok is not true")
    for k in ("deploy_id", "org_id", "project_id"):
        if not L.is_uuid(ans.get(k)):
            raise L.Refuse("one_answer_invalid", k)
    if ans.get("kind") not in ("deploy", "rollback") or ans.get("target") not in L.DEPLOY_TARGETS:
        raise L.Refuse("one_answer_invalid", "kind or target")
    if not L.is_digest(ans.get("artifact_digest")) or not L.is_hex64(ans.get("subject_hash")) or not isinstance(ans.get("repo"), str):
        raise L.Refuse("one_answer_invalid", "digest, subject or repo")
    prev = ans.get("previous_sha")
    if not isinstance(prev, str) or (prev != "" and not L.is_sha(prev)):
        raise L.Refuse("one_answer_invalid", "previous_sha")
    if not isinstance(ans.get("passkey_required"), bool):
        raise L.Refuse("one_answer_invalid", "passkey_required")
    bundle = ans.get("signature_bundle")
    if bundle is not None and not isinstance(bundle, dict):
        raise L.Refuse("one_answer_invalid", "signature_bundle")
    try:
        L.parse_iso_z(ans.get("used_at"))
    except ValueError:
        raise L.Refuse("one_answer_invalid", "used_at")
    if ans["project_id"] != inp["project_id"] or ans.get("commit_sha") != inp["sha"] or ans.get("approval_row_hash") != inp["approval_row_hash"]:
        raise L.Refuse("answer_differs_from_inputs")
    if ans["repo"].lower() != repo.lower():
        raise L.Refuse("repo_differs")
    return ans


def verify_with_one(one, inp, env, out, retries=3, sleep=time.sleep):
    body = {"project_id": inp["project_id"], "approval_id": inp["approval_id"], "approval_row_hash": inp["approval_row_hash"],
            "sha": inp["sha"], "workflow_run_id": str(env.get("GITHUB_RUN_ID", "")), "workflow_run_attempt": str(env.get("GITHUB_RUN_ATTEMPT", ""))}
    last = None
    for i in range(retries):
        try:
            status, data = one.call("POST", "/flow/deployer/verify", body)
        except L.Refuse as e:  # a lost answer is retried with the same body (One answers it again, nothing written)
            last = e
            sleep(2 * (i + 1))
            continue
        if status >= 500:
            last = L.Refuse("one_unreachable", "http %d" % status)
            sleep(2 * (i + 1))
            continue
        if status != 200:
            code = str(data["detail"].get("code", ""))[:60] if isinstance(data, dict) and isinstance(data.get("detail"), dict) else ""
            raise L.Refuse("one_refused", "http %d %s" % (status, code))
        return data
    raise last or L.Refuse("one_unreachable")


# ------------------------------------------------------------------------------------------------ verify
def run_verify(args, env, now=None, out=None, sleep=time.sleep, gh=None, one=None):
    out = out or L.Out()
    now = time.time() if now is None else now
    chk = L.Checker(out, BASE_CHECKS)
    try:
        return _verify(args, env, now, out, chk, sleep, gh, one)
    except L.Refuse as r:
        chk.summary()
        out.error("REFUSED %s: %s%s" % (r.code, L.reason_text(r.code), (" (%s)" % r.detail) if r.detail else ""))
        # for the failure step of the workflow (pf-report.py refused): the code from the closed list One accepts, never free text
        try:
            L.write_github_output(env, refusal_code=L.refused_code_for(r.code), refusal_reason=L.REASONS.get(r.code, (r.code, r.code))[0])
        except (OSError, ValueError):
            pass
        return L.EXIT_REFUSED


def _verify(args, env, now, out, chk, sleep, gh, one):
    inp = {"sha": args.sha, "approval_id": args.approval_id, "approval_row_hash": args.approval_row_hash, "project_id": args.project_id}
    # I41: One's dispatch passes the deploy id as an input, so a refusal on this side can be reported from the first step on
    if L.is_uuid(args.deploy_id):
        chk.deploy_id = args.deploy_id
        L.write_github_output(env, deploy_id=args.deploy_id)
    if not (L.is_sha(inp["sha"]) and L.is_uuid(inp["approval_id"]) and L.is_hex64(inp["approval_row_hash"]) and L.is_uuid(inp["project_id"])
            and L.is_uuid(args.deploy_id)):
        raise L.Refuse("inputs_malformed")
    chk.ok("inputs_well_formed")
    # I38: a re-run never ships. One refuses a second verify of the same deploy too (deploy_verify_used); this stops it before One is asked
    if str(env.get("GITHUB_RUN_ATTEMPT", "1")) != "1":
        raise L.Refuse("rerun_refused")
    # the key and the pinned signers come first: the REQUIREMENT of a signature is decided by the repo, before One says anything
    one = one or L.One(env, out)
    signers_doc, signers_raw = L.load_signers(os.path.join(args.trusted, ".pf", "signers.json"))
    repo_requires = L.signature_required_by_repo(signers_doc, env.get("PF_REQUIRE_PASSKEY"))
    if repo_requires:
        chk.add_names(SIG_CHECKS)
    default = env.get("PF_DEFAULT_BRANCH", "")
    if not default or env.get("GITHUB_REF") != "refs/heads/" + default:
        raise L.Refuse("workflow_not_default_branch")
    chk.ok("workflow_from_default_branch")
    rc, head = L.git(args.src, "rev-parse", "HEAD")
    if rc != 0 or head != inp["sha"]:
        raise L.Refuse("src_head_differs")
    chk.ok("src_is_sha")
    if not L.is_ancestor(args.trusted, inp["sha"], "HEAD"):
        raise L.Refuse("sha_not_on_default_branch")
    chk.ok("sha_on_default_branch")
    # 2 One re-verifies
    raw_ans = verify_with_one(one, inp, env, out, sleep=sleep)
    # One has answered verify: from here on a refusal is reported by the red live-check of the report job, never by the refused route (I41)
    L.write_github_output(env, one_answered="true")
    ans = validate_answer(raw_ans, inp, env.get("GITHUB_REPOSITORY", ""))
    if ans["deploy_id"] != args.deploy_id:
        raise L.Refuse("answer_differs_from_inputs", "deploy_id")
    L.write_github_output(env, kind=ans["kind"], target=ans["target"], artifact_digest=ans["artifact_digest"])
    chk.ok("one_verified")
    chk.ok("answer_binds_inputs")
    # 3 freshness and downgrade
    age = now - L.parse_iso_z(ans["used_at"])
    if age > L.DEPLOYER_MAX_AGE_SECONDS or age < -L.FUTURE_SKEW_SECONDS:
        raise L.Refuse("dispatch_too_old")
    chk.ok("dispatch_fresh")
    if ans["kind"] == "deploy" and ans["previous_sha"] and not L.is_ancestor(args.trusted, ans["previous_sha"], inp["sha"]):
        raise L.Refuse("downgrade")
    chk.ok("no_silent_downgrade")
    # 4 the artifact, hashed here
    gh = gh or GitHub(env)
    path, computed = download_artifact_file(gh, ans["artifact_digest"], args.out_dir)
    chk.ok("artifact_downloaded")
    # 5 the signature: the requirement is the repo's; One can only add to it
    required = L.signature_required_by_repo(signers_doc, env.get("PF_REQUIRE_PASSKEY"), one_says_required=ans["passkey_required"])
    if required and not repo_requires:
        chk.add_names(SIG_CHECKS)
    chk.ok("signature_requirement_decided")
    if required:
        if signers_doc is None or not signers_doc.get("signers"):
            raise L.Refuse("signers_invalid", "a signature is required and no signer is pinned")
        src_doc, src_raw = L.load_signers(os.path.join(args.src, ".pf", "signers.json"))
        if src_raw != signers_raw:
            raise L.Refuse("signers_differ")
        chk.ok("signers_pinned_and_equal")
        expect = {"kind": ans["kind"], "approval_id": inp["approval_id"], "row_hash": inp["approval_row_hash"], "commit_sha": inp["sha"],
                  "artifact_digest": computed, "target": ans["target"], "project_id": inp["project_id"], "org_id": ans["org_id"]}
        L.check_signature(ans["signature_bundle"], signers_doc, expect, now, chk)
    # 6 the computed digest must be the approved one, then the tag
    if computed != ans["artifact_digest"]:
        raise L.Refuse("artifact_digest_differs")
    chk.ok("artifact_digest_matches_one")
    gh.create_tag("pf-deployed-" + inp["approval_id"], inp["sha"])
    chk.ok("deploy_tag_claimed")
    with open(os.path.join(args.out_dir, "verified.json"), "w", encoding="utf-8") as f:
        json.dump({"deploy_id": ans["deploy_id"], "kind": ans["kind"], "target": ans["target"], "artifact_digest": computed, "sha": inp["sha"]}, f)
    done = chk.summary()
    out.line("VERIFIED %s deploy_id=%s target=%s signature=%s" % (ans["kind"], ans["deploy_id"], ans["target"], "checked" if required else "not required"))
    return 0 if done else L.EXIT_FAILED


# ------------------------------------------------------------------------------------------------ fetch (deploy job)
def run_fetch(args, env, out=None):
    out = out or L.Out()
    try:
        if not L.is_digest(args.artifact_digest):
            raise L.Refuse("inputs_malformed")
        gh = GitHub(env)
        path, computed = download_artifact_file(gh, args.artifact_digest, args.out_dir)
        if computed != args.artifact_digest:
            raise L.Refuse("artifact_digest_differs")
        n = safe_extract(path, os.path.join(args.out_dir, "site"))
        out.line("fetched %s: %d of %d entries unpacked, digest equal" % (artifact_name(args.artifact_digest), n, n))
        return 0
    except L.Refuse as r:
        out.error("REFUSED %s: %s%s" % (r.code, L.reason_text(r.code), (" (%s)" % r.detail) if r.detail else ""))
        return L.EXIT_REFUSED


def main(argv=None, env=None):
    p = argparse.ArgumentParser(prog="pf-deploy-verify")
    sub = p.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify")
    for a in ("trusted", "src", "sha", "approval-id", "approval-row-hash", "project-id", "deploy-id", "out-dir"):
        v.add_argument("--" + a, required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--artifact-digest", required=True)
    f.add_argument("--out-dir", required=True)
    args = p.parse_args(argv)
    env = dict(os.environ) if env is None else env
    if args.cmd == "verify":
        return run_verify(args, env)
    return run_fetch(args, env)


if __name__ == "__main__":
    sys.exit(main())
