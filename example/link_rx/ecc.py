"""SECDED (single error correction, double error detection) codec.

The teaching link uses fixed length headers.  A header carries an 8-bit
payload sample protected by a Hamming(12,8) code (4 check bits) plus one
overall parity bit, giving the classic SECDED protection:

* no error              -> the header is accepted as clean,
* a single bit error    -> the failing bit is located and corrected,
* a double bit error    -> detected but not correctable.

The 12 Hamming-protected bits are numbered with the standard convention:
positions that are powers of two hold check bits, every other position
holds a payload bit.  A 13th position (index 12) holds the overall parity
bit that covers all twelve Hamming bits.

The codec is written as plain MyHDL combinational logic so it can be
simulated directly and converted to Verilog/VHDL.  The companion
``ecc_model`` functions are pure-Python reference implementations used by
the test bench to predict the expected hardware behaviour.
"""

from myhdl import block, always_comb, Signal, intbv

PAYLOAD_BITS = 8
CHECK_BITS = 4
HAMMING_BITS = 12
CODEWORD_BITS = 13

# Status classes reported by the decoder.
STATUS_CLEAN = 0       # syndrome zero and even overall parity
STATUS_CORRECTED = 1   # single payload bit flipped back
STATUS_CHECK_FIX = 2   # single error located on a check / parity bit
STATUS_UNCORRECTABLE = 3  # double (or otherwise ambiguous) error

# Bit positions inside the 12-bit Hamming word.
CHECK_POSITIONS = (1, 2, 4, 8)
PARITY_POSITION = 12


def _hamming_positions():
    """Return (payload position, hamming index) for every payload bit."""
    positions = []
    for index in range(1, HAMMING_BITS + 1):
        if index not in CHECK_POSITIONS:
            positions.append(index)
    return positions


PAYLOAD_POSITIONS = _hamming_positions()


def parity_covered(index):
    """Hamming check bit ``index`` covers positions having that bit set."""
    return [
        position
        for position in range(1, HAMMING_BITS + 1)
        if position & index
    ]


def encode_hamming(payload):
    """Pure-Python reference encoder used by the test bench."""
    word = 0
    for payload_index, position in enumerate(PAYLOAD_POSITIONS):
        if (payload >> payload_index) & 1:
            word |= 1 << (position - 1)
    for check in CHECK_POSITIONS:
        value = 0
        for position in parity_covered(check):
            if position == check:
                continue
            value ^= (word >> (position - 1)) & 1
        if value:
            word |= 1 << (check - 1)
    overall = parity12(word)
    return word | (overall << PARITY_POSITION)


def parity12(word):
    value = 0
    for index in range(HAMMING_BITS):
        value ^= (word >> index) & 1
    return value


def decode_hamming(codeword):
    """Pure-Python reference decoder.

    Returns ``(status, corrected_payload, error_position)`` where
    ``error_position`` is the 0-based codeword bit that was flipped for a
    single error, otherwise -1.
    """
    word = codeword & ((1 << HAMMING_BITS) - 1)
    overall_in = (codeword >> PARITY_POSITION) & 1
    syndrome = 0
    for check in CHECK_POSITIONS:
        value = 0
        for position in parity_covered(check):
            value ^= (word >> (position - 1)) & 1
        if value:
            syndrome |= check
    even_parity = parity12(word) ^ overall_in == 0

    if syndrome == 0 and even_parity:
        payload = _extract_payload(word)
        return STATUS_CLEAN, payload, -1

    if syndrome != 0 and not even_parity:
        corrected = word ^ (1 << (syndrome - 1))
        payload = _extract_payload(corrected)
        if syndrome in CHECK_POSITIONS:
            return STATUS_CHECK_FIX, payload, syndrome - 1
        return STATUS_CORRECTED, payload, syndrome - 1

    # Syndrome zero with odd parity means only the overall parity bit is
    # wrong; any other combination is a double error we cannot trust.
    if syndrome == 0 and not even_parity:
        return STATUS_CHECK_FIX, _extract_payload(word), PARITY_POSITION
    return STATUS_UNCORRECTABLE, _extract_payload(word), -1


