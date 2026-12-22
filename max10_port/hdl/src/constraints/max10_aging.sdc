## ============================================================================
## Restricoes de timing (SDC) de max10_aging_top
##
## Clock de entrada clk50 (50 MHz) e clocks da PLL derivados (c0 = sys_clk,
## c1 = psclk, c2 = catcher_clk). Resumo do que e restringido e POR QUE:
##   - FF_sys/FF_ps -> XOR -> FF_alarm : set_max_delay 1,500 ns (C3). O XOR
##     precisa assentar antes do catcher amostrar (fase fixa c = 2,5 ns).
##   - launch -> FF_sys (c0 -> c0)     : analisado de verdade (NAO e false path).
##     E o atraso da cadeia: a leitura so e valida se a cadeia fecha em 1 periodo
##     (200 ns) em psclk = sys_clk. O slack deste caminho da o atraso estimado
##     (atraso ~ T - slack; scripts/sta_chain_delay.py).
##   - launch -> FF_psclk (c0 -> c1)   : false path. psclk e deslocado em tempo
##     real, a analise estatica so ve a fase 0 e nao representa nada.
##   - clk[2] <-> clk50                : false path. Travessia assincrona do alarm,
##     sincronizada por FFs em HDL (alarm_filter + 2 FFs no scc_controller).
## ============================================================================

# Clock de entrada: MAX10_CLK1_50, 50 MHz (periodo de 20 ns)
create_clock -name clk50 -period 20.000 [get_ports {clk50}]

# ADC_CLK_10: 10 MHz, alimenta so a PLL do ADC de temperatura
create_clock -name clk_10 -period 100.000 [get_ports {adc_clk_10}]

# Deriva automaticamente os clocks de saida da PLL (c0, c1, c2) a partir
# da definicao acima
derive_pll_clocks

# Calcula a incerteza de clock (jitter/skew) automaticamente
derive_clock_uncertainty

# C3 -- Caminho interno do sensor: FF_sys_clk / FF_psclk -> XOR -> FF_alarm
# (catcher_clk, fase FIXA c = 2,5 ns = 26 passos de 96,154 ps).
#
# ANTES: set_false_path clk[0]->clk[2] e clk[1]->clk[2], que escondia do STA um
# caminho que PRECISA fechar: o XOR tem de assentar antes do catcher amostrar.
# Como psclk e deslocado em tempo real, a relacao de fase estatica entre clk[1]
# e clk[2] nao representa nada; so o ATRASO DE DADOS importa.
#
# AGORA (restricao do relatorio de revisao, C3 item 3): o XOR precisa estar
# estavel antes do catcher (c), com folga. 1,500 ns = c (2,5 ns) - 1,0 ns.
# CONFERIR no relatorio do Timing Analyzer que este caminho fecha. Se der slack
# negativo, nao relaxe o numero as cegas: veja o atraso real e decida entre
# aproximar os 3 FFs (LOCATION) ou subir c em multiplos de 96,154 ps
# (c tem que continuar menor que o MENOR atraso da cadeia, o do corner rapido: 13 ns no build c6c7).
set_max_delay -from [get_registers {*ff_sys_clk_q* *ff_psclk_q*}] -to [get_registers {*ff_alarm_q*}] 1.500

# Travessia assincrona do sinal alarm: catcher_clk (clk[2], saida da PLL)
# <-> scanclk/clk50 (dominio do scc_controller). Ja sincronizada em HDL
# por duplo flip-flop; mantida por seguranca, ainda que nao fosse a
# causa da violacao reportada.
set_false_path -from [get_clocks {u_aging_pll|altpll_component|auto_generated|pll1|clk[2]}] -to [get_clocks {clk50}]
set_false_path -from [get_clocks {clk50}] -to [get_clocks {u_aging_pll|altpll_component|auto_generated|pll1|clk[2]}]

# Caminho launch -> critical_path_chain (50 LUTs) -> FF_psclk:
# este lado NAO pode ser analisado estaticamente, pois psclk e
# deslocado em tempo real via phasestep (a analise estatica so enxerga
# a fase inicial, 0 graus, definida em tempo de compilacao).
set_false_path -from [get_registers {*launch*}] -to [get_registers {*ff_psclk_q*}]

# Lado launch -> FF_sys_clk_q: SEM false path, de proposito (Secao II-A do artigo
# de referencia). Em psclk = sys_clk (fase 0, calibracao inicial) o alarme NAO
# deve disparar, entao o caminho critico precisa terminar DENTRO de um periodo
# de clock, com slack positivo. Alem disso, sem restricao real o Fitter nao teria
# incentivo para aproximar as LUTs da cadeia, e o roteamento entre elas domina o
# atraso. O slack deste caminho (clk[0]) e a medida de atraso usada em
# scripts/sta_chain_delay.py e na comparacao entre builds (C8).
