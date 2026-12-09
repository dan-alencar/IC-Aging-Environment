#!/usr/bin/env bash
# Compila o projeto VERSIONADO (hdl/max10_aging_port.qpf, revisao max10_aging_top) e verifica o resultado (relatorio C1).
#
#   bash scripts/build_bitstream.sh                 # compila e verifica
#   bash scripts/build_bitstream.sh --bitstream     # idem e guarda o .sof em hdl/bitstreams/ com o hash do commit
#   bash scripts/build_bitstream.sh --check-only    # NAO compila: so verifica o que ja esta em output_files/
#
# Verificacoes (qualquer falha => codigo de saida 1):
#   1. Versao do Quartus = a fixada no README (25.1std.0 Build 1129); outra versao so com --allow-other-version.
#   2. map.rpt SEM "Stuck at GND/VCC" em registradores de scc_controller, alarm_filter, critical_path_chain, aging_sensor_core
#      (sintoma do build quebrado de 06/10: o controlador inteiro virava constante).
#   3. sta.summary SEM folga negativa em nenhum corner/clock.
#   4. .sof existe.
# Quartus: QUARTUS_BIN (pasta ou executavel), ou quartus_sh/quartus_sh.exe no PATH, ou C:\altera_lite\25.1std (visto do WSL).
set -uo pipefail

HDL="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJECT="max10_aging_port"; REVISION="max10_aging_top"
PINNED="25.1std.0 Build 1129"
DO_COMPILE=1; DO_BITSTREAM=0; ALLOW_OTHER=0; ALLOW_DIRTY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --check-only) DO_COMPILE=0 ;;
    --bitstream) DO_BITSTREAM=1 ;;
    --allow-other-version) ALLOW_OTHER=1 ;;
    --allow-dirty) ALLOW_DIRTY=1 ;;
    --revision) REVISION="$2"; shift ;;
    -h|--help) sed -n '2,14p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) echo "argumento desconhecido: $1" >&2; exit 2 ;;
  esac; shift
done
cd "$HDL"
OUT="output_files"
fail=0; err() { echo "FALHA: $*" >&2; fail=1; }

find_quartus() {
  local d n
  if [ -n "${QUARTUS_BIN:-}" ]; then
    if [ -d "$QUARTUS_BIN" ]; then for n in quartus_sh quartus_sh.exe; do [ -x "$QUARTUS_BIN/$n" ] && { echo "$QUARTUS_BIN/$n"; return; }; done
    else echo "$QUARTUS_BIN"; return; fi
  fi
  for n in quartus_sh quartus_sh.exe; do command -v "$n" 2>/dev/null && return; done
  for d in /mnt/c/altera_lite/25.1std/quartus/bin64; do [ -x "$d/quartus_sh.exe" ] && { echo "$d/quartus_sh.exe"; return; }; done
}

QV="(nao consultada: --check-only)"
if [ $DO_COMPILE -eq 1 ]; then
  Q="$(find_quartus)"
  [ -n "$Q" ] || { echo "quartus_sh nao encontrado. Defina QUARTUS_BIN (pasta bin64 do Quartus) ou ponha o Quartus no PATH." >&2; exit 127; }
  QV="$("$Q" --version 2>&1 | tr -d '\r' | grep -m1 "Version")"
  echo "Quartus: $QV"
  if ! echo "$QV" | grep -q "$PINNED"; then
    if [ $ALLOW_OTHER -eq 1 ]; then echo "AVISO: versao diferente de '$PINNED' (--allow-other-version)."
    else err "versao do Quartus diferente da fixada ('$PINNED'). Mudancas de versao do Fitter invalidam comparacoes. Use --allow-other-version se for de proposito."; fi
  fi
  [ $fail -eq 0 ] || exit 1
  rm -f "$OUT/$REVISION.sta.summary" "$OUT/$REVISION.sof"      # nao confundir com resultado antigo
  echo "Compilando $PROJECT ($REVISION) ..."
  "$Q" --flow compile "$PROJECT" -c "$REVISION" || { echo "FALHA: compilacao terminou com erro." >&2; exit 1; }
