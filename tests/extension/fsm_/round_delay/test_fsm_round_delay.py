from __future__ import absolute_import
from __future__ import print_function
import veriloggen
import fsm_round_delay

expected_verilog = """

module test
(

);

  reg CLK;
  reg RST;
  reg start;
  reg cancel;
  reg [8-1:0] data;
  wire [8-1:0] value;

  blinkled
  uut
  (
    .CLK(CLK),
    .RST(RST),
    .start(start),
    .cancel(cancel),
    .data(data),
    .value(value)
  );


  initial begin
    CLK = 0;
    forever begin
      #5 CLK = !CLK;
    end
  end


  initial begin
    RST = 0;
    #100;
    RST = 1;
    #100;
    RST = 0;
    #1000;
    $finish;
  end


endmodule



module blinkled
(
  input CLK,
  input RST,
  input start,
  input cancel,
  input [8-1:0] data,
  output reg [8-1:0] value
);

  reg [32-1:0] fsm;
  localparam fsm_init = 0;
  reg [32-1:0] _fsm_round_abort_gen;
  reg [32-1:0] _fsm_round_tag_0_0_3_1;
  reg [8-1:0] _fsm_round_val_0_0_3_1;
  reg _fsm_round_vld_0_0_3_1;
  reg [32-1:0] _fsm_round_tag_0_0_3_2;
  reg [8-1:0] _fsm_round_val_0_0_3_2;
  reg _fsm_round_vld_0_0_3_2;
  reg [32-1:0] _fsm_round_tag_0_0_3_3;
  reg [8-1:0] _fsm_round_val_0_0_3_3;
  reg _fsm_round_vld_0_0_3_3;
  localparam fsm_1 = 1;
  localparam fsm_2 = 2;
  localparam fsm_3 = 3;

  always @(posedge CLK) begin
    if(RST) begin
      fsm <= fsm_init;
      _fsm_round_abort_gen <= 0;
      _fsm_round_tag_0_0_3_1 <= 0;
      _fsm_round_val_0_0_3_1 <= 0;
      _fsm_round_vld_0_0_3_1 <= 0;
      _fsm_round_tag_0_0_3_2 <= 0;
      _fsm_round_val_0_0_3_2 <= 0;
      _fsm_round_vld_0_0_3_2 <= 0;
      _fsm_round_tag_0_0_3_3 <= 0;
      _fsm_round_val_0_0_3_3 <= 0;
      _fsm_round_vld_0_0_3_3 <= 0;
      value <= 0;
    end else begin
      if(cancel) begin
        _fsm_round_abort_gen <= _fsm_round_abort_gen + 1;
      end 
      if((fsm == fsm_init) && start) begin
        _fsm_round_tag_0_0_3_1 <= _fsm_round_abort_gen;
        _fsm_round_val_0_0_3_1 <= data;
        _fsm_round_vld_0_0_3_1 <= 1;
      end else begin
        _fsm_round_vld_0_0_3_1 <= 0;
      end
      if(_fsm_round_vld_0_0_3_1) begin
        _fsm_round_tag_0_0_3_2 <= _fsm_round_tag_0_0_3_1;
        _fsm_round_val_0_0_3_2 <= _fsm_round_val_0_0_3_1;
      end 
      _fsm_round_vld_0_0_3_2 <= _fsm_round_vld_0_0_3_1;
      if(_fsm_round_vld_0_0_3_2) begin
        _fsm_round_tag_0_0_3_3 <= _fsm_round_tag_0_0_3_2;
        _fsm_round_val_0_0_3_3 <= _fsm_round_val_0_0_3_2;
      end 
      _fsm_round_vld_0_0_3_3 <= _fsm_round_vld_0_0_3_2;
      if(_fsm_round_vld_0_0_3_3 && (_fsm_round_tag_0_0_3_3 == _fsm_round_abort_gen)) begin
        value <= _fsm_round_val_0_0_3_3;
      end 
      case(fsm)
        fsm_init: begin
          if(cancel) begin
            fsm <= fsm_init;
          end 
          if(start) begin
            fsm <= fsm_1;
          end 
        end
        fsm_1: begin
          fsm <= fsm_2;
        end
        fsm_2: begin
          fsm <= fsm_3;
        end
        fsm_3: begin
          fsm <= fsm_init;
        end
      endcase
    end
  end


endmodule


"""


def test():
    veriloggen.reset()
    test_module = fsm_round_delay.mkTest()
    code = test_module.to_verilog()

    from pyverilog.vparser.parser import VerilogParser
    from pyverilog.ast_code_generator.codegen import ASTCodeGenerator
    parser = VerilogParser()
    expected_ast = parser.parse(expected_verilog)
    codegen = ASTCodeGenerator()
    expected_code = codegen.visit(expected_ast)

    assert(expected_code == code)