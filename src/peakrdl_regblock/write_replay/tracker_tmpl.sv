module peakrdl_write_replay_tracker #(
    parameter int TAG_WIDTH = 4,
    parameter int GEN_WIDTH = 2,
    parameter int ADDR_WIDTH = 16,
    parameter int DATA_WIDTH = 32,
    parameter int TAG_COUNT = (1 << TAG_WIDTH),
    parameter int STATUS_WIDTH = 4
)(
    input logic clk,
    input logic rst,

    input logic req,
    input logic req_is_wr,
    input logic [ADDR_WIDTH-1:0] addr,
    input logic [DATA_WIDTH-1:0] wr_data,
    input logic [DATA_WIDTH-1:0] wr_biten,
    input logic [TAG_WIDTH-1:0] tag,
    input logic req_valid,
    input logic req_err,

    input logic release_valid,
    input logic [TAG_WIDTH-1:0] release_tag,

    output logic core_req,
    output logic core_is_wr,
    output logic [ADDR_WIDTH-1:0] core_addr,
    output logic [DATA_WIDTH-1:0] core_wr_data,
    output logic [DATA_WIDTH-1:0] core_wr_biten,

    output logic rsp_valid,
    output logic rsp_ack,
    output logic [TAG_WIDTH-1:0] rsp_tag,
    output logic [STATUS_WIDTH-1:0] rsp_status,
    output logic [GEN_WIDTH-1:0] rsp_generation,
    output logic [DATA_WIDTH-1:0] rsp_mask,
    output logic rsp_err,
    output logic [TAG_WIDTH:0] occupied_slots
);

    localparam logic [STATUS_WIDTH-1:0] STATUS_NEW       = 4'd0;
    localparam logic [STATUS_WIDTH-1:0] STATUS_REPLAY    = 4'd1;
    localparam logic [STATUS_WIDTH-1:0] STATUS_CONFLICT  = 4'd2;
    localparam logic [STATUS_WIDTH-1:0] STATUS_WRAP      = 4'd3;
    localparam logic [STATUS_WIDTH-1:0] STATUS_NO_EFFECT = 4'd4;

    typedef struct packed {
        logic [ADDR_WIDTH-1:0] addr;
        logic [DATA_WIDTH-1:0] data;
        logic [DATA_WIDTH-1:0] biten;
    } replay_payload_t;

    logic valid_mem [0:TAG_COUNT-1];
    logic released_mem [0:TAG_COUNT-1];
    logic [GEN_WIDTH-1:0] generation_mem [0:TAG_COUNT-1];
    replay_payload_t payload_mem [0:TAG_COUNT-1];
    logic err_mem [0:TAG_COUNT-1];
    logic [TAG_WIDTH:0] occupied_count;

    replay_payload_t current_payload;
    logic request;
    logic tag_occupied;
    logic release_same_tag;
    logic release_same_active;
    logic effective_occupied;
    logic payload_match;
    logic no_effect;
    logic admit_core;
    logic alloc_entry;
    logic release_occ;
    logic wrap_reuse;
    logic [STATUS_WIDTH-1:0] response_status;

    assign request = req & req_is_wr;

    always_comb begin
        current_payload.addr = addr;
        current_payload.data = wr_data;
        current_payload.biten = wr_biten;
    end

    assign tag_occupied = valid_mem[tag];
    assign release_same_tag = release_valid && (release_tag == tag);
    assign release_same_active = release_same_tag && valid_mem[release_tag];
    assign effective_occupied = tag_occupied && !release_same_tag;
    assign payload_match = effective_occupied && (payload_mem[tag] == current_payload);
    assign no_effect = request && (wr_biten == '0);
    assign admit_core = request && !no_effect && !effective_occupied;
    assign alloc_entry = admit_core && req_valid;
    assign release_occ = release_valid && valid_mem[release_tag];
    assign wrap_reuse = released_mem[tag] || (generation_mem[tag] != '0)
                      || release_same_active;

    always_comb begin
        response_status = STATUS_NEW;
        if (request) begin
            if (no_effect) begin
                response_status = STATUS_NO_EFFECT;
            end else if (payload_match) begin
                response_status = STATUS_REPLAY;
            end else if (effective_occupied) begin
                response_status = STATUS_CONFLICT;
            end else if (wrap_reuse) begin
                response_status = STATUS_WRAP;
            end else begin
                response_status = STATUS_NEW;
            end
        end
    end

    assign core_req = req && (!req_is_wr || admit_core);
    assign core_is_wr = req_is_wr;
    assign core_addr = addr;
    assign core_wr_data = wr_data;
    assign core_wr_biten = wr_biten;

    // rsp_valid qualifies the response sideband.  rsp_ack is additionally
    // asserted for requests that were suppressed by the tracker and therefore
    // have no downstream request to generate the normal write acknowledgement.
    assign rsp_valid = request;
    assign rsp_ack = request && !admit_core;
    assign rsp_tag = tag;
    assign rsp_generation = release_same_active
                          ? (generation_mem[tag] + {{ wr.generation_width }}'d1)
                          : generation_mem[tag];
    assign rsp_status = response_status;

    always_comb begin
        if (response_status == STATUS_REPLAY) begin
            rsp_mask = payload_mem[tag].biten;
            rsp_err = err_mem[tag];
        end else begin
            rsp_mask = wr_biten;
            rsp_err = req_err;
        end
    end

    assign occupied_slots = occupied_count;

    always_ff {{ '@(posedge clk or posedge rst)' if wr.reset_async else '@(posedge clk)' }} begin
        if (rst) begin
            for (int slot = 0; slot < TAG_COUNT; slot++) begin
                valid_mem[slot] <= 1'b0;
                released_mem[slot] <= 1'b0;
                generation_mem[slot] <= '0;
                payload_mem[slot] <= '0;
                err_mem[slot] <= 1'b0;
            end
            occupied_count <= '0;
        end else begin
            if (release_valid && valid_mem[release_tag]) begin
                valid_mem[release_tag] <= 1'b0;
                released_mem[release_tag] <= 1'b1;
                generation_mem[release_tag] <=
                    generation_mem[release_tag] + {{ wr.generation_width }}'d1;
            end

            if (alloc_entry) begin
                valid_mem[tag] <= 1'b1;
                payload_mem[tag] <= current_payload;
                err_mem[tag] <= req_err;
            end

            if (release_occ && alloc_entry) begin
                occupied_count <= occupied_count;
            end else if (release_occ) begin
                occupied_count <= occupied_count - 1'b1;
            end else if (alloc_entry) begin
                occupied_count <= occupied_count + 1'b1;
            end
        end
    end
endmodule
