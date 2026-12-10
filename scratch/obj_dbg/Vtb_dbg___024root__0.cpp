// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Design implementation internals
// See Vtb_dbg.h for the primary calling header

#include "Vtb_dbg__pch.h"

VlCoroutine Vtb_dbg___024root___eval_initial__TOP__Vtiming__0(Vtb_dbg___024root* vlSelf);
VlCoroutine Vtb_dbg___024root___eval_initial__TOP__Vtiming__1(Vtb_dbg___024root* vlSelf);

void Vtb_dbg___024root___eval_initial(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___eval_initial\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    vlSelfRef.__Vactivity[2U] = 1U;
    Vtb_dbg___024root___eval_initial__TOP__Vtiming__0(vlSelf);
    Vtb_dbg___024root___eval_initial__TOP__Vtiming__1(vlSelf);
}

void Vtb_dbg___024root___eval_sample(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___eval_sample\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
}

#ifdef VL_DEBUG
VL_ATTR_COLD void Vtb_dbg___024root___dump_triggers__ico(const ::VlUnpacked<::QData/*63:0*/, 1> &triggers, const ::std::string &tag);
#endif  // VL_DEBUG

bool Vtb_dbg___024root___eval_ico(Vtb_dbg___024root* vlSelf, ::CData/*0:0*/ firstIteration) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___eval_ico\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    vlSelfRef.__VicoTriggered[0U] = ((0xfffffffffffffffeULL 
                                      & vlSelfRef.__VicoTriggered[0U]) 
                                     | (::IData)((::IData)(firstIteration)));
#ifdef VL_DEBUG
    if (VL_UNLIKELY(vlSymsp->_vm_contextp__->debug())) {
        Vtb_dbg___024root___dump_triggers__ico(vlSelfRef.__VicoTriggered, "ico"s);
    }
#endif
    return (0U);
}

void Vtb_dbg___024root___timing_ready(Vtb_dbg___024root* vlSelf);
void Vtb_dbg___024root___trigger_orInto__act_vec_vec(::VlUnpacked<::QData/*63:0*/, 1> &out, const ::VlUnpacked<::QData/*63:0*/, 1> &in);
#ifdef VL_DEBUG
VL_ATTR_COLD void Vtb_dbg___024root___dump_triggers__act(const ::VlUnpacked<::QData/*63:0*/, 1> &triggers, const ::std::string &tag);
#endif  // VL_DEBUG
bool Vtb_dbg___024root___trigger_anySet__act(const ::VlUnpacked<::QData/*63:0*/, 1> &in);
void Vtb_dbg___024root___timing_resume(Vtb_dbg___024root* vlSelf);

bool Vtb_dbg___024root___eval_act(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___eval_act\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Locals
    ::CData/*0:0*/ __VactExecute;
    // Body
    {
        // Body
        // Inlined CFunc: _eval_triggers_vec__act
        vlSelfRef.__VactTriggered[0U] = (::QData)((::IData)(
                                                            (((::IData)(vlSelfRef.__Vnontrivs.__VdlySched.awaitingCurrentTime()) 
                                                              << 2U) 
                                                             | ((((~ (::IData)(vlSelfRef.tb_dbg__DOT__clk)) 
                                                                  & (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__tb_dbg__DOT__clk__0)) 
                                                                 << 1U) 
                                                                | ((::IData)(vlSelfRef.tb_dbg__DOT__clk) 
                                                                   & (~ (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__tb_dbg__DOT__clk__0)))))));
        vlSelfRef.__Vtrigprevexpr___TOP__tb_dbg__DOT__clk__0 
            = vlSelfRef.tb_dbg__DOT__clk;
    }
    Vtb_dbg___024root___timing_ready(vlSelf);
    Vtb_dbg___024root___trigger_orInto__act_vec_vec(vlSelfRef.__VactTriggered, vlSelfRef.__VactTriggeredAcc);
#ifdef VL_DEBUG
    if (VL_UNLIKELY(vlSymsp->_vm_contextp__->debug())) {
        Vtb_dbg___024root___dump_triggers__act(vlSelfRef.__VactTriggered, "act"s);
    }
#endif
    Vtb_dbg___024root___trigger_orInto__act_vec_vec(vlSelfRef.__VnbaTriggered, vlSelfRef.__VactTriggered);
    __VactExecute = Vtb_dbg___024root___trigger_anySet__act(vlSelfRef.__VactTriggered);
    if (__VactExecute) {
        vlSelfRef.__VactTriggeredAcc.fill(0ULL);
        Vtb_dbg___024root___timing_resume(vlSelf);
        {
            // Body
            // Inlined CFunc: _eval_body__act
            if ((((3ULL & vlSelfRef.__VactTriggered[0U])) != 0ULL)) {
                vlSelfRef.__Vactivity[5U] = 1U;
                {
                    // Body
                    // Inlined CFunc: _act_comb__TOP__0
                    vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_acked 
                        = ((vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr
                            [(3U & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_rptr))]
                             ? (::IData)(vlSelfRef.tb_dbg__DOT__bready)
                             : (::IData)(vlSelfRef.tb_dbg__DOT__rready)) 
                           & (::IData)(vlSelfRef.__Vdfg_Regularize_320));
                }
            }
        }
    }
    return (__VactExecute);
}

bool Vtb_dbg___024root___eval_inact(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___eval_inact\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Locals
    ::CData/*0:0*/ __VinactExecute;
    // Body
    __VinactExecute = vlSelfRef.__Vnontrivs.__VdlySched.awaitingZeroDelay();
    if (__VinactExecute) {
        VL_FATAL_MT("scratch\\tb_dbg.sv", 3, "", "ZERODLY: Design Verilated with '--no-sched-zero-delay', but #0 delay executed at runtime");
    }
    return (__VinactExecute);
}

void Vtb_dbg___024root___nba_sequent__TOP__0(Vtb_dbg___024root* vlSelf);
void Vtb_dbg___024root___trigger_clear__act(::VlUnpacked<::QData/*63:0*/, 1> &out);

bool Vtb_dbg___024root___eval_nba(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___eval_nba\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Locals
    ::CData/*0:0*/ __VnbaExecute;
    // Body
    __VnbaExecute = Vtb_dbg___024root___trigger_anySet__act(vlSelfRef.__VnbaTriggered);
    if (__VnbaExecute) {
        {
            // Body
            // Inlined CFunc: _eval_body__nba
            if ((((1ULL & vlSelfRef.__VnbaTriggered[0U])) != 0ULL)) {
                vlSelfRef.__Vactivity[6U] = 1U;
                Vtb_dbg___024root___nba_sequent__TOP__0(vlSelf);
            }
            if ((((3ULL & vlSelfRef.__VnbaTriggered[0U])) != 0ULL)) {
                vlSelfRef.__Vactivity[7U] = 1U;
                {
                    // Body
                    // Inlined CFunc: _act_comb__TOP__0
                    vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_acked 
                        = ((vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr
                            [(3U & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_rptr))]
                             ? (::IData)(vlSelfRef.tb_dbg__DOT__bready)
                             : (::IData)(vlSelfRef.tb_dbg__DOT__rready)) 
                           & (::IData)(vlSelfRef.__Vdfg_Regularize_320));
                }
            }
        }
        Vtb_dbg___024root___trigger_clear__act(vlSelfRef.__VnbaTriggered);
    }
    return (__VnbaExecute);
}

bool Vtb_dbg___024root___eval_obs(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___eval_obs\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    return (0U);
}

bool Vtb_dbg___024root___eval_react(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___eval_react\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    return (0U);
}

void Vtb_dbg___024root___eval_postponed(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___eval_postponed\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
}

