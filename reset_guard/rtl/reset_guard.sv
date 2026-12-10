//==============================================================================
// reset_guard.sv
//
// Dual-channel, local-reset-safe CSR access guard.
//
// The board has two independent local reset channels (rst_a / rst_b at the
// top level).  Each channel owns:
//   * a CPU request/response port with transaction identifiers,
//   * a small fixed-size tracker table for every accepted read,
//   * retention registers that survive the local reset,
//   * ordinary SW RW registers that reload their reset defaults,
//   * a volatile sampled-data path whose "this round" state is not valid
//     until a short staged recovery/init sequence completes.
//
// Recovery semantics:
//   * The CPU/status path comes back before the sampled-data path.  While the
//     init sequence runs, status/tracker/retention registers are readable and
//     reads of the volatile snapshot register return RSP_NOTRDY with
//     data_valid=0 (explicit indication, never a guessed stale/default value).
//   * A read still waiting at the local reset assertion edge is finalized in
//     place to ST_TERM / RSN_RESET.  Its id/address/epoch are retained so the
//     CPU can later query an explicit termination.
//   * A read that already completed keeps its captured result and the epoch in
//     which it was taken.  Query decoding marks records from a previous epoch
//     as "old", distinguishing a pre-reset sampled value from a value loaded
//     after the latest initialization.
//   * The tracker is a fixed-depth array of per-field registers.  Local
//     resets finalize records in place and never append log entries, so table
//     size cannot grow with the number of consecutive resets.  Records are
//     recycled only through an explicit acknowledge of a terminal record.
//   * The most recent waiting-read id is held in a latch register that is only
//     updated by a new snapshot accept and is not cleared by the local reset,
//     so repeated owner reads return the same ownership.
//   * The two channels share no state; a reset of one never gates or stalls
//     the other channel's access timing.
//
// Timing contract (measured by tb_reset_guard.sv):
//   * normal register read: request handshake -> response poll count 2
//     (one registered response stage);
//   * triggered snapshot read in steady state: SNAP_LAT + 1 poll counts;
//   * the first response after recovery is never more than one extra cycle
//     slower than the same request class in steady state.
//
// All sequential logic uses explicit synchronous reset in always_ff; all
// combinational blocks fully assign their outputs, so no latches are inferred.
// The tracker is modelled as flattened arrays (rather than an array of packed
// structs) for broad parser/synthesis/formal tool compatibility.
//==============================================================================