def _extract_payload(word):
    payload = 0
    for payload_index, position in enumerate(PAYLOAD_POSITIONS):
        if (word >> (position - 1)) & 1:
            payload |= 1 << payload_index
    return payload


@block
def ecc_encoder(payload, codeword):
    """Combinational SECDED encoder.

    payload  -- 8-bit input sample
    codeword -- 13-bit protected header output
    """

    @always_comb
    def logic():
        word = intbv(0)[HAMMING_BITS:]
        # Payload bits live at hamming positions 3,5,6,7,9,10,11,12 which
        # are word indices 2,4,5,6,8,9,10,11.
        word[2] = payload[0]
        word[4] = payload[1]
        word[5] = payload[2]
        word[6] = payload[3]
        word[8] = payload[4]
        word[9] = payload[5]
        word[10] = payload[6]
        word[11] = payload[7]
        # Check bit at word index 0 (hamming position 1).
        word[0] = (
            word[2] ^ word[4] ^ word[6] ^ word[8] ^ word[10]
        )
        # Check bit at word index 1 (hamming position 2).
        word[1] = (
            word[2] ^ word[5] ^ word[6] ^ word[9] ^ word[10]
        )
        # Check bit at word index 3 (hamming position 4).
        word[3] = word[4] ^ word[5] ^ word[6] ^ word[11]
        # Check bit at word index 7 (hamming position 8).
        word[7] = word[8] ^ word[9] ^ word[10] ^ word[11]
        codeword.next[HAMMING_BITS:] = word
        overall = False
        for index in range(12):
            overall ^= word[index]
        codeword.next[PARITY_POSITION] = overall

    return logic


@block
def ecc_decoder(codeword, status, corrected_payload, error_position):
    """Combinational SECDEC decoder.

    codeword          -- 13-bit received header
    status            -- one of the STATUS_* constants
    corrected_payload -- payload after applying any located correction
    error_position    -- 0-based corrected bit, 15 when no single error
    """

    no_error_position = CODEWORD_BITS + 2  # fits in a 4-bit field

    @always_comb
    def logic():
        word = intbv(0)[HAMMING_BITS:]
        word[:] = codeword[HAMMING_BITS:]
        syndrome = intbv(0)[CHECK_BITS:]
        syndrome[0] = (
            word[0] ^ word[2] ^ word[4] ^ word[6] ^ word[8] ^ word[10]
        )
        syndrome[1] = (
            word[1] ^ word[2] ^ word[5] ^ word[6] ^ word[9] ^ word[10]
        )
        syndrome[2] = word[3] ^ word[4] ^ word[5] ^ word[6] ^ word[11]
        syndrome[3] = word[7] ^ word[8] ^ word[9] ^ word[10] ^ word[11]

        even_parity = True
        for index in range(12):
            even_parity ^= word[index]
        even_parity ^= codeword[PARITY_POSITION]

        corrected = intbv(0)[HAMMING_BITS:]
        corrected[:] = word
        if syndrome != 0:
            corrected[syndrome - 1] ^= 1

        corrected_payload.next[0] = corrected[2]
        corrected_payload.next[1] = corrected[4]
        corrected_payload.next[2] = corrected[5]
        corrected_payload.next[3] = corrected[6]
        corrected_payload.next[4] = corrected[8]
        corrected_payload.next[5] = corrected[9]
        corrected_payload.next[6] = corrected[10]
        corrected_payload.next[7] = corrected[11]

        if syndrome == 0:
            if even_parity:
                status.next = STATUS_CLEAN
                error_position.next = no_error_position
            else:
                # Only the overall parity bit itself can fail this way.
                status.next = STATUS_CHECK_FIX
                error_position.next = PARITY_POSITION
        else:
            if even_parity:
                # Non-zero syndrome with even parity is a double error.
                status.next = STATUS_UNCORRECTABLE
                error_position.next = no_error_position
            else:
                error_position.next = syndrome - 1
                # Power-of-two syndrome means the located bit is a check bit.
                syndrome_onehot = ((syndrome - 1) & syndrome) == 0
                if syndrome_onehot:
                    status.next = STATUS_CHECK_FIX
                else:
                    status.next = STATUS_CORRECTED

    return logic