void Vtb_dbg___024root____VbeforeTrig_h04a07139__0(Vtb_dbg___024root* vlSelf, const char* __VeventDescription);
void Vtb_dbg___024root____VbeforeTrig_h04a07000__0(Vtb_dbg___024root* vlSelf, const char* __VeventDescription);

VlCoroutine Vtb_dbg___024root___eval_initial__TOP__Vtiming__0(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___eval_initial__TOP__Vtiming__0\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Locals
    ::IData/*31:0*/ tb_dbg__DOT__unnamedblk1_1__DOT____Vrepeat0;
    ::IData/*31:0*/ tb_dbg__DOT__unnamedblk1_2__DOT____Vrepeat1;
    ::IData/*31:0*/ tb_dbg__DOT__unnamedblk1_3__DOT____Vrepeat2;
    ::IData/*31:0*/ tb_dbg__DOT__unnamedblk1_4__DOT____Vrepeat3;
    ::IData/*31:0*/ tb_dbg__DOT__unnamedblk1_5__DOT____Vrepeat4;
    ::CData/*3:0*/ __Vtask_tb_dbg__DOT__send_wr__addr_0;
    ::IData/*31:0*/ __Vtask_tb_dbg__DOT__send_wr__data_1;
    ::CData/*3:0*/ __Vtask_tb_dbg__DOT__send_ar__addr_2;
    ::CData/*3:0*/ __Vtask_tb_dbg__DOT__send_ar__addr_3;
    ::CData/*3:0*/ __Vtask_tb_dbg__DOT__send_ar__addr_4;
    ::CData/*3:0*/ __Vtask_tb_dbg__DOT__send_ar__addr_5;
    ::CData/*3:0*/ __Vtask_tb_dbg__DOT__send_wr__addr_6;
    ::IData/*31:0*/ __Vtask_tb_dbg__DOT__send_wr__data_7;
    // Body
    tb_dbg__DOT__unnamedblk1_1__DOT____Vrepeat0 = 0;
    tb_dbg__DOT__unnamedblk1_2__DOT____Vrepeat1 = 0;
    tb_dbg__DOT__unnamedblk1_3__DOT____Vrepeat2 = 0;
    tb_dbg__DOT__unnamedblk1_4__DOT____Vrepeat3 = 0;
    tb_dbg__DOT__unnamedblk1_5__DOT____Vrepeat4 = 0;
    __Vtask_tb_dbg__DOT__send_wr__addr_0 = 0;
    __Vtask_tb_dbg__DOT__send_wr__data_1 = 0;
    __Vtask_tb_dbg__DOT__send_ar__addr_2 = 0;
    __Vtask_tb_dbg__DOT__send_ar__addr_3 = 0;
    __Vtask_tb_dbg__DOT__send_ar__addr_4 = 0;
    __Vtask_tb_dbg__DOT__send_ar__addr_5 = 0;
    __Vtask_tb_dbg__DOT__send_wr__addr_6 = 0;
    __Vtask_tb_dbg__DOT__send_wr__data_7 = 0;
    vlSelfRef.__Vactivity[3U] = 1U;
    vlSymsp->_vm_contextp__->dumpfile("scratch/build/tb_dbg.vcd"s);
    vlSymsp->_traceDumpOpen();
    tb_dbg__DOT__unnamedblk1_1__DOT____Vrepeat0 = 3U;
    while (VL_LTS_III(32, 0U, tb_dbg__DOT__unnamedblk1_1__DOT____Vrepeat0)) {
        Vtb_dbg___024root____VbeforeTrig_h04a07139__0(vlSelf, 
                                                      "@(posedge tb_dbg.clk)");
        co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.trigger(0U, 
                                                                         nullptr, 
                                                                         "@(posedge tb_dbg.clk)", 
                                                                         "scratch\\tb_dbg.sv", 
                                                                         86);
        vlSelfRef.__Vactivity[3U] = 1U;
        tb_dbg__DOT__unnamedblk1_1__DOT____Vrepeat0 
            = (tb_dbg__DOT__unnamedblk1_1__DOT____Vrepeat0 
               - (::IData)(1U));
    }
    vlSelfRef.tb_dbg__DOT__rst = 0U;
    tb_dbg__DOT__unnamedblk1_2__DOT____Vrepeat1 = 2U;
    while (VL_LTS_III(32, 0U, tb_dbg__DOT__unnamedblk1_2__DOT____Vrepeat1)) {
        Vtb_dbg___024root____VbeforeTrig_h04a07139__0(vlSelf, 
                                                      "@(posedge tb_dbg.clk)");
        co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.trigger(0U, 
                                                                         nullptr, 
                                                                         "@(posedge tb_dbg.clk)", 
                                                                         "scratch\\tb_dbg.sv", 
                                                                         88);
        vlSelfRef.__Vactivity[3U] = 1U;
        tb_dbg__DOT__unnamedblk1_2__DOT____Vrepeat1 
            = (tb_dbg__DOT__unnamedblk1_2__DOT____Vrepeat1 
               - (::IData)(1U));
    }
    __Vtask_tb_dbg__DOT__send_wr__data_1 = 0x11111111U;
    __Vtask_tb_dbg__DOT__send_wr__addr_0 = 0U;
    Vtb_dbg___024root____VbeforeTrig_h04a07000__0(vlSelf, 
                                                  "@(negedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07000__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     66);
    vlSelfRef.__Vactivity[3U] = 1U;
    vlSelfRef.tb_dbg__DOT__awaddr = __Vtask_tb_dbg__DOT__send_wr__addr_0;
    vlSelfRef.tb_dbg__DOT__awvalid = 1U;
    Vtb_dbg___024root____VbeforeTrig_h04a07139__0(vlSelf, 
                                                  "@(posedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(posedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     69);
    vlSelfRef.__Vactivity[3U] = 1U;
    while ((1U & (~ (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_awready)))) {
        Vtb_dbg___024root____VbeforeTrig_h04a07139__0(vlSelf, 
                                                      "@(posedge tb_dbg.clk)");
        co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.trigger(0U, 
                                                                         nullptr, 
                                                                         "@(posedge tb_dbg.clk)", 
                                                                         "scratch\\tb_dbg.sv", 
                                                                         70);
        vlSelfRef.__Vactivity[3U] = 1U;
    }
    Vtb_dbg___024root____VbeforeTrig_h04a07000__0(vlSelf, 
                                                  "@(negedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07000__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     71);
    vlSelfRef.__Vactivity[3U] = 1U;
    vlSelfRef.tb_dbg__DOT__awvalid = 0U;
    Vtb_dbg___024root____VbeforeTrig_h04a07000__0(vlSelf, 
                                                  "@(negedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07000__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     74);
    vlSelfRef.__Vactivity[3U] = 1U;
    vlSelfRef.tb_dbg__DOT__wdata = __Vtask_tb_dbg__DOT__send_wr__data_1;
    vlSelfRef.tb_dbg__DOT__wvalid = 1U;
    Vtb_dbg___024root____VbeforeTrig_h04a07139__0(vlSelf, 
                                                  "@(posedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(posedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     77);
    vlSelfRef.__Vactivity[3U] = 1U;
    while ((1U & (~ (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_wready)))) {
        Vtb_dbg___024root____VbeforeTrig_h04a07139__0(vlSelf, 
                                                      "@(posedge tb_dbg.clk)");
        co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.trigger(0U, 
                                                                         nullptr, 
                                                                         "@(posedge tb_dbg.clk)", 
                                                                         "scratch\\tb_dbg.sv", 
                                                                         78);
        vlSelfRef.__Vactivity[3U] = 1U;
    }
    Vtb_dbg___024root____VbeforeTrig_h04a07000__0(vlSelf, 
                                                  "@(negedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07000__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     79);
    vlSelfRef.__Vactivity[3U] = 1U;
    vlSelfRef.tb_dbg__DOT__wvalid = 0U;
    tb_dbg__DOT__unnamedblk1_3__DOT____Vrepeat2 = 2U;
    while (VL_LTS_III(32, 0U, tb_dbg__DOT__unnamedblk1_3__DOT____Vrepeat2)) {
        Vtb_dbg___024root____VbeforeTrig_h04a07139__0(vlSelf, 
                                                      "@(posedge tb_dbg.clk)");
        co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.trigger(0U, 
                                                                         nullptr, 
                                                                         "@(posedge tb_dbg.clk)", 
                                                                         "scratch\\tb_dbg.sv", 
                                                                         91);
        vlSelfRef.__Vactivity[3U] = 1U;
        tb_dbg__DOT__unnamedblk1_3__DOT____Vrepeat2 
            = (tb_dbg__DOT__unnamedblk1_3__DOT____Vrepeat2 
               - (::IData)(1U));
    }
    vlSelfRef.tb_dbg__DOT__rready = 0U;
    vlSelfRef.tb_dbg__DOT__bready = 1U;
    __Vtask_tb_dbg__DOT__send_ar__addr_2 = 0U;
    Vtb_dbg___024root____VbeforeTrig_h04a07000__0(vlSelf, 
                                                  "@(negedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07000__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     56);
    vlSelfRef.__Vactivity[3U] = 1U;
    vlSelfRef.tb_dbg__DOT__araddr = __Vtask_tb_dbg__DOT__send_ar__addr_2;
    vlSelfRef.tb_dbg__DOT__arvalid = 1U;
    Vtb_dbg___024root____VbeforeTrig_h04a07139__0(vlSelf, 
                                                  "@(posedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(posedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     59);
    vlSelfRef.__Vactivity[3U] = 1U;
    while ((1U & (~ (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_arready)))) {
        Vtb_dbg___024root____VbeforeTrig_h04a07139__0(vlSelf, 
                                                      "@(posedge tb_dbg.clk)");
        co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.trigger(0U, 
                                                                         nullptr, 
                                                                         "@(posedge tb_dbg.clk)", 
                                                                         "scratch\\tb_dbg.sv", 
                                                                         60);
        vlSelfRef.__Vactivity[3U] = 1U;
    }
    Vtb_dbg___024root____VbeforeTrig_h04a07000__0(vlSelf, 
                                                  "@(negedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07000__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     61);
    vlSelfRef.__Vactivity[3U] = 1U;
    vlSelfRef.tb_dbg__DOT__arvalid = 0U;
    __Vtask_tb_dbg__DOT__send_ar__addr_3 = 4U;
    Vtb_dbg___024root____VbeforeTrig_h04a07000__0(vlSelf, 
                                                  "@(negedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07000__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     56);
    vlSelfRef.__Vactivity[3U] = 1U;
    vlSelfRef.tb_dbg__DOT__araddr = __Vtask_tb_dbg__DOT__send_ar__addr_3;
    vlSelfRef.tb_dbg__DOT__arvalid = 1U;
    Vtb_dbg___024root____VbeforeTrig_h04a07139__0(vlSelf, 
                                                  "@(posedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(posedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     59);
    vlSelfRef.__Vactivity[3U] = 1U;
    while ((1U & (~ (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_arready)))) {
        Vtb_dbg___024root____VbeforeTrig_h04a07139__0(vlSelf, 
                                                      "@(posedge tb_dbg.clk)");
        co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.trigger(0U, 
                                                                         nullptr, 
                                                                         "@(posedge tb_dbg.clk)", 
                                                                         "scratch\\tb_dbg.sv", 
                                                                         60);
        vlSelfRef.__Vactivity[3U] = 1U;
    }
    Vtb_dbg___024root____VbeforeTrig_h04a07000__0(vlSelf, 
                                                  "@(negedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07000__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     61);
    vlSelfRef.__Vactivity[3U] = 1U;
    vlSelfRef.tb_dbg__DOT__arvalid = 0U;
    __Vtask_tb_dbg__DOT__send_ar__addr_4 = 8U;
    Vtb_dbg___024root____VbeforeTrig_h04a07000__0(vlSelf, 
                                                  "@(negedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07000__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     56);
    vlSelfRef.__Vactivity[3U] = 1U;
    vlSelfRef.tb_dbg__DOT__araddr = __Vtask_tb_dbg__DOT__send_ar__addr_4;
    vlSelfRef.tb_dbg__DOT__arvalid = 1U;
    Vtb_dbg___024root____VbeforeTrig_h04a07139__0(vlSelf, 
                                                  "@(posedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(posedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     59);
    vlSelfRef.__Vactivity[3U] = 1U;
    while ((1U & (~ (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_arready)))) {
        Vtb_dbg___024root____VbeforeTrig_h04a07139__0(vlSelf, 
                                                      "@(posedge tb_dbg.clk)");
        co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.trigger(0U, 
                                                                         nullptr, 
                                                                         "@(posedge tb_dbg.clk)", 
                                                                         "scratch\\tb_dbg.sv", 
                                                                         60);
        vlSelfRef.__Vactivity[3U] = 1U;
    }
    Vtb_dbg___024root____VbeforeTrig_h04a07000__0(vlSelf, 
                                                  "@(negedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07000__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     61);
    vlSelfRef.__Vactivity[3U] = 1U;
    vlSelfRef.tb_dbg__DOT__arvalid = 0U;
    __Vtask_tb_dbg__DOT__send_ar__addr_5 = 0x0cU;
    Vtb_dbg___024root____VbeforeTrig_h04a07000__0(vlSelf, 
                                                  "@(negedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07000__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     56);
    vlSelfRef.__Vactivity[3U] = 1U;
    vlSelfRef.tb_dbg__DOT__araddr = __Vtask_tb_dbg__DOT__send_ar__addr_5;
    vlSelfRef.tb_dbg__DOT__arvalid = 1U;
    Vtb_dbg___024root____VbeforeTrig_h04a07139__0(vlSelf, 
                                                  "@(posedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(posedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     59);
    vlSelfRef.__Vactivity[3U] = 1U;
    while ((1U & (~ (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_arready)))) {
        Vtb_dbg___024root____VbeforeTrig_h04a07139__0(vlSelf, 
                                                      "@(posedge tb_dbg.clk)");
        co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.trigger(0U, 
                                                                         nullptr, 
                                                                         "@(posedge tb_dbg.clk)", 
                                                                         "scratch\\tb_dbg.sv", 
                                                                         60);
        vlSelfRef.__Vactivity[3U] = 1U;
    }
    Vtb_dbg___024root____VbeforeTrig_h04a07000__0(vlSelf, 
                                                  "@(negedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07000__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     61);
    vlSelfRef.__Vactivity[3U] = 1U;
    vlSelfRef.tb_dbg__DOT__arvalid = 0U;
    tb_dbg__DOT__unnamedblk1_4__DOT____Vrepeat3 = 0x0000000aU;
    while (VL_LTS_III(32, 0U, tb_dbg__DOT__unnamedblk1_4__DOT____Vrepeat3)) {
        Vtb_dbg___024root____VbeforeTrig_h04a07139__0(vlSelf, 
                                                      "@(posedge tb_dbg.clk)");
        co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.trigger(0U, 
                                                                         nullptr, 
                                                                         "@(posedge tb_dbg.clk)", 
                                                                         "scratch\\tb_dbg.sv", 
                                                                         100);
        vlSelfRef.__Vactivity[3U] = 1U;
        tb_dbg__DOT__unnamedblk1_4__DOT____Vrepeat3 
            = (tb_dbg__DOT__unnamedblk1_4__DOT____Vrepeat3 
               - (::IData)(1U));
    }
    __Vtask_tb_dbg__DOT__send_wr__data_7 = 0x22222222U;
    __Vtask_tb_dbg__DOT__send_wr__addr_6 = 0U;
    Vtb_dbg___024root____VbeforeTrig_h04a07000__0(vlSelf, 
                                                  "@(negedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07000__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     66);
    vlSelfRef.__Vactivity[3U] = 1U;
    vlSelfRef.tb_dbg__DOT__awaddr = __Vtask_tb_dbg__DOT__send_wr__addr_6;
    vlSelfRef.tb_dbg__DOT__awvalid = 1U;
    Vtb_dbg___024root____VbeforeTrig_h04a07139__0(vlSelf, 
                                                  "@(posedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(posedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     69);
    vlSelfRef.__Vactivity[3U] = 1U;
    while ((1U & (~ (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_awready)))) {
        Vtb_dbg___024root____VbeforeTrig_h04a07139__0(vlSelf, 
                                                      "@(posedge tb_dbg.clk)");
        co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.trigger(0U, 
                                                                         nullptr, 
                                                                         "@(posedge tb_dbg.clk)", 
                                                                         "scratch\\tb_dbg.sv", 
                                                                         70);
        vlSelfRef.__Vactivity[3U] = 1U;
    }
    Vtb_dbg___024root____VbeforeTrig_h04a07000__0(vlSelf, 
                                                  "@(negedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07000__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     71);
    vlSelfRef.__Vactivity[3U] = 1U;
    vlSelfRef.tb_dbg__DOT__awvalid = 0U;
    Vtb_dbg___024root____VbeforeTrig_h04a07000__0(vlSelf, 
                                                  "@(negedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07000__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     74);
    vlSelfRef.__Vactivity[3U] = 1U;
    vlSelfRef.tb_dbg__DOT__wdata = __Vtask_tb_dbg__DOT__send_wr__data_7;
    vlSelfRef.tb_dbg__DOT__wvalid = 1U;
    Vtb_dbg___024root____VbeforeTrig_h04a07139__0(vlSelf, 
                                                  "@(posedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(posedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     77);
    vlSelfRef.__Vactivity[3U] = 1U;
    while ((1U & (~ (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_wready)))) {
        Vtb_dbg___024root____VbeforeTrig_h04a07139__0(vlSelf, 
                                                      "@(posedge tb_dbg.clk)");
        co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.trigger(0U, 
                                                                         nullptr, 
                                                                         "@(posedge tb_dbg.clk)", 
                                                                         "scratch\\tb_dbg.sv", 
                                                                         78);
        vlSelfRef.__Vactivity[3U] = 1U;
    }
    Vtb_dbg___024root____VbeforeTrig_h04a07000__0(vlSelf, 
                                                  "@(negedge tb_dbg.clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07000__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb_dbg.clk)", 
                                                                     "scratch\\tb_dbg.sv", 
                                                                     79);
    vlSelfRef.__Vactivity[3U] = 1U;
    vlSelfRef.tb_dbg__DOT__wvalid = 0U;
    tb_dbg__DOT__unnamedblk1_5__DOT____Vrepeat4 = 0x0000001eU;
    while (VL_LTS_III(32, 0U, tb_dbg__DOT__unnamedblk1_5__DOT____Vrepeat4)) {
        Vtb_dbg___024root____VbeforeTrig_h04a07139__0(vlSelf, 
                                                      "@(posedge tb_dbg.clk)");
        co_await vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.trigger(0U, 
                                                                         nullptr, 
                                                                         "@(posedge tb_dbg.clk)", 
                                                                         "scratch\\tb_dbg.sv", 
                                                                         103);
        vlSelfRef.__Vactivity[3U] = 1U;
        tb_dbg__DOT__unnamedblk1_5__DOT____Vrepeat4 
            = (tb_dbg__DOT__unnamedblk1_5__DOT____Vrepeat4 
               - (::IData)(1U));
    }
    VL_WRITEF_NX("done cyc=%0d\n",1, '~',32,vlSelfRef.tb_dbg__DOT__cycle);
    VL_FINISH_MT("scratch\\tb_dbg.sv", 105, "");
    co_return;
}

VlCoroutine Vtb_dbg___024root___eval_initial__TOP__Vtiming__1(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___eval_initial__TOP__Vtiming__1\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    vlSelfRef.__Vactivity[4U] = 1U;
    while (VL_LIKELY(!vlSymsp->_vm_contextp__->gotFinish())) {
        co_await vlSelfRef.__Vnontrivs.__VdlySched.delay(0x0000000000001388ULL, 
                                                         nullptr, 
                                                         "scratch\\tb_dbg.sv", 
                                                         7);
        vlSelfRef.__Vactivity[4U] = 1U;
        vlSelfRef.tb_dbg__DOT__clk = (1U & (~ (::IData)(vlSelfRef.tb_dbg__DOT__clk)));
    }
    co_return;
}

bool Vtb_dbg___024root___trigger_anySet__ico(const ::VlUnpacked<::QData/*63:0*/, 1> &in) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___trigger_anySet__ico\n"); );
    // Locals
    ::IData/*31:0*/ n;
    // Body
    n = 0U;
    do {
        if (in[n]) {
            return (1U);
        }
        n = ((::IData)(1U) + n);
    } while ((1U > n));
    return (0U);
}

bool Vtb_dbg___024root___trigger_anySet__act(const ::VlUnpacked<::QData/*63:0*/, 1> &in) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___trigger_anySet__act\n"); );
    // Locals
    ::IData/*31:0*/ n;
    // Body
    n = 0U;
    do {
        if (in[n]) {
            return (1U);
        }
        n = ((::IData)(1U) + n);
    } while ((1U > n));
    return (0U);
}

void Vtb_dbg___024root___nba_sequent__TOP__0(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___nba_sequent__TOP__0\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Locals
    ::CData/*2:0*/ tb_dbg__DOT__dut__DOT____VlemCall_6__ad_low;
    ::CData/*2:0*/ tb_dbg__DOT__dut__DOT____VlemCall_3__ad_low;
    ::CData/*2:0*/ tb_dbg__DOT__dut__DOT____VlemCall_0__ad_low;
    ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__decoded_reg_strb__DOT____PVT__side_effect;
    ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__decoded_reg_strb__DOT____PVT__data;
    ::VlUnpacked<::IData/*31:0*/, 2> tb_dbg__DOT__dut__DOT__unnamedblk6__DOT__readback_data_var;
    ::CData/*3:0*/ __Vfunc_tb_dbg__DOT__dut__DOT__ad_low__addr_0;
    ::CData/*3:0*/ __Vfunc_tb_dbg__DOT__dut__DOT__ad_low__addr_3;
    ::CData/*3:0*/ __Vfunc_tb_dbg__DOT__dut__DOT__ad_low__addr_6;
    ::CData/*0:0*/ __Vdfg_Regularize_318;
    ::CData/*0:0*/ __Vdfg_Regularize_319;
    ::IData/*31:0*/ __Vdfg_Regularize_323;
    ::CData/*0:0*/ __Vdfg_Regularize_324;
    ::CData/*0:0*/ __Vdfg_Regularize_325;
    ::CData/*0:0*/ __Vdfg_Regularize_327;
    ::CData/*2:0*/ __Vdly__tb_dbg__DOT__dut__DOT__axil_n_in_flight_9;
    ::CData/*2:0*/ __Vdly__tb_dbg__DOT__dut__DOT__axil_resp_wptr_10;
    ::CData/*2:0*/ __Vdly__tb_dbg__DOT__dut__DOT__axil_resp_rptr_11;
    ::CData/*0:0*/ __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_22;
    ::CData/*1:0*/ __Vdly_Dim0__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_23;
    ::CData/*0:0*/ __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_24;
    ::CData/*1:0*/ __Vdly_Dim0__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_25;
    ::CData/*0:0*/ __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_26;
    ::CData/*0:0*/ __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_27;
    ::CData/*0:0*/ __Vdly_Val__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_28;
    ::CData/*1:0*/ __Vdly_Dim0__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_29;
    ::CData/*0:0*/ __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_30;
    ::CData/*0:0*/ __Vdly_Val__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_31;
    ::CData/*1:0*/ __Vdly_Dim0__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_32;
    ::CData/*0:0*/ __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_33;
    ::CData/*0:0*/ __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata_34;
    ::IData/*31:0*/ __Vdly_Val__tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata_35;
    ::CData/*1:0*/ __Vdly_Dim0__tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata_36;
    ::CData/*0:0*/ __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata_37;
    // Body
    tb_dbg__DOT__dut__DOT__decoded_reg_strb__DOT____PVT__side_effect = 0;
    tb_dbg__DOT__dut__DOT__decoded_reg_strb__DOT____PVT__data = 0;
    for (int __Vi0 = 0; __Vi0 < 2; ++__Vi0) {
        tb_dbg__DOT__dut__DOT__unnamedblk6__DOT__readback_data_var[__Vi0] = 0;
    }
    __Vfunc_tb_dbg__DOT__dut__DOT__ad_low__addr_0 = 0;
    __Vfunc_tb_dbg__DOT__dut__DOT__ad_low__addr_3 = 0;
    __Vfunc_tb_dbg__DOT__dut__DOT__ad_low__addr_6 = 0;
    __Vdfg_Regularize_318 = 0;
    __Vdfg_Regularize_319 = 0;
    __Vdfg_Regularize_323 = 0;
    __Vdfg_Regularize_324 = 0;
    __Vdfg_Regularize_325 = 0;
    __Vdfg_Regularize_327 = 0;
    __Vdly__tb_dbg__DOT__dut__DOT__axil_n_in_flight_9 = 0;
    __Vdly__tb_dbg__DOT__dut__DOT__axil_resp_wptr_10 = 0;
    __Vdly__tb_dbg__DOT__dut__DOT__axil_resp_rptr_11 = 0;
    __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_22 = 0;
    __Vdly_Dim0__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_23 = 0;
    __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_24 = 0;
    __Vdly_Dim0__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_25 = 0;
    __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_26 = 0;
    __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_27 = 0;
    __Vdly_Val__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_28 = 0;
    __Vdly_Dim0__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_29 = 0;
    __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_30 = 0;
    __Vdly_Val__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_31 = 0;
    __Vdly_Dim0__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_32 = 0;
    __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_33 = 0;
    __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata_34 = 0;
    __Vdly_Val__tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata_35 = 0;
    __Vdly_Dim0__tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata_36 = 0;
    __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata_37 = 0;
    __Vdly__tb_dbg__DOT__dut__DOT__axil_resp_rptr_11 
        = vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_rptr;
    if ((1U & (~ (::IData)(vlSelfRef.tb_dbg__DOT__rst)))) {
        if (VL_UNLIKELY((((::IData)(vlSelfRef.tb_dbg__DOT__arvalid) 
                          & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_arready))))) {
            VL_WRITEF_NX("cyc %0d AR  handshake addr=%h\n",2
                         , '~',32,vlSelfRef.tb_dbg__DOT__cycle
                         , '#',4,(::IData)(vlSelfRef.tb_dbg__DOT__araddr));
        }
        if (VL_UNLIKELY((((::IData)(vlSelfRef.tb_dbg__DOT__awvalid) 
                          & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_awready))))) {
            VL_WRITEF_NX("cyc %0d AW  handshake addr=%h\n",2
                         , '~',32,vlSelfRef.tb_dbg__DOT__cycle
                         , '#',4,(::IData)(vlSelfRef.tb_dbg__DOT__awaddr));
        }
        if (VL_UNLIKELY((((::IData)(vlSelfRef.tb_dbg__DOT__wvalid) 
                          & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_wready))))) {
            VL_WRITEF_NX("cyc %0d W   handshake data=%h\n",2
                         , '~',32,vlSelfRef.tb_dbg__DOT__cycle
                         , '#',32,vlSelfRef.tb_dbg__DOT__wdata);
        }
        if (VL_UNLIKELY(((((~ (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr
                                        [(3U & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_rptr))])) 
                           & (::IData)(vlSelfRef.__Vdfg_Regularize_320)) 
                          & (::IData)(vlSelfRef.tb_dbg__DOT__rready))))) {
            VL_WRITEF_NX("cyc %0d R   handshake data=%h resp=%0d\n",3
                         , '~',32,vlSelfRef.tb_dbg__DOT__cycle
                         , '#',32,vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata
                         [(3U & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_rptr))]
                         , '#',2,vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_bresp);
        }
        if (VL_UNLIKELY((((vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr
                           [(3U & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_rptr))] 
                           & (::IData)(vlSelfRef.__Vdfg_Regularize_320)) 
                          & (::IData)(vlSelfRef.tb_dbg__DOT__bready))))) {
            VL_WRITEF_NX("cyc %0d B   handshake resp=%0d\n",2
                         , '~',32,vlSelfRef.tb_dbg__DOT__cycle
                         , '#',2,(::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_bresp));
        }
    }
    __Vdly__tb_dbg__DOT__dut__DOT__axil_resp_wptr_10 
        = vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_wptr;
    __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_22 = 0U;
    __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_24 = 0U;
    __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_26 = 0U;
    __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_27 = 0U;
    __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_30 = 0U;
    __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_33 = 0U;
    __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata_34 = 0U;
    __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata_37 = 0U;
    __Vdly__tb_dbg__DOT__dut__DOT__axil_n_in_flight_9 
        = vlSelfRef.tb_dbg__DOT__dut__DOT__axil_n_in_flight;
    vlSelfRef.tb_dbg__DOT__cycle = ((::IData)(1U) + vlSelfRef.tb_dbg__DOT__cycle);
    if (vlSelfRef.tb_dbg__DOT__rst) {
        __Vdly__tb_dbg__DOT__dut__DOT__axil_resp_rptr_11 = 0U;
        __Vdly__tb_dbg__DOT__dut__DOT__axil_resp_wptr_10 = 0U;
        __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_22 = 1U;
        __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_27 = 1U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_stall_sr = 0U;
        __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata_34 = 1U;
        __Vdly__tb_dbg__DOT__dut__DOT__axil_n_in_flight_9 = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_wdata = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__side_effect__DOT____PVT__consume__DOT____PVT__value = 0xaaaaaaaaU;
        vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__data__DOT____PVT__value__DOT____PVT__value = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_wstrb = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_araddr = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_awaddr = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_prev_was_rd = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_awvalid = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_wvalid = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_arvalid = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_rd_data = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__readback_data_rt[0U] = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__readback_data_rt[1U] = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__readback_addr_rt = 0U;
    } else {
        if (vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_acked) {
            __Vdly__tb_dbg__DOT__dut__DOT__axil_resp_rptr_11 
                = (7U & ((::IData)(1U) + (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_rptr)));
        }
        if (((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_rd_ack) 
             | (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_wr_ack))) {
            __Vdly__tb_dbg__DOT__dut__DOT__axil_resp_wptr_10 
                = (7U & ((::IData)(1U) + (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_wptr)));
            if (vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_rd_ack) {
                __Vdly_Dim0__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_23 
                    = (3U & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_wptr));
                __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_24 = 1U;
                __Vdly_Val__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_28 
                    = vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_rd_err;
                __Vdly_Dim0__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_29 
                    = (3U & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_wptr));
                __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_30 = 1U;
                __Vdly_Val__tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata_35 
                    = vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_rd_data;
                __Vdly_Dim0__tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata_36 
                    = (3U & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_wptr));
                __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata_37 = 1U;
            } else if (vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_wr_ack) {
                __Vdly_Dim0__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_25 
                    = (3U & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_wptr));
                __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_26 = 1U;
                __Vdly_Val__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_31 
                    = vlSelfRef.tb_dbg__DOT__dut__DOT__decoded_err;
                __Vdly_Dim0__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_32 
                    = (3U & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_wptr));
                __Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_33 = 1U;
            }
        }
        vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_stall_sr 
            = (((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req) 
                & (~ (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_is_wr)))
                ? 3U : ((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_stall_sr) 
                        >> 1U));
        if ((((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_ar_accept) 
              | (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_aw_accept)) 
             & (~ (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_acked)))) {
            __Vdly__tb_dbg__DOT__dut__DOT__axil_n_in_flight_9 
                = (7U & ((::IData)(1U) + (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_n_in_flight)));
        } else if (((~ ((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_ar_accept) 
                        | (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_aw_accept))) 
                    & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_acked))) {
            __Vdly__tb_dbg__DOT__dut__DOT__axil_n_in_flight_9 
                = (7U & ((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_n_in_flight) 
                         - (::IData)(1U)));
        }
        if (vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__side_effect__DOT____PVT__consume__DOT____PVT__load_next) {
            vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__side_effect__DOT____PVT__consume__DOT____PVT__value 
                = vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__side_effect__DOT____PVT__consume__DOT____PVT__next;
        }
        if (vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data__DOT____PVT__value__DOT____PVT__load_next) {
            vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__data__DOT____PVT__value__DOT____PVT__value 
                = vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data__DOT____PVT__value__DOT____PVT__next;
        }
        if (vlSelfRef.tb_dbg__DOT__dut__DOT__axil_ar_accept) {
            vlSelfRef.tb_dbg__DOT__dut__DOT__axil_prev_was_rd = 1U;
            vlSelfRef.tb_dbg__DOT__dut__DOT__axil_arvalid = 0U;
        }
        if (((::IData)(vlSelfRef.tb_dbg__DOT__arvalid) 
             & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_arready))) {
            vlSelfRef.tb_dbg__DOT__dut__DOT__axil_araddr 
                = vlSelfRef.tb_dbg__DOT__araddr;
            vlSelfRef.tb_dbg__DOT__dut__DOT__axil_arvalid = 1U;
        }
        if (vlSelfRef.tb_dbg__DOT__dut__DOT__axil_aw_accept) {
            vlSelfRef.tb_dbg__DOT__dut__DOT__axil_prev_was_rd = 0U;
            vlSelfRef.tb_dbg__DOT__dut__DOT__axil_awvalid = 0U;
            vlSelfRef.tb_dbg__DOT__dut__DOT__axil_wvalid = 0U;
        }
        if (((::IData)(vlSelfRef.tb_dbg__DOT__wvalid) 
             & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_wready))) {
            vlSelfRef.tb_dbg__DOT__dut__DOT__axil_wdata 
                = vlSelfRef.tb_dbg__DOT__wdata;
            vlSelfRef.tb_dbg__DOT__dut__DOT__axil_wstrb = 0x0fU;
            vlSelfRef.tb_dbg__DOT__dut__DOT__axil_wvalid = 1U;
        }
        if (((::IData)(vlSelfRef.tb_dbg__DOT__awvalid) 
             & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_awready))) {
            vlSelfRef.tb_dbg__DOT__dut__DOT__axil_awaddr 
                = vlSelfRef.tb_dbg__DOT__awaddr;
            vlSelfRef.tb_dbg__DOT__dut__DOT__axil_awvalid = 1U;
        }
        vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_rd_data 
            = vlSelfRef.tb_dbg__DOT__dut__DOT__readback_data_rt
            [(1U & ((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__readback_addr_rt) 
                    >> 3U))];
        vlSelfRef.tb_dbg__DOT__dut__DOT__readback_data_rt 
            = vlSelfRef.tb_dbg__DOT__dut__DOT__readback_data_rt_c;
        vlSelfRef.tb_dbg__DOT__dut__DOT__readback_addr_rt 
            = vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_addr;
    }
    vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_rptr 
        = __Vdly__tb_dbg__DOT__dut__DOT__axil_resp_rptr_11;
    if (__Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_22) {
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr[0U] = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr[1U] = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr[2U] = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr[3U] = 0U;
    }
    if (__Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_24) {
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr[__Vdly_Dim0__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_23] = 0U;
    }
    if (__Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_26) {
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr[__Vdly_Dim0__tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr_25] = 1U;
    }
    if (__Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_27) {
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_err[0U] = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_err[1U] = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_err[2U] = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_err[3U] = 0U;
    }
    if (__Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_30) {
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_err[__Vdly_Dim0__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_29] 
            = __Vdly_Val__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_28;
    }
    if (__Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_33) {
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_err[__Vdly_Dim0__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_32] 
            = __Vdly_Val__tb_dbg__DOT__dut__DOT__axil_resp_buffer_err_31;
    }
    if (__Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata_34) {
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata[0U] = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata[1U] = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata[2U] = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata[3U] = 0U;
    }
    if (__Vdly_Set__tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata_37) {
        vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata[__Vdly_Dim0__tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata_36] 
            = __Vdly_Val__tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata_35;
    }
    vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_wptr 
        = __Vdly__tb_dbg__DOT__dut__DOT__axil_resp_wptr_10;
    vlSelfRef.tb_dbg__DOT__dut__DOT__axil_n_in_flight 
        = __Vdly__tb_dbg__DOT__dut__DOT__axil_n_in_flight_9;
    vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_bresp = 
        (2U & (- (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_err
                           [(3U & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_rptr))])));
    vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_rd_err = 
        ((1U & (~ (::IData)(vlSelfRef.tb_dbg__DOT__rst))) 
         && (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__readback_err_rt));
    vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_stall_wr 
        = (1U & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_stall_sr));
    vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_rdata = vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata
        [(3U & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_rptr))];
    vlSelfRef.__Vdfg_Regularize_320 = ((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_wptr) 
                                       != (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_rptr));
    vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_rd_ack = 
        ((1U & (~ (::IData)(vlSelfRef.tb_dbg__DOT__rst))) 
         && (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__readback_done_rt));
    vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__side_effect__DOT____PVT__consume.__PVT__value 
        = vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__side_effect__DOT____PVT__consume__DOT____PVT__value;
    vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__data__DOT____PVT__value.__PVT__value 
        = vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__data__DOT____PVT__value__DOT____PVT__value;
    vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_wr_biten 
        = ((((0x0000ff00U & ((- (::IData)((1U & ((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_wstrb) 
                                                 >> 3U)))) 
                             << 8U)) | (0x000000ffU 
                                        & (- (::IData)(
                                                       (1U 
                                                        & ((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_wstrb) 
                                                           >> 2U)))))) 
            << 0x00000010U) | ((0x0000ff00U & ((- (::IData)(
                                                            (1U 
                                                             & ((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_wstrb) 
                                                                >> 1U)))) 
                                               << 8U)) 
                               | (0x000000ffU & (- (::IData)(
                                                             (1U 
                                                              & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_wstrb)))))));
    __Vdfg_Regularize_318 = ((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_awvalid) 
                             & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_wvalid));
    __Vdfg_Regularize_319 = ((~ (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_prev_was_rd)) 
                             & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_arvalid));
    vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_rvalid 
        = ((~ (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr
                        [(3U & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_rptr))])) 
           & (::IData)(vlSelfRef.__Vdfg_Regularize_320));
    vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_bvalid 
        = (vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr
           [(3U & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_rptr))] 
           & (::IData)(vlSelfRef.__Vdfg_Regularize_320));
    vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__side_effect.__PVT__consume 
        = vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__side_effect__DOT____PVT__consume;
    vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__data.__PVT__value 
        = vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__data__DOT____PVT__value;
    __Vdfg_Regularize_323 = (vlSelfRef.tb_dbg__DOT__dut__DOT__axil_wdata 
                             & vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_wr_biten);
    vlSelfRef.tb_dbg__DOT__dut__DOT__axil_ar_accept 
        = ((4U > (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_n_in_flight)) 
           & (((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_arvalid) 
               & (~ (::IData)(__Vdfg_Regularize_318))) 
              | (::IData)(__Vdfg_Regularize_319)));
    vlSelfRef.tb_dbg__DOT__dut__DOT__axil_aw_accept 
        = ((4U > (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_n_in_flight)) 
           & ((::IData)(__Vdfg_Regularize_318) & ((~ (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_stall_sr)) 
                                                  & (~ (::IData)(__Vdfg_Regularize_319)))));
    vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req = ((4U 
                                                   > (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_n_in_flight)) 
                                                  & ((::IData)(__Vdfg_Regularize_319) 
                                                     | ((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_arvalid) 
                                                        | (::IData)(__Vdfg_Regularize_318))));
    vlSelfRef.tb_dbg__DOT__dut__DOT__readback_err_rt 
        = ((1U & (~ (::IData)(vlSelfRef.tb_dbg__DOT__rst))) 
           && (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__decoded_err));
    vlSelfRef.tb_dbg__DOT__dut__DOT__readback_done_rt 
        = ((1U & (~ (::IData)(vlSelfRef.tb_dbg__DOT__rst))) 
           && ((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_masked) 
               & (~ (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_is_wr))));
    vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage.__PVT__side_effect 
        = vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__side_effect;
    vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage.__PVT__data 
        = vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__data;
    vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_arready 
        = (1U & ((~ (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_arvalid)) 
                 | (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_ar_accept)));
    vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_awready 
        = (1U & ((~ (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_awvalid)) 
                 | (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_aw_accept)));
    vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_wready 
        = (1U & ((~ (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_wvalid)) 
                 | (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_aw_accept)));
    vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_addr = (
                                                   ((::IData)(__Vdfg_Regularize_319)
                                                     ? 
                                                    (0x0000000cU 
                                                     & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_araddr))
                                                     : 
                                                    ((::IData)(__Vdfg_Regularize_318)
                                                      ? 
                                                     (0x0000000cU 
                                                      & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_awaddr))
                                                      : 
                                                     (0x0000000cU 
                                                      & ((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_araddr) 
                                                         & (- (::IData)((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_arvalid))))))) 
                                                   & (- (::IData)(
                                                                  (4U 
                                                                   > (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_n_in_flight)))));
    vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_is_wr 
        = ((4U > (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_n_in_flight)) 
           & ((~ (::IData)(__Vdfg_Regularize_319)) 
              & (::IData)(__Vdfg_Regularize_318)));
    vlSelfRef.tb_dbg__DOT__dut__DOT__readback_data 
        = vlSelfRef.tb_dbg__DOT__dut__DOT__readback_data_rt
        [(1U & ((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__readback_addr_rt) 
                >> 3U))];
    for (int __Vi0 = 0; __Vi0 < 2; ++__Vi0) {
        tb_dbg__DOT__dut__DOT__unnamedblk6__DOT__readback_data_var[__Vi0] = 0;
    }
    tb_dbg__DOT__dut__DOT__unnamedblk6__DOT__readback_data_var[0U] = 0U;
    tb_dbg__DOT__dut__DOT__unnamedblk6__DOT__readback_data_var[1U] = 0U;
    __Vfunc_tb_dbg__DOT__dut__DOT__ad_low__addr_0 = vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_addr;
    tb_dbg__DOT__dut__DOT____VlemCall_0__ad_low = (7U 
                                                   & (::IData)(__Vfunc_tb_dbg__DOT__dut__DOT__ad_low__addr_0));
    if ((0U == (::IData)(tb_dbg__DOT__dut__DOT____VlemCall_0__ad_low))) {
        tb_dbg__DOT__dut__DOT__unnamedblk6__DOT__readback_data_var[0U] 
            = vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__data__DOT____PVT__value__DOT____PVT__value;
    }
    __Vfunc_tb_dbg__DOT__dut__DOT__ad_low__addr_3 = vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_addr;
    tb_dbg__DOT__dut__DOT____VlemCall_3__ad_low = (7U 
                                                   & (::IData)(__Vfunc_tb_dbg__DOT__dut__DOT__ad_low__addr_3));
    if ((4U == (::IData)(tb_dbg__DOT__dut__DOT____VlemCall_3__ad_low))) {
        tb_dbg__DOT__dut__DOT__unnamedblk6__DOT__readback_data_var[0U] 
            = vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__side_effect__DOT____PVT__consume__DOT____PVT__value;
    }
    __Vfunc_tb_dbg__DOT__dut__DOT__ad_low__addr_6 = vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_addr;
    tb_dbg__DOT__dut__DOT____VlemCall_6__ad_low = (7U 
                                                   & (::IData)(__Vfunc_tb_dbg__DOT__dut__DOT__ad_low__addr_6));
    if ((0U == (::IData)(tb_dbg__DOT__dut__DOT____VlemCall_6__ad_low))) {
        tb_dbg__DOT__dut__DOT__unnamedblk6__DOT__readback_data_var[1U] = 0x12345678U;
    }
    vlSelfRef.tb_dbg__DOT__dut__DOT__readback_data_rt_c 
        = tb_dbg__DOT__dut__DOT__unnamedblk6__DOT__readback_data_var;
    vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_masked 
        = ((~ ((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_stall_sr) 
               & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_is_wr))) 
           & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req));
    vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_wr_ack = 
        ((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_is_wr) 
         & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_masked));
    __Vdfg_Regularize_327 = ((8U == (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_addr)) 
                             & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_masked));
    tb_dbg__DOT__dut__DOT__decoded_reg_strb__DOT____PVT__data 
        = ((0U == (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_addr)) 
           & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_masked));
    tb_dbg__DOT__dut__DOT__decoded_reg_strb__DOT____PVT__side_effect 
        = ((4U == (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_addr)) 
           & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_masked));
    vlSelfRef.tb_dbg__DOT__dut__DOT__decoded_reg_strb.__PVT__readonly_reg 
        = ((~ (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_is_wr)) 
           & (::IData)(__Vdfg_Regularize_327));
    vlSelfRef.tb_dbg__DOT__dut__DOT__decoded_reg_strb.__PVT__data 
        = tb_dbg__DOT__dut__DOT__decoded_reg_strb__DOT____PVT__data;
    vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data__DOT____PVT__value__DOT____PVT__load_next 
        = ((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_is_wr) 
           & (::IData)(tb_dbg__DOT__dut__DOT__decoded_reg_strb__DOT____PVT__data));
    vlSelfRef.tb_dbg__DOT__dut__DOT__decoded_reg_strb.__PVT__side_effect 
        = tb_dbg__DOT__dut__DOT__decoded_reg_strb__DOT____PVT__side_effect;
    vlSelfRef.tb_dbg__DOT__dut__DOT__decoded_err = 
        ((~ ((::IData)(tb_dbg__DOT__dut__DOT__decoded_reg_strb__DOT____PVT__data) 
             | ((::IData)(__Vdfg_Regularize_327) | (::IData)(tb_dbg__DOT__dut__DOT__decoded_reg_strb__DOT____PVT__side_effect)))) 
         & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_masked));
    __Vdfg_Regularize_324 = ((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_is_wr) 
                             & (::IData)(tb_dbg__DOT__dut__DOT__decoded_reg_strb__DOT____PVT__side_effect));
    __Vdfg_Regularize_325 = ((~ (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_is_wr)) 
                             & (::IData)(tb_dbg__DOT__dut__DOT__decoded_reg_strb__DOT____PVT__side_effect));
    if (vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data__DOT____PVT__value__DOT____PVT__load_next) {
        vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data__DOT____PVT__value.__PVT__load_next = 1U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data__DOT____PVT__value__DOT____PVT__next 
            = (__Vdfg_Regularize_323 | ((~ vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_wr_biten) 
                                        & vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__data__DOT____PVT__value__DOT____PVT__value));
    } else {
        vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data__DOT____PVT__value.__PVT__load_next = 0U;
        vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data__DOT____PVT__value__DOT____PVT__next 
            = vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__data__DOT____PVT__value__DOT____PVT__value;
    }
    vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__side_effect__DOT____PVT__consume__DOT____PVT__load_next 
        = ((::IData)(__Vdfg_Regularize_324) | (::IData)(__Vdfg_Regularize_325));
    vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__side_effect__DOT____PVT__consume__DOT____PVT__next 
        = (((::IData)(__Vdfg_Regularize_324) ? (__Vdfg_Regularize_323 
                                                | ((~ vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_wr_biten) 
                                                   & vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__side_effect__DOT____PVT__consume__DOT____PVT__value))
             : vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__side_effect__DOT____PVT__consume__DOT____PVT__value) 
           & (- (::IData)((1U & (~ (::IData)(__Vdfg_Regularize_325))))));
    vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data__DOT____PVT__value.__PVT__next 
        = vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data__DOT____PVT__value__DOT____PVT__next;
    vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__side_effect__DOT____PVT__consume.__PVT__load_next 
        = vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__side_effect__DOT____PVT__consume__DOT____PVT__load_next;
    vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__side_effect__DOT____PVT__consume.__PVT__next 
        = vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__side_effect__DOT____PVT__consume__DOT____PVT__next;
    vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data.__PVT__value 
        = vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data__DOT____PVT__value;
    vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__side_effect.__PVT__consume 
        = vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__side_effect__DOT____PVT__consume;
    vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo.__PVT__data 
        = vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data;
    vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo.__PVT__side_effect 
        = vlSelfRef.tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__side_effect;
}

