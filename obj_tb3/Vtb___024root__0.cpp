// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Design implementation internals
// See Vtb.h for the primary calling header

#include "Vtb__pch.h"

VlCoroutine Vtb___024root___eval_initial__TOP__Vtiming__0(Vtb___024root* vlSelf);
VlCoroutine Vtb___024root___eval_initial__TOP__Vtiming__1(Vtb___024root* vlSelf);

void Vtb___024root___eval_initial(Vtb___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb___024root___eval_initial\n"); );
    Vtb__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    Vtb___024root___eval_initial__TOP__Vtiming__0(vlSelf);
    Vtb___024root___eval_initial__TOP__Vtiming__1(vlSelf);
}

void Vtb___024root___eval_sample(Vtb___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb___024root___eval_sample\n"); );
    Vtb__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
}

#ifdef VL_DEBUG
VL_ATTR_COLD void Vtb___024root___dump_triggers__ico(const ::VlUnpacked<::QData/*63:0*/, 1> &triggers, const ::std::string &tag);
#endif  // VL_DEBUG

bool Vtb___024root___eval_ico(Vtb___024root* vlSelf, ::CData/*0:0*/ firstIteration) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb___024root___eval_ico\n"); );
    Vtb__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    vlSelfRef.__VicoTriggered[0U] = ((0xfffffffffffffffeULL 
                                      & vlSelfRef.__VicoTriggered[0U]) 
                                     | (::IData)((::IData)(firstIteration)));
#ifdef VL_DEBUG
    if (VL_UNLIKELY(vlSymsp->_vm_contextp__->debug())) {
        Vtb___024root___dump_triggers__ico(vlSelfRef.__VicoTriggered, "ico"s);
    }
#endif
    return (0U);
}

void Vtb___024root___timing_ready(Vtb___024root* vlSelf);
void Vtb___024root___trigger_orInto__act_vec_vec(::VlUnpacked<::QData/*63:0*/, 1> &out, const ::VlUnpacked<::QData/*63:0*/, 1> &in);
#ifdef VL_DEBUG
VL_ATTR_COLD void Vtb___024root___dump_triggers__act(const ::VlUnpacked<::QData/*63:0*/, 1> &triggers, const ::std::string &tag);
#endif  // VL_DEBUG
bool Vtb___024root___trigger_anySet__act(const ::VlUnpacked<::QData/*63:0*/, 1> &in);
void Vtb___024root___timing_resume(Vtb___024root* vlSelf);

bool Vtb___024root___eval_act(Vtb___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb___024root___eval_act\n"); );
    Vtb__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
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
                                                             | ((((::IData)(vlSelfRef.tb__DOT__sys_clk) 
                                                                  & (~ (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__tb__DOT__sys_clk__0))) 
                                                                 << 1U) 
                                                                | ((~ (::IData)(vlSelfRef.tb__DOT__sys_clk)) 
                                                                   & (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__tb__DOT__sys_clk__0))))));
        vlSelfRef.__Vtrigprevexpr___TOP__tb__DOT__sys_clk__0 
            = vlSelfRef.tb__DOT__sys_clk;
    }
    Vtb___024root___timing_ready(vlSelf);
    Vtb___024root___trigger_orInto__act_vec_vec(vlSelfRef.__VactTriggered, vlSelfRef.__VactTriggeredAcc);
#ifdef VL_DEBUG
    if (VL_UNLIKELY(vlSymsp->_vm_contextp__->debug())) {
        Vtb___024root___dump_triggers__act(vlSelfRef.__VactTriggered, "act"s);
    }
#endif
    Vtb___024root___trigger_orInto__act_vec_vec(vlSelfRef.__VnbaTriggered, vlSelfRef.__VactTriggered);
    __VactExecute = Vtb___024root___trigger_anySet__act(vlSelfRef.__VactTriggered);
    if (__VactExecute) {
        vlSelfRef.__VactTriggeredAcc.fill(0ULL);
        Vtb___024root___timing_resume(vlSelf);
        {
            // Body
            // Inlined CFunc: _eval_body__act
            if ((((7ULL & vlSelfRef.__VactTriggered[0U])) != 0ULL)) {
                {
                    // Body
                    // Inlined CFunc: _act_comb__TOP__0
                    vlSelfRef.tb__DOT__dut__DOT__do_read 
                        = ((::IData)(vlSelfRef.tb__DOT__re) 
                           & (0U != (::IData)(vlSelfRef.tb__DOT__dut__DOT__level)));
                    vlSelfRef.tb__DOT__dut__DOT__wrport_adr 
                        = (3U & ((::IData)(vlSelfRef.tb__DOT__replace)
                                  ? ((0U == (::IData)(vlSelfRef.tb__DOT__dut__DOT__produce))
                                      ? 2U : ((::IData)(vlSelfRef.tb__DOT__dut__DOT__produce) 
                                              - (::IData)(1U)))
                                  : (::IData)(vlSelfRef.tb__DOT__dut__DOT__produce)));
                }
            }
        }
    }
    return (__VactExecute);
}

