#!/usr/bin/env bash
# Confere a integridade do projeto Quartus versionado (nao compila). Ver create_project.tcl.
#   bash scripts/create_project.sh
# Quartus: QUARTUS_BIN (pasta ou executavel), PATH, ou C:\altera_lite\25.1std (visto do WSL).
set -uo pipefail
HDL="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
find_quartus() {
  local d n
  if [ -n "${QUARTUS_BIN:-}" ]; then
    if [ -d "$QUARTUS_BIN" ]; then for n in quartus_sh quartus_sh.exe; do [ -x "$QUARTUS_BIN/$n" ] && { echo "$QUARTUS_BIN/$n"; return; }; done
    else echo "$QUARTUS_BIN"; return; fi
  fi
  for n in quartus_sh quartus_sh.exe; do command -v "$n" 2>/dev/null && return; done
  for d in /mnt/c/altera_lite/25.1std/quartus/bin64; do [ -x "$d/quartus_sh.exe" ] && { echo "$d/quartus_sh.exe"; return; }; done
}
Q="$(find_quartus)"
[ -n "$Q" ] || { echo "quartus_sh nao encontrado. Defina QUARTUS_BIN (pasta bin64) ou ponha o Quartus no PATH." >&2; exit 127; }
cd "$HDL" && "$Q" -t scripts/create_project.tcl 2>&1 | tr -d '\r' | grep -v "^Info\|^Quartus Prime\|^Copyright\|^Your use\|^the Intel\|^and sold\|^Intel\|^agreement\|^verbatim\|^applicable\|^without\|^Warning: .*license"
exit "${PIPESTATUS[0]}"
