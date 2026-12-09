Addrmap/Regfile Properties
==========================

.. note:: Any properties not explicitly listed here are either implicitly
    supported, or are not relevant to the regblock exporter and are ignored.


errextbus
---------
|NO|

sharedextbus
------------
|NO|


--------------------------------------------------------------------------------

Addrmap Properties
==================

bigendian/littleendian
----------------------
|YES|

Controls the byte order used for software-accessible multi-byte registers.
The selected order applies to the enclosing addrmap and is inherited by
nested components unless a nested addrmap explicitly selects a different
order. Little-endian is the default when neither property is specified.

rsvdset
-------
|NO|
