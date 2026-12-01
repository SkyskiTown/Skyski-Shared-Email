#!/usr/bin/env bash
set -euo pipefail
base=09e36494d6d400661d2d4951fc9face7af0a7855
target=d3607513a4ba1cdbebe159087a828689b5302798
bundle=$(mktemp)
trap 'rm -f "$bundle"' EXIT
cat import/part-0{1,2,3,4,5,6} > "$bundle"
printf '%s  %s\n' 40ac365efbc3ecc3e2ce2fe6a227f833c7ccc762eafd3f40aae4d507e13467ac "$bundle" | sha256sum --check --strict
git bundle verify "$bundle"
git fetch --no-tags "$bundle" HEAD:refs/heads/verified-docs
test "$(git rev-parse verified-docs)" = "$target"
test "$(git rev-parse verified-docs^)" = "$base"
test "$(git ls-remote origin refs/heads/develop | cut -f1)" = "$base"
git checkout --detach "$target"
python scripts/build_packages.py
git config user.name "Skyski Development"
git config user.email "skyski@users.noreply.github.com"
git add packages/Skyski-Shared-Email-v0.9.4-Windows.zip packages/Skyski-Shared-Email-v0.9.4-Linux-Docker.zip
git commit -m "build: include Windows and Linux Docker deployment archives"
git push origin HEAD:refs/heads/develop
test "$(git ls-remote origin refs/heads/develop | cut -f1)" = "$(git rev-parse HEAD)"
echo "Verified deployment commit: $(git rev-parse HEAD)"
