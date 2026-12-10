{% extends "lib/tb_base.sv" %}

{% block seq %}
    {% sv_line_anchor %}
    cb.hwif_in.commit_block_n <= '1;
    ##1;
    cb.rst <= '0;
    ##1;

    //--------------------------------------------------------------------------
    // Read-only register behaves as before
    //--------------------------------------------------------------------------
    cpuif.assert_read('h18, 'h5A5A);

    //--------------------------------------------------------------------------
    // Rejected commit: reported, old config kept, candidate retained
    //--------------------------------------------------------------------------
    cpuif.assert_read('h00, 'h0);
    cpuif.assert_read('h02, 'h0);
    cpuif.write('h00, 'h0201);
    cpuif.write('h02, 'h0403);
    cpuif.assert_read('h00, 'h0);
    cpuif.assert_read('h02, 'h0);
    assert(cb.hwif_out.range_lo.start_addr.value == 0);
    assert(cb.hwif_out.range_hi.end_addr.value == 0);
    // Commit attempt is rejected and reported with an error response
    cpuif.write('h04, 'h1, 'hFFFF, 1'b1);
    @cb;
    assert(cb.hwif_out.range_lo.start_addr.value == 0);
    assert(cb.hwif_out.range_lo.end_addr.value == 0);
    assert(cb.hwif_out.range_hi.start_addr.value == 0);
    cpuif.assert_read('h00, 'h0);
    cpuif.assert_read('h02, 'h0);
    // Candidate was retained. Open the gate and retry the commit
    cb.hwif_in.commit_ok <= '1;
    cpuif.write('h04, 'h1, 'hFFFF, 1'b0);
    @cb;
    assert(cb.hwif_out.range_lo.start_addr.value == 'h01);
    assert(cb.hwif_out.range_lo.end_addr.value == 'h02);
    assert(cb.hwif_out.range_hi.start_addr.value == 'h03);
    assert(cb.hwif_out.range_hi.end_addr.value == 'h04);
    cpuif.assert_read('h00, 'h0201);
    cpuif.assert_read('h02, 'h0403);

    //--------------------------------------------------------------------------
    // Partial-byte candidate still commits a complete register
    //--------------------------------------------------------------------------
    cpuif.write('h00, 'h0005, 'h00FF);
    cpuif.write('h04, 'h1, 'hFFFF, 1'b0);
    @cb;
    assert(cb.hwif_out.range_lo.start_addr.value == 'h05);
    assert(cb.hwif_out.range_lo.end_addr.value == 'h02);
    cpuif.assert_read('h00, 'h0205);

    //--------------------------------------------------------------------------
    // Independent groups are not blocked while a group waits
    //--------------------------------------------------------------------------
    cb.hwif_in.commit_ok <= '0;
    cpuif.write('h00, 'h0706);
    // Normal write takes effect immediately
    cpuif.write('h16, 'h00AA, 'hFFFF, 1'b0);
    @cb;
    assert(cb.hwif_out.normal_reg.f.value == 'h00AA);
    // Ungated group still commits even though the gated group is rejected
    cpuif.write('h14, 'h00BB);
    cpuif.write('h04, 'h1, 'hFFFF, 1'b1);
    @cb;
    assert(cb.hwif_out.plain_buffered.f.value == 'h00BB);
    assert(cb.hwif_out.range_lo.start_addr.value == 'h05);
    // Retry with the gate open
    cb.hwif_in.commit_ok <= '1;
    cpuif.write('h04, 'h1, 'hFFFF, 1'b0);
    @cb;
    assert(cb.hwif_out.range_lo.start_addr.value == 'h06);
    assert(cb.hwif_out.range_lo.end_addr.value == 'h07);

    //--------------------------------------------------------------------------
    // Self-triggered wide register with active-low gate
    //--------------------------------------------------------------------------
    cpuif.write('h08, 'hCDEF);
    cpuif.write('h0A, 'h89AB);
    cpuif.write('h0C, 'h4567, 'hFFFF, 1'b0);
    cpuif.write('h0E, 'h0123, 'hFFFF, 1'b1);
    @cb; @cb;
    assert(cb.hwif_out.wide_reg.f.value == 0);
    cb.hwif_in.commit_block_n <= '0;
    cpuif.write('h0E, 'h0123, 'hFFFF, 1'b0);
    @cb; @cb;
    assert(cb.hwif_out.wide_reg.f.value == 64'h0123_4567_89AB_CDEF);
    cpuif.assert_read('h08, 'hCDEF);
    cpuif.assert_read('h0E, 'h0123);

    //--------------------------------------------------------------------------
    // Gate driven by a field in another register
    //--------------------------------------------------------------------------
    cpuif.write('h12, 'h0F0F);
    cpuif.write('h04, 'h1, 'hFFFF, 1'b1);
    @cb;
    assert(cb.hwif_out.gated_by_field.f.value == 0);
    cpuif.write('h10, 'h1);
    cpuif.write('h04, 'h1, 'hFFFF, 1'b0);
    @cb;
    assert(cb.hwif_out.gated_by_field.f.value == 'h0F0F);
    cpuif.assert_read('h12, 'h0F0F);

{% endblock %}
