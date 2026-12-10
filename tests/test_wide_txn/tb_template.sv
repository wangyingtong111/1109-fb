{% extends "lib/tb_base.sv" %}

{% block seq %}
    {% sv_line_anchor %}
    integer event_count;
    integer a_event_count;
    integer b_event_count;
    integer event_log [0:15];
    logic [15:0] read_data;
    integer adjacent_base;
    integer equal_base;

    event_count = 0;
    a_event_count = 0;
    b_event_count = 0;
    for (int i = 0; i < 16; i++) begin
        event_log[i] = 0;
    end

    ##1;
    cb.rst <= 1'b0;
    repeat (2) @cb;

    if (cb.hwif_out.txn_a.txn_state !== 2'd0) $error("txn_a should be idle after reset");
    if (cb.hwif_out.txn_b.txn_state !== 2'd0) $error("txn_b should be idle after reset");
    if (cb.hwif_out.txn_a.txn_notify !== 1'b0) $error("txn_a notify should be idle after reset");
    if (cb.hwif_out.txn_b.txn_notify !== 1'b0) $error("txn_b notify should be idle after reset");
    if (cb.hwif_out.txn_a.txn_segment_mask !== 4'd0) $error("txn_a mask should be zero after reset");

    fork begin
        forever begin
            @(cb);
            if (cb.hwif_out.txn_a.txn_notify) begin
                a_event_count++;
                event_log[event_count] = 32'h41;
                event_count++;
            end
            if (cb.hwif_out.txn_b.txn_notify) begin
                b_event_count++;
                event_log[event_count] = 32'h42;
                event_count++;
            end
        end
    end join_none

    // A accepts only its low segment. Its visible value and transaction state stay partial.
    cpuif.write('h00, 16'h1111);
    repeat (2) @cb;
    if (cb.hwif_out.txn_a.value.value !== 64'h0) $error("A visible value changed after a partial segment");
    if (cb.hwif_out.txn_a.txn_state !== 2'd1) $error("A should report PARTIAL state");
    if (cb.hwif_out.txn_a.txn_segment_mask !== 4'b0001) $error("A low segment mask is incorrect");
    if (cb.hwif_out.txn_a.txn_notify !== 1'b0) $error("A notified before full commit");

    cpuif.assert_read('h00, 16'h0000);
    cpuif.assert_read('h02, 16'h0000);
    cpuif.assert_read('h04, 16'h0000);
    cpuif.assert_read('h06, 16'h0000);

    for (int pause_cycle = 0; pause_cycle < 8; pause_cycle++) begin
        @(cb);
        if (cb.hwif_out.txn_a.txn_state !== 2'd1) $error("A partial state changed while waiting");
        if (cb.hwif_out.txn_a.txn_segment_mask !== 4'b0001) $error("A segment mask changed while waiting");
        if (cb.hwif_out.txn_a.txn_notify !== 1'b0) $error("A notify asserted while waiting");
    end

    // B completes while A is still waiting for its remaining segments.
    cpuif.write('h08, 16'hAAAA);
    cpuif.write('h0a, 16'hBBBB);
    cpuif.write('h0c, 16'hCCCC);
    cpuif.write('h0e, 16'hDDDD);
    repeat (4) @cb;
    if (cb.hwif_out.txn_b.value.value !== 64'hDDDD_CCCC_BBBB_AAAA) $error("B committed value mismatch");
    if (b_event_count !== 1) $error("B produced more than one commit notification");
    if (event_log[event_count - 1] !== 32'h42) $error("B commit was not recorded");
    if (cb.hwif_out.txn_a.txn_state !== 2'd1) $error("A state was disturbed by independent B commit");
    if (cb.hwif_out.txn_a.txn_segment_mask !== 4'b0001) $error("A mask was disturbed by independent B commit");
    if (a_event_count !== 0) $error("A notified while still partial");

    // A now completes. Actual effective commit order is B then A.
    cpuif.write('h02, 16'h2222);
    cpuif.write('h04, 16'h3333);
    cpuif.write('h06, 16'h4444);
    repeat (4) @cb;
    if (cb.hwif_out.txn_a.value.value !== 64'h4444_3333_2222_1111) $error("A committed value mismatch");
    if (a_event_count !== 1) $error("A produced more than one commit notification");
    if (event_log[event_count - 2] !== 32'h42 || event_log[event_count - 1] !== 32'h41) begin
        $error("Interleaved notification order was not B then A");
    end

    // Adjacent complete transactions to two independent registers.
    adjacent_base = event_count;
    cpuif.write('h00, 16'h1001);
    cpuif.write('h02, 16'h2002);
    cpuif.write('h04, 16'h3003);
    cpuif.write('h06, 16'h4004);
    repeat (4) @cb;
    cpuif.write('h08, 16'ha00a);
    cpuif.write('h0a, 16'hb00b);
    cpuif.write('h0c, 16'hc00c);
    cpuif.write('h0e, 16'hd00d);
    repeat (4) @cb;
    if (cb.hwif_out.txn_a.value.value !== 64'h4004_3003_2002_1001) $error("Adjacent A value mismatch");
    if (cb.hwif_out.txn_b.value.value !== 64'hd00d_c00c_b00b_a00a) $error("Adjacent B value mismatch");
    if (event_count - adjacent_base !== 2) $error("Adjacent transactions produced wrong event count");
    if (event_log[adjacent_base] !== 32'h41 || event_log[adjacent_base + 1] !== 32'h42) begin
        $error("Adjacent notification order was not A then B");
    end
    if (a_event_count !== 2 || b_event_count !== 2) $error("Independent register event counts incorrect");

    // Rewriting every segment with the same visible value is still a complete access.
    equal_base = event_count;
    cpuif.write('h00, 16'h1001);
    repeat (2) @cb;
    if (cb.hwif_out.txn_a.txn_state !== 2'd1) $error("Equal-value first segment did not enter PARTIAL");
    if (event_count !== equal_base) $error("Equal-value partial segment produced a notification");
    cpuif.write('h02, 16'h2002);
    cpuif.write('h04, 16'h3003);
    cpuif.write('h06, 16'h4004);
    repeat (4) @cb;
    if (cb.hwif_out.txn_a.value.value !== 64'h4004_3003_2002_1001) $error("Equal-value commit changed the visible value");
    if (event_count !== equal_base + 1) $error("Equal-value full access did not produce exactly one notification");
    if (event_log[equal_base] !== 32'h41) $error("Equal-value commit attributed to the wrong register");
    if (a_event_count !== 3) $error("A total notification count is incorrect");

    // An unsegmented register keeps the existing direct access/read semantics.
    cpuif.write('h10, 16'hbeef);
    repeat (2) @cb;
    cpuif.assert_read('h10, 16'hbeef);

    $display("TEST_WIDE_TXN_PASSED events=%0d", event_count);
{% endblock %}
