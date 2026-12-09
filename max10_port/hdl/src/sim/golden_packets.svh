// GERADO por scripts/gen_golden_packets.py -- NAO edite a mao.
// Vetores de referencia do pacote UART v2; bytes esperados vem do codificador do host (Python).
localparam integer NV = 15;
reg [15:0] v_seq, v_cnt, v_tsd; reg [7:0] v_step_err;
reg v_valid, v_sat, v_org, v_to, v_lost, v_cal, v_alarm, v_lock;
reg [119:0] v_exp;   // byte 0 em [7:0] ... byte 14 em [119:112]
task load_vec(input integer i);
    begin case (i)
        0: begin // medida tipica
            v_seq=16'd1; v_cnt=16'd1900; v_tsd=16'd0; v_step_err=8'd0;
            v_valid=1; v_sat=0; v_org=0; v_to=0; v_lost=0; v_cal=1; v_alarm=0; v_lock=1;
            v_exp=120'hc94b0000258f0051076c0001025aa5;
        end
        1: begin // alarm=1
            v_seq=16'd2; v_cnt=16'd1870; v_tsd=16'd0; v_step_err=8'd0;
            v_valid=1; v_sat=0; v_org=0; v_to=0; v_lost=0; v_cal=1; v_alarm=1; v_lock=1;
            v_exp=120'h4f390000258f0059074e0002025aa5;
        end
        2: begin // saturada: valid=0 sat=1
            v_seq=16'd3; v_cnt=16'd2054; v_tsd=16'd0; v_step_err=8'd0;
            v_valid=0; v_sat=1; v_org=0; v_to=0; v_lost=0; v_cal=1; v_alarm=0; v_lock=1;
            v_exp=120'h67930000258f005208060003025aa5;
        end
        3: begin // alarme na origem -> fora_de_faixa
            v_seq=16'd4; v_cnt=16'd0; v_tsd=16'd0; v_step_err=8'd0;
            v_valid=0; v_sat=0; v_org=1; v_to=0; v_lost=0; v_cal=1; v_alarm=1; v_lock=1;
            v_exp=120'h792a0000258f005c00000004025aa5;
        end
        4: begin // timeout -> fora_de_faixa
            v_seq=16'd5; v_cnt=16'd2080; v_tsd=16'd0; v_step_err=8'd0;
            v_valid=0; v_sat=0; v_org=0; v_to=1; v_lost=0; v_cal=1; v_alarm=0; v_lock=1;
            v_exp=120'h2cf10000258f005408200005025aa5;
        end
        5: begin // pll_lost
            v_seq=16'd6; v_cnt=16'd1900; v_tsd=16'd0; v_step_err=8'd0;
            v_valid=1; v_sat=0; v_org=0; v_to=0; v_lost=1; v_cal=1; v_alarm=0; v_lock=1;
            v_exp=120'h73fd0000258f0071076c0006025aa5;
        end
        6: begin // calibrated=0
            v_seq=16'd7; v_cnt=16'd1900; v_tsd=16'd0; v_step_err=8'd0;
            v_valid=1; v_sat=0; v_org=0; v_to=0; v_lost=0; v_cal=0; v_alarm=0; v_lock=1;
            v_exp=120'h16a50000258f0011076c0007025aa5;
        end
        7: begin // lock=0
            v_seq=16'd8; v_cnt=16'd1900; v_tsd=16'd0; v_step_err=8'd0;
            v_valid=1; v_sat=0; v_org=0; v_to=0; v_lost=0; v_cal=1; v_alarm=0; v_lock=0;
            v_exp=120'h76990000258f0041076c0008025aa5;
        end
        8: begin // step_err saturado
            v_seq=16'd9; v_cnt=16'd1900; v_tsd=16'd0; v_step_err=8'd255;
            v_valid=1; v_sat=0; v_org=0; v_to=0; v_lost=0; v_cal=1; v_alarm=0; v_lock=1;
            v_exp=120'h37de0000258fff51076c0009025aa5;
        end
        9: begin // A5 5A dentro da carga util (count)
            v_seq=16'd10; v_cnt=16'd42330; v_tsd=16'd0; v_step_err=8'd0;
            v_valid=1; v_sat=0; v_org=0; v_to=0; v_lost=0; v_cal=1; v_alarm=0; v_lock=1;
            v_exp=120'hd83a0000258f0051a55a000a025aa5;
        end
        10: begin // A5 5A dentro da carga util (seq)
            v_seq=16'd42330; v_cnt=16'd1900; v_tsd=16'd0; v_step_err=8'd0;
            v_valid=1; v_sat=0; v_org=0; v_to=0; v_lost=0; v_cal=1; v_alarm=0; v_lock=1;
            v_exp=120'h3afe0000258f0051076ca55a025aa5;
        end
        11: begin // A5 5A dentro da carga util (tsd)
            v_seq=16'd11; v_cnt=16'd1900; v_tsd=16'd42330; v_step_err=8'd0;
            v_valid=1; v_sat=0; v_org=0; v_to=0; v_lost=0; v_cal=1; v_alarm=0; v_lock=1;
            v_exp=120'h3291a55a258f0051076c000b025aa5;
        end
        12: begin // tudo em 1 (seq maximo)
            v_seq=16'd65535; v_cnt=16'd65535; v_tsd=16'd65535; v_step_err=8'd255;
            v_valid=1; v_sat=1; v_org=1; v_to=1; v_lost=1; v_cal=1; v_alarm=1; v_lock=1;
            v_exp=120'h5749ffff258fff7fffffffff025aa5;
        end
        13: begin // tudo em 0 (seq deu a volta)
            v_seq=16'd0; v_cnt=16'd0; v_tsd=16'd0; v_step_err=8'd0;
            v_valid=0; v_sat=0; v_org=0; v_to=0; v_lost=0; v_cal=0; v_alarm=0; v_lock=0;
            v_exp=120'h30670000258f000000000000025aa5;
        end
        14: begin // bytes distintos: confere a ordem little-endian
            v_seq=16'd258; v_cnt=16'd772; v_tsd=16'd1543; v_step_err=8'd5;
            v_valid=1; v_sat=0; v_org=0; v_to=0; v_lost=0; v_cal=1; v_alarm=0; v_lock=1;
            v_exp=120'h2aba0607258f055103040102025aa5;
        end
        default: begin v_seq=0; v_cnt=0; v_tsd=0; v_step_err=0; v_valid=0; v_sat=0; v_org=0; v_to=0;
                 v_lost=0; v_cal=0; v_alarm=0; v_lock=0; v_exp=120'h0; end
    endcase end
endtask