bool Vtb___024root___eval_inact(Vtb___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb___024root___eval_inact\n"); );
    Vtb__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Locals
    ::CData/*0:0*/ __VinactExecute;
    // Body
    __VinactExecute = vlSelfRef.__Vnontrivs.__VdlySched.awaitingZeroDelay();
    if (__VinactExecute) {
        VL_FATAL_MT("F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 2, "", "ZERODLY: Design Verilated with '--no-sched-zero-delay', but #0 delay executed at runtime");
    }
    return (__VinactExecute);
}

void Vtb___024root___eval_body__nba(Vtb___024root* vlSelf);
void Vtb___024root___trigger_clear__act(::VlUnpacked<::QData/*63:0*/, 1> &out);

bool Vtb___024root___eval_nba(Vtb___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb___024root___eval_nba\n"); );
    Vtb__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Locals
    ::CData/*0:0*/ __VnbaExecute;
    // Body
    __VnbaExecute = Vtb___024root___trigger_anySet__act(vlSelfRef.__VnbaTriggered);
    if (__VnbaExecute) {
        Vtb___024root___eval_body__nba(vlSelf);
        Vtb___024root___trigger_clear__act(vlSelfRef.__VnbaTriggered);
    }
    return (__VnbaExecute);
}

bool Vtb___024root___eval_obs(Vtb___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb___024root___eval_obs\n"); );
    Vtb__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    return (0U);
}

bool Vtb___024root___eval_react(Vtb___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb___024root___eval_react\n"); );
    Vtb__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    return (0U);
}

void Vtb___024root___eval_postponed(Vtb___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb___024root___eval_postponed\n"); );
    Vtb__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
}

void Vtb___024root____VbeforeTrig_h08253fb4__0(Vtb___024root* vlSelf, const char* __VeventDescription);
void Vtb___024root____VbeforeTrig_h08253edd__0(Vtb___024root* vlSelf, const char* __VeventDescription);

VlCoroutine Vtb___024root___eval_initial__TOP__Vtiming__0(Vtb___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb___024root___eval_initial__TOP__Vtiming__0\n"); );
    Vtb__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Locals
    ::CData/*0:0*/ tb__DOT__set__Vstatic__w;
    ::CData/*7:0*/ tb__DOT__set__Vstatic__d;
    ::CData/*0:0*/ tb__DOT__set__Vstatic__r;
    ::CData/*0:0*/ tb__DOT__set__Vstatic__p;
    ::CData/*0:0*/ __Vtask_tb__DOT__set__w_0;
    ::CData/*7:0*/ __Vtask_tb__DOT__set__d_1;
    ::CData/*0:0*/ __Vtask_tb__DOT__set__r_2;
    ::CData/*0:0*/ __Vtask_tb__DOT__set__p_3;
    ::CData/*0:0*/ __Vtask_tb__DOT__set__w_4;
    ::CData/*7:0*/ __Vtask_tb__DOT__set__d_5;
    ::CData/*0:0*/ __Vtask_tb__DOT__set__r_6;
    ::CData/*0:0*/ __Vtask_tb__DOT__set__p_7;
    ::CData/*0:0*/ __Vtask_tb__DOT__set__w_8;
    ::CData/*7:0*/ __Vtask_tb__DOT__set__d_9;
    ::CData/*0:0*/ __Vtask_tb__DOT__set__r_10;
    ::CData/*0:0*/ __Vtask_tb__DOT__set__p_11;
    ::CData/*0:0*/ __Vtask_tb__DOT__set__w_12;
    ::CData/*7:0*/ __Vtask_tb__DOT__set__d_13;
    ::CData/*0:0*/ __Vtask_tb__DOT__set__r_14;
    ::CData/*0:0*/ __Vtask_tb__DOT__set__p_15;
    ::CData/*0:0*/ __Vtask_tb__DOT__set__w_16;
    ::CData/*7:0*/ __Vtask_tb__DOT__set__d_17;
    ::CData/*0:0*/ __Vtask_tb__DOT__set__r_18;
    ::CData/*0:0*/ __Vtask_tb__DOT__set__p_19;
    ::CData/*0:0*/ __Vtask_tb__DOT__set__w_20;
    ::CData/*7:0*/ __Vtask_tb__DOT__set__d_21;
    ::CData/*0:0*/ __Vtask_tb__DOT__set__r_22;
    ::CData/*0:0*/ __Vtask_tb__DOT__set__p_23;
    ::CData/*0:0*/ __Vtask_tb__DOT__set__w_24;
    ::CData/*7:0*/ __Vtask_tb__DOT__set__d_25;
    ::CData/*0:0*/ __Vtask_tb__DOT__set__r_26;
    ::CData/*0:0*/ __Vtask_tb__DOT__set__p_27;
    // Body
    tb__DOT__set__Vstatic__w = 0;
    tb__DOT__set__Vstatic__d = 0;
    tb__DOT__set__Vstatic__r = 0;
    tb__DOT__set__Vstatic__p = 0;
    __Vtask_tb__DOT__set__w_0 = 0;
    __Vtask_tb__DOT__set__d_1 = 0;
    __Vtask_tb__DOT__set__r_2 = 0;
    __Vtask_tb__DOT__set__p_3 = 0;
    __Vtask_tb__DOT__set__w_4 = 0;
    __Vtask_tb__DOT__set__d_5 = 0;
    __Vtask_tb__DOT__set__r_6 = 0;
    __Vtask_tb__DOT__set__p_7 = 0;
    __Vtask_tb__DOT__set__w_8 = 0;
    __Vtask_tb__DOT__set__d_9 = 0;
    __Vtask_tb__DOT__set__r_10 = 0;
    __Vtask_tb__DOT__set__p_11 = 0;
    __Vtask_tb__DOT__set__w_12 = 0;
    __Vtask_tb__DOT__set__d_13 = 0;
    __Vtask_tb__DOT__set__r_14 = 0;
    __Vtask_tb__DOT__set__p_15 = 0;
    __Vtask_tb__DOT__set__w_16 = 0;
    __Vtask_tb__DOT__set__d_17 = 0;
    __Vtask_tb__DOT__set__r_18 = 0;
    __Vtask_tb__DOT__set__p_19 = 0;
    __Vtask_tb__DOT__set__w_20 = 0;
    __Vtask_tb__DOT__set__d_21 = 0;
    __Vtask_tb__DOT__set__r_22 = 0;
    __Vtask_tb__DOT__set__p_23 = 0;
    __Vtask_tb__DOT__set__w_24 = 0;
    __Vtask_tb__DOT__set__d_25 = 0;
    __Vtask_tb__DOT__set__r_26 = 0;
    __Vtask_tb__DOT__set__p_27 = 0;
    co_await vlSelfRef.__Vnontrivs.__VdlySched.delay(0x0000000000004e20ULL, 
                                                     nullptr, 
                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                     42);
    Vtb___024root____VbeforeTrig_h08253fb4__0(vlSelf, 
                                              "@(negedge tb.sys_clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h08253fb4__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb.sys_clk)", 
                                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                                     43);
    vlSelfRef.tb__DOT__sys_rst = 0U;
    __Vtask_tb__DOT__set__p_3 = 0U;
    __Vtask_tb__DOT__set__r_2 = 0U;
    __Vtask_tb__DOT__set__d_1 = 0x0bU;
    __Vtask_tb__DOT__set__w_0 = 1U;
    tb__DOT__set__Vstatic__p = __Vtask_tb__DOT__set__p_3;
    tb__DOT__set__Vstatic__r = __Vtask_tb__DOT__set__r_2;
    tb__DOT__set__Vstatic__d = __Vtask_tb__DOT__set__d_1;
    tb__DOT__set__Vstatic__w = __Vtask_tb__DOT__set__w_0;
    Vtb___024root____VbeforeTrig_h08253fb4__0(vlSelf, 
                                              "@(negedge tb.sys_clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h08253fb4__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb.sys_clk)", 
                                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                                     33);
    vlSelfRef.tb__DOT__we = tb__DOT__set__Vstatic__w;
    vlSelfRef.tb__DOT__din = tb__DOT__set__Vstatic__d;
    vlSelfRef.tb__DOT__re = tb__DOT__set__Vstatic__r;
    vlSelfRef.tb__DOT__replace = tb__DOT__set__Vstatic__p;
    Vtb___024root____VbeforeTrig_h08253edd__0(vlSelf, 
                                              "@(posedge tb.sys_clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h08253edd__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(posedge tb.sys_clk)", 
                                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                                     35);
    co_await vlSelfRef.__Vnontrivs.__VdlySched.delay(0x00000000000003e8ULL, 
                                                     nullptr, 
                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                     36);
    vlSelfRef.tb__DOT__we = 0U;
    vlSelfRef.tb__DOT__re = 0U;
    vlSelfRef.tb__DOT__replace = 0U;
    __Vtask_tb__DOT__set__p_7 = 0U;
    __Vtask_tb__DOT__set__r_6 = 0U;
    __Vtask_tb__DOT__set__d_5 = 0x16U;
    __Vtask_tb__DOT__set__w_4 = 1U;
    tb__DOT__set__Vstatic__p = __Vtask_tb__DOT__set__p_7;
    tb__DOT__set__Vstatic__r = __Vtask_tb__DOT__set__r_6;
    tb__DOT__set__Vstatic__d = __Vtask_tb__DOT__set__d_5;
    tb__DOT__set__Vstatic__w = __Vtask_tb__DOT__set__w_4;
    Vtb___024root____VbeforeTrig_h08253fb4__0(vlSelf, 
                                              "@(negedge tb.sys_clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h08253fb4__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb.sys_clk)", 
                                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                                     33);
    vlSelfRef.tb__DOT__we = tb__DOT__set__Vstatic__w;
    vlSelfRef.tb__DOT__din = tb__DOT__set__Vstatic__d;
    vlSelfRef.tb__DOT__re = tb__DOT__set__Vstatic__r;
    vlSelfRef.tb__DOT__replace = tb__DOT__set__Vstatic__p;
    Vtb___024root____VbeforeTrig_h08253edd__0(vlSelf, 
                                              "@(posedge tb.sys_clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h08253edd__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(posedge tb.sys_clk)", 
                                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                                     35);
    co_await vlSelfRef.__Vnontrivs.__VdlySched.delay(0x00000000000003e8ULL, 
                                                     nullptr, 
                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                     36);
    vlSelfRef.tb__DOT__we = 0U;
    vlSelfRef.tb__DOT__re = 0U;
    vlSelfRef.tb__DOT__replace = 0U;
    __Vtask_tb__DOT__set__p_11 = 0U;
    __Vtask_tb__DOT__set__r_10 = 0U;
    __Vtask_tb__DOT__set__d_9 = 0x21U;
    __Vtask_tb__DOT__set__w_8 = 1U;
    tb__DOT__set__Vstatic__p = __Vtask_tb__DOT__set__p_11;
    tb__DOT__set__Vstatic__r = __Vtask_tb__DOT__set__r_10;
    tb__DOT__set__Vstatic__d = __Vtask_tb__DOT__set__d_9;
    tb__DOT__set__Vstatic__w = __Vtask_tb__DOT__set__w_8;
    Vtb___024root____VbeforeTrig_h08253fb4__0(vlSelf, 
                                              "@(negedge tb.sys_clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h08253fb4__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb.sys_clk)", 
                                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                                     33);
    vlSelfRef.tb__DOT__we = tb__DOT__set__Vstatic__w;
    vlSelfRef.tb__DOT__din = tb__DOT__set__Vstatic__d;
    vlSelfRef.tb__DOT__re = tb__DOT__set__Vstatic__r;
    vlSelfRef.tb__DOT__replace = tb__DOT__set__Vstatic__p;
    Vtb___024root____VbeforeTrig_h08253edd__0(vlSelf, 
                                              "@(posedge tb.sys_clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h08253edd__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(posedge tb.sys_clk)", 
                                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                                     35);
    co_await vlSelfRef.__Vnontrivs.__VdlySched.delay(0x00000000000003e8ULL, 
                                                     nullptr, 
                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                     36);
    vlSelfRef.tb__DOT__we = 0U;
    vlSelfRef.tb__DOT__re = 0U;
    vlSelfRef.tb__DOT__replace = 0U;
    VL_WRITEF_NX("after fill level=%0d wr=%0d\n",2, '#',2,vlSelfRef.tb__DOT__dut__DOT__level
                 , '#',1,(3U != (::IData)(vlSelfRef.tb__DOT__dut__DOT__level)));
    __Vtask_tb__DOT__set__p_15 = 1U;
    __Vtask_tb__DOT__set__r_14 = 1U;
    __Vtask_tb__DOT__set__d_13 = 0x63U;
    __Vtask_tb__DOT__set__w_12 = 1U;
    tb__DOT__set__Vstatic__p = __Vtask_tb__DOT__set__p_15;
    tb__DOT__set__Vstatic__r = __Vtask_tb__DOT__set__r_14;
    tb__DOT__set__Vstatic__d = __Vtask_tb__DOT__set__d_13;
    tb__DOT__set__Vstatic__w = __Vtask_tb__DOT__set__w_12;
    Vtb___024root____VbeforeTrig_h08253fb4__0(vlSelf, 
                                              "@(negedge tb.sys_clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h08253fb4__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb.sys_clk)", 
                                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                                     33);
    vlSelfRef.tb__DOT__we = tb__DOT__set__Vstatic__w;
    vlSelfRef.tb__DOT__din = tb__DOT__set__Vstatic__d;
    vlSelfRef.tb__DOT__re = tb__DOT__set__Vstatic__r;
    vlSelfRef.tb__DOT__replace = tb__DOT__set__Vstatic__p;
    Vtb___024root____VbeforeTrig_h08253edd__0(vlSelf, 
                                              "@(posedge tb.sys_clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h08253edd__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(posedge tb.sys_clk)", 
                                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                                     35);
    co_await vlSelfRef.__Vnontrivs.__VdlySched.delay(0x00000000000003e8ULL, 
                                                     nullptr, 
                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                     36);
    vlSelfRef.tb__DOT__we = 0U;
    vlSelfRef.tb__DOT__re = 0U;
    vlSelfRef.tb__DOT__replace = 0U;
    VL_WRITEF_NX("after replace+read level=%0d wr=%0d dout=%0d\n",3
                 , '#',2,vlSelfRef.tb__DOT__dut__DOT__level
                 , '#',1,(3U != (::IData)(vlSelfRef.tb__DOT__dut__DOT__level))
                 , '#',8,(::IData)(vlSelfRef.tb__DOT__dut__DOT__rdport_dat_r));
    __Vtask_tb__DOT__set__p_19 = 0U;
    __Vtask_tb__DOT__set__r_18 = 1U;
    __Vtask_tb__DOT__set__d_17 = 0U;
    __Vtask_tb__DOT__set__w_16 = 0U;
    tb__DOT__set__Vstatic__p = __Vtask_tb__DOT__set__p_19;
    tb__DOT__set__Vstatic__r = __Vtask_tb__DOT__set__r_18;
    tb__DOT__set__Vstatic__d = __Vtask_tb__DOT__set__d_17;
    tb__DOT__set__Vstatic__w = __Vtask_tb__DOT__set__w_16;
    Vtb___024root____VbeforeTrig_h08253fb4__0(vlSelf, 
                                              "@(negedge tb.sys_clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h08253fb4__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb.sys_clk)", 
                                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                                     33);
    vlSelfRef.tb__DOT__we = tb__DOT__set__Vstatic__w;
    vlSelfRef.tb__DOT__din = tb__DOT__set__Vstatic__d;
    vlSelfRef.tb__DOT__re = tb__DOT__set__Vstatic__r;
    vlSelfRef.tb__DOT__replace = tb__DOT__set__Vstatic__p;
    Vtb___024root____VbeforeTrig_h08253edd__0(vlSelf, 
                                              "@(posedge tb.sys_clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h08253edd__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(posedge tb.sys_clk)", 
                                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                                     35);
    co_await vlSelfRef.__Vnontrivs.__VdlySched.delay(0x00000000000003e8ULL, 
                                                     nullptr, 
                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                     36);
    vlSelfRef.tb__DOT__we = 0U;
    vlSelfRef.tb__DOT__re = 0U;
    vlSelfRef.tb__DOT__replace = 0U;
    __Vtask_tb__DOT__set__p_23 = 0U;
    __Vtask_tb__DOT__set__r_22 = 1U;
    __Vtask_tb__DOT__set__d_21 = 0U;
    __Vtask_tb__DOT__set__w_20 = 0U;
    tb__DOT__set__Vstatic__p = __Vtask_tb__DOT__set__p_23;
    tb__DOT__set__Vstatic__r = __Vtask_tb__DOT__set__r_22;
    tb__DOT__set__Vstatic__d = __Vtask_tb__DOT__set__d_21;
    tb__DOT__set__Vstatic__w = __Vtask_tb__DOT__set__w_20;
    Vtb___024root____VbeforeTrig_h08253fb4__0(vlSelf, 
                                              "@(negedge tb.sys_clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h08253fb4__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb.sys_clk)", 
                                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                                     33);
    vlSelfRef.tb__DOT__we = tb__DOT__set__Vstatic__w;
    vlSelfRef.tb__DOT__din = tb__DOT__set__Vstatic__d;
    vlSelfRef.tb__DOT__re = tb__DOT__set__Vstatic__r;
    vlSelfRef.tb__DOT__replace = tb__DOT__set__Vstatic__p;
    Vtb___024root____VbeforeTrig_h08253edd__0(vlSelf, 
                                              "@(posedge tb.sys_clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h08253edd__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(posedge tb.sys_clk)", 
                                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                                     35);
    co_await vlSelfRef.__Vnontrivs.__VdlySched.delay(0x00000000000003e8ULL, 
                                                     nullptr, 
                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                     36);
    vlSelfRef.tb__DOT__we = 0U;
    vlSelfRef.tb__DOT__re = 0U;
    vlSelfRef.tb__DOT__replace = 0U;
    __Vtask_tb__DOT__set__p_27 = 0U;
    __Vtask_tb__DOT__set__r_26 = 0U;
    __Vtask_tb__DOT__set__d_25 = 0U;
    __Vtask_tb__DOT__set__w_24 = 0U;
    tb__DOT__set__Vstatic__p = __Vtask_tb__DOT__set__p_27;
    tb__DOT__set__Vstatic__r = __Vtask_tb__DOT__set__r_26;
    tb__DOT__set__Vstatic__d = __Vtask_tb__DOT__set__d_25;
    tb__DOT__set__Vstatic__w = __Vtask_tb__DOT__set__w_24;
    Vtb___024root____VbeforeTrig_h08253fb4__0(vlSelf, 
                                              "@(negedge tb.sys_clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h08253fb4__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(negedge tb.sys_clk)", 
                                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                                     33);
    vlSelfRef.tb__DOT__we = tb__DOT__set__Vstatic__w;
    vlSelfRef.tb__DOT__din = tb__DOT__set__Vstatic__d;
    vlSelfRef.tb__DOT__re = tb__DOT__set__Vstatic__r;
    vlSelfRef.tb__DOT__replace = tb__DOT__set__Vstatic__p;
    Vtb___024root____VbeforeTrig_h08253edd__0(vlSelf, 
                                              "@(posedge tb.sys_clk)");
    co_await vlSelfRef.__Vnontrivs.__VtrigSched_h08253edd__0.trigger(0U, 
                                                                     nullptr, 
                                                                     "@(posedge tb.sys_clk)", 
                                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                                     35);
    co_await vlSelfRef.__Vnontrivs.__VdlySched.delay(0x00000000000003e8ULL, 
                                                     nullptr, 
                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                     36);
    vlSelfRef.tb__DOT__we = 0U;
    vlSelfRef.tb__DOT__re = 0U;
    vlSelfRef.tb__DOT__replace = 0U;
    VL_WRITEF_NX("reads=%0d final level=%0d\n",2, '~',32,vlSelfRef.tb__DOT__reads
                 , '#',2,(::IData)(vlSelfRef.tb__DOT__dut__DOT__level));
    if ((3U != vlSelfRef.tb__DOT__reads)) {
        VL_WRITEF_NX("FAIL count\n",0);
    }
    co_await vlSelfRef.__Vnontrivs.__VdlySched.delay(0x0000000000002710ULL, 
                                                     nullptr, 
                                                     "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                     55);
    VL_FINISH_MT("F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 55, "");
    co_return;
}

VlCoroutine Vtb___024root___eval_initial__TOP__Vtiming__1(Vtb___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb___024root___eval_initial__TOP__Vtiming__1\n"); );
    Vtb__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    while (VL_LIKELY(!vlSymsp->_vm_contextp__->gotFinish())) {
        co_await vlSelfRef.__Vnontrivs.__VdlySched.delay(0x0000000000001388ULL, 
                                                         nullptr, 
                                                         "F:\\GSB\\operations\\midnight-personal-130-20261210\\service\\codex-homes\\C10\\runs\\b9d7fb745406fc926d640ac8\\tmp\\tb3.v", 
                                                         17);
        vlSelfRef.tb__DOT__sys_clk = (1U & (~ (::IData)(vlSelfRef.tb__DOT__sys_clk)));
    }
    co_return;
}

bool Vtb___024root___trigger_anySet__ico(const ::VlUnpacked<::QData/*63:0*/, 1> &in) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb___024root___trigger_anySet__ico\n"); );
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

bool Vtb___024root___trigger_anySet__act(const ::VlUnpacked<::QData/*63:0*/, 1> &in) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb___024root___trigger_anySet__act\n"); );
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

void Vtb___024root___eval_body__nba(Vtb___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb___024root___eval_body__nba\n"); );
    Vtb__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    if ((((2ULL & vlSelfRef.__VnbaTriggered[0U])) != 0ULL)) {
        {
            // Locals
            ::CData/*1:0*/ __Vinline_0__nba_sequent__TOP__0___Vdly__tb__DOT__dut__DOT__level_2;
            ::CData/*7:0*/ __Vinline_0__nba_sequent__TOP__0___Vdly_Val__tb__DOT__dut__DOT__storage_3;
            ::CData/*1:0*/ __Vinline_0__nba_sequent__TOP__0___Vdly_Dim0__tb__DOT__dut__DOT__storage_4;
            ::CData/*0:0*/ __Vinline_0__nba_sequent__TOP__0___Vdly_Set__tb__DOT__dut__DOT__storage_5;
            // Body
            __Vinline_0__nba_sequent__TOP__0___Vdly__tb__DOT__dut__DOT__level_2 = 0;
            __Vinline_0__nba_sequent__TOP__0___Vdly_Val__tb__DOT__dut__DOT__storage_3 = 0;
            __Vinline_0__nba_sequent__TOP__0___Vdly_Dim0__tb__DOT__dut__DOT__storage_4 = 0;
            __Vinline_0__nba_sequent__TOP__0___Vdly_Set__tb__DOT__dut__DOT__storage_5 = 0;
            // Inlined CFunc: _nba_sequent__TOP__0
            __Vinline_0__nba_sequent__TOP__0___Vdly__tb__DOT__dut__DOT__level_2 
                = vlSelfRef.tb__DOT__dut__DOT__level;
            __Vinline_0__nba_sequent__TOP__0___Vdly_Set__tb__DOT__dut__DOT__storage_5 = 0U;
            if (vlSelfRef.tb__DOT__dut__DOT__do_read) {
                vlSelfRef.tb__DOT__dut__DOT__consume 
                    = ((2U == (::IData)(vlSelfRef.tb__DOT__dut__DOT__consume))
                        ? 0U : (3U & ((::IData)(1U) 
                                      + (::IData)(vlSelfRef.tb__DOT__dut__DOT__consume))));
            }
            if ((((::IData)(vlSelfRef.tb__DOT__we) 
                  & (3U != (::IData)(vlSelfRef.tb__DOT__dut__DOT__level))) 
                 & (~ (::IData)(vlSelfRef.tb__DOT__replace)))) {
                vlSelfRef.tb__DOT__dut__DOT__produce 
                    = ((2U == (::IData)(vlSelfRef.tb__DOT__dut__DOT__produce))
                        ? 0U : (3U & ((::IData)(1U) 
                                      + (::IData)(vlSelfRef.tb__DOT__dut__DOT__produce))));
                if ((1U & (~ (::IData)(vlSelfRef.tb__DOT__dut__DOT__do_read)))) {
                    __Vinline_0__nba_sequent__TOP__0___Vdly__tb__DOT__dut__DOT__level_2 
                        = (3U & ((::IData)(1U) + (::IData)(vlSelfRef.tb__DOT__dut__DOT__level)));
                }
            } else if (vlSelfRef.tb__DOT__dut__DOT__do_read) {
                __Vinline_0__nba_sequent__TOP__0___Vdly__tb__DOT__dut__DOT__level_2 
                    = (3U & ((::IData)(vlSelfRef.tb__DOT__dut__DOT__level) 
                             - (::IData)(1U)));
            }
            if (vlSelfRef.tb__DOT__sys_rst) {
                vlSelfRef.tb__DOT__dut__DOT__consume = 0U;
                vlSelfRef.tb__DOT__dut__DOT__produce = 0U;
                __Vinline_0__nba_sequent__TOP__0___Vdly__tb__DOT__dut__DOT__level_2 = 0U;
            }
            if (((::IData)(vlSelfRef.tb__DOT__we) & 
                 ((~ ((::IData)(vlSelfRef.tb__DOT__replace) 
                      | (3U == (::IData)(vlSelfRef.tb__DOT__dut__DOT__level)))) 
                  | ((::IData)(vlSelfRef.tb__DOT__replace) 
                     & ((1U < (::IData)(vlSelfRef.tb__DOT__dut__DOT__level)) 
                        | ((~ (::IData)(vlSelfRef.tb__DOT__dut__DOT__do_read)) 
                           & (1U == (::IData)(vlSelfRef.tb__DOT__dut__DOT__level)))))))) {
                if (VL_LIKELY(((2U >= (::IData)(vlSelfRef.tb__DOT__dut__DOT__wrport_adr))))) {
                    __Vinline_0__nba_sequent__TOP__0___Vdly_Val__tb__DOT__dut__DOT__storage_3 
                        = vlSelfRef.tb__DOT__din;
                    __Vinline_0__nba_sequent__TOP__0___Vdly_Dim0__tb__DOT__dut__DOT__storage_4 
                        = vlSelfRef.tb__DOT__dut__DOT__wrport_adr;
                    __Vinline_0__nba_sequent__TOP__0___Vdly_Set__tb__DOT__dut__DOT__storage_5 = 1U;
                }
            }
            vlSelfRef.tb__DOT__dut__DOT__level = __Vinline_0__nba_sequent__TOP__0___Vdly__tb__DOT__dut__DOT__level_2;
            if (__Vinline_0__nba_sequent__TOP__0___Vdly_Set__tb__DOT__dut__DOT__storage_5) {
                vlSelfRef.tb__DOT__dut__DOT__storage[__Vinline_0__nba_sequent__TOP__0___Vdly_Dim0__tb__DOT__dut__DOT__storage_4] 
                    = __Vinline_0__nba_sequent__TOP__0___Vdly_Val__tb__DOT__dut__DOT__storage_3;
            }
            vlSelfRef.tb__DOT__dut__DOT__rdport_dat_r 
                = ((2U >= (::IData)(vlSelfRef.tb__DOT__dut__DOT__consume))
                    ? vlSelfRef.tb__DOT__dut__DOT__storage
                   [vlSelfRef.tb__DOT__dut__DOT__consume]
                    : 0U);
        }
    }
    if ((((1ULL & vlSelfRef.__VnbaTriggered[0U])) != 0ULL)) {
        {
            // Body
            // Inlined CFunc: _nba_sequent__TOP__1
            if (VL_UNLIKELY((((~ (::IData)(vlSelfRef.tb__DOT__sys_rst)) 
                              & (0U != (::IData)(vlSelfRef.tb__DOT__dut__DOT__level)))))) {
                VL_WRITEF_NX("t=%0t level=%0d wr=%0d rd=%0d dout=%0d\n",6, 'T',-9
                             , '#',64,VL_TIME_UNITED_Q(1000)
                             , '#',2,(::IData)(vlSelfRef.tb__DOT__dut__DOT__level)
                             , '#',1,(3U != (::IData)(vlSelfRef.tb__DOT__dut__DOT__level))
                             , '#',1,(0U != (::IData)(vlSelfRef.tb__DOT__dut__DOT__level))
                             , '#',8,(::IData)(vlSelfRef.tb__DOT__dut__DOT__rdport_dat_r));
            }
            if ((((~ (::IData)(vlSelfRef.tb__DOT__sys_rst)) 
                  & (0U != (::IData)(vlSelfRef.tb__DOT__dut__DOT__level))) 
                 & (::IData)(vlSelfRef.tb__DOT__re))) {
                vlSelfRef.tb__DOT__reads = ((::IData)(1U) 
                                            + vlSelfRef.tb__DOT__reads);
                if (VL_UNLIKELY((((1U == vlSelfRef.tb__DOT__reads) 
                                  & (0x0bU != (::IData)(vlSelfRef.tb__DOT__dut__DOT__rdport_dat_r)))))) {
                    VL_WRITEF_NX("FAIL read1 %0d\n",1
                                 , '#',8,vlSelfRef.tb__DOT__dut__DOT__rdport_dat_r);
                }
                if (VL_UNLIKELY((((2U == vlSelfRef.tb__DOT__reads) 
                                  & (0x16U != (::IData)(vlSelfRef.tb__DOT__dut__DOT__rdport_dat_r)))))) {
                    VL_WRITEF_NX("FAIL read2 %0d\n",1
                                 , '#',8,vlSelfRef.tb__DOT__dut__DOT__rdport_dat_r);
                }
                if (VL_UNLIKELY((((3U == vlSelfRef.tb__DOT__reads) 
                                  & (0x63U != (::IData)(vlSelfRef.tb__DOT__dut__DOT__rdport_dat_r)))))) {
                    VL_WRITEF_NX("FAIL read3 %0d\n",1
                                 , '#',8,vlSelfRef.tb__DOT__dut__DOT__rdport_dat_r);
                }
            }
        }
    }
    if ((((7ULL & vlSelfRef.__VnbaTriggered[0U])) != 0ULL)) {
        {
            // Body
            // Inlined CFunc: _nba_comb__TOP__0
            vlSelfRef.tb__DOT__dut__DOT__wrport_adr 
                = (3U & ((::IData)(vlSelfRef.tb__DOT__replace)
                          ? ((0U == (::IData)(vlSelfRef.tb__DOT__dut__DOT__produce))
                              ? 2U : ((::IData)(vlSelfRef.tb__DOT__dut__DOT__produce) 
                                      - (::IData)(1U)))
                          : (::IData)(vlSelfRef.tb__DOT__dut__DOT__produce)));
            vlSelfRef.tb__DOT__dut__DOT__do_read = 
                ((::IData)(vlSelfRef.tb__DOT__re) & 
                 (0U != (::IData)(vlSelfRef.tb__DOT__dut__DOT__level)));
        }
    }
}

void Vtb___024root___timing_ready(Vtb___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb___024root___timing_ready\n"); );
    Vtb__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    if ((((1ULL & vlSelfRef.__VactTriggered[0U])) != 0ULL)) {
        vlSelfRef.__Vnontrivs.__VtrigSched_h08253fb4__0.ready(
                                                              "@(negedge tb.sys_clk)");
    }
    if ((((2ULL & vlSelfRef.__VactTriggered[0U])) != 0ULL)) {
        vlSelfRef.__Vnontrivs.__VtrigSched_h08253edd__0.ready(
                                                              "@(posedge tb.sys_clk)");
    }
}

void Vtb___024root___timing_resume(Vtb___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb___024root___timing_resume\n"); );
    Vtb__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    vlSelfRef.__Vnontrivs.__VtrigSched_h08253fb4__0.moveToResumeQueue(
                                                                      "@(negedge tb.sys_clk)");
    vlSelfRef.__Vnontrivs.__VtrigSched_h08253edd__0.moveToResumeQueue(
                                                                      "@(posedge tb.sys_clk)");
    vlSelfRef.__Vnontrivs.__VtrigSched_h08253fb4__0.resume(
                                                           "@(negedge tb.sys_clk)");
    vlSelfRef.__Vnontrivs.__VtrigSched_h08253edd__0.resume(
                                                           "@(posedge tb.sys_clk)");
    if ((((4ULL & vlSelfRef.__VactTriggered[0U])) != 0ULL)) {
        vlSelfRef.__Vnontrivs.__VdlySched.resume();
    }
}

void Vtb___024root___trigger_orInto__act_vec_vec(::VlUnpacked<::QData/*63:0*/, 1> &out, const ::VlUnpacked<::QData/*63:0*/, 1> &in) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb___024root___trigger_orInto__act_vec_vec\n"); );
    // Locals
    ::IData/*31:0*/ n;
    // Body
    n = 0U;
    do {
        out[n] = (out[n] | in[n]);
        n = ((::IData)(1U) + n);
    } while ((0U >= n));
}

void Vtb___024root___trigger_clear__act(::VlUnpacked<::QData/*63:0*/, 1> &out) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb___024root___trigger_clear__act\n"); );
    // Locals
    ::IData/*31:0*/ n;
    // Body
    n = 0U;
    do {
        out[n] = 0ULL;
        n = ((::IData)(1U) + n);
    } while ((1U > n));
}

void Vtb___024root____VbeforeTrig_h08253fb4__0(Vtb___024root* vlSelf, const char* __VeventDescription) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb___024root____VbeforeTrig_h08253fb4__0\n"); );
    Vtb__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Locals
    ::VlUnpacked<::QData/*63:0*/, 1> __VTmp;
    // Body
    __VTmp[0U] = (::QData)((::IData)(((((::IData)(vlSelfRef.tb__DOT__sys_clk) 
                                        & (~ (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__tb__DOT__sys_clk__0))) 
                                       << 1U) | ((~ (::IData)(vlSelfRef.tb__DOT__sys_clk)) 
                                                 & (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__tb__DOT__sys_clk__0)))));
    vlSelfRef.__Vtrigprevexpr___TOP__tb__DOT__sys_clk__0 
        = vlSelfRef.tb__DOT__sys_clk;
    if ((1ULL & __VTmp[0U])) {
        vlSelfRef.__Vnontrivs.__VtrigSched_h08253fb4__0.ready(__VeventDescription);
    }
    if ((2ULL & __VTmp[0U])) {
        vlSelfRef.__Vnontrivs.__VtrigSched_h08253edd__0.ready(__VeventDescription);
    }
    vlSelfRef.__VactTriggeredAcc[0U] = (vlSelfRef.__VactTriggeredAcc[0U] 
                                        | __VTmp[0U]);
}

