#
# This file is part of LiteX.
#
# Copyright (c) 2018-2021 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

"""
Error Correcting Code

Hamming codes with additional parity (SECDED):
- Single Error Correction
- Double Error Detection

This module contains modules for SECDED (Single Error Correction, Double Error Detection) ECC encoding
and decoding.
"""

from migen import *

from litex.gen import *

# Helpers ------------------------------------------------------------------------------------------

def compute_m_n(k):
    """
    Compute the number of syndrome and data bits.

    This function computes the number of syndrome bits, `m`, and data bits, `n`, given the length of
    the input binary string, `k`.

    Args:
        k (int): The length of the input binary string.

    Returns:
        tuple: A tuple containing the number of syndrome and data bits.
    """
    m = 1
    while (2**m < (m + k + 1)):
        m = m + 1;
    n = m + k
    return m, n

def compute_syndrome_positions(m):
    """
    Compute the positions of the syndrome bits.

    This function computes the positions of the syndrome bits in the codeword, given the number of
    syndrome bits, `m`.

    Args:
        m (int): The number of syndrome bits.

    Returns:
        list: A list of the positions of the syndrome bits in the codeword.
    """
    r = []
    i = 1
    while i <= m:
        r.append(i)
        i = i << 1
    return r

def compute_data_positions(m):
    """
    Compute the positions of the data bits.

    This function computes the positions of the data bits in the codeword, given the number of
    syndrome bits, `m`.

    Args:
        m (int): The number of syndrome bits.

    Returns:
        list: A list of the positions of the data bits in the codeword.
    """
    r = []
    e = compute_syndrome_positions(m)
    for i in range(1, m + 1):
        if not i in e:
            r.append(i)
    return r

def compute_cover_positions(m, p):
    """
    Compute the positions of the bits covered by a syndrome bit.

    This function computes the positions of the bits covered by a syndrome bit in the codeword, given
    the number of syndrome bits, `m`, and the position of the syndrome bit, `p`.

    Args:
        m (int): The number of syndrome bits.
        p (int): The position of the syndrome bit.

    Returns:
        list: A list of the positions of the bits covered by the syndrome bit in the codeword.
    """
    r = []
    i = p
    while i <= m:
        for j in range(min(p, m - i + 1)):
            r.append(i + j)
        i += 2*p
    return r

# SECDED (Single Error Correction, Double Error Detection) -----------------------------------------

class SECDED:
    """
    The SECDED class provides methods for encoding and decoding data using the SECDED (Single Error
    Correction, Double Error Detection) method.
    """
    def place_data(self, data, codeword):
        """
        Place the data bits in the codeword.

        This method places the input data bits in the codeword, setting the values of the data bits
        in the codeword.

        Args:
            data (list)     : A list of the data bits to be placed in the codeword.
            codeword (list) : A list of the codeword bits.
        """
        d_pos = compute_data_positions(len(codeword))
        for i, d in enumerate(d_pos):
            self.comb += codeword[d-1].eq(data[i])

    def extract_data(self, codeword, data):
        """
        Extract the data bits from the codeword.

        This method extracts the data bits from the codeword, setting the values of the data bits to
        be the values of the data bits in the codeword.

        Args:
            codeword (list) : A list of the codeword bits.
            data (list)     : A list of the data bits to be extracted from the codeword.
        """
        d_pos = compute_data_positions(len(codeword))
        for i, d in enumerate(d_pos):
            self.comb += data[i].eq(codeword[d-1])

    def compute_syndrome(self, codeword, syndrome):
        """
        Compute the syndrome bits for the codeword.

        This method computes the syndrome bits for the given codeword, setting the values of the
        syndrome bits.

        Args:
            codeword (list): A list of the codeword bits.
            syndrome (list): A list of the syndrome bits to be computed.
        """
        p_pos = compute_syndrome_positions(len(codeword))
        for i, p in enumerate(p_pos):
            pn = Signal()
            c_pos = compute_cover_positions(len(codeword), 2**i)
            for c in c_pos:
                new_pn = Signal()
                self.comb += new_pn.eq(pn ^ codeword[c-1])
                pn = new_pn
            self.comb += syndrome[i].eq(pn)

    def place_syndrome(self, syndrome, codeword):
        """
        Place the syndrome bits in the codeword.

        This method places the input syndrome bits in the codeword, setting the values of the syndrome
        bits in the codeword.

        Args:
            syndrome (list): A list of the syndrome bits to be placed in the codeword.
            codeword (list): A list of the codeword bits.
        """
        p_pos = compute_syndrome_positions(len(codeword))
        for i, p in enumerate(p_pos):
            self.comb += codeword[p-1].eq(syndrome[i])

    def compute_parity(self, codeword, parity):
        """
        Compute the parity bit of the input data.

        This function computes the parity bit of the input data, given the length of the input data,
        data`, and the parity bit, `parity`.

        Args:
            data (list)     : The input data.
            parity (Signal) : The parity bit.

        Returns:
            Signal: The computed parity bit.
        """
        self.comb += parity.eq(Reduce("XOR", [codeword[i] for i in range(len(codeword))]))

