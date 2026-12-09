module bench;
reg [7:0] A[2][3]; reg ROW=0; reg [1:0] COL=0;
wire [7:0] ITEM; wire ACCEPTED;
RawArrayLookup dut(.A(A),.ROW(ROW),.COL(COL),.ITEM(ITEM),.ACCEPTED(ACCEPTED));
task sample(input row,input [1:0] col); begin
  ROW=row; COL=col; #2; $display("SAMPLE %h %h",ITEM,ACCEPTED);
end endtask
initial begin
    A[0][0]=8'hA0; A[0][1]=8'hA1; A[0][2]=8'hA2;
    A[1][0]=8'hB0; A[1][1]=8'hB1; A[1][2]=8'hB2;
    sample(0,1); sample(0,3); sample(1,2); sample(1,3); sample(1,1);
    $finish;
end
endmodule
