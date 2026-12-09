import pyxhdl as X


STATUS_OK = 0
STATUS_BAD_ROW = 1
STATUS_BAD_COLUMN = 2
STATUS_EMPTY_ROW = 3
STATUS_BAD_LAYOUT = 4


class RaggedArrayLookup(X.Entity):
  """Combinational ragged two-dimensional calibration read.

  ROW_LEN[ROW] is the number of valid columns in the selected logical row.
  A physical TABLE access is emitted only after the complete logical window
  check passes.  Invalid reads return INVALID_DATA with a non-OK status.
  """

  PORTS = (
    'TABLE, ROW, COL, ROW_LEN, LAYOUT_ID, '
    '=ITEM, =VALID, =STATUS, '
    '=DEC_ROW, =DEC_COL, =DEC_LEN, =DEC_LAYOUT'
  )

  @X.hdl_process(proc_mode='comb')
  def lookup():
    ITEM = INVALID_DATA
    VALID = 0
    STATUS = STATUS_BAD_ROW
    DEC_ROW = ROW
    DEC_COL = COL
    DEC_LEN = 0
    DEC_LAYOUT = LAYOUT_ID

    if ROW < ROWS:
      row_length = ROW_LEN[ROW]
      DEC_LEN = row_length

      if row_length > COLS:
        STATUS = STATUS_BAD_LAYOUT
      elif row_length == 0:
        STATUS = STATUS_EMPTY_ROW
      elif COL >= row_length:
        STATUS = STATUS_BAD_COLUMN
      elif COL >= COLS:
        STATUS = STATUS_BAD_COLUMN
      else:
        STATUS = STATUS_OK
        VALID = 1
        ITEM = TABLE[ROW, COL]


class RaggedCalibrationReadPort(X.Entity):
  """Handshake read port with per-request layout ownership.

  Accepted requests capture the row, column, layout identifier and the selected
  row length.  The decoded payload and status are stored in a bounded FIFO, so
  later window changes or a stalled response consumer cannot rewrite an accepted
  result.  The queue depth is the only in-flight state; TABLE itself is not
  duplicated.
  """

  PORTS = (
    'CLK, RST_N, '
    'REQ_VALID, =REQ_READY, ROW, COL, ROW_LEN, TABLE, LAYOUT_ID, TAG, '
    '=RSP_VALID, RSP_READY, =ITEM, =VALID, =STATUS, '
    '=RSP_ROW, =RSP_COL, =RSP_LEN, =RSP_LAYOUT, =RSP_TAG'
  )

  @X.hdl_process(kind=X.ROOT_PROCESS)
  def root():
    queue_data = X.mkreg(X.mkarray(X.Uint(DATA_WIDTH), QUEUE_DEPTH))
    queue_status = X.mkreg(X.mkarray(X.Uint(STATUS_WIDTH), QUEUE_DEPTH))
    queue_row = X.mkreg(X.mkarray(X.Uint(ROW_WIDTH), QUEUE_DEPTH))
    queue_col = X.mkreg(X.mkarray(X.Uint(COL_WIDTH), QUEUE_DEPTH))
    queue_len = X.mkreg(X.mkarray(X.Uint(LEN_WIDTH), QUEUE_DEPTH))
    queue_layout = X.mkreg(X.mkarray(X.Uint(LAYOUT_WIDTH), QUEUE_DEPTH))
    queue_tag = X.mkreg(X.mkarray(X.Uint(TAG_WIDTH), QUEUE_DEPTH))

    queue_count = X.mkreg(X.Uint(COUNT_WIDTH))
    queue_head = X.mkreg(X.Uint(PTR_WIDTH))
    queue_tail = X.mkreg(X.Uint(PTR_WIDTH))

    REQ_READY = queue_count < QUEUE_DEPTH
    RSP_VALID = queue_count != 0
    VALID = RSP_VALID & (queue_status[queue_head] == STATUS_OK)

    ITEM = queue_data[queue_head] if queue_count != 0 else INVALID_DATA
    STATUS = queue_status[queue_head] if queue_count != 0 else STATUS_OK
    RSP_ROW = queue_row[queue_head] if queue_count != 0 else 0
    RSP_COL = queue_col[queue_head] if queue_count != 0 else 0
    RSP_LEN = queue_len[queue_head] if queue_count != 0 else 0
    RSP_LAYOUT = queue_layout[queue_head] if queue_count != 0 else 0
    RSP_TAG = queue_tag[queue_head] if queue_count != 0 else 0

  @X.hdl_process(sens='+CLK')
  def update():
    if RST_N != 1:
      queue_count = 0
      queue_head = 0
      queue_tail = 0
    else:
      request_accepted = REQ_VALID & REQ_READY
      response_taken = RSP_VALID & RSP_READY

      queue_count = queue_count + request_accepted - response_taken

      if request_accepted:
        queue_row[queue_tail] = ROW
        queue_col[queue_tail] = COL
        queue_layout[queue_tail] = LAYOUT_ID
        queue_tag[queue_tail] = TAG

        if ROW < ROWS:
          row_length = ROW_LEN[ROW]
          queue_len[queue_tail] = row_length

          if row_length > COLS:
            queue_status[queue_tail] = STATUS_BAD_LAYOUT
            queue_data[queue_tail] = INVALID_DATA
          elif row_length == 0:
            queue_status[queue_tail] = STATUS_EMPTY_ROW
            queue_data[queue_tail] = INVALID_DATA
          elif COL >= row_length:
            queue_status[queue_tail] = STATUS_BAD_COLUMN
            queue_data[queue_tail] = INVALID_DATA
          elif COL >= COLS:
            queue_status[queue_tail] = STATUS_BAD_COLUMN
            queue_data[queue_tail] = INVALID_DATA
          else:
            queue_status[queue_tail] = STATUS_OK
            queue_data[queue_tail] = TABLE[ROW, COL]
        else:
          queue_len[queue_tail] = 0
          queue_status[queue_tail] = STATUS_BAD_ROW
          queue_data[queue_tail] = INVALID_DATA

        queue_tail = (queue_tail + 1) % QUEUE_DEPTH

      if response_taken:
        queue_head = (queue_head + 1) % QUEUE_DEPTH