# ECC Encoder --------------------------------------------------------------------------------------

class ECCEncoder(SECDED, LiteXModule):
    """
    ECCEncoder

    This module does the ECC (Error Correcting Code) encoding using the SECDED (Single Error Correction,
    Double Error Detection) method. This class provides methods for encoding data, computing
    the parity bits, and generating the codeword.

    Generates the codeword and parity bits for the input data.
    """
    def __init__(self, k):
        m, n = compute_m_n(k)

        self.i = i = Signal(k)
        self.o = o = Signal(n + 1)

        # # #

        syndrome     = Signal(m)
        parity       = Signal()
        codeword_d   = Signal(n)
        codeword_d_p = Signal(n)
        codeword     = Signal(n + 1)

        # Place data bits in codeword.
        self.place_data(i, codeword_d)

        # Compute and place syndrome bits.
        self.compute_syndrome(codeword_d, syndrome)
        self.comb += codeword_d_p.eq(codeword_d)
        self.place_syndrome(syndrome, codeword_d_p)

        # Compute parity.
        self.compute_parity(codeword_d_p, parity)

        # Output codeword + parity.
        self.comb += o.eq(Cat(parity, codeword_d_p))

# ECC readback status -----------------------------------------------------------------------------

ECC_READ_STATUS_UNCHECKED     = 0b00
ECC_READ_STATUS_ORIGINAL      = 0b01
ECC_READ_STATUS_CORRECTED     = 0b10
ECC_READ_STATUS_UNCORRECTABLE = 0b11

ECC_READ_STATUS_RAW = ECC_READ_STATUS_ORIGINAL

ECC_READ_MODE_CORRECT = 0b00
ECC_READ_MODE_RAW     = 0b01


class ECCReadStatus:
    UNCHECKED     = ECC_READ_STATUS_UNCHECKED
    ORIGINAL      = ECC_READ_STATUS_ORIGINAL
    RAW           = ECC_READ_STATUS_RAW
    CORRECTED     = ECC_READ_STATUS_CORRECTED
    UNCORRECTABLE = ECC_READ_STATUS_UNCORRECTABLE


class ECCReadMode:
    CORRECT = ECC_READ_MODE_CORRECT
    RAW     = ECC_READ_MODE_RAW


# ECC Decoder --------------------------------------------------------------------------------------

class ECCDecoder(SECDED, LiteXModule):
    """
    ECCDecoder

    This modules does the ECC (Error Correcting Code) decoding using the SECDED (Single Error Correction,
    Double Error Detection) method.

    Generates output data from codeword + parity bits  + sed/dec detection.
    """
    def __init__(self, k):
        m, n = compute_m_n(k)

        self.enable = Signal()
        self.i = i  = Signal(n + 1)
        self.o = o  = Signal(k)

        self.sec = sec = Signal()
        self.ded = ded = Signal()
        self.status = Signal(2, reset=ECC_READ_STATUS_UNCHECKED)

        # # #

        syndrome   = Signal(m)
        parity     = Signal()
        codeword   = Signal(n)
        codeword_c = Signal(n)

        # Input codeword + parity.
        self.compute_parity(i, parity)
        self.comb += codeword.eq(i[1:])

        # Compute_syndrome
        self.compute_syndrome(codeword, syndrome)
        self.comb += If(~self.enable, syndrome.eq(0))

        # Locate/correct codeword error bit if any and flip it.
        cases = {}
        cases["default"] = codeword_c.eq(codeword)
        for i in range(1, 2**len(syndrome)):
            cases[i] = codeword_c.eq(codeword ^ (1<<(i-1)))
        self.comb += Case(syndrome, cases)

        # Extract data / status.
        self.extract_data(codeword_c, o)
        self.comb += [
            # An overall-parity-bit error has odd parity and a zero syndrome. It still counts
            # as a single-bit error even though no payload bit needs to be corrected.
            sec.eq(self.enable & parity),
            ded.eq(self.enable & (syndrome != 0) & ~parity),
        ]
        self.comb += [
            If(~self.enable,
                self.status.eq(ECC_READ_STATUS_UNCHECKED)
            ).Elif(sec,
                self.status.eq(ECC_READ_STATUS_CORRECTED)
            ).Elif(ded,
                self.status.eq(ECC_READ_STATUS_UNCORRECTABLE)
            ).Else(
                self.status.eq(ECC_READ_STATUS_ORIGINAL)
            ),
        ]

# ECC readback ------------------------------------------------------------------------------------