void Vtb___024root____VbeforeTrig_h08253edd__0(Vtb___024root* vlSelf, const char* __VeventDescription) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb___024root____VbeforeTrig_h08253edd__0\n"); );
    Vtb__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Locals
    ::VlUnpacked<::QData/*63:0*/, 1> __VTmp;
    // Body
    __VTmp[0U] = (::QData)((::IData)(((((::IData)(vlSelfRef.tb__DOT__sys_clk) 
                                        & (~ (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__tb__DOT__sys_clk__0))) 
                                       << 1U) | ((~ (::IData)(vlSelfRef.tb__DOT__sys_clk)) 
                                                 & (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__tb__DOT__sys_clk__0)))));
    vlSelfRef.__Vtrigprevexpr___TOP__tb__DOT__sys_clk__0 
        = vlSelfRef.tb__DOT__sys_clk;
    if ((1ULL & __VTmp[0U])) {
        vlSelfRef.__Vnontrivs.__VtrigSched_h08253fb4__0.ready(__VeventDescription);
    }
    if ((2ULL & __VTmp[0U])) {
        vlSelfRef.__Vnontrivs.__VtrigSched_h08253edd__0.ready(__VeventDescription);
    }
    vlSelfRef.__VactTriggeredAcc[0U] = (vlSelfRef.__VactTriggeredAcc[0U] 
                                        | __VTmp[0U]);
}

#ifdef VL_DEBUG
void Vtb___024root___eval_debug_assertions(Vtb___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb___024root___eval_debug_assertions\n"); );
    Vtb__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
}
#endif  // VL_DEBUG
