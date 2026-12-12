.. _enum_check:

Enumeration Mode Constraint
===========================

A field that uses the SystemRDL ``encode`` property is backed by an ordinary
``logic`` vector, so by default software is free to write any bit pattern into
it - including encodings that are not members of the enumeration. The
``enum_check`` user-defined property turns on hardware mode-constraint checking
for such a field.

When enabled, a software write only updates the field if the value driven into
the field matches one of the enumeration's legal members. A write that would
otherwise load a reserved encoding is rejected for that field:

*   The previous legal mode is retained; the reserved value is never stored or
    read back as the field's current value.
*   The bus write response for the offending transaction reports an error via
    the module's ``enum_error`` output (which is also combined into the CPU
    interface's write-error response, e.g. APB ``PSLVERR``).
*   Other fields written by the same transaction - including fields that share
    the same byte - are still updated according to their own write strobes.
    Each field's mask can therefore be updated independently.

The check is purely combinational on the in-flight write, so back-to-back legal
accesses retain their original throughput; the additional logic adds no extra
wait states. Fields that do not enable ``enum_check`` keep their legacy
read/write behavior unchanged.

Properties
----------

.. literalinclude:: ../../hdl-src/regblock_udps.rdl
    :lines: 56-59

This UDP definition, along with others supported by PeakRDL-regblock, can be
enabled by compiling the following file along with your design:
:download:`regblock_udps.rdl <../../hdl-src/regblock_udps.rdl>`.

.. describe:: enum_check

    *   Assigned value is a boolean.
    *   Only valid on a software-writable field that also sets ``encode`` to a
        user-defined enumeration.
    *   Only supported with the ordinary software write action; it is
        incompatible with explicit ``onwrite`` actions such as ``wset`` or
        ``woclr`` whose next value is not the written encoding.

Reset Rule
----------

Any field encoded with an enumeration must have a constant reset value that is
one of the enumeration's legal members. An export error is raised if the reset
value resolves to an encoding that the enumeration cannot interpret, so a
constrained (or any encoded) field always comes out of reset in a defined mode.

Scope and Naming
----------------

Enumerations declared in different scopes may reuse the same short type name
with different member tables (for example two board generations). Each
enumeration is emitted with a scope-qualified SystemVerilog name, and each
constrained field is checked against its own enumeration, so status and reset
ownership remain independently queryable.

Example
-------

.. code-block:: systemrdl

    addrmap top {
        enum mode_e {
            m_a = 3;
            m_b = 4;
        };

        reg {
            field {
                encode = mode_e;
                enum_check;
                sw=rw; hw=na;
            } mode[2:0] = mode_e::m_b;

            // ordinary field sharing the same byte
            field {
                sw=rw; hw=na;
            } adj[7:3] = 0;
        } r0;
    };
