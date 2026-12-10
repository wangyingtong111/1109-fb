import pyxhdl as X


class AxiIfc(X.Interface):

  AW_FIELDS = ('AWID:u${id_width}',
               'AWADDR:u${addr_width}',
               'AWLEN:u8',
               'AWSIZE:u3',
               'AWBURST:u2',
               'AWVALID:bit',
               'AWREADY:bit')

  W_FIELDS = ('WDATA:b${data_width}',
              'WSTRB:b${strb_width}',
              'WLAST:bit',
              'WVALID:bit',
              'WREADY:bit')

  B_FIELDS = ('BID:u${id_width}',
              'BRESP:u2',
              'BVALID:bit',
              'BREADY:bit')

  AR_FIELDS = ('ARID:u${id_width}',
               'ARADDR:u${addr_width}',
               'ARLEN:u8',
               'ARSIZE:u3',
               'ARBURST:u2',
               'ARVALID:bit',
               'ARREADY:bit')

  R_FIELDS = ('RID:u${id_width}',
              'RDATA:b${data_width}',
              'RRESP:u2',
              'RLAST:bit',
              'RVALID:bit',
              'RREADY:bit')

  FIELDS = AW_FIELDS + W_FIELDS + B_FIELDS + AR_FIELDS + R_FIELDS

  MASTER = ('CLK, RST_N, AWREADY, WREADY, BID, BRESP, BVALID, ARREADY, RID, RDATA, RRESP, RLAST, RVALID, '
            '=AWID, =AWADDR, =AWLEN, =AWSIZE, =AWBURST, =AWVALID, =WDATA, =WSTRB, =WLAST, '
            '=WVALID, =BREADY, =ARID, =ARADDR, =ARLEN, =ARSIZE, =ARBURST, =ARVALID, =RREADY')

  SLAVE = ('CLK, RST_N, AWID, AWADDR, AWLEN, AWSIZE, AWBURST, AWVALID, WDATA, WSTRB, WLAST, '
           'WVALID, BREADY, ARID, ARADDR, ARLEN, ARSIZE, ARBURST, ARVALID, RREADY, '
           '=AWREADY, =WREADY, =BID, =BRESP, =BVALID, =ARREADY, =RID, =RDATA, =RRESP, =RLAST, =RVALID')

  def __init__(self,
               id_width=0,
               strb_width=None,
               **kwargs):
    data_width = kwargs.get('data_width', 8)
    addr_width = kwargs.get('addr_width', 32)
    if strb_width is None:
      strb_width = max((data_width + 7) // 8, 1)
    kwargs['data_width'] = data_width
    kwargs['addr_width'] = addr_width

    has_ids = id_width > 0
    has_strb = strb_width > 0

    fields = []
    if has_ids:
      fields.append(f'AWID:u{id_width}')
    fields.extend(('AWADDR:u${addr_width}',
                   'AWLEN:u8',
                   'AWSIZE:u3',
                   'AWBURST:u2',
                   'AWVALID:bit',
                   'AWREADY:bit'))
    fields.append(f'WDATA:b{data_width}')
    if has_strb:
      fields.append(f'WSTRB:b{strb_width}')
    fields.extend(('WLAST:bit',
                   'WVALID:bit',
                   'WREADY:bit'))
    if has_ids:
      fields.append(f'BID:u{id_width}')
    fields.extend(('BRESP:u2',
                   'BVALID:bit',
                   'BREADY:bit'))
    if has_ids:
      fields.append(f'ARID:u{id_width}')
    fields.extend(('ARADDR:u${addr_width}',
                   'ARLEN:u8',
                   'ARSIZE:u3',
                   'ARBURST:u2',
                   'ARVALID:bit',
                   'ARREADY:bit'))
    if has_ids:
      fields.append(f'RID:u{id_width}')
    fields.extend((f'RDATA:b{data_width}',
                   'RRESP:u2',
                   'RLAST:bit',
                   'RVALID:bit',
                   'RREADY:bit'))
    self.FIELDS = tuple(fields)

    master_ports = ['CLK', 'RST_N', 'AWREADY', 'WREADY']
    if has_ids:
      master_ports.append('BID')
    master_ports.extend(('BRESP', 'BVALID', 'ARREADY'))
    if has_ids:
      master_ports.append('RID')
    master_ports.extend(('RDATA', 'RRESP', 'RLAST', 'RVALID'))

    master_inputs = []
    if has_ids:
      master_inputs.append('AWID')
    master_inputs.extend(('AWADDR', 'AWLEN', 'AWSIZE', 'AWBURST', 'AWVALID',
                          'WDATA'))
    if has_strb:
      master_inputs.append('WSTRB')
    master_inputs.extend(('WLAST', 'WVALID', 'BREADY'))
    if has_ids:
      master_inputs.append('ARID')
    master_inputs.extend(('ARADDR', 'ARLEN', 'ARSIZE', 'ARBURST', 'ARVALID',
                          'RREADY'))
    master_ports.extend('=' + p for p in master_inputs)
    self.MASTER = ', '.join(master_ports)

    slave_ports = ['CLK', 'RST_N']
    if has_ids:
      slave_ports.append('AWID')
    slave_ports.extend(('AWADDR', 'AWLEN', 'AWSIZE', 'AWBURST', 'AWVALID',
                        'WDATA'))
    if has_strb:
      slave_ports.append('WSTRB')
    slave_ports.extend(('WLAST', 'WVALID', 'BREADY'))
    if has_ids:
      slave_ports.append('ARID')
    slave_ports.extend(('ARADDR', 'ARLEN', 'ARSIZE', 'ARBURST', 'ARVALID',
                        'RREADY', '=AWREADY', '=WREADY'))
    if has_ids:
      slave_ports.append('=BID')
    slave_ports.extend(('=BRESP', '=BVALID', '=ARREADY'))
    if has_ids:
      slave_ports.append('=RID')
    slave_ports.extend(('=RDATA', '=RRESP', '=RLAST', '=RVALID'))
    self.SLAVE = ', '.join(slave_ports)

    super().__init__('AXI',
                     id_width=id_width,
                     strb_width=strb_width,
                     **kwargs)
