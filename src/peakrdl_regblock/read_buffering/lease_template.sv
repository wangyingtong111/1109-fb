// Two bounded read-lease snapshots for {{node.inst_name}}.
logic [{{regwidth-1}}:0] {{prefix}}data [0:1];
logic [{{subword_count-1}}:0] {{prefix}}mask [0:1];
logic [{{subword_count-1}}:0] {{prefix}}upper_strobe;
logic [{{subword_count-1}}:0] {{prefix}}next_head_mask;
logic [1:0] {{prefix}}valid;
logic {{prefix}}oldest;

assign {{prefix}}low_strobe = {{low_trigger}};
assign {{prefix}}upper_strobe = {{strobe_vector}} & {{upper_mask_literal}};
assign {{prefix}}next_head_mask = {{prefix}}mask[{{prefix}}oldest] | {{prefix}}upper_strobe;
assign {{prefix}}low_full = cpuif_req
                         & ~cpuif_req_is_wr
                         & (cpuif_addr == {{base_addr}})
                         & {{prefix}}valid[0]
                         & {{prefix}}valid[1];

always_ff {{ get_always_ff_event(reset) }} begin
    if ({{ get_resetsignal(reset) }}) begin
        {{prefix}}valid <= '0;
        {{prefix}}mask[0] <= '0;
        {{prefix}}mask[1] <= '0;
        {{prefix}}oldest <= 1'b0;
    end else begin
        if ({{prefix}}low_strobe) begin
            if (!{{prefix}}valid[0]) begin
                {{ capture_assignments_slot0|indent(8) }}
                {{prefix}}valid[0] <= 1'b1;
                {{prefix}}mask[0] <= {{low_mask_literal}};
                if (!{{prefix}}valid[1]) begin
                    {{prefix}}oldest <= 1'b0;
                end
            end else if (!{{prefix}}valid[1]) begin
                {{ capture_assignments_slot1|indent(8) }}
                {{prefix}}valid[1] <= 1'b1;
                {{prefix}}mask[1] <= {{low_mask_literal}};
            end
        end

        if ({{prefix}}upper_strobe != '0) begin
            {{prefix}}mask[{{prefix}}oldest] <= {{prefix}}next_head_mask;
            if (&{{prefix}}next_head_mask) begin
                {{prefix}}valid[{{prefix}}oldest] <= 1'b0;
                if ({{prefix}}oldest == 1'b0) begin
                    {{prefix}}oldest <= {{prefix}}valid[1] ? 1'b1 : 1'b0;
                end else begin
                    {{prefix}}oldest <= {{prefix}}valid[0] ? 1'b0 : 1'b1;
                end
            end
        end
    end
end
