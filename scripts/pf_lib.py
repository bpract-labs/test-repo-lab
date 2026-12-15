"""Shared helpers of the project flow scripts (pf-deploy-verify, pf-report, pf-probe, pf-preview-upload).

Python standard library only, except the passkey signature check, which imports the `cryptography` package
lazily (pinned by exact version in scripts/pf-requirements.txt). Every script runs from the TRUSTED checkout
of the default branch (CONTRACT 5.C): nothing here is ever run from a branch that is being deployed.

Rules kept by every function in this file:
  * the deploy key is read from the environment only, sent in one header and never printed (redact()),
  * a refusal is a Refuse(code); the code has an English and a Malayalam text (REASONS),
  * every gate prints its denominator: "checks passed: N of M".
"""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

EXIT_REFUSED = 3
EXIT_FAILED = 1
DEPLOYER_MAX_AGE_SECONDS = 3600          # CONTRACT 5.C step 3; the same number as flow_contract.DEPLOYER_MAX_AGE_SECONDS
FUTURE_SKEW_SECONDS = 300
DEPLOY_TARGETS = ("production", "staging")
KEY_PREFIX_DEPLOY = "pfd_"
SIGN_TAG = "pf.sign.v1"
SIGN_FIELDS = ("approval_id", "artifact_digest", "commit_sha", "expires_at", "kind", "org_id", "plan_hash",
               "project_id", "row_hash", "target", "user_id")
BUNDLE_KEYS = ("v", "approval_id", "credential_id", "alg", "authenticator_data", "client_data_json", "signature", "statement")
PASSKEY_ALGS = (-7, -8)
MAX_ARTIFACT_BYTES = 512 * 1024 * 1024
MAX_ARTIFACT_FILES = 20000
USER_AGENT = "pf-deployer/1"

