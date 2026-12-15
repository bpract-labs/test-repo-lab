# Deploy truth

Every claim carries a verification date. Verify against the provider or the host, not memory.
Status: set up 2026-12-16 (the same Pages setup as test-bakery). The repository settings below were read back from GitHub on that date. No deploy has run yet: the first
real run is the first approved deploy from One, and until it is green every line about the deploy path is "built, not yet proven live".

## 1. How does a byte reach production?
- Production is GitHub Pages for this repository: https://bpract-labs.github.io/test-repo-lab/ , served from the root of the branch
  `gh-pages` (Pages source "Deploy from a branch"). There is no other host and no custom domain.
- Sanctioned path: a person approves the exact commit, artifact and target in One (hold to confirm, and a passkey signature once
  `.pf/signers.json` lists a signer) -> One starts `.github/workflows/deploy.yml` on the default branch -> `verify` job -> `deploy`
  job (`scripts/pf-deploy-apply.sh`) -> `report` job (probe, then One's live-check). Nothing else deploys.
- Build: `build.yml` on every push to the default branch builds with `scripts/pf-build.sh` (copies `index.html` and the asset
  folders from the repo root into `dist/`, adds `build.json` with the commit), packs `dist/` with `scripts/pf-pack.sh`
  (GNU tar, fixed order and times) and uploads `pf-artifact-<64 hex of the digest>` for 30 days. The digest is
  `sha256:` + the SHA-256 of that one `artifact.tar.gz`. The deployer ships that file and no other.
- Build evidence: `evidence.yml` starts when the build run has finished (`workflow_run`), runs from the default branch and tells One which accepted review heads the build contains; the digest it sends is hashed from the run's own artifact file.
- What the deploy script does: refuses unless the target is `production` and `build.json` in the artifact names the commit being
  deployed; then pushes ONE new commit holding exactly the artifact (plus `.nojekyll`) to `gh-pages` with the job token (no force
  push); then waits up to 7 minutes until the live `build.json` shows the commit.
- What the deploy script does not cover: nothing else exists (no DNS, no CDN rules, no data).
- Fan-out required: none.
- Target `staging`: not set up. The environment exists (the protection check wants it) but the deploy script refuses it.
- Protected: the default branch takes no direct push (pull request plus owner review of `.pf/`, `.github/`, `scripts/`, lockfiles and
  migrations), tags `pf-deployed-*` cannot be deleted or moved. `scripts/check-ruleset` fails when this is not so. The branch
  `gh-pages` cannot be deleted or force pushed (ruleset `pf-pages-branch`).

## 2. How do I verify it landed?
- Marker: `https://bpract-labs.github.io/test-repo-lab/build.json` answers `{"build":{"sha":"<commit>"}}`. `.pf/probe.json` names that
  url, the path `build.sha` and the value `{sha}` (replaced by the deployed commit). A page that merely answers 200 is not a pass (M-08).
- External check: `scripts/pf-probe.py` (the `report` job runs it, up to 10 tries 6 seconds apart) and One's own live-check.
- By hand: `curl -s "https://bpract-labs.github.io/test-repo-lab/build.json?t=$(date +%s)"` and compare with the approved commit.
- Cache considerations: GitHub Pages serves through a CDN with a 10 minute browser cache. A publish takes about one minute to show.
  The deploy script waits for the new commit to show before the probe runs; the probe asks with `Cache-Control: no-cache`.
- Refusals: the deployer prints `REFUSED <code>` with an English and a Malayalam text and `checks passed: k of N`. A refusal after
  One answered turns the deploy red in One and the flow goes back to `accepted`.

## 3. How do I roll back?
- A rollback is a second approval of kind `rollback` for an earlier commit (One allows it for 7 days after the deploy; the artifact is
  kept 30 days). It runs the same `deploy.yml` and the same checks. The only run that may go back to an older commit is a rollback.
- Backup: `.pf/backup.json` says `none_static`: the site is static files that all live in git, there is no data to dump.
  `backup.yml` reports that to One daily and on demand (One refuses a deploy request when nothing was reported in the last 24 hours).
  `scripts/pf-backup-run.sh` is not used for this kind and stays a stub.
- Restore: every published state is a commit on `gh-pages` (message `Publish <commit> (...)`) and an artifact of a commit on the
  default branch. To restore, approve a rollback to that commit in One.

## 4. Where do secrets live?
- Runtime: none. The site is static and public; the host credential of the deploy job is the job's own `GITHUB_TOKEN`.
- CI: GitHub Environment `pf-deploy` (default branch only): secret `PF_DEPLOY_KEY` (scopes verify, backup, live_check,
  build_evidence, review_heads). Repository variables `PF_ONE_URL`, `PF_REQUIRE_PASSKEY`. Repository secrets `PF_REVIEW_KEY` (scope
  review_heads, used by agent branches) and `PF_PREVIEW_KEY` (scope preview). GitHub Environments `production` and `staging`
  (default branch only) hold no secret. The project repo never holds `INTERNAL_SECRET` or any key of the preview origin.
- Keys expire after 90 days: mint a new one in One, replace the secret, revoke the old one.
- Local: the team secret registry, never values here.