`timescale 1ns/1ps

module reset_guard_channel #(
    parameter int unsigned DATA_W   = 32,
    parameter int unsigned ADDR_W   = 6,
    parameter int unsigned ID_W      = 8,
    parameter int unsigned SLOT_N    = 8,   // fixed tracker depth (small)
    parameter int unsigned EPOCH_W = 8,   // reset/init generation counter
    parameter int unsigned INIT_CYC  = 4,  // staged recovery length
    parameter int unsigned SNAP_LAT  = 3,  // snapshot sampling wait in cycles
    parameter [DATA_W-1:0] CHAN_TAG = 32'h4142_5247,
    parameter [DATA_W-1:0] RET0_DEF = 32'h5245_7430,
    parameter [DATA_W-1:0] RET1_DEF = 32'h5245_7431,
    parameter [DATA_W-1:0] CFG0_DEF = 32'h0000_00A5,
    parameter [DATA_W-1:0] CFG1_DEF = 32'h0000_5A5A,
    parameter [DATA_W-1:0] VOL_DEF  = 32'h0000_0000
) (
    input  logic                    clk,
    input  logic                    por,       // global power-on reset (sync, active high)
    input  logic                    rst,       // this channel local reset (sync, active high)

    input  logic                    req_valid,
    output logic                    req_ready,
    input  logic                    req_write,
    input  logic [ADDR_W-1:0]        req_addr,
    input  logic [DATA_W-1:0]       req_wdata,
    input  logic [ID_W-1:0]         req_id,

    output logic                    rsp_valid,
    output logic [ID_W-1:0]        rsp_id,
    output logic [DATA_W-1:0]       rsp_data,
    output logic [2:0]              rsp_status,

    input  logic [DATA_W-1:0]       hw_sample
);

    localparam int unsigned SLOT_W = (SLOT_N <= 1) ? 1 : $clog2(SLOT_N);
    localparam [SLOT_W-1:0] SLOT_LAST = SLOT_N - 1;

    // Word-address map.
    localparam [ADDR_W-1:0] A_CHAN_ID = 6'h00;
    localparam [ADDR_W-1:0] A_STAT    = 6'h01;
    localparam [ADDR_W-1:0] A_EPOCH   = 6'h02;
    localparam [ADDR_W-1:0] A_CTRL    = 6'h03;
    localparam [ADDR_W-1:0] A_RET0    = 6'h04;
    localparam [ADDR_W-1:0] A_RET1    = 6'h05;
    localparam [ADDR_W-1:0] A_CFG0    = 6'h06;
    localparam [ADDR_W-1:0] A_CFG1    = 6'h07;
    localparam [ADDR_W-1:0] A_SNAP    = 6'h08;
    localparam [ADDR_W-1:0] A_SNAPST  = 6'h09;
    localparam [ADDR_W-1:0] A_QID     = 6'h0A;
    localparam [ADDR_W-1:0] A_SEL     = 6'h0B;
    localparam [ADDR_W-1:0] A_TID     = 6'h0C;
    localparam [ADDR_W-1:0] A_TSTATE  = 6'h0D;
    localparam [ADDR_W-1:0] A_TINFO   = 6'h0E;
    localparam [ADDR_W-1:0] A_TDATA   = 6'h0F;
    localparam [ADDR_W-1:0] A_TACK    = 6'h10;
    localparam [ADDR_W-1:0] A_OWNER   = 6'h11;
    localparam [ADDR_W-1:0] A_TCOUNT  = 6'h12;
    localparam [ADDR_W-1:0] A_TOP     = 6'h12;

    // Tracker slot state.
    localparam [2:0] ST_FREE = 3'd0;
    localparam [2:0] ST_PEND = 3'd1;
    localparam [2:0] ST_DONE = 3'd2;
    localparam [2:0] ST_TERM = 3'd3;

    // Record source classification.
    localparam [1:0] SRC_OTHER = 2'd0;
    localparam [1:0] SRC_REG   = 2'd1;
    localparam [1:0] SRC_SNAP  = 2'd2;

    // Termination reason.
    localparam [2:0] RSN_NONE  = 3'd0;
    localparam [2:0] RSN_RESET = 3'd1;

    // Response status codes.
    localparam [2:0] RSP_OK      = 3'd0;
    localparam [2:0] RSP_TERM    = 3'd1;
    localparam [2:0] RSP_NOTRDY  = 3'd2;
    localparam [2:0] RSP_BADADDR = 3'd3;

    // Flattened fixed-capacity tracker table (one array per record field).
    logic               slot_valid  [0:SLOT_N-1];
    logic [EPOCH_W-1:0] slot_epoch  [0:SLOT_N-1];
    logic [ID_W-1:0]    slot_id     [0:SLOT_N-1];
    logic [ADDR_W-1:0]  slot_addr   [0:SLOT_N-1];
    logic [2:0]         slot_state  [0:SLOT_N-1];
    logic [1:0]         slot_src    [0:SLOT_N-1];
    logic [2:0]         slot_reason [0:SLOT_N-1];
    logic [2:0]         slot_rstat  [0:SLOT_N-1];
    logic [DATA_W-1:0]  slot_data   [0:SLOT_N-1];

    // Configuration / status registers.  ret0_q/ret1_q are retention state and
    // are intentionally absent from the local-reset branch.
    logic [DATA_W-1:0] ret0_q;
    logic [DATA_W-1:0] ret1_q;
    logic [DATA_W-1:0] cfg0_q;
    logic [DATA_W-1:0] cfg1_q;
    logic [DATA_W-1:0] vol_q;
    logic [DATA_W-1:0] ctrl_q;
    logic [EPOCH_W-1:0] epoch_q;
    logic               init_done_q;
    logic               data_valid_q;
    logic [7:0]         init_cnt_q;

    // Reset / response FSM state.
    logic               soft_rst_q;
    logic               rst_d_q;
    logic               outstanding_q;
    logic [7:0]         rsp_cnt_q;
    logic               rsp_valid_q;
    logic [ID_W-1:0]    rsp_id_q;
    logic [ADDR_W-1:0]  rsp_addr_q;
    logic               rsp_write_q;
    logic [DATA_W-1:0]  rsp_data_q;
    logic [2:0]         rsp_status_q;
    logic [SLOT_W-1:0]  rsp_slot_q;

    // Tracker query / ownership state.
    logic [ID_W-1:0]    qid_q;
    logic [SLOT_W-1:0]  sel_q;
    logic [ID_W-1:0]    owner_q;   // latched identity of the last waiting read
    logic [DATA_W-1:0]  qdata_q;   // registered tracker-result window readback

    logic               local_rst;
    logic               rst_rise;
    logic               alloc_avail;
    logic [SLOT_W-1:0]  alloc_idx;
    logic               q_found;
    logic [SLOT_W-1:0]  q_idx;
    logic [SLOT_W-1:0]  win_idx;
    logic [$clog2(SLOT_N+1)-1:0] slot_count;
    logic               any_pending;
    logic               any_terminated;
    logic               any_done;
    logic [DATA_W-1:0]  read_mux;

    assign local_rst = rst | soft_rst_q;
    assign rst_rise  = local_rst & ~rst_d_q;

    // Fixed-table allocator: lowest free slot.
    always_comb begin
        alloc_avail = 1'b0;
        alloc_idx   = '0;
        for (int unsigned i = 0; i < SLOT_N; i++) begin
            if (!slot_valid[i] && !alloc_avail) begin
                alloc_avail = 1'b1;
                alloc_idx = i[SLOT_W-1:0];
            end
        end
    end

    // ID query match.
    always_comb begin
        q_found = 1'b0;
        q_idx   = '0;
        for (int unsigned i = 0; i < SLOT_N; i++) begin
            if (slot_valid[i] && (slot_id[i] == qid_q) && !q_found) begin
                q_found = 1'b1;
                q_idx   = i[SLOT_W-1:0];
            end
        end
    end

    always_comb begin
        if (q_found)
            win_idx = q_idx;
        else if (sel_q <= SLOT_LAST)
            win_idx = sel_q;
        else
            win_idx = '0;
    end

    always_comb begin
        slot_count     = '0;
        any_pending    = 1'b0;
        any_terminated = 1'b0;
        any_done       = 1'b0;
        for (int unsigned i = 0; i < SLOT_N; i++) begin
            if (slot_valid[i]) begin
                slot_count = slot_count + 1'b1;
                if (slot_state[i] == ST_PEND)      any_pending    = 1'b1;
                if (slot_state[i] == ST_TERM)      any_terminated = 1'b1;
                if (slot_state[i] == ST_DONE)      any_done       = 1'b1;
            end
        end
    end

    // Response read-data mux for the captured request address.
    always_comb begin
        read_mux = '0;
        unique case (rsp_addr_q)
            A_CHAN_ID: read_mux = CHAN_TAG;
            A_STAT: begin
                read_mux[0]  = local_rst;
                read_mux[1]  = ~local_rst;
                read_mux[2]  = init_done_q;
                read_mux[3]  = data_valid_q;
                read_mux[4]  = any_pending;
                read_mux[5]  = any_terminated;
                read_mux[6]  = any_done;
                read_mux[7]  = q_found;
            end
            A_EPOCH: read_mux[EPOCH_W-1:0] = epoch_q;
            A_CTRL: read_mux = ctrl_q;
            A_RET0: read_mux = ret0_q;
            A_RET1: read_mux = ret1_q;
            A_CFG0: read_mux = cfg0_q;
            A_CFG1: read_mux = cfg1_q;
            A_SNAP: read_mux = vol_q;
            A_SNAPST: begin
                read_mux[0] = outstanding_q;
                read_mux[1] = init_done_q;
                read_mux[2] = data_valid_q;
            end
            A_TID: read_mux[ID_W-1:0] = slot_id[win_idx];
            A_TSTATE: read_mux[5:0] = {slot_rstat[win_idx], slot_state[win_idx]};
            A_TINFO: begin
                read_mux[EPOCH_W-1:0]        = slot_epoch[win_idx];
                read_mux[EPOCH_W+3:EPOCH_W+1] = slot_reason[win_idx]; // [11:9]
                read_mux[EPOCH_W+5:EPOCH_W+4] = slot_src[win_idx];    // [13:12]
                read_mux[EPOCH_W+6]          = (slot_epoch[win_idx] != epoch_q); // [14]
            end
            A_TDATA: read_mux = qdata_q;
            A_OWNER: read_mux[ID_W-1:0] = owner_q;
            A_TCOUNT: read_mux[$clog2(SLOT_N+1)-1:0] = slot_count;
            default: read_mux = '0;
        endcase
    end

    // Registered readback of the selected tracker result.  Registering the
    // wide result window breaks a combinational read-mux -> response-write
    // dependency through the tracker array and gives clean timing.
    always_ff @(posedge clk) begin
        if (por)
            qdata_q <= '0;
        else
            qdata_q <= slot_data[win_idx];
    end

    assign req_ready  = !outstanding_q && !local_rst &&
                        (req_write || alloc_avail);
    assign rsp_valid  = rsp_valid_q;
    assign rsp_id     = rsp_id_q;
    assign rsp_data   = rsp_data_q;
    assign rsp_status = rsp_status_q;

    //----------------------------------------------------------------------
    // Main sequential logic
    //----------------------------------------------------------------------
    always_ff @(posedge clk) begin
        // Output pulse / reset-edge history defaults.
        rsp_valid_q <= 1'b0;
        rst_d_q     <= local_rst;

        if (por) begin
            // Global power-on: initialize everything, including the table.
            epoch_q       <= '0;
            init_done_q   <= 1'b0;
            data_valid_q  <= 1'b0;
            init_cnt_q    <= INIT_CYC[7:0];
            soft_rst_q    <= 1'b0;
            ctrl_q        <= '0;
            qid_q         <= '0;
            sel_q         <= '0;
            owner_q       <= '0;
            ret0_q        <= RET0_DEF;
            ret1_q        <= RET1_DEF;
            cfg0_q        <= CFG0_DEF;
            cfg1_q        <= CFG1_DEF;
            vol_q         <= VOL_DEF;
            outstanding_q <= 1'b0;
            rsp_cnt_q     <= '0;
            rsp_id_q      <= '0;
            rsp_addr_q    <= '0;
            rsp_write_q   <= 1'b0;
            rsp_data_q    <= '0;
            rsp_status_q  <= RSP_OK;
            rsp_slot_q    <= '0;
            for (int unsigned i = 0; i < SLOT_N; i++) begin
                slot_valid[i]  <= 1'b0;
                slot_epoch[i]  <= '0;
                slot_id[i]     <= '0;
                slot_addr[i]   <= '0;
                slot_state[i]  <= ST_FREE;
                slot_src[i]    <= SRC_OTHER;
                slot_reason[i] <= RSN_NONE;
                slot_rstat[i]  <= RSP_OK;
                slot_data[i]   <= '0;
            end
        end else if (local_rst) begin
            //--------------------------------------------------------------
            // Local reset: reset the CPU/response and storage-default state,
            // but preserve the tracker records and the retention fields and
            // the latched waiting-read owner.
            //--------------------------------------------------------------
            soft_rst_q    <= 1'b0;
            ctrl_q        <= '0;
            qid_q         <= '0;
            sel_q         <= '0;
            cfg0_q        <= CFG0_DEF;
            cfg1_q        <= CFG1_DEF;
            vol_q         <= VOL_DEF;
            init_cnt_q    <= INIT_CYC[7:0];
            init_done_q   <= 1'b0;
            data_valid_q  <= 1'b0;
            outstanding_q <= 1'b0;
            rsp_cnt_q     <= '0;
            rsp_valid_q   <= 1'b0;
            rsp_id_q      <= '0;
            rsp_addr_q    <= '0;
            rsp_write_q   <= 1'b0;
            rsp_data_q    <= '0;
            rsp_status_q  <= RSP_OK;

            if (rst_rise) begin
                // One generation per reset assertion; finalize every request
                // still waiting.  Completed records keep data + original epoch.
                epoch_q <= epoch_q + 8'd1;
                for (int unsigned i = 0; i < SLOT_N; i++) begin
                    if (slot_valid[i] && (slot_state[i] == ST_PEND)) begin
                        slot_state[i]  <= ST_TERM;
                        slot_reason[i] <= RSN_RESET;
                        slot_rstat[i]  <= RSP_TERM;
                    end
                end
            end
        end else begin
            //--------------------------------------------------------------
            // Normal operation / staged recovery init countdown.
            //--------------------------------------------------------------
            if (!init_done_q) begin
                if (init_cnt_q == 8'd0) begin
                    // Sampled-data path becomes valid only now; take the first
                    // post-reset sample as this round's state.
                    init_done_q  <= 1'b1;
                    data_valid_q <= 1'b1;
                    vol_q        <= hw_sample;
                end else begin
                    init_cnt_q <= init_cnt_q - 8'd1;
                end
            end else begin
                vol_q <= hw_sample;
            end

            // CPU write decode (applied at the accept edge).
            if (req_valid && req_ready && req_write) begin
                unique case (req_addr)
                    A_CTRL: begin
                        ctrl_q <= req_wdata;
                        if (req_wdata[0])
                            soft_rst_q <= 1'b1;
                    end
                    A_RET0: ret0_q <= req_wdata;
                    A_RET1: ret1_q <= req_wdata;
                    A_CFG0: cfg0_q <= req_wdata;
                    A_CFG1: cfg1_q <= req_wdata;
                    A_QID:  qid_q  <= req_wdata[ID_W-1:0];
                    A_SEL:  sel_q  <= req_wdata[SLOT_W-1:0];
                    A_TACK: begin
                        // Reclaim a terminal record by transaction id.
                        for (int unsigned i = 0; i < SLOT_N; i++) begin
                            if (slot_valid[i] &&
                                (slot_id[i] == req_wdata[ID_W-1:0]) &&
                                (slot_state[i] != ST_PEND)) begin
                                slot_valid[i] <= 1'b0;
                                slot_state[i] <= ST_FREE;
                            end
                        end
                    end
                    default: begin
                        // Read-only / unmapped: ignore writes.
                    end
                endcase
            end

            // Accept a read: atomically allocate and populate its record.
            if (req_valid && req_ready && !req_write) begin
                slot_valid[alloc_idx]  <= 1'b1;
                slot_epoch[alloc_idx]  <= epoch_q;
                slot_id[alloc_idx]     <= req_id;
                slot_addr[alloc_idx]  <= req_addr;
                slot_state[alloc_idx]  <= ST_PEND;
                slot_src[alloc_idx]    <= (req_addr == A_SNAP) ? SRC_SNAP :
                    (((req_addr == A_RET0) || (req_addr == A_RET1) ||
                      (req_addr == A_CFG0) || (req_addr == A_CFG1)) ? SRC_REG : SRC_OTHER);
                slot_reason[alloc_idx] <= RSN_NONE;
                slot_rstat[alloc_idx]  <= RSP_OK;
                slot_data[alloc_idx]   <= '0;
                rsp_slot_q             <= alloc_idx;
                if (req_addr == A_SNAP)
                    owner_q <= req_id; // stable ownership anchor for waiters
            end

            // Schedule the response latency.
            if (req_valid && req_ready) begin
                outstanding_q <= 1'b1;
                rsp_id_q      <= req_id;
                rsp_addr_q    <= req_addr;
                rsp_write_q   <= req_write;
                if (!req_write && (req_addr == A_SNAP) && data_valid_q)
                    rsp_cnt_q <= SNAP_LAT[7:0];
                else
                    rsp_cnt_q <= 8'd1;
            end

            // Produce the response when the countdown expires.
            if (outstanding_q) begin
                if (rsp_cnt_q <= 8'd1) begin
                    rsp_valid_q   <= 1'b1;
                    outstanding_q <= 1'b0;
                    rsp_cnt_q     <= 8'd0;

                    if (rsp_write_q) begin
                        rsp_status_q <= RSP_OK;
                        rsp_data_q   <= '0;
                    end else if (rsp_addr_q == A_SNAP) begin
                        if (data_valid_q) begin
                            rsp_status_q               <= RSP_OK;
                            rsp_data_q                 <= hw_sample;
                            slot_state[rsp_slot_q]      <= ST_DONE;
                            slot_data[rsp_slot_q]      <= hw_sample;
                            slot_rstat[rsp_slot_q]     <= RSP_OK;
                            slot_src[rsp_slot_q]       <= SRC_SNAP;
                        end else begin
                            // Volatile state not ready for this generation:
                            // explicit NOT_READY, record the attempt as done.
                            rsp_status_q               <= RSP_NOTRDY;
                            rsp_data_q                 <= '0;
                            slot_state[rsp_slot_q]      <= ST_DONE;
                            slot_data[rsp_slot_q]      <= '0;
                            slot_rstat[rsp_slot_q]     <= RSP_NOTRDY;
                        end
                    end else begin
                        rsp_data_q <= read_mux;
                        if (rsp_addr_q <= A_TOP) begin
                            rsp_status_q           <= RSP_OK;
                            slot_rstat[rsp_slot_q] <= RSP_OK;
                        end else begin
                            rsp_status_q           <= RSP_BADADDR;
                            slot_rstat[rsp_slot_q] <= RSP_BADADDR;
                        end
                        slot_state[rsp_slot_q] <= ST_DONE;
                        slot_data[rsp_slot_q] <= read_mux;
                    end
                end else begin
                    rsp_cnt_q <= rsp_cnt_q - 8'd1;
                end
            end
        end
    end

    //----------------------------------------------------------------------
    // Formal invariants (only compiled when RG_FORMAL is defined, e.g. by
    // formal/reset_guard.sby; excluded from simulation/synthesis builds).
    //----------------------------------------------------------------------
    `ifdef RG_FORMAL
    always @(posedge clk) begin
        if (!por) begin
            assert (slot_count <= SLOT_N);
            if (rsp_valid_q)
                assert (rsp_status_q <= 3'd3);
            // While the local reset is held after its assertion edge, no
            // tracker record may remain PENDING (the rise edge finalizes all).
            if (rst && rst_d_q) begin
                for (int unsigned i = 0; i < SLOT_N; i++)
                    assert (slot_state[i] != ST_PEND);
            end
            for (int unsigned i = 0; i < SLOT_N; i++) begin
                assert (slot_state[i]  <= 3'd3);
                assert (slot_reason[i] <= 3'd1);
                assert (slot_rstat[i]  <= 3'd3);
                assert (slot_src[i]    <= 2'd2);
                // Valid bit and state are always consistent.
                assert (slot_valid[i] == (slot_state[i] != ST_FREE));
                // A terminated record always carries the reset reason.
                if (slot_state[i] == ST_TERM)
                    assert (slot_reason[i] == RSN_RESET);
            end
        end
    end

    // Reachability: reset termination of a waiting read must be reachable.
    always @(posedge clk) begin
        for (int unsigned i = 0; i < SLOT_N; i++)
            if (slot_state[i] == ST_TERM && slot_reason[i] == RSN_RESET)
                cover (1);
    end
    `endif

endmodule

//==============================================================================
// Top: two independent local-reset channels sharing one clock/por.
//==============================================================================
module dual_reset_regblock #(
    parameter int unsigned DATA_W  = 32,
    parameter int unsigned ADDR_W  = 6,
    parameter int unsigned ID_W    = 8,
    parameter int unsigned SLOT_N = 8,
    parameter int unsigned EPOCH_W = 8,
    parameter int unsigned INIT_CYC = 4,
    parameter int unsigned SNAP_LAT = 3
) (
    input  logic                    clk,
    input  logic                    por,
    input  logic                    rst_a,
    input  logic                    rst_b,

    input  logic                    a_req_valid,
    output logic                    a_req_ready,
    input  logic                    a_req_write,
    input  logic [ADDR_W-1:0]       a_req_addr,
    input  logic [DATA_W-1:0]       a_req_wdata,
    input  logic [ID_W-1:0]         a_req_id,
    output logic                    a_rsp_valid,
    output logic [ID_W-1:0]         a_rsp_id,
    output logic [DATA_W-1:0]       a_rsp_data,
    output logic [2:0]              a_rsp_status,
    input  logic [DATA_W-1:0]       a_hw_sample,

    input  logic                    b_req_valid,
    output logic                    b_req_ready,
    input  logic                    b_req_write,
    input  logic [ADDR_W-1:0]       b_req_addr,
    input  logic [DATA_W-1:0]       b_req_wdata,
    input  logic [ID_W-1:0]         b_req_id,
    output logic                    b_rsp_valid,
    output logic [ID_W-1:0]         b_rsp_id,
    output logic [DATA_W-1:0]       b_rsp_data,
    output logic [2:0]              b_rsp_status,
    input  logic [DATA_W-1:0]       b_hw_sample
);

    reset_guard_channel #(
        .DATA_W(DATA_W), .ADDR_W(ADDR_W), .ID_W(ID_W),
        .SLOT_N(SLOT_N), .EPOCH_W(EPOCH_W),
        .INIT_CYC(INIT_CYC), .SNAP_LAT(SNAP_LAT),
        .CHAN_TAG(32'h4142_5247), // "ABRG"
        .RET0_DEF(32'hA0A0_0001),
        .RET1_DEF(32'hA0A0_0002),
        .CFG0_DEF(32'h0000_00A5),
        .CFG1_DEF(32'h0000_5A5A),
        .VOL_DEF(32'hA5A5_0000)
    ) ch_a (
        .clk(clk), .por(por), .rst(rst_a),
        .req_valid(a_req_valid), .req_ready(a_req_ready),
        .req_write(a_req_write), .req_addr(a_req_addr),
        .req_wdata(a_req_wdata), .req_id(a_req_id),
        .rsp_valid(a_rsp_valid), .rsp_id(a_rsp_id),
        .rsp_data(a_rsp_data), .rsp_status(a_rsp_status),
        .hw_sample(a_hw_sample)
    );

    reset_guard_channel #(
        .DATA_W(DATA_W), .ADDR_W(ADDR_W), .ID_W(ID_W),
        .SLOT_N(SLOT_N), .EPOCH_W(EPOCH_W),
        .INIT_CYC(INIT_CYC), .SNAP_LAT(SNAP_LAT),
        .CHAN_TAG(32'h4242_5247), // "BBRG"
        .RET0_DEF(32'hB0B0_0001),
        .RET1_DEF(32'hB0B0_0002),
        .CFG0_DEF(32'h0000_00A5),
        .CFG1_DEF(32'h0000_5A5A),
        .VOL_DEF(32'hB5B5_0000)
    ) ch_b (
        .clk(clk), .por(por), .rst(rst_b),
        .req_valid(b_req_valid), .req_ready(b_req_ready),
        .req_write(b_req_write), .req_addr(b_req_addr),
        .req_wdata(b_req_wdata), .req_id(b_req_id),
        .rsp_valid(b_rsp_valid), .rsp_id(b_rsp_id),
        .rsp_data(b_rsp_data), .rsp_status(b_rsp_status),
        .hw_sample(b_hw_sample)
    );

endmodule