# code -> (English, Malayalam). Simple words. Shown in the job log next to the code.
REASONS = {
    "inputs_malformed": ("The dispatch inputs are not in the right form.", "ഡിസ്പാച്ച് വിവരങ്ങൾ ശരിയായ രൂപത്തിലല്ല."),
    "key_missing": ("The deploy key is missing or not in the right form.", "ഡിപ്ലോയ് കീ ഇല്ല, അല്ലെങ്കിൽ ശരിയായ രൂപത്തിലല്ല."),
    "one_unreachable": ("Could not reach One.", "One-നെ ബന്ധപ്പെടാൻ കഴിഞ്ഞില്ല."),
    "one_refused": ("One refused the check.", "പരിശോധന One നിരസിച്ചു."),
    "one_answer_invalid": ("The answer from One is not in the right form.", "One-ന്റെ മറുപടി ശരിയായ രൂപത്തിലല്ല."),
    "workflow_not_default_branch": ("This run is not from the default branch.", "ഈ റൺ ഡിഫോൾട്ട് ബ്രാഞ്ചിൽ നിന്നല്ല."),
    "src_head_differs": ("The checked out commit is not the commit asked for.", "ചെക്ക് ഔട്ട് ചെയ്ത കമ്മിറ്റ് ആവശ്യപ്പെട്ടതല്ല."),
    "sha_not_on_default_branch": ("The commit is not on the default branch.", "ഈ കമ്മിറ്റ് ഡിഫോൾട്ട് ബ്രാഞ്ചിലില്ല."),
    "answer_differs_from_inputs": ("One's answer does not match what was asked.", "One-ന്റെ മറുപടി ചോദിച്ചതുമായി ചേരുന്നില്ല."),
    "repo_differs": ("The approval is for another repository.", "ഈ അംഗീകാരം മറ്റൊരു റിപ്പോസിറ്ററിക്കുള്ളതാണ്."),
    "dispatch_too_old": ("The approval was used too long ago.", "അംഗീകാരം ഉപയോഗിച്ചിട്ട് വളരെ സമയമായി."),
    "downgrade": ("A deploy may not go back to an older commit. Use a rollback.", "ഡിപ്ലോയ് പഴയ കമ്മിറ്റിലേക്ക് പോകരുത്. റോൾബാക്ക് ഉപയോഗിക്കുക."),
    "artifact_missing": ("The build artifact was not found.", "ബിൽഡ് ആർട്ടിഫാക്ട് കണ്ടെത്തിയില്ല."),
    "artifact_invalid": ("The build artifact is not safe or not in the right form.", "ബിൽഡ് ആർട്ടിഫാക്ട് സുരക്ഷിതമല്ല, അല്ലെങ്കിൽ ശരിയായ രൂപത്തിലല്ല."),
    "artifact_digest_differs": ("The build artifact is not the one that was approved.", "ബിൽഡ് ആർട്ടിഫാക്ട് അംഗീകരിച്ചതല്ല."),
    "already_deployed": ("This approval has already been used to deploy.", "ഈ അംഗീകാരം ഇതിനകം ഡിപ്ലോയ്ക്ക് ഉപയോഗിച്ചു."),
    "tag_failed": ("Could not record the deploy tag.", "ഡിപ്ലോയ് ടാഗ് രേഖപ്പെടുത്താൻ കഴിഞ്ഞില്ല."),
    "crypto_unavailable": ("The signature check tool is not installed.", "ഒപ്പ് പരിശോധിക്കാനുള്ള ഉപകരണം ഇല്ല."),
    "signature_missing": ("A passkey signature is required and there is none.", "പാസ്കീ ഒപ്പ് വേണം, പക്ഷേ ഒന്നുമില്ല."),
    "signers_invalid": ("The pinned signers file is missing or not valid.", "പിൻ ചെയ്ത signers ഫയൽ ഇല്ല, അല്ലെങ്കിൽ ശരിയല്ല."),
    "signers_differ": ("The signers file of this commit differs from the default branch.", "ഈ കമ്മിറ്റിലെ signers ഫയൽ ഡിഫോൾട്ട് ബ്രാഞ്ചിലേതിൽ നിന്ന് വ്യത്യസ്തമാണ്."),
    "statement_invalid": ("The signed statement is not in the right form.", "ഒപ്പിട്ട പ്രസ്താവന ശരിയായ രൂപത്തിലല്ല."),
    "statement_differs": ("The signed statement is about something else.", "ഒപ്പിട്ട പ്രസ്താവന മറ്റൊന്നിനെക്കുറിച്ചാണ്."),
    "signature_expired": ("The signature is too old.", "ഒപ്പ് വളരെ പഴയതാണ്."),
    "challenge_differs": ("The signature does not cover this statement.", "ഈ ഒപ്പ് ഈ പ്രസ്താവനയെ ഉൾക്കൊള്ളുന്നില്ല."),
    "client_data_invalid": ("The signature client data is wrong.", "ഒപ്പിന്റെ ക്ലയന്റ് ഡാറ്റ തെറ്റാണ്."),
    "authenticator_invalid": ("The authenticator data is wrong or the person was not verified.", "ഓതന്റിക്കേറ്റർ ഡാറ്റ തെറ്റാണ്, അല്ലെങ്കിൽ വ്യക്തിയെ പരിശോധിച്ചിട്ടില്ല."),
    "signer_unknown": ("The signing key is not in the pinned signers file.", "ഒപ്പിട്ട കീ പിൻ ചെയ്ത signers ഫയലിലില്ല."),
    "signature_invalid": ("The signature is not valid.", "ഒപ്പ് ശരിയല്ല."),
    "backup_kind_invalid": ("The backup kind is not set. Set it in .pf/backup.json.", "ബാക്കപ്പ് തരം സജ്ജമാക്കിയിട്ടില്ല. .pf/backup.json ൽ സജ്ജമാക്കുക."),
    "probe_config_invalid": ("The probe file .pf/probe.json is missing or not valid.", ".pf/probe.json ഇല്ല, അല്ലെങ്കിൽ ശരിയല്ല."),
    "probe_failed": ("The live site did not show the expected value.", "ലൈവ് സൈറ്റ് പ്രതീക്ഷിച്ച മൂല്യം കാണിച്ചില്ല."),
    "preview_failed": ("The preview could not be uploaded.", "പ്രിവ്യൂ അപ്‌ലോഡ് ചെയ്യാൻ കഴിഞ്ഞില്ല."),
    "evidence_failed": ("The build evidence could not be sent.", "ബിൽഡ് തെളിവ് അയയ്ക്കാൻ കഴിഞ്ഞില്ല."),
    "rerun_refused": ("A re-run of a deploy never ships. Ask for a new deploy in One.", "ഡിപ്ലോയ് വീണ്ടും ഓടിച്ചാൽ ഒന്നും അയയ്ക്കില്ല. One-ൽ പുതിയ ഡിപ്ലോയ് ആവശ്യപ്പെടുക."),
    "run_artifact_invalid": ("The build run has no single artifact of the right form.", "ബിൽഡ് റണ്ണിൽ ശരിയായ ഒരു ആർട്ടിഫാക്ട് ഇല്ല."),
}


