// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: RTMD hierarchy table

#include "Vtb_dbg__pch.h"
#include "verilated_rtmd.h"

#if defined(__GNUC__)
# pragma GCC diagnostic push
# pragma GCC diagnostic ignored "-Winvalid-offsetof"
#endif

#define VL_RTMD_OFFSETOF(scopeType, scope, member) \
    (offsetof(Vtb_dbg__Syms, scope) + offsetof(scopeType, member))

VL_CONSTINIT_CXX20 extern const VlRtmdHierRow Vtb_dbg__RtmdHierTable__chunk__0[] = {
    /*0*/ VlRtmdHierRow::Push{"$root", VlRtmdHierRow::Push::Kind::ROOT, VlRtmdHierRow::HierFlags::HAS_VARS | VlRtmdHierRow::HierFlags::HAS_TRACED_VARS}, // push
    /*1*/ VlRtmdHierRow::Instance{"tb_dbg"},
    /*2*/ VlRtmdHierRow::Push{"tb_dbg", VlRtmdHierRow::Push::Kind::MODULE, VlRtmdHierRow::HierFlags::HAS_VARS | VlRtmdHierRow::HierFlags::HAS_TRACED_VARS}, // push
    /*3*/ VlRtmdHierRow::Var{"clk", 0, 0, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__clk), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*4*/ VlRtmdHierRow::Var{"rst", 0, 1, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__rst), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*5*/ VlRtmdHierRow::Var{"awaddr", 1, 1, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__awaddr), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*6*/ VlRtmdHierRow::Var{"awprot", 2, 2, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__awprot), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*7*/ VlRtmdHierRow::Var{"awvalid", 0, 1, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__awvalid), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*8*/ VlRtmdHierRow::Var{"awready", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__s_axil_awready), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*9*/ VlRtmdHierRow::Var{"wdata", 3, 1, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__wdata), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*10*/ VlRtmdHierRow::Var{"wstrb", 1, 2, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__wstrb), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*11*/ VlRtmdHierRow::Var{"wvalid", 0, 1, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__wvalid), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*12*/ VlRtmdHierRow::Var{"wready", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__s_axil_wready), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*13*/ VlRtmdHierRow::Var{"bready", 0, 1, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__bready), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*14*/ VlRtmdHierRow::Var{"bvalid", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__s_axil_bvalid), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*15*/ VlRtmdHierRow::Var{"bresp", 4, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__s_axil_bresp), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*16*/ VlRtmdHierRow::Var{"araddr", 1, 1, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__araddr), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*17*/ VlRtmdHierRow::Var{"arprot", 2, 2, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__arprot), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*18*/ VlRtmdHierRow::Var{"arvalid", 0, 1, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__arvalid), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*19*/ VlRtmdHierRow::Var{"arready", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__s_axil_arready), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*20*/ VlRtmdHierRow::Var{"rready", 0, 1, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__rready), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*21*/ VlRtmdHierRow::Var{"rvalid", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__s_axil_rvalid), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*22*/ VlRtmdHierRow::Var{"rdata", 3, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__s_axil_rdata), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*23*/ VlRtmdHierRow::Var{"rresp", 4, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__s_axil_bresp), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*24*/ VlRtmdHierRow::Var{"cycle", 5, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__cycle), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*25*/ VlRtmdHierRow::Instance{"dut"},
    /*26*/ VlRtmdHierRow::Push{"regblock", VlRtmdHierRow::Push::Kind::MODULE, VlRtmdHierRow::HierFlags::HAS_VARS | VlRtmdHierRow::HierFlags::HAS_TRACED_VARS}, // push
    /*27*/ VlRtmdHierRow::Var{"clk", 8, 0, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__clk), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*28*/ VlRtmdHierRow::Var{"rst", 8, 1, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__rst), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*29*/ VlRtmdHierRow::Var{"s_axil_awready", 9, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__s_axil_awready), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*30*/ VlRtmdHierRow::Var{"s_axil_awvalid", 8, 1, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__awvalid), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*31*/ VlRtmdHierRow::Var{"s_axil_awaddr", 10, 1, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__awaddr), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*32*/ VlRtmdHierRow::Var{"s_axil_awprot", 11, 2, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__awprot), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*33*/ VlRtmdHierRow::Var{"s_axil_wready", 9, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__s_axil_wready), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*34*/ VlRtmdHierRow::Var{"s_axil_wvalid", 8, 1, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__wvalid), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*35*/ VlRtmdHierRow::Var{"s_axil_wdata", 12, 1, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__wdata), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*36*/ VlRtmdHierRow::Var{"s_axil_wstrb", 10, 2, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__wstrb), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*37*/ VlRtmdHierRow::Var{"s_axil_bready", 8, 1, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__bready), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*38*/ VlRtmdHierRow::Var{"s_axil_bvalid", 9, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__s_axil_bvalid), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*39*/ VlRtmdHierRow::Var{"s_axil_bresp", 13, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__s_axil_bresp), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*40*/ VlRtmdHierRow::Var{"s_axil_arready", 9, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__s_axil_arready), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*41*/ VlRtmdHierRow::Var{"s_axil_arvalid", 8, 1, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__arvalid), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*42*/ VlRtmdHierRow::Var{"s_axil_araddr", 10, 1, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__araddr), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*43*/ VlRtmdHierRow::Var{"s_axil_arprot", 11, 2, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__arprot), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*44*/ VlRtmdHierRow::Var{"s_axil_rready", 8, 1, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__rready), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*45*/ VlRtmdHierRow::Var{"s_axil_rvalid", 9, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__s_axil_rvalid), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*46*/ VlRtmdHierRow::Var{"s_axil_rdata", 14, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__s_axil_rdata), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*47*/ VlRtmdHierRow::Var{"s_axil_rresp", 13, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__s_axil_bresp), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*48*/ VlRtmdHierRow::Var{"cpuif_req", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__cpuif_req), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*49*/ VlRtmdHierRow::Var{"cpuif_req_is_wr", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__cpuif_req_is_wr), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*50*/ VlRtmdHierRow::Var{"cpuif_addr", 1, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__cpuif_addr), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*51*/ VlRtmdHierRow::Var{"cpuif_wr_data", 3, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__axil_wdata), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*52*/ VlRtmdHierRow::Var{"cpuif_wr_biten", 3, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__cpuif_wr_biten), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*53*/ VlRtmdHierRow::Var{"cpuif_req_stall_wr", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__cpuif_req_stall_wr), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*54*/ VlRtmdHierRow::Var{"cpuif_req_stall_rd", 0, 4, 1, VlRtmdHierRow::VarFlags::IS_GLOBAL | VlRtmdHierRow::VarFlags::IS_TRACED},
    /*55*/ VlRtmdHierRow::Var{"cpuif_rd_ack", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__cpuif_rd_ack), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*56*/ VlRtmdHierRow::Var{"cpuif_rd_err", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__cpuif_rd_err), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*57*/ VlRtmdHierRow::Var{"cpuif_rd_data", 3, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__cpuif_rd_data), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*58*/ VlRtmdHierRow::Var{"cpuif_wr_ack", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__cpuif_wr_ack), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*59*/ VlRtmdHierRow::Var{"cpuif_wr_err", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__decoded_err), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*60*/ VlRtmdHierRow::Var{"axil_n_in_flight", 2, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__axil_n_in_flight), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*61*/ VlRtmdHierRow::Var{"axil_prev_was_rd", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__axil_prev_was_rd), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*62*/ VlRtmdHierRow::Var{"axil_arvalid", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__axil_arvalid), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*63*/ VlRtmdHierRow::Var{"axil_araddr", 1, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__axil_araddr), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*64*/ VlRtmdHierRow::Var{"axil_ar_accept", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__axil_ar_accept), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*65*/ VlRtmdHierRow::Var{"axil_awvalid", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__axil_awvalid), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*66*/ VlRtmdHierRow::Var{"axil_awaddr", 1, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__axil_awaddr), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*67*/ VlRtmdHierRow::Var{"axil_wvalid", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__axil_wvalid), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*68*/ VlRtmdHierRow::Var{"axil_wdata", 3, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__axil_wdata), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*69*/ VlRtmdHierRow::Var{"axil_wstrb", 1, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__axil_wstrb), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*70*/ VlRtmdHierRow::Var{"axil_aw_accept", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__axil_aw_accept), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*71*/ VlRtmdHierRow::Var{"axil_resp_acked", 0, 5, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__axil_resp_acked), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*72*/ VlRtmdHierRow::Var{"axil_resp_buffer_is_wr", 15, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*73*/ VlRtmdHierRow::Var{"axil_resp_buffer_err", 15, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__axil_resp_buffer_err), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*74*/ VlRtmdHierRow::Var{"axil_resp_buffer_rdata", 16, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*75*/ VlRtmdHierRow::Var{"axil_resp_wptr", 2, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__axil_resp_wptr), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*76*/ VlRtmdHierRow::Var{"axil_resp_rptr", 2, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__axil_resp_rptr), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*77*/ VlRtmdHierRow::Var{"cpuif_req_masked", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__cpuif_req_masked), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*78*/ VlRtmdHierRow::Var{"cpuif_req_stall_sr", 4, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__cpuif_req_stall_sr), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*79*/ VlRtmdHierRow::Var{"decoded_reg_strb", 17, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__decoded_reg_strb), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*80*/ VlRtmdHierRow::Var{"decoded_err", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__decoded_err), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*81*/ VlRtmdHierRow::Var{"decoded_addr", 1, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__cpuif_addr), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*82*/ VlRtmdHierRow::Var{"decoded_req", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__cpuif_req_masked), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*83*/ VlRtmdHierRow::Var{"decoded_req_is_wr", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__cpuif_req_is_wr), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*84*/ VlRtmdHierRow::Var{"decoded_wr_data", 3, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__axil_wdata), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*85*/ VlRtmdHierRow::Var{"decoded_wr_biten", 3, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__cpuif_wr_biten), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*86*/ VlRtmdHierRow::Push{"unnamedblk3", VlRtmdHierRow::Push::Kind::BEGIN, 0}, // push
    /*87*/ VlRtmdHierRow::Pop{}, // pop #86
    /*88*/ VlRtmdHierRow::Var{"field_combo", 18, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__field_combo), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*89*/ VlRtmdHierRow::Var{"field_storage", 19, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__field_storage), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*90*/ VlRtmdHierRow::Push{"unnamedblk4", VlRtmdHierRow::Push::Kind::BEGIN, 0}, // push
    /*91*/ VlRtmdHierRow::Pop{}, // pop #90
    /*92*/ VlRtmdHierRow::Push{"unnamedblk5", VlRtmdHierRow::Push::Kind::BEGIN, 0}, // push
    /*93*/ VlRtmdHierRow::Pop{}, // pop #92
    /*94*/ VlRtmdHierRow::Var{"rd_mux_addr", 1, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__cpuif_addr), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*95*/ VlRtmdHierRow::Var{"readback_err", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__readback_err_rt), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*96*/ VlRtmdHierRow::Var{"readback_done", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__readback_done_rt), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*97*/ VlRtmdHierRow::Var{"readback_data", 3, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__readback_data), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*98*/ VlRtmdHierRow::Push{"ad_low", VlRtmdHierRow::Push::Kind::FUNCTION, 0}, // push
    /*99*/ VlRtmdHierRow::Pop{}, // pop #98
    /*100*/ VlRtmdHierRow::Push{"ad_hi", VlRtmdHierRow::Push::Kind::FUNCTION, 0}, // push
    /*101*/ VlRtmdHierRow::Pop{}, // pop #100
    /*102*/ VlRtmdHierRow::Var{"readback_data_rt_c", 20, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__readback_data_rt_c), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*103*/ VlRtmdHierRow::Push{"unnamedblk6", VlRtmdHierRow::Push::Kind::BEGIN, 0}, // push
    /*104*/ VlRtmdHierRow::Pop{}, // pop #103
    /*105*/ VlRtmdHierRow::Var{"readback_data_rt", 20, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__readback_data_rt), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*106*/ VlRtmdHierRow::Var{"readback_done_rt", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__readback_done_rt), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*107*/ VlRtmdHierRow::Var{"readback_err_rt", 0, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__readback_err_rt), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*108*/ VlRtmdHierRow::Var{"readback_addr_rt", 1, 3, VL_RTMD_OFFSETOF(Vtb_dbg___024root, vlInst.TOP, tb_dbg__DOT__dut__DOT__readback_addr_rt), VlRtmdHierRow::VarFlags::IS_TRACED},
    /*109*/ VlRtmdHierRow::Pop{}, // pop #26
    /*110*/ VlRtmdHierRow::Push{"send_ar", VlRtmdHierRow::Push::Kind::TASK, 0}, // push
    /*111*/ VlRtmdHierRow::Pop{}, // pop #110
    /*112*/ VlRtmdHierRow::Push{"send_wr", VlRtmdHierRow::Push::Kind::TASK, 0}, // push
    /*113*/ VlRtmdHierRow::Pop{}, // pop #112
    /*114*/ VlRtmdHierRow::Pop{}, // pop #2
    /*115*/ VlRtmdHierRow::Instance{"$unit"},
    /*116*/ VlRtmdHierRow::Push{"$unit", VlRtmdHierRow::Push::Kind::PACKAGE, 0}, // push
    /*117*/ VlRtmdHierRow::Pop{}, // pop #116
    /*118*/ VlRtmdHierRow::Instance{"regblock_pkg"},
    /*119*/ VlRtmdHierRow::Push{"regblock_pkg", VlRtmdHierRow::Push::Kind::PACKAGE, VlRtmdHierRow::HierFlags::HAS_VARS | VlRtmdHierRow::HierFlags::HAS_TRACED_VARS}, // push
    /*120*/ VlRtmdHierRow::Var{"REGBLOCK_DATA_WIDTH", 6, 4, 2, VlRtmdHierRow::VarFlags::IS_GLOBAL | VlRtmdHierRow::VarFlags::IS_TRACED},
    /*121*/ VlRtmdHierRow::Var{"REGBLOCK_MIN_ADDR_WIDTH", 6, 4, 3, VlRtmdHierRow::VarFlags::IS_GLOBAL | VlRtmdHierRow::VarFlags::IS_TRACED},
    /*122*/ VlRtmdHierRow::Var{"REGBLOCK_SIZE", 7, 4, 4, VlRtmdHierRow::VarFlags::IS_GLOBAL | VlRtmdHierRow::VarFlags::IS_TRACED},
    /*123*/ VlRtmdHierRow::Pop{}, // pop #119
    /*124*/ VlRtmdHierRow::Pop{}, // pop #0
};

#undef VL_RTMD_OFFSETOF

#if defined(__GNUC__)
# pragma GCC diagnostic pop
#endif
