{% extends "lib/tb_base.sv" %}

{% block seq %}
    {% sv_line_anchor %}
    ##1;
    cb.rst <= '0;
    ##1;

    // Reset value is a legal, interpretable mode (m_b = 4)
    cpuif.assert_read('h0, 'h4);

    //---------------------------------
    // Legal mode write (m_a = 3)
    //---------------------------------
    cpuif.write('h0, 'h3);
    cpuif.assert_read('h0, 'h3);

    //---------------------------------
    // Reserved encodings are rejected on the bus and never latched
    //---------------------------------
    cpuif.write('h0, 'h0, 'hF, /*expects_err*/ 1'b1);
    cpuif.assert_read('h0, 'h3);

    cpuif.write('h0, 'h5, 'hF, 1'b1);
    cpuif.assert_read('h0, 'h3);

    cpuif.write('h0, 'h7, 'hF, 1'b1);
    cpuif.assert_read('h0, 'h3);

    //---------------------------------
    // A write carrying the current legal mode updates the adjacent field in
    // the same byte while the mode itself is retained
    //---------------------------------
    cpuif.write('h0, 'hA3);
    cpuif.assert_read('h0, 'hA3);

    //---------------------------------
    // Reserved mode while the adjacent field changes: the mode write is
    // rejected, but the mask-independent adjacent field still applies
    //---------------------------------
    cpuif.write('h0, 'h70, 'hF, 1'b1);
    cpuif.assert_read('h0, 'h73); // mode stays 3, adj becomes 0xE

    //---------------------------------
    // The next legal transaction has no lingering error and updates normally
    //---------------------------------
    cpuif.write('h2, 'hC);
    cpuif.assert_read('h2, 'hC);

    cpuif.write('h0, 'h4);
    cpuif.assert_read('h0, 'h04);

    //---------------------------------
    // Unchecked encoded field retains the legacy behavior: reserved values are
    // accepted and read back
    //---------------------------------
    cpuif.write('h4, 'h0);
    cpuif.assert_read('h4, 'h0);

{% endblock %}