# CONTRACT 5.C (I28): the closed list of codes One accepts on POST /flow/deployer/refused, and where each repo-side refusal lands.
REFUSED_CODES = ("signature_missing", "signer_not_allowed", "backup_missing", "commit_mismatch", "artifact_mismatch", "config_invalid", "other")
_REFUSED_MAP = {
    "signature_missing": "signature_missing",
    "signer_unknown": "signer_not_allowed", "signers_invalid": "signer_not_allowed", "signers_differ": "signer_not_allowed",
    "src_head_differs": "commit_mismatch", "sha_not_on_default_branch": "commit_mismatch", "answer_differs_from_inputs": "commit_mismatch",
    "repo_differs": "commit_mismatch", "downgrade": "commit_mismatch", "statement_differs": "commit_mismatch",
    "artifact_missing": "artifact_mismatch", "artifact_invalid": "artifact_mismatch", "artifact_digest_differs": "artifact_mismatch",
    "inputs_malformed": "config_invalid", "key_missing": "config_invalid", "workflow_not_default_branch": "config_invalid",
    "crypto_unavailable": "config_invalid", "probe_config_invalid": "config_invalid", "backup_kind_invalid": "config_invalid",
}


def refused_code_for(code: str) -> str:
    """The code One's refused route takes for a repo-side refusal `code` (always one of REFUSED_CODES)."""
    return _REFUSED_MAP.get(code, "other")


class Refuse(Exception):
    """A refusal. `code` is a key of REASONS; `detail` is a short plain text (never a secret)."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code = code
        self.detail = detail


def reason_text(code: str) -> str:
    en, ml = REASONS.get(code, (code, code))
    return "%s / %s" % (en, ml)


# ------------------------------------------------------------------------------------------------ output (no secret ever)
def redact(text, secrets):
    """Replace every secret (and its sha256) in `text`. Applied to every line a script prints."""
    out = str(text)
    for s in secrets:
        if s and len(s) >= 8:
            out = out.replace(s, "[redacted]")
            out = out.replace(hashlib.sha256(s.encode("utf-8")).hexdigest(), "[redacted]")
    return out


class Out:
    """Prints through redact(). `secrets` is a list the caller fills (the deploy key, the upload token)."""

    def __init__(self, stream=None, secrets=None):
        self.stream = stream or sys.stdout
        self.err = sys.stderr if stream is None else stream
        self.secrets = secrets if secrets is not None else []

    def line(self, text=""):
        print(redact(text, self.secrets), file=self.stream)
        self.stream.flush()

    def error(self, text):
        print(redact(text, self.secrets), file=self.err)
        self.err.flush()


class Checker:
    """Counts checks against a total fixed before the run. A refusal prints how many passed: 'checks passed: k of N'."""

    def __init__(self, out: Out, names):
        self.out = out
        self.names = list(names)
        self.done = []
        self.deploy_id = ""          # set once One has answered verify
        self.deploy_id_written = False

    @property
    def total(self):
        return len(self.names)

    def add_names(self, names):
        self.names.extend(n for n in names if n not in self.names)

    def ok(self, name):
        if name not in self.names:
            raise RuntimeError("unplanned check " + name)
        self.done.append(name)
        self.out.line("check ok: %s (%d of %d)" % (name, len(self.done), self.total))

    def summary(self):
        self.out.line("checks passed: %d of %d" % (len(self.done), self.total))
        return len(self.done) == self.total and self.total > 0


# ------------------------------------------------------------------------------------------------ small codecs
_B64U_RE = re.compile(r"^[A-Za-z0-9_-]*$")


def b64u_decode(text) -> bytes:
    if not isinstance(text, str) or not _B64U_RE.match(text) or len(text) % 4 == 1:
        raise ValueError("not base64url")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def canonical_json(obj) -> bytes:
    """Same bytes as flow_hashing.canonical_json for the statement (strings only): sorted keys, no spaces, UTF-8 as is."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


