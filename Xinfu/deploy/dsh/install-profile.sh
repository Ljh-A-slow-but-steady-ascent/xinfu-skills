#!/usr/bin/env bash
set -euo pipefail

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
dsh_bin=${XINFU_DSH_BIN:-"$repo/.local/web/bin/dsh"}
bundle="$repo/deploy/dsh/xinfu-clinical"
export DSH_HOME=${XINFU_DSH_HOME:-"$repo/data/dsh"}
umask 077
mkdir -p "$DSH_HOME"
if [[ $("$dsh_bin" --version) != 0.2.2-rc.2 ]]; then
  echo 'Xinfu requires dsh 0.2.2-rc.2.' >&2
  exit 1
fi
for profile in xinfu-clinical xinfu-general; do
  profile_dir="$DSH_HOME/profiles/$profile"
  if [[ ! -f "$profile_dir/package.json" ]]; then
    "$dsh_bin" --profile "$profile" --from-default-profile sdk-minimal --dump-default-config >/dev/null
  fi
  installed="$profile_dir/node_modules/xinfu-clinical-bundle/package.json"
  if [[ -f "$installed" ]] && ! cmp -s "$bundle/package.json" "$installed"; then
    "$dsh_bin" plugin --profile "$profile" remove xinfu-clinical-bundle
  fi
  if [[ ! -f "$installed" ]]; then
    "$dsh_bin" plugin --profile "$profile" add "file:$bundle"
  fi
  if [[ "$profile" == xinfu-general ]]; then
    install -m 600 "$repo/deploy/dsh/xinfu-general/cordis.patch.yml" "$profile_dir/cordis.patch.yml"
  fi
  "$dsh_bin" --profile "$profile" --dump-config >/dev/null
done
