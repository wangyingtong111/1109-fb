{%- if cpuif.is_interface -%}
`ifndef SYNTHESIS
    initial begin
        assert_bad_addr_width: assert($bits({{cpuif.signal("addr")}}) >= {{ds.package_name}}::{{ds.module_name.upper()}}_MIN_ADDR_WIDTH)
            else $error("Interface address width of %0d is too small. Shall be at least %0d bits", $bits({{cpuif.signal("addr")}}), {{ds.package_name}}::{{ds.module_name.upper()}}_MIN_ADDR_WIDTH);
        assert_bad_data_width: assert($bits({{cpuif.signal("wdata")}}) == {{ds.package_name}}::{{ds.module_name.upper()}}_DATA_WIDTH)
            else $error("Interface data width of %0d is incorrect. Shall be %0d bits", $bits({{cpuif.signal("wdata")}}), {{ds.package_name}}::{{ds.module_name.upper()}}_DATA_WIDTH);
    end
`endif

{% endif -%}

// Outstanding transaction tracking
localparam int OBI_MAX_OUTSTANDING = {{cpuif.max_outstanding}};

logic [{{clog2(cpuif.max_outstanding+1)-1}}:0] n_req;
logic [{{clog2(cpuif.max_outstanding+1)-1}}:0] n_in_flight;
logic [{{clog2(cpuif.max_outstanding+1)-1}}:0] n_resp;
logic [{{clog2(cpuif.max_outstanding+1)-1}}:0] n_outstanding;

logic [{{clog2(cpuif.max_outstanding+1)-1}}:0] req_wptr;
logic [{{clog2(cpuif.max_outstanding+1)-1}}:0] req_rptr;
logic [{{cpuif.addr_width-1}}:0] req_addr_q[OBI_MAX_OUTSTANDING];
logic req_we_q[OBI_MAX_OUTSTANDING];
logic [{{cpuif.data_width_bytes-1}}:0] req_be_q[OBI_MAX_OUTSTANDING];
logic [{{cpuif.data_width-1}}:0] req_wdata_q[OBI_MAX_OUTSTANDING];
logic [$bits({{cpuif.signal("aid")}})-1:0] req_aid_q[OBI_MAX_OUTSTANDING];

logic [{{clog2(cpuif.max_outstanding+1)-1}}:0] inflight_wptr;
logic [{{clog2(cpuif.max_outstanding+1)-1}}:0] inflight_rptr;
logic [$bits({{cpuif.signal("aid")}})-1:0] inflight_aid_q[OBI_MAX_OUTSTANDING];

logic [{{clog2(cpuif.max_outstanding+1)-1}}:0] resp_wptr;
logic [{{clog2(cpuif.max_outstanding+1)-1}}:0] resp_rptr;
logic [{{cpuif.data_width-1}}:0] resp_data_q[OBI_MAX_OUTSTANDING];
logic resp_err_q[OBI_MAX_OUTSTANDING];
logic [$bits({{cpuif.signal("rid")}})-1:0] resp_id_q[OBI_MAX_OUTSTANDING];

