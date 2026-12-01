#!/usr/bin/env bash
set -euo pipefail
bundle="$PWD/Skyski-Shared-Email.bundle"
interval=${IMPORT_INTERVAL_SECONDS:-300}
bootstrap=ccf5c993720793c169bba5fbe74554d7546fe356
versions=(v0.1.0 v0.2.0 v0.3.0 v0.4.0 v0.5.0 v0.6.0 v0.7.0 v0.8.0 v0.9.0 v0.9.1 v0.9.2 v0.9.3)
printf '%s  %s\n' 5c6eb16d9867bcdf1cac380d8fe30bf7066f04116bc15ac40c6f55f823765b38 "$bundle" | sha256sum --check --strict
git bundle verify "$bundle"
git fetch --no-tags "$bundle" 'refs/tags/v0.*:refs/tags/v0.*'
remote_ref() { git ls-remote --refs origin "$1" | awk 'NR==1 {print $1}'; }
main=$(remote_ref refs/heads/main)
develop=$(remote_ref refs/heads/develop)
last=''
start=0
for i in "${!versions[@]}"; do
  tag=${versions[i]}
  sha=$(git rev-parse "refs/tags/$tag^{commit}")
  if [[ -n "$last" ]]; then git merge-base --is-ancestor "$last" "$sha"; fi
  last=$sha
  remote_tag=$(remote_ref "refs/tags/$tag")
  if [[ -n "$remote_tag" ]]; then
    [[ "$remote_tag" == "$sha" && "$start" == "$i" ]] || { echo "Unexpected tag $tag"; exit 1; }
    start=$((start+1))
  fi
done
if (( start == 0 )); then
  [[ "$main" == "$bootstrap" && -z "$develop" ]] || { echo 'Unexpected initial branch heads'; exit 1; }
else
  prev=$(git rev-parse "refs/tags/${versions[start-1]}^{commit}")
  [[ "$main" == "$prev" && "$develop" == "$prev" ]] || { echo 'Branch heads no longer match published history'; exit 1; }
fi
if (( start == ${#versions[@]} )); then echo 'All versions already published'; exit 0; fi
if (( start > 0 )); then sleep "$interval"; fi
for ((i=start;i<${#versions[@]};i++)); do
  tag=${versions[i]}
  sha=$(git rev-parse "refs/tags/$tag^{commit}")
  [[ $(remote_ref refs/heads/main) == "$main" && $(remote_ref refs/heads/develop) == "$develop" && -z $(remote_ref "refs/tags/$tag") ]] || { echo 'Remote changed; stopping safely'; exit 1; }
  git push --atomic --force-with-lease="refs/heads/main:$main" --force-with-lease="refs/heads/develop:$develop" origin "$sha:refs/heads/main" "$sha:refs/heads/develop" "refs/tags/$tag:refs/tags/$tag"
  [[ $(remote_ref refs/heads/main) == "$sha" && $(remote_ref refs/heads/develop) == "$sha" && $(remote_ref "refs/tags/$tag") == "$sha" ]] || { echo 'Remote verification failed'; exit 1; }
  printf 'Published and verified %s %s at %s UTC\n' "$tag" "$sha" "$(date -u '+%Y-%m-%d %H:%M:%S')"
  main=$sha
  develop=$sha
  if (( i+1 < ${#versions[@]} )); then sleep "$interval"; fi
done
