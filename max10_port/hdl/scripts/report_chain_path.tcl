# Gera o relatorio de caminho launch -> FF_sys (corner Slow 85C) para o comparador c8_compare.py.
# Uso (pasta max10_port/hdl):  quartus_sta -t scripts/report_chain_path.tcl <rotulo>
# Saida: output_files/path_<rotulo>.txt
set label [lindex $quartus(args) 0]
if {$label eq ""} { set label "build" }
project_open max10_aging_port -revision max10_aging_top
create_timing_netlist -model slow
read_sdc
update_timing_netlist
report_timing -setup -npaths 1 -to [get_registers {*ff_sys_clk_q*}] -detail full_path -file output_files/path_${label}.txt
delete_timing_netlist
project_close