_TS_RE = re.compile(r"^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.\d+)?Z$")


def parse_iso_z(text) -> float:
    m = _TS_RE.match(text) if isinstance(text, str) else None
    if not m:
        raise ValueError("not an iso z time")
    y, mo, d, h, mi, s = (int(x) for x in m.groups())
    return datetime(y, mo, d, h, mi, s, tzinfo=timezone.utc).timestamp()


def sha256_file(path, limit=MAX_ARTIFACT_BYTES) -> str:
    h = hashlib.sha256()
    n = 0
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            n += len(chunk)
            if n > limit:
                raise Refuse("artifact_invalid", "file larger than the limit")
            h.update(chunk)
    return h.hexdigest()


_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_SHA_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_KEY_RE = re.compile(r"^pfd_[0-9a-f]{32}_[A-Za-z0-9_-]{43}$")


def is_uuid(v):
    return isinstance(v, str) and _UUID_RE.match(v) is not None


def is_sha(v):
    return isinstance(v, str) and _SHA_RE.match(v) is not None


def is_hex64(v):
    return isinstance(v, str) and _HEX64_RE.match(v) is not None


def is_digest(v):
    return isinstance(v, str) and _DIGEST_RE.match(v) is not None


def signature_required_by_repo(signers_doc, require_passkey_var=None, one_says_required=False) -> bool:
    """CONTRACT 5.C step 4, the same rule as flow_contract.signature_required_by_repo (a test compares the two).
    The REQUIREMENT comes from the repo; One can only add to it."""
    if one_says_required is True:
        return True
    if str(require_passkey_var or "").strip() == "1":
        return True
    if isinstance(signers_doc, dict):
        if signers_doc.get("require_signature") is True:
            return True
        signers = signers_doc.get("signers")
        if isinstance(signers, list) and len(signers) > 0:
            return True
    return False


# ------------------------------------------------------------------------------------------------ http
def _loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def check_url(url: str) -> str:
    p = urllib.parse.urlsplit(url)
    if p.scheme == "https" and p.hostname:
        return url
    if p.scheme == "http" and p.hostname and _loopback(p.hostname):
        return url
    raise Refuse("one_unreachable", "only https is allowed (http only for a loopback host)")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def http(method, url, *, headers=None, body=None, timeout=30, follow_redirects=False):
    """Returns (status, bytes, headers dict). Never raises for an HTTP status; raises Refuse('one_unreachable') for a network error.
    The URL scheme is checked first. `body` is bytes or None."""
    check_url(url)
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("User-Agent", USER_AGENT)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    opener = urllib.request.build_opener() if follow_redirects else urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.status, r.read(MAX_ARTIFACT_BYTES + 1), dict(r.headers)
    except urllib.error.HTTPError as e:
        try:
            data = e.read(1 << 20)
        except Exception:  # noqa: BLE001
            data = b""
        return e.code, data, dict(e.headers or {})
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise Refuse("one_unreachable", type(e).__name__)


