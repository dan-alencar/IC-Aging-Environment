// ============================================================================
// Modulo: uart_packet_sender   (v2 -- pacote de telemetria v2, item C7)
// Descricao: envia, por UART, um pacote de 15 bytes por MEDIDA concluida
//            (meas_seq mudou) e, se nao houver medida, um pacote de "batimento"
//            a cada HEARTBEAT_MS (a sequencia repetida avisa o host de dado velho).
//
// Formato (little-endian; especificacao completa em docs/telemetry_v2.md):
//
//   Byte  0    : 0xA5   \  cabecalho de 2 bytes
//   Byte  1    : 0x5A   /
//   Byte  2    : versao do protocolo (2)
//   Bytes 3-4  : sequencia u16  = numero de medidas concluidas (da a volta);
//                lacunas = pacotes perdidos/descartados
//   Bytes 5-6  : contagem u16   = ultimo resultado (slack_count, em passos)
//   Byte  7    : flags  bit0 valido   bit1 saturado   bit2 fora de faixa
//                       (timeout ou alarme na origem)   bit3 alarme (sincronizado)
//                       bit4 lock da PLL   bit5 PLL ja perdeu lock
//                       bit6 calibrado     bit7 reservado (0)
//   Byte  8    : erros de passo u8 (passos sem phasedone observado; informativo)
//   Bytes 9-10 : STEP_PS u16 em centesimos de ps (9615 = 96,15 ps)
//   Bytes 11-12: temperatura TSD u16 (reservado p/ F3; 0 ate o ADC existir)
//   Bytes 13-14: CRC16-Modbus (poli 0xA001, init 0xFFFF) de TODOS os bytes 0..12, LE
//                (a mesma funcao compute_crc16_modbus do app do SBCCI)
//
// Os campos sao congelados num instante so (inicio da transmissao), entao o
// pacote e consistente (sem leitura rasgada).
// ============================================================================
module uart_packet_sender #(
    parameter integer CLK_FREQ_HZ  = 50_000_000,
    parameter integer BAUD_RATE    = 115200,
    parameter integer HEARTBEAT_MS = 1000,     // pacote mesmo sem medida nova
    parameter integer STEP_PS_X100 = 9615,     // passo nominal, centesimos de ps
    parameter integer PROTO_VERSION = 2
)(
    input  wire        clk,
    input  wire        reset,         // assincrono, ativo em nivel alto
    input  wire [15:0] meas_seq,      // do scc_controller (medidas concluidas)
    input  wire [15:0] slack_count,
    input  wire [5:0]  flags,         // {seq, pll_lost, timeout, at_origin, sat_hi, valid}
    input  wire        calibrated,
    input  wire        alarm,         // alarm_sync (ja sincronizado em clk)
    input  wire        lock,          // pll_locked sincronizado em clk
    input  wire [7:0]  step_err,
    input  wire [15:0] tsd,           // reservado (0)
    output wire        uart_txd
);
    // ------------------------------------------------------------------
    // CRC16-Modbus, um byte por vez
    // ------------------------------------------------------------------
    function [15:0] crc_byte(input [15:0] c, input [7:0] b);
        integer k;
        reg [15:0] x;
        begin
            x = c ^ {8'h00, b};
            for (k = 0; k < 8; k = k + 1)
                x = x[0] ? ((x >> 1) ^ 16'hA001) : (x >> 1);
            crc_byte = x;
        end
    endfunction

    // ------------------------------------------------------------------
    // Gatilho: medida nova OU batimento
    // ------------------------------------------------------------------
    localparam integer HB_CYCLES = (CLK_FREQ_HZ / 1000) * HEARTBEAT_MS;

    reg [15:0] last_seq;
    reg [31:0] hb_timer;
    wire       new_meas  = (meas_seq != last_seq);
    wire       hb_expire = (hb_timer >= HB_CYCLES - 1);

    // ------------------------------------------------------------------
    // Transmissor UART
    // ------------------------------------------------------------------
    wire       tx_busy;
    reg        tx_start;
    reg [7:0]  data_in;

    uart_tx #(.CLK_FREQ_HZ(CLK_FREQ_HZ), .BAUD_RATE(BAUD_RATE)) u_uart_tx (
        .clk(clk), .reset(reset), .data_in(data_in), .tx_start(tx_start),
        .tx(uart_txd), .tx_busy(tx_busy));

    // ------------------------------------------------------------------
    // Montagem e envio
    // ------------------------------------------------------------------
    (* ramstyle = "logic" *) reg [7:0] pkt [0:14];
    reg [3:0]  idx;
    reg [15:0] crc;

    localparam [2:0]
        S_IDLE      = 3'd0,
        S_CRC       = 3'd1,
        S_SEND      = 3'd2,
        S_WAIT_HIGH = 3'd3,
        S_WAIT_LOW  = 3'd4;

    reg [2:0] state;
    wire [15:0] crc_n = crc_byte(crc, pkt[idx]);
    wire [7:0] flags_byte = {1'b0, calibrated, flags[4], lock, alarm,
                             (flags[2] | flags[3]), flags[1], flags[0]};

    integer j;
    always @(posedge clk or posedge reset) begin
        if (reset) begin
            state    <= S_IDLE;
            tx_start <= 1'b0;
            data_in  <= 8'h00;
            idx      <= 4'd0;
            crc      <= 16'hFFFF;
            last_seq <= 16'd0;
            hb_timer <= 32'd0;
            for (j = 0; j < 15; j = j + 1) pkt[j] <= 8'h00;
        end else begin
            tx_start <= 1'b0;
            if (state == S_IDLE && !hb_expire) hb_timer <= hb_timer + 32'd1;

            case (state)
                S_IDLE: begin
                    if (new_meas || hb_expire) begin
                        pkt[0]  <= 8'hA5;               pkt[1]  <= 8'h5A;
                        pkt[2]  <= PROTO_VERSION[7:0];
                        pkt[3]  <= meas_seq[7:0];       pkt[4]  <= meas_seq[15:8];
                        pkt[5]  <= slack_count[7:0];    pkt[6]  <= slack_count[15:8];
                        pkt[7]  <= flags_byte;
                        pkt[8]  <= step_err;
                        pkt[9]  <= STEP_PS_X100[7:0];   pkt[10] <= STEP_PS_X100[15:8];
                        pkt[11] <= tsd[7:0];            pkt[12] <= tsd[15:8];
                        last_seq <= meas_seq;
                        hb_timer <= 32'd0;
                        crc      <= 16'hFFFF;
                        idx      <= 4'd0;
                        state    <= S_CRC;
                    end
                end

                // um byte do CRC por ciclo (bytes 0..12)
                S_CRC: begin
                    if (idx == 4'd12) begin
                        pkt[13] <= crc_n[7:0];
                        pkt[14] <= crc_n[15:8];
                        idx     <= 4'd0;
                        state   <= S_SEND;
                    end else begin
                        crc <= crc_n;
                        idx <= idx + 4'd1;
                    end
                end

                S_SEND: begin
                    data_in  <= pkt[0];
                    tx_start <= 1'b1;
                    state    <= S_WAIT_HIGH;
                end

                S_WAIT_HIGH: if (tx_busy) state <= S_WAIT_LOW;

                S_WAIT_LOW: begin
                    if (!tx_busy) begin
                        if (idx == 4'd14) begin
                            state <= S_IDLE;
                        end else begin
                            idx      <= idx + 4'd1;
                            data_in  <= pkt[idx + 4'd1];
                            tx_start <= 1'b1;
                            state    <= S_WAIT_HIGH;
                        end
                    end
                end

                default: state <= S_IDLE;
            endcase
        end
    end
endmodule