class ECCReadback(SECDED, LiteXModule):
    """
    Combinational ECC readback with explicit result states.

    The returned state is derived from the SECDED syndrome and overall parity, never from a
    comparison between the raw and corrected payloads.  In raw mode ``o`` is the payload extracted
    from the untouched codeword while ``status`` still reports the actual ECC result.
    """
    def __init__(self, k):
        m, n = compute_m_n(k)

        self.enable     = Signal(reset=1)
        self.check_enable = self.enable
        self.raw_mode   = Signal()
        self.raw        = self.raw_mode
        self.mode       = Signal(2, reset=ECC_READ_MODE_CORRECT)

        self.i = i = Signal(n + 1)

        self.raw_data       = Signal(k)
        self.corrected_data = Signal(k)
        self.o              = Signal(k)

        self.status        = Signal(2, reset=ECC_READ_STATUS_UNCHECKED)
        self.original      = Signal()
        self.corrected     = Signal()
        self.uncorrectable = Signal()
        self.unchecked     = Signal()
        self.checked       = Signal()
        self.detected      = Signal()
        self.sec           = Signal()
        self.ded           = Signal()

        self.raw_codeword = Signal(n + 1)

        self.decoder = ECCDecoder(k)
        raw_codeword = Signal(n)
        raw_select = self.raw_mode | (self.mode == ECC_READ_MODE_RAW)

        self.extract_data(raw_codeword, self.raw_data)
        self.comb += [
            self.decoder.i.eq(i),
            self.decoder.enable.eq(self.enable),
            raw_codeword.eq(i[1:]),
            self.corrected_data.eq(self.decoder.o),
            self.raw_codeword.eq(i),

            self.sec.eq(self.decoder.sec),
            self.ded.eq(self.decoder.ded),
            self.checked.eq(self.enable),
            self.detected.eq(self.decoder.sec | self.decoder.ded),
            self.status.eq(self.decoder.status),

            self.original.eq(self.status == ECC_READ_STATUS_ORIGINAL),
            self.corrected.eq(self.status == ECC_READ_STATUS_CORRECTED),
            self.uncorrectable.eq(self.status == ECC_READ_STATUS_UNCORRECTABLE),
            self.unchecked.eq(self.status == ECC_READ_STATUS_UNCHECKED),

            If(raw_select,
                self.o.eq(self.raw_data)
            ).Else(
                self.o.eq(self.decoder.o)
            ),
        ]


class ECCReadPort(LiteXModule):
    """
    Registered read port for a sampled ECC-protected storage word.

    A request captures the complete codeword, mode and check configuration at acceptance.  The
    returned result group is registered and remains stable while the downstream response is not
    ready or ``pause`` is asserted.  Configuration changes after acceptance only affect later
    requests.  With ``ready`` asserted, one request and one result complete per clock cycle and
    the registered diagnostic path adds one cycle.
    """
    def __init__(self, k):
        m, n = compute_m_n(k)

        self.i = Signal(n + 1)

        self.enable       = Signal(reset=1)
        self.check_enable = self.enable
        self.raw_mode     = Signal()
        self.raw          = self.raw_mode
        self.mode         = Signal(2, reset=ECC_READ_MODE_CORRECT)

        self.request     = Signal()
        self.req_valid   = self.request
        self.accept      = Signal()
        self.req_ready   = self.accept
        self.pause       = Signal()

        self.valid = Signal()
        self.ready = Signal()

        self.data           = Signal(k)
        self.raw_data       = Signal(k)
        self.corrected_data = Signal(k)
        self.status         = Signal(2, reset=ECC_READ_STATUS_UNCHECKED)
        self.original       = Signal()
        self.corrected      = Signal()
        self.uncorrectable  = Signal()
        self.unchecked      = Signal()
        self.sec            = Signal()
        self.ded            = Signal()
        self.checked        = Signal()
        self.detected       = Signal()
        self.raw_codeword   = Signal(n + 1)
        self.accepted_raw   = Signal()
        self.accepted_check = Signal(reset=1)

        self.readback = ECCReadback(k)
        raw_select = self.raw_mode | (self.mode == ECC_READ_MODE_RAW)

        self.comb += [
            self.readback.i.eq(self.i),
            self.readback.enable.eq(self.enable),
            self.readback.raw_mode.eq(self.raw_mode),
            self.readback.mode.eq(self.mode),

            self.accept.eq(
                self.req_valid &
                ~self.pause &
                (~self.valid | self.ready)
            ),
        ]

        self.sync += [
            If(self.accept,
                self.valid.eq(1),
                self.data.eq(self.readback.o),
                self.raw_data.eq(self.readback.raw_data),
                self.corrected_data.eq(self.readback.corrected_data),
                self.status.eq(self.readback.status),
                self.original.eq(self.readback.original),
                self.corrected.eq(self.readback.corrected),
                self.uncorrectable.eq(self.readback.uncorrectable),
                self.unchecked.eq(self.readback.unchecked),
                self.sec.eq(self.readback.sec),
                self.ded.eq(self.readback.ded),
                self.checked.eq(self.readback.checked),
                self.detected.eq(self.readback.detected),
                self.raw_codeword.eq(self.i),
                self.accepted_raw.eq(raw_select),
                self.accepted_check.eq(self.enable),
            ).Elif(self.valid & self.ready & ~self.pause,
                self.valid.eq(0)
            ),
        ]


SampledECCReadPort = ECCReadPort
SampleECCReadPort  = ECCReadPort
ECCReadbackPort    = ECCReadPort
SampledStorageReadPort = ECCReadPort
SampleStorageECCReadPort = ECCReadPort
ECCDiagnosticReadPort = ECCReadPort