void Vtb_dbg___024root___timing_ready(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___timing_ready\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    if ((((1ULL & vlSelfRef.__VactTriggered[0U])) != 0ULL)) {
        vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.ready(
                                                              "@(posedge tb_dbg.clk)");
    }
    if ((((2ULL & vlSelfRef.__VactTriggered[0U])) != 0ULL)) {
        vlSelfRef.__Vnontrivs.__VtrigSched_h04a07000__0.ready(
                                                              "@(negedge tb_dbg.clk)");
    }
}

void Vtb_dbg___024root___timing_resume(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___timing_resume\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.moveToResumeQueue(
                                                                      "@(posedge tb_dbg.clk)");
    vlSelfRef.__Vnontrivs.__VtrigSched_h04a07000__0.moveToResumeQueue(
                                                                      "@(negedge tb_dbg.clk)");
    vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.resume(
                                                           "@(posedge tb_dbg.clk)");
    vlSelfRef.__Vnontrivs.__VtrigSched_h04a07000__0.resume(
                                                           "@(negedge tb_dbg.clk)");
    if ((((4ULL & vlSelfRef.__VactTriggered[0U])) != 0ULL)) {
        vlSelfRef.__Vnontrivs.__VdlySched.resume();
    }
}

void Vtb_dbg___024root___trigger_orInto__act_vec_vec(::VlUnpacked<::QData/*63:0*/, 1> &out, const ::VlUnpacked<::QData/*63:0*/, 1> &in) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___trigger_orInto__act_vec_vec\n"); );
    // Locals
    ::IData/*31:0*/ n;
    // Body
    n = 0U;
    do {
        out[n] = (out[n] | in[n]);
        n = ((::IData)(1U) + n);
    } while ((0U >= n));
}

