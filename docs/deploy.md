# Deploy, backup, build evidence and previews (One project flow)

English first, Malayalam notes under each heading. Written for the owner of this repository.
Malayalam: ഈ പ്രമാണം റിപ്പോസിറ്ററിയുടെ ഉടമയ്ക്കുള്ളതാണ്. ഓരോ തലക്കെട്ടിനു കീഴിലും ചെറിയ മലയാളം കുറിപ്പുണ്ട്.

## What is in this repo

| File | What it does |
|---|---|
| `.github/workflows/deploy.yml` | Deploy and rollback. Started only by One. Jobs: `verify`, `deploy`, `report` (and `rerun-refused`). Five inputs: `sha`, `approval_id`, `approval_row_hash`, `project_id`, `deploy_id` (One's deploy id, so a refusal before verify can be reported). A re-run (attempt 2) never ships. |
| `.github/workflows/build.yml` | Builds, packs and uploads the artifact. On agent branches it only checks ancestry. |
| `.github/workflows/evidence.yml` | Starts when the build run has FINISHED on the default branch (`workflow_run`), runs from the default branch, reads the run's artifact as data, hashes it and tells One which accepted review heads the build contains. |
| `.github/workflows/backup.yml` | Daily backup and its report to One. |
| `.github/workflows/preview.yml` | Builds a branch and uploads a static preview. |
| `scripts/pf-deploy-verify.py` | The deployer: refuses unless everything checks out (`verify`), fetches the approved artifact (`fetch`). |
| `scripts/pf-report.py` | Reports to One: backup, build evidence, review heads, live-check. Never prints the key. |
| `scripts/pf-probe.py` | Checks the live site by value. |
| `scripts/pf-preview-upload.py` | Reserves a preview, uploads it, posts its page address. |
| `scripts/pf-build.sh`, `pf-deploy-apply.sh`, `pf-backup-run.sh` | PROJECT hooks. Red on purpose until you replace them. |
| `scripts/pf-pack.sh` | The pinned deterministic pack command and the digest. |
| `scripts/pf-requirements.txt`, `pf-requirements.lock`, `pf-install-deps.sh` | The one library the signature check needs: `cryptography==43.0.3`. It is installed by hash from the lock file; the job refuses while the lock has no hashes. |
| `.pf/signers.json` | The public keys of the people whose signature may authorise a deploy. Empty until the first person is added. |
| `.pf/probe.json`, `.pf/backup.json` | What the live check expects, and what kind of backup this project makes. |
| `CODEOWNERS` | The owner must review changes to `.pf/`, `.github/`, `scripts/`, lockfiles and migrations. |
| `scripts/check-ruleset` | Fails when the repository ruleset, the environment or CODEOWNERS is not as the flow needs. |

## The deployer, step by step

`deploy.yml` runs from the default branch. Two folders are checked out: `trusted/` (default branch head, every script runs from here)
and `src/` (the exact commit, only read). Each refusal ends the job with `REFUSED <code>` in English and Malayalam and the line
`checks passed: k of N`.

1. The run is from the default branch, `src/` is exactly the asked commit, and that commit is on the default branch.
2. One re-verifies the approval (`POST /flow/deployer/verify`, deploy key in a header). One's answer must match the inputs
   (commit, row hash, project, repository).
3. The approval was used at most 3600 seconds ago. A deploy may not go back to an older commit (only a rollback may).
4. The artifact `pf-artifact-<digest>` is downloaded and its SHA-256 is computed here. The name is public, so any branch workflow could
   upload another file under it: the deployer looks at the live artifacts of that name newest first (leaving out any that the API
   says another branch than the default branch built) and takes the first whose SHA-256 equals the approved digest. It refuses only
   when none does.
5. Passkey signature, when the repo requires one. The repo requires it when `.pf/signers.json` lists a signer, or has
   `"require_signature": true`, or the variable `PF_REQUIRE_PASSKEY` is `1`. One can only add to that: an answer "no signature
   needed" from One never relaxes it. The check: `src/.pf/signers.json` equals `trusted/.pf/signers.json` byte for byte; the signed
   statement (`pf.sign.v1`) names this commit, this artifact digest (the one computed in step 4), this target, this kind, this approval
   and row hash; the signature is not older than its own signed expiry plus 3600 seconds; the challenge is the SHA-256 of the
   statement; origin and rp id equal the pinned ones; user presence and user verification are set; the signature verifies with the
   pinned public key (ES256 or EdDSA only).
6. The computed digest equals the digest One approved, and the tag `pf-deployed-<approval_id>` is created (a second try finds it
   and refuses): one approval deploys once.
7. The `deploy` job runs `scripts/pf-deploy-apply.sh` in the GitHub Environment named like the target. The `report` job probes the
   live site by value and posts green or red to One. It also runs when an earlier job failed, so One is never left waiting.

Malayalam: ഡിപ്ലോയർ ഓരോ ഘട്ടവും പരിശോധിക്കുന്നു. ഒന്ന് തെറ്റിയാൽ ജോലി അവിടെ നിൽക്കും, കാരണം ഇംഗ്ലീഷിലും മലയാളത്തിലും കാണിക്കും.
ഒരു അംഗീകാരം കൊണ്ട് ഒരിക്കൽ മാത്രമേ ഡിപ്ലോയ് നടക്കൂ.

### Which tool checks the signature

The `cryptography` package, pinned to the exact version `43.0.3` in `scripts/pf-requirements.txt` (the same version One's project
service pins). Everything else in the scripts is the Python standard library. If the package is missing the deployer refuses
(`crypto_unavailable`); it never skips the check. The job that holds the deploy key installs it by hash
(`pip --require-hashes --no-deps --only-binary :all:` from `scripts/pf-requirements.lock`, through `scripts/pf-install-deps.sh`). The lock must be generated
once, on a machine with network access (owner step 6); until then the deploy refuses and nothing is fetched.

### Rules the owner must keep

- Do not add required reviewers to the GitHub Environments `production`, `staging` or `pf-deploy`. The approval is One's. A second
  wait in GitHub can last up to 30 days, and One times a deploy out after 75 minutes (`PF_DEPLOY_TIMEOUT_MIN`, default 75, above the 65 minutes the three job caps add up to), so the late deploy would run with no valid
  state in One. (Malayalam: ഈ എൻവയോൺമെന്റുകളിൽ റിവ്യൂവർമാരെ ചേർക്കരുത്; അംഗീകാരം One-ന്റേതാണ്.)
- `.pf/probe.json` `expect_value` must contain `{sha}`, `{artifact_digest}` or `{deploy_id}`. A fixed text such as "Welcome" is also on the
  previous version, so the live check would pass on a deploy that did not land. The scripts refuse such a file (`probe_config_invalid`).
- `.pf/signers.json` takes only the keys of `signers.schema.json`; `require_signature` must be a true boolean. Anything else is
  refused (`signers_invalid`), so a typo can never switch the requirement off.
- Each key has its own scope: `PF_DEPLOY_KEY` (verify, backup, live_check, build_evidence, review_heads, only in the Environment
  `pf-deploy`), `PF_REVIEW_KEY` (review_heads only) and `PF_PREVIEW_KEY` (preview only). The last two are read by branch code, so
  never mint them wider and never reuse one as `PF_DEPLOY_KEY`.
- `build.yml` runs on every branch. The default branch, whatever its name, gets the artifact; other branches only the ancestry check. The
  build evidence is sent by `evidence.yml` after the build run finished and only for a green push of the default branch: One requires the
  run to be completed and successful, which a report inside the run itself can never be. `evidence.yml` checks out nothing of that run.
- A GitHub "Re-run failed jobs" or "Re-run all jobs" never deploys: the `deploy` and `report` jobs are skipped when the attempt is not 1, the
  verify step refuses, and One refuses a second verify of the same deploy. The owner asks for a new deploy in One.
- Every `uses:` line is a full commit sha with the version as a comment. Change one only through a reviewed pull request;
  `scripts/project-flow/check-template.sh` of One fails on a tag.
- `scripts/check-ruleset OWNER/REPO` must print `13 of 13 checks passed`. It also reads the environment branch policies: `pf-deploy`, `production` and `staging` must
  each be limited to exactly the default branch (no `*`, no `agent/*`; production and staging hold the host credentials), the rulesets must not exclude the default branch, and CODEOWNERS
  must cover `.pf/`, `.github/`, `scripts/`, `migrations/` and the three lockfiles.

### Publishing the template repository (owner step)

`scripts/project-flow/new-project-repo.sh` uses `gh repo create --template`, which copies the ROOT of a GitHub template repository.
So `OWNER/TEMPLATE_REPO` must be a repository marked "Template repository" whose root holds the content of `tools/project-template`
(`CODEOWNERS`, `.github/`, `scripts/`, `.pf/` at the top level). Publish it from the One repository by copying that folder into
the template repository and keep the two in step; `PF_TEMPLATE_REPO` (or `--template`) names it. Malayalam: ടെംപ്ലേറ്റ് റിപ്പോയുടെ
റൂട്ടിൽ tools/project-template-ന്റെ ഉള്ളടക്കം വേണം; അത് പ്രസിദ്ധീകരിക്കേണ്ടത് ഉടമയാണ്.

## Names (GitHub)

| Name | Where | Value |
|---|---|---|
| `PF_DEPLOY_KEY` | secret of the Environment `pf-deploy` | a `pfd_` key with the scopes `verify`, `backup`, `live_check`, `build_evidence`, `review_heads` |
| `PF_REVIEW_KEY` | repository secret | a `pfd_` key with the scope `review_heads` only (agent branches) |
| `PF_PREVIEW_KEY` | repository secret | a `pfd_` key with the scope `preview` only |
| `PF_ONE_URL` | repository variable | the base address of One's gateway, for example `https://one.example.com` (https only) |
| `PF_REQUIRE_PASSKEY` | repository variable | `1` once the first signer is committed |
| `pf-deploy`, `production`, `staging` | Environments | `pf-deploy` limited to the default branch; the other two hold the host credentials |

The scripts call One at `PF_ONE_URL` + `/project/flow/deployer/...`. A key is shown once when minted; keys expire after 90 days.

## Owner steps (nothing here is automatic)

1. Create the repository with `scripts/project-flow/new-project-repo.sh` of the One repo (it prints the commands first; add `--apply` to run them).
2. Mint the three keys in One, then store them with `gh secret set` (the key is typed or piped, never put in a file or a message).
3. Replace the three PROJECT hooks, `.pf/probe.json` and `.pf/backup.json`.
4. Add the first signer: In One, enrol a passkey, open `GET /flow/passkeys/signers-file`, put the result in `.pf/signers.json` through a pull
   request that you review, then set `PF_REQUIRE_PASSKEY` to `1`.
5. Run `scripts/check-ruleset OWNER/REPO` until it prints `N of N checks passed`.
6. Generate the hash lock: `pip install pip-tools && pip-compile --generate-hashes --allow-unsafe --strip-extras scripts/pf-requirements.txt -o scripts/pf-requirements.lock`, review it in a pull request. Check the shas of the three actions (`actions/checkout`, `actions/setup-python`, `actions/upload-artifact`) against their release pages.
7. Rehearse on a project that is not production: request, approve, wait 10 seconds, confirm, dispatch, live-check green, rollback.

Malayalam: ആദ്യ ഒപ്പിടുന്നയാളെ ചേർത്ത ശേഷം മാത്രം `PF_REQUIRE_PASSKEY` 1 ആക്കുക. ലൈവ് പ്രോജക്ടിൽ പരീക്ഷിക്കരുത്.

## Rollback

A rollback is a separate approval for an earlier commit, inside 7 days of the deploy (One refuses later). The artifact stays 30 days.
The same workflow and the same checks run. If the rollback fails, the project stays on the version that was live.

## Previews

`preview.yml` builds a branch with `scripts/pf-build.sh` and uploads `dist/` (with `index.html` at its root) to the preview origin:
reserve, upload with an upload token (valid 15 minutes, reusable until then), post the page address `<origin>/p/<preview id>/`. The upload token and the key are
never printed. Previews are static only. Malayalam: പ്രിവ്യൂ സ്റ്റാറ്റിക് പേജുകൾക്ക് മാത്രം.

## Where this differs from the plain reading of the contract

- The signature check runs after the artifact is downloaded, because the statement must name the digest computed from the file.
- The `target` of the statement is compared with One's answer, and the `deploy` job's Environment is set from that answer, so the
  host credentials used are those of the target that was signed.
- A rollback to a commit whose `.pf/signers.json` differs from the default branch copy is refused (`signers_differ`). Keep the file
  unchanged, or approve a rollback only to commits after the last signers change.