class One:
    """Calls One with the deploy key. The key never leaves this object except in the header."""

    def __init__(self, env, out: Out):
        key = env.get("PF_DEPLOY_KEY", "")
        if not _KEY_RE.match(key):
            raise Refuse("key_missing")
        out.secrets.append(key)
        self._key = key
        base = (env.get("PF_ONE_URL") or "").strip().rstrip("/")
        if not base:
            raise Refuse("one_unreachable", "PF_ONE_URL is not set")
        check_url(base)
        prefix = env.get("PF_ONE_PATH_PREFIX")
        self.base = base + ("/project" if prefix is None else prefix.rstrip("/"))
        self.out = out

    def call(self, method, path, payload=None, timeout=30):
        """-> (status, parsed json or None). A non-JSON answer parses to None."""
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        headers = {"X-PF-Deploy-Key": self._key, "Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        status, raw, _ = http(method, self.base + path, headers=headers, body=body, timeout=timeout)
        try:
            data = json.loads(raw.decode("utf-8")) if raw else None
        except ValueError:
            data = None
        return status, data

    RETRY_WAITS = (2, 5, 10, 20)

    def post_retry(self, path, payload, refuse_code="one_refused", sleep=time.sleep, waits=None):
        """POST the same body again after a network error or a 5xx (a lost answer must not lose the report). -> (data, already_reported).
        A 409 state_conflict on a LATER try means an earlier try did land: already_reported is True and nothing more is done. A 409 on the
        first try is a real conflict and is refused like any other non-2xx answer."""
        waits = self.RETRY_WAITS if waits is None else waits
        last = None
        for i in range(len(waits) + 1):
            if i:
                sleep(waits[i - 1])
            try:
                status, data = self.call("POST", path, payload)
            except Refuse as e:
                if e.code != "one_unreachable":
                    raise
                last = e
                continue
            if status >= 500:
                last = Refuse(refuse_code, "http %d" % status)
                continue
            if 200 <= status < 300:
                return data, False
            code = ""
            if isinstance(data, dict) and isinstance(data.get("detail"), dict):
                code = str(data["detail"].get("code", ""))[:60]
            if status == 409 and code == "state_conflict" and i > 0:
                return None, True
            raise Refuse(refuse_code, "http %d %s" % (status, code))
        raise last or Refuse(refuse_code, "no answer")

    def post_ok(self, path, payload, refuse_code="one_refused"):
        status, data = self.call("POST", path, payload)
        if status < 200 or status >= 300:
            code = ""
            if isinstance(data, dict) and isinstance(data.get("detail"), dict):
                code = str(data["detail"].get("code", ""))[:60]
            raise Refuse(refuse_code, "http %d %s" % (status, code))
        return data


_RUN_ART_RE = re.compile(r"^pf-artifact-([0-9a-f]{64})$")


def run_artifact_digest(env, run_id, out=None):
    """The digest of the build artifact of ONE finished run, computed here from the file itself (never taken from the run's own words).
    The run is read as DATA: the artifact list of the run, then the zip, held in memory, size checked, hashed, never unpacked and never run.
    The run must hold exactly one live artifact, named pf-artifact-<sha256 of its file>. -> 'sha256:<hex>'"""
    import io
    import zipfile
    if not str(run_id).isdigit():
        raise Refuse("inputs_malformed", "run id")
    api = (env.get("GITHUB_API_URL") or "https://api.github.com").rstrip("/")
    token, repo = env.get("GITHUB_TOKEN", ""), env.get("GITHUB_REPOSITORY", "")
    if not token or not repo:
        raise Refuse("run_artifact_invalid", "GITHUB_TOKEN or GITHUB_REPOSITORY is not set")
    check_url(api)
    hdr = {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    status, raw, _ = http("GET", "%s/repos/%s/actions/runs/%s/artifacts?per_page=30" % (api, repo, run_id), headers=hdr)
    if status != 200:
        raise Refuse("run_artifact_invalid", "list answered %d" % status)
    try:
        items = json.loads(raw.decode("utf-8")).get("artifacts", [])
    except (ValueError, AttributeError):
        raise Refuse("run_artifact_invalid", "list not json")
    live = [a for a in items if isinstance(a, dict) and not a.get("expired") and isinstance(a.get("id"), int)]
    if len(live) != 1 or not _RUN_ART_RE.match(str(live[0].get("name", ""))):
        raise Refuse("run_artifact_invalid", "%d live artifacts" % len(live))
    status, raw, hdrs = http("GET", "%s/repos/%s/actions/artifacts/%d/zip" % (api, repo, live[0]["id"]), headers=hdr)
    if status in (301, 302, 303, 307, 308):
        loc = {k.lower(): v for k, v in hdrs.items()}.get("location", "")
        check_url(loc)  # the blob host gets NO Authorization header
        status, raw, _ = http("GET", loc, follow_redirects=True, timeout=300)
    if status != 200 or len(raw) > MAX_ARTIFACT_BYTES:
        raise Refuse("run_artifact_invalid", "download answered %d" % status)
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
        infos = zf.infolist()
        if len(infos) != 1 or infos[0].filename != "artifact.tar.gz" or infos[0].file_size > MAX_ARTIFACT_BYTES:
            raise Refuse("run_artifact_invalid", "the zip must hold exactly artifact.tar.gz")
        h, n = hashlib.sha256(), 0
        with zf.open(infos[0]) as src:
            while True:
                chunk = src.read(1 << 20)
                if not chunk:
                    break
                n += len(chunk)
                if n > MAX_ARTIFACT_BYTES:
                    raise Refuse("run_artifact_invalid", "unpacked file too large")
                h.update(chunk)
    except zipfile.BadZipFile:
        raise Refuse("run_artifact_invalid", "not a zip")
    if h.hexdigest() != _RUN_ART_RE.match(live[0]["name"]).group(1):
        raise Refuse("run_artifact_invalid", "the file does not hash to its name")
    return "sha256:" + h.hexdigest()


def write_github_output(env, **pairs):
    path = env.get("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as f:
        for k, v in pairs.items():
            v = str(v)
            if "\n" in v or "\r" in v:
                raise ValueError("output value with a line break")
            f.write("%s=%s\n" % (k, v))


# ------------------------------------------------------------------------------------------------ pinned signers and the signature
def load_signers(path):
    """-> (doc or None, raw bytes or None). A missing file is (None, None); an unreadable or invalid one raises signers_invalid."""
    try:
        with open(path, "rb") as f:
            raw = f.read(1 << 20)
    except FileNotFoundError:
        return None, None
    except OSError:
        raise Refuse("signers_invalid", "unreadable")
    try:
        doc = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise Refuse("signers_invalid", "not json")
    if not isinstance(doc, dict) or doc.get("v") != 1 or not isinstance(doc.get("signers", []), list):
        raise Refuse("signers_invalid", "schema")
    # the file is the repo's own requirement: a typo must not switch it off (signers.schema.json has additionalProperties false)
    if set(doc) - {"v", "rp_id", "origin", "require_signature", "signers"} or ("require_signature" in doc and not isinstance(doc["require_signature"], bool)):
        raise Refuse("signers_invalid", "unknown key or require_signature is not a boolean")
    return doc, raw


def _signers_entries(doc):
    if not isinstance(doc.get("rp_id"), str) or not doc["rp_id"] or not isinstance(doc.get("origin"), str) or not doc["origin"]:
        raise Refuse("signers_invalid", "rp_id and origin are required")
    out = []
    for e in doc.get("signers", []):
        if not isinstance(e, dict) or not all(isinstance(e.get(k), str) and e[k] for k in ("user_id", "credential_id", "public_key")) \
                or e.get("alg") not in PASSKEY_ALGS:
            raise Refuse("signers_invalid", "entry")
        out.append(e)
    return out


def _load_public_key(alg, spki_b64u):
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec, ed25519
    except ImportError:
        raise Refuse("crypto_unavailable")
    try:
        key = serialization.load_der_public_key(b64u_decode(spki_b64u))
    except Exception:  # noqa: BLE001
        raise Refuse("signers_invalid", "public key")
    if alg == -7 and isinstance(key, ec.EllipticCurvePublicKey) and key.curve.name == "secp256r1":
        return key
    if alg == -8 and isinstance(key, ed25519.Ed25519PublicKey):
        return key
    raise Refuse("signers_invalid", "key type does not match alg")


def check_signature(bundle, signers_doc, expect, now, checker=None):
    """CONTRACT 5.C step 4. `expect` has: kind, approval_id, row_hash, commit_sha, artifact_digest (COMPUTED here, not read from One),
    target, project_id, org_id. Raises Refuse(code); on success calls checker.ok for every named check."""
    ok = checker.ok if checker else (lambda _n: None)
    try:
        from cryptography.exceptions import InvalidSignature  # noqa: F401
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
    except ImportError:
        raise Refuse("crypto_unavailable")
    if not isinstance(bundle, dict) or set(bundle) != set(BUNDLE_KEYS) or bundle.get("v") != 1 \
            or not all(isinstance(bundle[k], str) for k in BUNDLE_KEYS if k not in ("v", "alg")) or bundle.get("alg") not in PASSKEY_ALGS:
        raise Refuse("signature_missing", "bundle shape")
    ok("bundle_present")
    # the statement: parse, require the exact key set, re-serialise and require the same bytes (one spelling)
    text = bundle["statement"]
    try:
        stmt = json.loads(text)
    except ValueError:
        raise Refuse("statement_invalid", "not json")
    if not isinstance(stmt, dict) or set(stmt) != {"t", *SIGN_FIELDS} or not all(isinstance(v, str) for v in stmt.values()) \
            or stmt["t"] != SIGN_TAG:
        raise Refuse("statement_invalid", "keys")
    stmt_bytes = text.encode("utf-8")
    if canonical_json(stmt) != stmt_bytes:
        raise Refuse("statement_invalid", "not canonical")
    ok("statement_canonical")
    # the statement is about THIS deploy
    for field, want in (("kind", expect["kind"]), ("approval_id", expect["approval_id"]), ("row_hash", expect["row_hash"]),
                        ("commit_sha", expect["commit_sha"]), ("artifact_digest", expect["artifact_digest"]),
                        ("target", expect["target"]), ("project_id", expect["project_id"]), ("org_id", expect["org_id"])):
        if stmt[field] != want:
            raise Refuse("statement_differs", field)
    if stmt["plan_hash"] != "" or stmt["kind"] not in ("deploy", "rollback") or bundle["approval_id"] != expect["approval_id"]:
        raise Refuse("statement_differs", "plan_hash or kind or bundle approval_id")
    ok("statement_binds_this_deploy")
    try:
        exp = parse_iso_z(stmt["expires_at"])
    except ValueError:
        raise Refuse("statement_invalid", "expires_at")
    if now > exp + DEPLOYER_MAX_AGE_SECONDS:
        raise Refuse("signature_expired")
    ok("signed_expiry_fresh")
    # the pinned key
    entries = _signers_entries(signers_doc)
    entry = next((e for e in entries if e["user_id"] == stmt["user_id"] and e["credential_id"] == bundle["credential_id"]), None)
    if entry is None or entry["alg"] != bundle["alg"]:
        raise Refuse("signer_unknown")
    ok("signer_pinned")
    # WebAuthn checks
    try:
        cdj = b64u_decode(bundle["client_data_json"])
        auth = b64u_decode(bundle["authenticator_data"])
        sig = b64u_decode(bundle["signature"])
        cd = json.loads(cdj.decode("utf-8"))
        challenge = b64u_decode(cd.get("challenge", "")) if isinstance(cd, dict) else b""
    except (ValueError, UnicodeDecodeError):
        raise Refuse("client_data_invalid", "decode")
    if not isinstance(cd, dict):
        raise Refuse("client_data_invalid", "not an object")
    if cd.get("type") != "webauthn.get" or cd.get("origin") != signers_doc["origin"] or cd.get("crossOrigin") is True:
        raise Refuse("client_data_invalid", "type, origin or crossOrigin")
    if challenge != hashlib.sha256(stmt_bytes).digest():
        raise Refuse("challenge_differs")
    ok("challenge_covers_statement")
    if len(auth) < 37 or auth[:32] != hashlib.sha256(signers_doc["rp_id"].encode("utf-8")).digest() or not auth[32] & 0x01 or not auth[32] & 0x04:
        raise Refuse("authenticator_invalid")
    ok("client_and_authenticator_data")
    pub = _load_public_key(entry["alg"], entry["public_key"])
    msg = auth + hashlib.sha256(cdj).digest()
    try:
        if entry["alg"] == -7:
            pub.verify(sig, msg, ec.ECDSA(hashes.SHA256()))
        else:
            pub.verify(sig, msg)
    except Exception:  # noqa: BLE001 - a bad signature, a bad encoding and a wrong key type are one refusal
        raise Refuse("signature_invalid")
    ok("signature_valid")


SIGNATURE_CHECK_NAMES = ("bundle_present", "signers_pinned_and_equal", "statement_canonical", "statement_binds_this_deploy",
                         "signed_expiry_fresh", "signer_pinned", "challenge_covers_statement", "client_and_authenticator_data",
                         "signature_valid")


# ------------------------------------------------------------------------------------------------ probe by value
def _walk(doc, path):
    cur = doc
    for part in [p for p in path.split(".") if p != ""]:
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            raise KeyError(part)
    return cur


def load_probe_config(path):
    try:
        with open(path, "rb") as f:
            cfg = json.loads(f.read(1 << 16).decode("utf-8"))
    except (OSError, ValueError):
        raise Refuse("probe_config_invalid")
    if not isinstance(cfg, dict) or not isinstance(cfg.get("url"), str) or not isinstance(cfg.get("expect_path"), str) \
            or not isinstance(cfg.get("expect_value"), str) or not cfg["expect_value"]:
        raise Refuse("probe_config_invalid")
    # M-08: the expected value must change with the deploy, or the previous version passes the probe too
    if not any(t in cfg["expect_value"] for t in ("{sha}", "{artifact_digest}", "{deploy_id}")):
        raise Refuse("probe_config_invalid", "expect_value must contain {sha}, {artifact_digest} or {deploy_id}")
    try:
        p = urllib.parse.urlsplit(cfg["url"])
    except ValueError:
        raise Refuse("probe_config_invalid")
    if not (p.scheme == "https" or (p.scheme == "http" and p.hostname and _loopback(p.hostname))) or not p.hostname:
        raise Refuse("probe_config_invalid")
    return cfg


def probe_once(cfg, subst, timeout=15):
    """One request. The page must SHOW the expected value (M-08): `expect_path` is a dotted path into a JSON answer ('' = the plain text
    body contains the value); `expect_value` may use {sha} {artifact_digest} {deploy_id}. -> dict(ok, url, http_status, ms, detail)."""
    want = cfg["expect_value"]
    for k, v in subst.items():
        want = want.replace("{" + k + "}", str(v))
    t0 = time.monotonic()
    try:
        status, raw, _ = http("GET", cfg["url"], headers={"Cache-Control": "no-cache"}, timeout=timeout, follow_redirects=True)
    except Refuse:
        return {"ok": False, "url": cfg["url"], "http_status": 0, "ms": int((time.monotonic() - t0) * 1000), "detail": "unreachable"}
    ms = int((time.monotonic() - t0) * 1000)
    res = {"ok": False, "url": cfg["url"], "http_status": status, "ms": ms, "detail": ""}
    if status != 200:
        res["detail"] = "http status %d" % status
        return res
    text = raw[:2 << 20].decode("utf-8", "replace")
    if cfg["expect_path"] == "":
        res["ok"] = want in text
        res["detail"] = "" if res["ok"] else "value not in the page"
        return res
    try:
        found = _walk(json.loads(text), cfg["expect_path"])
    except (ValueError, KeyError):
        res["detail"] = "path not found"
        return res
    res["ok"] = isinstance(found, (str, int, bool)) and str(found) == want
    res["detail"] = "" if res["ok"] else "value differs"
    return res


def probe(cfg, subst, *, attempts=10, wait=6.0, sleep=time.sleep, timeout=15):
    """Retries while a fresh deploy settles. Returns the last result."""
    res = {"ok": False, "url": cfg["url"], "http_status": 0, "ms": 0, "detail": "not tried"}
    for i in range(max(1, attempts)):
        res = probe_once(cfg, subst, timeout=timeout)
        if res["ok"]:
            return res
        if i + 1 < attempts:
            sleep(wait)
    return res


# ------------------------------------------------------------------------------------------------ git
def git(repo_dir, *args, timeout=120):
    import subprocess
    p = subprocess.run(["git", "-C", repo_dir, *args], capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout.strip()


def is_ancestor(repo_dir, older, newer) -> bool:
    rc, _ = git(repo_dir, "merge-base", "--is-ancestor", older, newer)
    return rc == 0