fi

MAP="$OUT/$REVISION.map.rpt"; STA="$OUT/$REVISION.sta.summary"; SOF="$OUT/$REVISION.sof"
for f in "$MAP" "$STA" "$SOF"; do [ -f "$f" ] || err "arquivo ausente: $f (compile antes, ou use sem --check-only)"; done
[ $fail -eq 0 ] || exit 1

# 2. controlador/sensor virando constante
BAD="$(tr -d '\r' < "$MAP" | grep -i "stuck at" | grep -E "scc_controller|alarm_filter|critical_path_chain|aging_sensor_core")"
if [ -n "$BAD" ]; then err "registradores do controlador/sensor 'Stuck at GND/VCC' no map.rpt (build quebrado):"; echo "$BAD" | head -5 >&2
else echo "OK  map.rpt: nenhum registrador do controlador/sensor preso em GND/VCC."; fi

# 3. folgas negativas
NEG="$(tr -d '\r' < "$STA" | awk '/^Type/{t=$0} /^Slack/{ if ($3+0 < 0) print t "  =>  " $3 }')"
if [ -n "$NEG" ]; then err "folga negativa em:"; echo "$NEG" >&2; else echo "OK  sta.summary: todas as folgas >= 0."; fi

# resumo
S2="$(tr -d '\r' < "$STA" | awk '/^Type/{t=$0} /^Slack/{ if (t ~ /Slow 1200mV 85C Model Setup/ && t ~ /clk\[2\]/) print $3 }')"
S0="$(tr -d '\r' < "$STA" | awk '/^Type/{t=$0} /^Slack/{ if (t ~ /Slow 1200mV 85C Model Setup/ && t ~ /clk\[0\]/) print $3 }')"
D="$(awk -v s="${S0:-0}" 'BEGIN{printf "%.3f", 200 - s}')"
echo "    setup clk[2] (slow 85C): ${S2:-?} ns | atraso da cadeia (T - folga clk[0]): $D ns"
SUM="$(sha256sum "$SOF" | cut -c1-16)"; echo "    .sof sha256: ${SUM}..."

[ $fail -eq 0 ] || { echo "RESULTADO: FALHOU" >&2; exit 1; }

if [ $DO_BITSTREAM -eq 1 ]; then
  GITH="$(git -C "$HDL" rev-parse --short HEAD 2>/dev/null || echo semgit)"
  DIRTY="$(git -C "$HDL" status --porcelain -- src aging_pll.v aging_pll.qip "$REVISION.qsf" "$PROJECT.qpf" 2>/dev/null)"
  TAG="$GITH"
  if [ -n "$DIRTY" ]; then
    [ $ALLOW_DIRTY -eq 1 ] || { echo "FALHA: ha mudancas nao commitadas nas fontes (o hash nao identificaria o circuito). Commite, ou use --allow-dirty." >&2; echo "$DIRTY" | head -5 >&2; exit 1; }
    TAG="$GITH-dirty"
  fi
  mkdir -p bitstreams
  cp "$SOF" "bitstreams/${REVISION}_${TAG}.sof"
  { echo "arquivo:  ${REVISION}_${TAG}.sof"; echo "commit:   $TAG"; echo "data:     $(date '+%Y-%m-%d %H:%M:%S')"
    echo "quartus:  $QV"; echo "sha256:   $(sha256sum "$SOF" | cut -d' ' -f1)"
    echo "setup clk[2] slow85C: ${S2:-?} ns | atraso da cadeia (STA 85C): $D ns"; } > "bitstreams/${REVISION}_${TAG}.txt"
  echo "Bitstream guardado: bitstreams/${REVISION}_${TAG}.sof (+ .txt)"
fi
echo "RESULTADO: OK"