void Vtb_dbg___024root___trigger_clear__act(::VlUnpacked<::QData/*63:0*/, 1> &out) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___trigger_clear__act\n"); );
    // Locals
    ::IData/*31:0*/ n;
    // Body
    n = 0U;
    do {
        out[n] = 0ULL;
        n = ((::IData)(1U) + n);
    } while ((1U > n));
}

void Vtb_dbg___024root____VbeforeTrig_h04a07139__0(Vtb_dbg___024root* vlSelf, const char* __VeventDescription) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root____VbeforeTrig_h04a07139__0\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Locals
    ::VlUnpacked<::QData/*63:0*/, 1> __VTmp;
    // Body
    __VTmp[0U] = (::QData)((::IData)(((((~ (::IData)(vlSelfRef.tb_dbg__DOT__clk)) 
                                        & (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__tb_dbg__DOT__clk__0)) 
                                       << 1U) | ((::IData)(vlSelfRef.tb_dbg__DOT__clk) 
                                                 & (~ (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__tb_dbg__DOT__clk__0))))));
    vlSelfRef.__Vtrigprevexpr___TOP__tb_dbg__DOT__clk__0 
        = vlSelfRef.tb_dbg__DOT__clk;
    if ((1ULL & __VTmp[0U])) {
        vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.ready(__VeventDescription);
    }
    if ((2ULL & __VTmp[0U])) {
        vlSelfRef.__Vnontrivs.__VtrigSched_h04a07000__0.ready(__VeventDescription);
    }
    vlSelfRef.__VactTriggeredAcc[0U] = (vlSelfRef.__VactTriggeredAcc[0U] 
                                        | __VTmp[0U]);
}

