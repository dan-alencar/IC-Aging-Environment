# Verifica a integridade do projeto Quartus VERSIONADO (max10_aging_port.qpf / revisao max10_aging_top).
# O projeto NAO e mais gerado do zero: o .qpf/.qsf ja estao no git (com a trava de posicionamento do C8).
# Este script so confere que ele esta coerente, sem compilar:
#   - todos os arquivos referenciados no .qsf existem;
#   - dispositivo 10M50DAF484C7G e topo max10_aging_top;
#   - SignalTap desligado (relatorio, item de reprodutibilidade);
#   - nenhum caminho absoluto no .qsf (o projeto precisa abrir em qualquer maquina);
#   - bloco "sensor placement" presente (C8).
# Uso (a partir de hdl/):  quartus_sh -t scripts/create_project.tcl
set proj  max10_aging_port
set rev   max10_aging_top
set fails 0
proc bad {msg} { global fails; puts "FALHA: $msg"; incr fails }

if {![file exists $proj.qpf]} { bad "$proj.qpf nao encontrado (rode a partir de hdl/)"; exit 1 }
if {![file exists $rev.qsf]}  { bad "$rev.qsf nao encontrado"; exit 1 }

set fh [open $rev.qsf r]; set qsf [read $fh]; close $fh
set lines [split $qsf "\n"]

set has_dev 0; set has_top 0; set tap_on 0; set has_lock 0; set nfiles 0
foreach l $lines {
    set l [string trim $l]
    if {[regexp {^set_global_assignment -name DEVICE (\S+)} $l -> v]}           { if {$v eq "10M50DAF484C7G"} {set has_dev 1} else {bad "DEVICE = $v (esperado 10M50DAF484C7G)"} }
    if {[regexp {^set_global_assignment -name TOP_LEVEL_ENTITY (\S+)} $l -> v]} { if {$v eq $rev} {set has_top 1} else {bad "TOP_LEVEL_ENTITY = $v (esperado $rev)"} }
    if {[regexp {^set_global_assignment -name ENABLE_SIGNALTAP ON} $l]}          { set tap_on 1 }
    if {[regexp {BEGIN sensor placement} $l]}                                   { set has_lock 1 }
    if {[regexp {^set_global_assignment -name (SYSTEMVERILOG_FILE|VERILOG_FILE|VHDL_FILE|QIP_FILE|SDC_FILE|MIF_FILE|SIP_FILE) (\S+)} $l -> kind f]} {
        incr nfiles
        if {[regexp {^([A-Za-z]:|/|\\)} $f]} { bad "caminho absoluto no .qsf: $f" }
        if {![file exists $f]} { bad "arquivo referenciado nao existe: $f" }
    }
}
if {!$has_dev}  { bad "DEVICE nao definido" }
if {!$has_top}  { bad "TOP_LEVEL_ENTITY nao definido" }
if {$tap_on}    { bad "ENABLE_SIGNALTAP esta ON (deve ficar OFF no projeto versionado)" }
if {!$has_lock} { bad "bloco 'sensor placement' (trava do C8) ausente no .qsf" }

puts "Arquivos de projeto conferidos: $nfiles"
puts "Dispositivo/topo/SignalTap/trava: [expr {$has_dev && $has_top && !$tap_on && $has_lock ? {OK} : {com problema}}]"
if {$fails > 0} { puts "RESULTADO: FALHOU ($fails problema(s))"; exit 1 }
puts "RESULTADO: OK"