logic req_empty;
assign req_empty = (n_req == '0);

// Dispatch the head of the request queue to the internal register block.
// The request is held stable while the internal interface is stalled.
always_comb begin
    cpuif_req = '0;
    cpuif_req_is_wr = '0;
    cpuif_addr = '0;
    cpuif_wr_data = '0;
    cpuif_wr_biten = '0;
    if(!req_empty) begin
        cpuif_req = '1;
        cpuif_req_is_wr = req_we_q[req_rptr];
        cpuif_addr = req_addr_q[req_rptr];
        cpuif_wr_data = req_wdata_q[req_rptr];
        for(int i=0; i<{{cpuif.data_width_bytes}}; i++) begin
            cpuif_wr_biten[i*8 +: 8] = {8{req_be_q[req_rptr][i]}};
        end
    end
end

logic req_stalled;
assign req_stalled = cpuif_req_is_wr ? cpuif_req_stall_wr : cpuif_req_stall_rd;

logic req_accept;
assign req_accept = cpuif_req && !req_stalled;

logic ack;
assign ack = cpuif_rd_ack | cpuif_wr_ack;

logic same_cycle_resp;
assign same_cycle_resp = req_accept && ack && (n_in_flight == '0);

logic push_inflight;
assign push_inflight = req_accept && !same_cycle_resp;

logic pop_inflight;
assign pop_inflight = ack && (n_in_flight != '0);

logic resp_accept;
assign resp_accept = (n_resp != '0) && {{cpuif.signal("rready")}};

// Accept a new command whenever there is room in the outstanding pool.
// A completed response that is being accepted this cycle frees a slot.
assign {{cpuif.signal("gnt")}} = {{cpuif.signal("req")}}
    && ((n_outstanding < OBI_MAX_OUTSTANDING) || resp_accept);

always_ff {{get_always_ff_event(cpuif.reset)}} begin
    if({{get_resetsignal(cpuif.reset)}}) begin
        n_req <= '0;
        n_in_flight <= '0;
        n_resp <= '0;
        n_outstanding <= '0;
        req_wptr <= '0;
        req_rptr <= '0;
        inflight_wptr <= '0;
        inflight_rptr <= '0;
        resp_wptr <= '0;
        resp_rptr <= '0;
        for(int i=0; i<OBI_MAX_OUTSTANDING; i++) begin
            req_addr_q[i] <= '0;
            req_we_q[i] <= '0;
            req_be_q[i] <= '0;
            req_wdata_q[i] <= '0;
            req_aid_q[i] <= '0;
            inflight_aid_q[i] <= '0;
            resp_data_q[i] <= '0;
            resp_err_q[i] <= '0;
            resp_id_q[i] <= '0;
        end
    end else begin
        // Capture newly accepted commands
        if({{cpuif.signal("gnt")}}) begin
            req_addr_q[req_wptr] <= {{cpuif.signal("addr")}}[{{cpuif.addr_width-1}}:0];
            req_we_q[req_wptr] <= {{cpuif.signal("we")}};
            req_be_q[req_wptr] <= {{cpuif.signal("be")}};
            req_wdata_q[req_wptr] <= {{cpuif.signal("wdata")}};
            req_aid_q[req_wptr] <= {{cpuif.signal("aid")}};
            if(req_wptr == OBI_MAX_OUTSTANDING-1) req_wptr <= '0;
            else req_wptr <= req_wptr + 1'b1;
        end

        // Dispatch the queue head to the internal interface
        if(req_accept) begin
            if(req_rptr == OBI_MAX_OUTSTANDING-1) req_rptr <= '0;
            else req_rptr <= req_rptr + 1'b1;
        end

        // Track requests that have been dispatched, but have not responded yet
        if(push_inflight) begin
            inflight_aid_q[inflight_wptr] <= req_aid_q[req_rptr];
            if(inflight_wptr == OBI_MAX_OUTSTANDING-1) inflight_wptr <= '0;
            else inflight_wptr <= inflight_wptr + 1'b1;
        end
        if(pop_inflight) begin
            if(inflight_rptr == OBI_MAX_OUTSTANDING-1) inflight_rptr <= '0;
            else inflight_rptr <= inflight_rptr + 1'b1;
        end

        // Capture completed responses. Responses are guaranteed by the
        // internal protocol to arrive in dispatch order.
        if(ack) begin
            resp_data_q[resp_wptr] <= cpuif_rd_data;
            resp_err_q[resp_wptr] <= cpuif_rd_err | cpuif_wr_err;
            if(same_cycle_resp) begin
                resp_id_q[resp_wptr] <= req_aid_q[req_rptr];
            end else begin
                resp_id_q[resp_wptr] <= inflight_aid_q[inflight_rptr];
            end
            if(resp_wptr == OBI_MAX_OUTSTANDING-1) resp_wptr <= '0;
            else resp_wptr <= resp_wptr + 1'b1;
        end
        if(resp_accept) begin
            if(resp_rptr == OBI_MAX_OUTSTANDING-1) resp_rptr <= '0;
            else resp_rptr <= resp_rptr + 1'b1;
        end

        // Queue occupancy
        if({{cpuif.signal("gnt")}} && !req_accept) n_req <= n_req + 1'b1;
        else if(!{{cpuif.signal("gnt")}} && req_accept) n_req <= n_req - 1'b1;

        if(push_inflight && !pop_inflight) n_in_flight <= n_in_flight + 1'b1;
        else if(!push_inflight && pop_inflight) n_in_flight <= n_in_flight - 1'b1;

        if(ack && !resp_accept) n_resp <= n_resp + 1'b1;
        else if(!ack && resp_accept) n_resp <= n_resp - 1'b1;

        if({{cpuif.signal("gnt")}} && !resp_accept) n_outstanding <= n_outstanding + 1'b1;
        else if(!{{cpuif.signal("gnt")}} && resp_accept) n_outstanding <= n_outstanding - 1'b1;
    end
end

// Response channel. Sideband values are explicit even when no response is
// pending so that no latches are inferred.
always_comb begin
    {{cpuif.signal("rdata")}} = '0;
    {{cpuif.signal("err")}} = '0;
    {{cpuif.signal("rid")}} = '0;
    if(n_resp != '0) begin
        {{cpuif.signal("rdata")}} = resp_data_q[resp_rptr];
        {{cpuif.signal("err")}} = resp_err_q[resp_rptr];
        {{cpuif.signal("rid")}} = resp_id_q[resp_rptr];
    end
end
assign {{cpuif.signal("rvalid")}} = (n_resp != '0);