void Vtb_dbg___024root____VbeforeTrig_h04a07000__0(Vtb_dbg___024root* vlSelf, const char* __VeventDescription) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root____VbeforeTrig_h04a07000__0\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Locals
    ::VlUnpacked<::QData/*63:0*/, 1> __VTmp;
    // Body
    __VTmp[0U] = (::QData)((::IData)(((((~ (::IData)(vlSelfRef.tb_dbg__DOT__clk)) 
                                        & (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__tb_dbg__DOT__clk__0)) 
                                       << 1U) | ((::IData)(vlSelfRef.tb_dbg__DOT__clk) 
                                                 & (~ (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__tb_dbg__DOT__clk__0))))));
    vlSelfRef.__Vtrigprevexpr___TOP__tb_dbg__DOT__clk__0 
        = vlSelfRef.tb_dbg__DOT__clk;
    if ((1ULL & __VTmp[0U])) {
        vlSelfRef.__Vnontrivs.__VtrigSched_h04a07139__0.ready(__VeventDescription);
    }
    if ((2ULL & __VTmp[0U])) {
        vlSelfRef.__Vnontrivs.__VtrigSched_h04a07000__0.ready(__VeventDescription);
    }
    vlSelfRef.__VactTriggeredAcc[0U] = (vlSelfRef.__VactTriggeredAcc[0U] 
                                        | __VTmp[0U]);
}

#ifdef VL_DEBUG
void Vtb_dbg___024root___eval_debug_assertions(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___eval_debug_assertions\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
}
#endif  // VL_DEBUG
