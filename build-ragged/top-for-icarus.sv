module RawArrayLookup(A, ROW, COL, ITEM, ACCEPTED);
  input logic [7: 0] A[2][3];
  input logic ROW;
  input logic [1: 0] COL;
  output logic [7: 0] ITEM;
  output logic ACCEPTED;
  always_comb
  run : begin
    ITEM = A[longint'(ROW)][longint'(COL)];
    ACCEPTED = 1'(1);
  end
endmodule
