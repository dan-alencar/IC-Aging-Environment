# Le slack e temperatura do nucleo JUNTOS pelo cabo USB (nao precisa de ESP32/UART).
# Uso, a partir de hdl/:   quartus_stp -t scripts/medir.tcl NOME      (Ctrl+C para parar)
# Grava em NOME.csv (padrao: medicao.csv) uma linha por janela de 256 medidas (~1 s).
set PASSO_PS 96.154
# Tabela: MAX 10 ADC User Guide (Temperature Measurement Code Conversion)
set tabela {20 3688 25 3677 30 3666 35 3656 40 3643 45 3636 50 3625 55 3610 60 3595 65 3590 70 3576 75 3561 80 3550 85 3542}

proc code2temp {c} {
    global tabela
    set n [expr {[llength $tabela] / 2}]
    for {set i 0} {$i < $n - 1} {incr i} {
        lassign [lrange $tabela [expr {2*$i}] [expr {2*$i+3}]] t0 c0 t1 c1
        if {$c >= $c1 || $i == $n - 2} {
            return [expr {$t0 + ($c0 - $c) * double($t1 - $t0) / ($c0 - $c1)}]
        }
    }
}

# 19 digitos hex -> janela n_valid soma temp step_err estado
proc decodificar {h} {
    set h [string trim $h]
    set h "[string repeat 0 [expr {19 - [string length $h]}]]$h"
    set r {}
    foreach {a b} {0 1 2 4 5 10 11 14 15 16 17 18} { scan [string range $h $a $b] %x v; lappend r $v }
    return $r
}

proc achar_placa {} {
    foreach hw [get_hardware_names] {
        foreach dev [get_device_names -hardware_name $hw] {
            if {[catch {get_insystem_source_probe_instance_info -device_name $dev -hardware_name $hw} info]} continue
            foreach inst $info {
                if {[lindex $inst 3] eq "SLCK"} { return [list $hw $dev [lindex $inst 0]] }
            }
        }
    }
    error "Sonda SLCK nao encontrada: confira o cabo USB e se o .sof com temperatura foi gravado."
}

proc principal {nome} {
    global PASSO_PS
    lassign [achar_placa] hw dev idx
    puts "Placa: $hw / $dev   ->  $nome.csv"
    start_insystem_source_probe -device_name $dev -hardware_name $hw
    set novo [expr {![file exists $nome.csv]}]
    set f [open $nome.csv a]
    if {$novo} { puts $f "data_hora,temp_nucleo_c,slack_passos,slack_ns,n_validas,step_err,lock,flags,codigo_adc" }
    set ultima -1
    set parado 0
    while {1} {
        lassign [decodificar [read_probe_data -instance_index $idx -value_in_hex]] jan nv soma temp serr est
        if {$jan == $ultima || ($ultima == -1 && $jan == 0)} {
            after 200
            if {[incr parado] % 25 == 0} { puts "sem medida nova ha [expr {$parado/5}] s (KEY0 apertado? PLL sem lock?)" }
            continue
        }
        # a primeira leitura pode ser antiga: so serve de referencia
        set primeira [expr {$ultima == -1}]
        set ultima $jan
        set parado 0
        if {$primeira} continue
        set agora [clock format [clock seconds] -format "%Y-%m-%d %H:%M:%S"]
        set lock [expr {$est >> 7}]
        set flags [expr {$est & 63}]
        if {$temp == 0} { puts "$agora  ADC de temperatura ainda sem leitura"; continue }
        set cod [expr {$temp / 16.0}]
        set t [code2temp $cod]
        if {$nv == 0} {
            puts [format "%s  T=%.1f C  SLACK INVALIDO (flags=%d lock=%d)%s" $agora $t $flags $lock [expr {$t >= 80 ? "  <<< PARE DE AQUECER" : ""}]]
            puts $f [format "%s,%.2f,,,0,%d,%d,%d,%.2f" $agora $t $serr $lock $flags $cod]
        } else {
            set k [expr {double($soma) / $nv}]
            set ns [expr {$k * $PASSO_PS / 1000.0}]
            puts [format "%s  T=%.1f C  slack=%.2f passos = %.3f ns  (%d/256 validas)%s" $agora $t $k $ns $nv \
                [expr {$t >= 80 ? "  <<< PARE DE AQUECER" : ""}]]
            puts $f [format "%s,%.2f,%.3f,%.4f,%d,%d,%d,%d,%.2f" $agora $t $k $ns $nv $serr $lock $flags $cod]
        }
        flush $f
        after 200
    }
}
if {![info exists ::teste]} {
    global quartus
    set nome medicao
    if {[info exists quartus(args)] && [llength $quartus(args)] > 0} { set nome [lindex $quartus(args) 0] }
    principal $nome
}
