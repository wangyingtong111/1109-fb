#
# This file is part of LiteI2C.
#
# Copyright (c) 2024 Fin Maaß <f.maass@vogl-electronic.com>
# SPDX-License-Identifier: BSD-2-Clause

from migen import *
from migen.genlib.cdc import MultiReg

# Core <-> PHY Layouts -----------------------------------------------------------------------------

"""
Stream layout for LiteI2CCore->PHY connection:
data - data to be transmitted
addr - slave address
len_tx - number of bytes to transmit
len_rx - number of bytes to receive
"""
i2c_core2phy_layout = [
    ("data",     32),
    ("addr",     7),
    ("len_tx",   3),
    ("len_rx",   3),
    ("recover",  1)
]
"""
Stream layout for PHY->LiteI2CCore connection
data - received data
nack - NACK signal
bus_error - bus error signal
unfinished_tx - another tx transfer is expected
unfinished_rx - another rx transfer is expected
stage - furthest protocol phase reached by this result chunk
error - classified failure reason
addr - target address used by this result
seq - rolling result sequence number
tx_acked - number of transmit data bytes acknowledged in this chunk
rx_count - number of receive data bytes returned in this chunk
"""
i2c_phy2core_layout = [
    ("data",      32),
    ("nack",       1),
    ("bus_error",  1),
    ("unfinished_tx", 1),
    ("unfinished_rx", 1),
    ("stage",      4),
    ("error",      3),
    ("addr",       7),
    ("seq",        4),
    ("tx_acked",   3),
    ("rx_count",   3)
]


class I2CStage:
    """Protocol phase reported by a transfer result."""
    IDLE           = 0
    START          = 1
    ADDRESS        = 2
    WRITE_DATA     = 3
    READ_DATA      = 4
    REPEATED_START = 5
    STOP           = 6
    BUS            = 7


class I2CResultError:
    """Classified transfer result."""
    NONE             = 0
    ADDRESS_NACK     = 1
    WRITE_DATA_NACK  = 2
    READ_DATA_NACK   = 3
    BUS_ERROR        = 4
    ARBITRATION_LOST = 5
    TIMEOUT          = 6
    NACK             = 7

# Helpers ------------------------------------------------------------------------------------------

class ResyncReg(Module):
    def __init__(self, src, dst, clock_domain):
        if clock_domain == "sys":
            self.comb += dst.eq(src)
        else:
            self.specials += MultiReg(src, dst, clock_domain)
