#!/usr/bin/env bash
# PROJECT HOOK: put the verified site on the host. Red on purpose until replaced.
#   bash scripts/pf-deploy-apply.sh <site-dir> <target> <kind> <sha>
# Runs in the deploy job, from the TRUSTED checkout, inside the GitHub Environment named like the target (its secrets are the host
# credentials). <site-dir> holds the artifact that was approved and hash-checked. <kind> is deploy or rollback. Describe the real path in
# DEPLOY-TRUTH.md section 1.
set -euo pipefail
echo "REPLACE scripts/pf-deploy-apply.sh with the real deploy command; a stub must not pass / യഥാർത്ഥ ഡിപ്ലോയ് കമാൻഡ് ചേർക്കുക" >&2
exit 1
