{%- if monitor_txn %}
{%- set txn_signal = wbuf_prefix | replace('.', '_') | replace('[', '_') | replace(']', '') %}
logic [{{n_segments-1}}:0] {{ txn_signal }}_seg_wr;
{%- for segment in segments %}
assign {{ txn_signal }}_seg_wr[{{loop.index0}}] = {{segment.strobe}} && decoded_req_is_wr;
{%- endfor %}
logic {{ txn_signal }}_commit_fire;
assign {{ txn_signal }}_commit_fire = {{wbuf_prefix}}.pending && {{wbuf.get_trigger(node)}};
{%- endif %}

always_ff {{get_always_ff_event(cpuif.reset)}} begin
    if({{get_resetsignal(cpuif.reset)}}) begin
        {{wbuf_prefix}}.pending <= '0;
        {{wbuf_prefix}}.data <= '0;
        {{wbuf_prefix}}.biten <= '0;
        {%- if is_own_trigger %}
        {{wbuf_prefix}}.trigger_q <= '0;
        {%- endif %}
        {%- if monitor_txn %}
        {{wbuf_prefix}}.txn_notify <= 1'b0;
        {{wbuf_prefix}}.txn_mask <= '0;
        {{wbuf_prefix}}.txn_state_q <= 2'd0;
        {%- endif %}
    end else begin
        if({{wbuf.get_trigger(node)}}) begin
            {{wbuf_prefix}}.pending <= '0;
            {{wbuf_prefix}}.data <= '0;
            {{wbuf_prefix}}.biten <= '0;
        end
        {%- for segment in segments %}
        if({{segment.strobe}} && decoded_req_is_wr) begin
            {{wbuf_prefix}}.pending <= '1;
            {%- if node.is_msb0_order %}
            {{wbuf_prefix}}.data{{segment.bslice}} <= ({{wbuf_prefix}}.data{{segment.bslice}} & ~decoded_wr_biten_bswap) | (decoded_wr_data_bswap & decoded_wr_biten_bswap);
            {{wbuf_prefix}}.biten{{segment.bslice}} <= {{wbuf_prefix}}.biten{{segment.bslice}} | decoded_wr_biten_bswap;
            {%- else %}
            {{wbuf_prefix}}.data{{segment.bslice}} <= ({{wbuf_prefix}}.data{{segment.bslice}} & ~decoded_wr_biten) | (decoded_wr_data & decoded_wr_biten);
            {{wbuf_prefix}}.biten{{segment.bslice}} <= {{wbuf_prefix}}.biten{{segment.bslice}} | decoded_wr_biten;
            {%- endif %}
        end
        {%- endfor %}
        {%- if is_own_trigger %}
        {{wbuf_prefix}}.trigger_q <= {{wbuf.get_raw_trigger(node)}};
        {%- endif %}
        {%- if monitor_txn %}
        if({{ txn_signal }}_commit_fire) begin
            {{wbuf_prefix}}.txn_mask <= '0;
            {{wbuf_prefix}}.txn_state_q <= 2'd3;
        end else begin
            {%- for segment in segments %}
            if({{ txn_signal }}_seg_wr[{{loop.index0}}]) begin
                {{wbuf_prefix}}.txn_mask[{{loop.index0}}] <= 1'b1;
            end
            {%- endfor %}
            if(|{{ txn_signal }}_seg_wr) begin
                {{wbuf_prefix}}.txn_state_q <= 2'd1;
            end else if({{wbuf_prefix}}.txn_state_q == 2'd3) begin
                {{wbuf_prefix}}.txn_state_q <= 2'd0;
            end
        end
        {{wbuf_prefix}}.txn_notify <= {{ txn_signal }}_commit_fire;
        {%- endif %}
    end
end
{%- if monitor_txn %}

assign {{wbuf.get_txn_output_path(node, 'txn_state')}} =
    {{ txn_signal }}_commit_fire ? 2'd2 : {{wbuf_prefix}}.txn_state_q;
assign {{wbuf.get_txn_output_path(node, 'txn_notify')}} = {{wbuf_prefix}}.txn_notify;
assign {{wbuf.get_txn_output_path(node, 'txn_segment_mask')}} = {{wbuf_prefix}}.txn_mask;
{%- endif %}
