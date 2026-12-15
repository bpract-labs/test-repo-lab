# Deploy truth

Every claim carries a verification date. Verify against the provider or the host, not memory.
Status: TEMPLATE, filled in 2026-12-11 from the One project flow contract (v4.1) and a local rehearsal with fake servers
(scripts/project-flow/rehearse-deploy.sh in the One repo). Nothing below has run against a real host yet: the first real run is
the rehearsal on a project that is not production (docs/deploy.md, owner steps). Lines marked PROJECT are filled in per project.

## 1. How does a byte reach production?
- Sanctioned path: a person approves the exact commit, artifact and target in One (hold to confirm, and a passkey signature once
  `.pf/signers.json` lists a signer) -> One starts `.github/workflows/deploy.yml` on the default branch -> `verify` job -> `deploy`
  job (`scripts/pf-deploy-apply.sh`) -> `report` job (probe, then One's live-check). Nothing else deploys.
- Build: `build.yml` on every push to the default branch builds with `scripts/pf-build.sh`, packs `dist/` with `scripts/pf-pack.sh`
  (GNU tar, fixed order and times) and uploads `pf-artifact-<64 hex of the digest>` for 30 days. The digest is
  `sha256:` + the SHA-256 of that one `artifact.tar.gz`. The deployer ships that file and no other.
- Build evidence: `evidence.yml` starts when the build run has finished (`workflow_run`), runs from the default branch and tells One which accepted review heads the build contains; the digest it sends is hashed from the run's own artifact file.
- What the deploy script does not cover: PROJECT (everything `scripts/pf-deploy-apply.sh` does not do: DNS, CDN rules, data changes).
- Fan-out required: PROJECT (other copies that must also be triggered, or "none").
- Protected: the default branch takes no direct push (pull request plus owner review of `.pf/`, `.github/`, `scripts/`, lockfiles and
  migrations), tags `pf-deployed-*` cannot be deleted or moved. `scripts/check-ruleset` fails when this is not so.

## 2. How do I verify it landed?
- Marker: the live site shows the commit it runs. `.pf/probe.json` names the url, the path inside the JSON answer and the value
  (`{sha}` is replaced by the deployed commit). A page that merely answers 200 is not a pass (M-08).
- External check: `scripts/pf-probe.py` (the `report` job runs it, up to 10 tries 6 seconds apart) and One's own live-check.
- Cache considerations: PROJECT (cache purge or lag; the probe asks with `Cache-Control: no-cache`).
- Refusals: the deployer prints `REFUSED <code>` with an English and a Malayalam text and `checks passed: k of N`. A refusal after
  One answered turns the deploy red in One and the flow goes back to `accepted`.

## 3. How do I roll back?
- A rollback is a second approval of kind `rollback` for an earlier commit (One allows it for 7 days after the deploy; the artifact is
  kept 30 days). It runs the same `deploy.yml` and the same checks. The only run that may go back to an older commit is a rollback.
- Backup gate before data changes: `backup.yml` runs daily and on demand: `scripts/pf-backup-run.sh <target>` (PROJECT) then a report
  to One. One refuses a deploy request when no backup was reported in the last 24 hours. `.pf/backup.json` says what kind
  (`db_dump`, `files`, `none_static`); `unset` keeps the job red until the owner decides.
- Restore: PROJECT (exact commands).

## 4. Where do secrets live?
- Runtime: PROJECT (where the host reads its credentials; names only).
- CI: GitHub Environment `pf-deploy` (default branch only): secret `PF_DEPLOY_KEY` (scopes verify, backup, live_check,
  build_evidence, review_heads) and variables `PF_ONE_URL`, `PF_REQUIRE_PASSKEY`. Repository secrets `PF_REVIEW_KEY` (scope
  review_heads, used by agent branches) and `PF_PREVIEW_KEY` (scope preview). GitHub Environments named `production` and `staging`
  hold the host credentials of the deploy job. The project repo never holds `INTERNAL_SECRET` or any key of the preview origin.
- Keys expire after 90 days: mint a new one in One, replace the secret, revoke the old one.
- Local: the team secret registry, never values here.
