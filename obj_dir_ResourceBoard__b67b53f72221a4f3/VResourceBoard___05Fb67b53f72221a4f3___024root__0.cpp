// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Design implementation internals
// See VResourceBoard___05Fb67b53f72221a4f3.h for the primary calling header

#include "VResourceBoard___05Fb67b53f72221a4f3__pch.h"

void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_sample(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_sample\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
}

#ifdef VL_DEBUG
VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___dump_triggers__ico(const ::VlUnpacked<::QData/*63:0*/, 2> &triggers, const ::std::string &tag);
#endif  // VL_DEBUG
bool VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_anySet__ico(const ::VlUnpacked<::QData/*63:0*/, 2> &in);
void VResourceBoard___05Fb67b53f72221a4f3___024root___ico_comb__TOP__2(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf);
void VResourceBoard___05Fb67b53f72221a4f3___024root___ico_comb__TOP__4(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf);

bool VResourceBoard___05Fb67b53f72221a4f3___024root___eval_ico(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf, ::CData/*0:0*/ firstIteration) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_ico\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Locals
    ::CData/*0:0*/ __VicoExecute;
    // Body
    vlSelfRef.__VicoTriggered[1U] = ((0xfffffffffffffffeULL 
                                      & vlSelfRef.__VicoTriggered[1U]) 
                                     | (::IData)((::IData)(firstIteration)));
    {
        // Body
        // Inlined CFunc: _eval_triggers_vec__ico
        vlSelfRef.__VicoTriggered[0U] = (::QData)((::IData)(
                                                            (((::IData)(
                                                                        ((((::IData)(vlSelfRef.__VprimaryPorts.reset) 
                                                                           != (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__reset__0)) 
                                                                          << 1U) 
                                                                         | ((::IData)(vlSelfRef.__VprimaryPorts.req_valid) 
                                                                            != (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__req_valid__0)))) 
                                                              << 8U) 
                                                             | (((((((::IData)(vlSelfRef.__VprimaryPorts.req_mask) 
                                                                     != (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__req_mask__0)) 
                                                                    << 3U) 
                                                                   | (((::IData)(vlSelfRef.__VprimaryPorts.req_id) 
                                                                       != (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__req_id__0)) 
                                                                      << 2U)) 
                                                                  | ((((::IData)(vlSelfRef.__VprimaryPorts.query_mask) 
                                                                       != (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__query_mask__0)) 
                                                                      << 1U) 
                                                                     | ((::IData)(vlSelfRef.__VprimaryPorts.done_valid) 
                                                                        != (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__done_valid__0)))) 
                                                                 << 4U) 
                                                                | (((((::IData)(vlSelfRef.__VprimaryPorts.done_slot) 
                                                                      != (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__done_slot__0)) 
                                                                     << 3U) 
                                                                    | (((::IData)(vlSelfRef.__VprimaryPorts.done_id) 
                                                                        != (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__done_id__0)) 
                                                                       << 2U)) 
                                                                   | ((((::IData)(vlSelfRef.__VprimaryPorts.done_epoch) 
                                                                        != (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__done_epoch__0)) 
                                                                       << 1U) 
                                                                      | ((::IData)(vlSelfRef.__VprimaryPorts.clk) 
                                                                         != (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__clk__0))))))));
        vlSelfRef.__Vtrigprevexpr___TOP__clk__0 = vlSelfRef.__VprimaryPorts.clk;
        vlSelfRef.__Vtrigprevexpr___TOP__done_epoch__0 
            = vlSelfRef.__VprimaryPorts.done_epoch;
        vlSelfRef.__Vtrigprevexpr___TOP__done_id__0 
            = vlSelfRef.__VprimaryPorts.done_id;
        vlSelfRef.__Vtrigprevexpr___TOP__done_slot__0 
            = vlSelfRef.__VprimaryPorts.done_slot;
        vlSelfRef.__Vtrigprevexpr___TOP__done_valid__0 
            = vlSelfRef.__VprimaryPorts.done_valid;
        vlSelfRef.__Vtrigprevexpr___TOP__query_mask__0 
            = vlSelfRef.__VprimaryPorts.query_mask;
        vlSelfRef.__Vtrigprevexpr___TOP__req_id__0 
            = vlSelfRef.__VprimaryPorts.req_id;
        vlSelfRef.__Vtrigprevexpr___TOP__req_mask__0 
            = vlSelfRef.__VprimaryPorts.req_mask;
        vlSelfRef.__Vtrigprevexpr___TOP__req_valid__0 
            = vlSelfRef.__VprimaryPorts.req_valid;
        vlSelfRef.__Vtrigprevexpr___TOP__reset__0 = vlSelfRef.__VprimaryPorts.reset;
    }
#ifdef VL_DEBUG
    if (VL_UNLIKELY(vlSymsp->_vm_contextp__->debug())) {
        VResourceBoard___05Fb67b53f72221a4f3___024root___dump_triggers__ico(vlSelfRef.__VicoTriggered, "ico"s);
    }
#endif
    __VicoExecute = VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_anySet__ico(vlSelfRef.__VicoTriggered);
    if (__VicoExecute) {
        {
            // Body
            // Inlined CFunc: _eval_body__ico
            if ((((0x0000000000000020ULL & vlSelfRef.__VicoTriggered[0U])) != 0ULL)) {
                {
                    // Body
                    // Inlined CFunc: _ico_comb__TOP__0
                    vlSelfRef.__VprimaryPorts.query_available 
                        = (0U == ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__busy_r) 
                                  & (::IData)(vlSelfRef.__VprimaryPorts.query_mask)));
                }
            }
            if ((((0x0000000000000180ULL & vlSelfRef.__VicoTriggered[0U])) != 0ULL)) {
                {
                    // Body
                    // Inlined CFunc: _ico_comb__TOP__1
                    vlSelfRef.__VprimaryPorts.req_invalid 
                        = ((::IData)(vlSelfRef.__VprimaryPorts.req_valid) 
                           & (0U == (::IData)(vlSelfRef.__VprimaryPorts.req_mask)));
                }
            }
            if ((((0x000000000000001eULL & vlSelfRef.__VicoTriggered[0U])) != 0ULL)) {
                VResourceBoard___05Fb67b53f72221a4f3___024root___ico_comb__TOP__2(vlSelf);
            }
            if ((((0x000000000000019eULL & vlSelfRef.__VicoTriggered[0U])) != 0ULL)) {
                {
                    // Body
                    // Inlined CFunc: _ico_comb__TOP__3
                    vlSelfRef.__VprimaryPorts.req_accept 
                        = ((::IData)(vlSelfRef.__VprimaryPorts.req_valid) 
                           & ((~ (::IData)(vlSelfRef.__VprimaryPorts.req_invalid)) 
                              & (::IData)(vlSelfRef.__VprimaryPorts.req_ready)));
                    vlSelfRef.__VprimaryPorts.req_failed 
                        = ((~ (::IData)(vlSelfRef.__VprimaryPorts.req_accept)) 
                           & (::IData)(vlSelfRef.__VprimaryPorts.req_valid));
                }
            }
            if ((((0x00000000000001deULL & vlSelfRef.__VicoTriggered[0U])) != 0ULL)) {
                VResourceBoard___05Fb67b53f72221a4f3___024root___ico_comb__TOP__4(vlSelf);
            }
        }
    }
    return (__VicoExecute);
}

#ifdef VL_DEBUG
VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___dump_triggers__act(const ::VlUnpacked<::QData/*63:0*/, 1> &triggers, const ::std::string &tag);
#endif  // VL_DEBUG
void VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_orInto__act_vec_vec(::VlUnpacked<::QData/*63:0*/, 1> &out, const ::VlUnpacked<::QData/*63:0*/, 1> &in);

bool VResourceBoard___05Fb67b53f72221a4f3___024root___eval_act(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_act\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    {
        // Body
        // Inlined CFunc: _eval_triggers_vec__act
        vlSelfRef.__VactTriggered[0U] = (::QData)((::IData)(
                                                            ((::IData)(vlSelfRef.__VprimaryPorts.clk) 
                                                             & (~ (::IData)(vlSelfRef.__Vtrigprevexpr___TOP__clk__1)))));
        vlSelfRef.__Vtrigprevexpr___TOP__clk__1 = vlSelfRef.__VprimaryPorts.clk;
    }
#ifdef VL_DEBUG
    if (VL_UNLIKELY(vlSymsp->_vm_contextp__->debug())) {
        VResourceBoard___05Fb67b53f72221a4f3___024root___dump_triggers__act(vlSelfRef.__VactTriggered, "act"s);
    }
#endif
    VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_orInto__act_vec_vec(vlSelfRef.__VnbaTriggered, vlSelfRef.__VactTriggered);
    return (0U);
}

bool VResourceBoard___05Fb67b53f72221a4f3___024root___eval_inact(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_inact\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    return (0U);
}

bool VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_anySet__act(const ::VlUnpacked<::QData/*63:0*/, 1> &in);
void VResourceBoard___05Fb67b53f72221a4f3___024root___nba_sequent__TOP__0(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf);
void VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_clear__act(::VlUnpacked<::QData/*63:0*/, 1> &out);

bool VResourceBoard___05Fb67b53f72221a4f3___024root___eval_nba(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_nba\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Locals
    ::CData/*0:0*/ __VnbaExecute;
    // Body
    __VnbaExecute = VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_anySet__act(vlSelfRef.__VnbaTriggered);
    if (__VnbaExecute) {
        {
            // Body
            // Inlined CFunc: _eval_body__nba
            if ((((1ULL & vlSelfRef.__VnbaTriggered[0U])) != 0ULL)) {
                VResourceBoard___05Fb67b53f72221a4f3___024root___nba_sequent__TOP__0(vlSelf);
            }
        }
        VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_clear__act(vlSelfRef.__VnbaTriggered);
    }
    return (__VnbaExecute);
}

bool VResourceBoard___05Fb67b53f72221a4f3___024root___eval_obs(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_obs\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    return (0U);
}

bool VResourceBoard___05Fb67b53f72221a4f3___024root___eval_react(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_react\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    return (0U);
}

void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_postponed(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_postponed\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
}

bool VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_anySet__ico(const ::VlUnpacked<::QData/*63:0*/, 2> &in) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_anySet__ico\n"); );
    // Locals
    ::IData/*31:0*/ n;
    // Body
    n = 0U;
    do {
        if (in[n]) {
            return (1U);
        }
        n = ((::IData)(1U) + n);
    } while ((2U > n));
    return (0U);
}

void VResourceBoard___05Fb67b53f72221a4f3___024root___ico_comb__TOP__2(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___ico_comb__TOP__2\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Locals
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__done_any_hit;
    ::CData/*0:0*/ __Vdfg_Regularize_676;
    ::CData/*0:0*/ __Vdfg_Regularize_700;
    ::CData/*0:0*/ __Vdfg_Regularize_701;
    ::CData/*0:0*/ __Vdfg_Regularize_702;
    // Body
    ResourceBoard___05Fb67b53f72221a4f3__DOT__done_any_hit = 0;
    __Vdfg_Regularize_676 = 0;
    __Vdfg_Regularize_700 = 0;
    __Vdfg_Regularize_701 = 0;
    __Vdfg_Regularize_702 = 0;
    ResourceBoard___05Fb67b53f72221a4f3__DOT__done_any_hit = 0U;
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__released_mask = 0U;
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__0__KET__ = 0U;
    if ((((::IData)(vlSelfRef.__VprimaryPorts.done_valid) 
          & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__0__KET__)) 
         & (0U == (::IData)(vlSelfRef.__VprimaryPorts.done_slot)))) {
        if ((0U != (::IData)(vlSelfRef.__VprimaryPorts.done_epoch))) {
            if (((::IData)(vlSelfRef.__VprimaryPorts.done_epoch) 
                 == (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__0__KET__))) {
                vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__0__KET__ = 1U;
            }
        } else if (((0U != (::IData)(vlSelfRef.__VprimaryPorts.done_id)) 
                    & ((::IData)(vlSelfRef.__VprimaryPorts.done_id) 
                       == (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__0__KET__)))) {
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__0__KET__ = 1U;
        }
    }
    if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__0__KET__) {
        if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__0__KET__) {
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__released_mask 
                = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__released_mask) 
                   | (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__0__KET__));
        }
        ResourceBoard___05Fb67b53f72221a4f3__DOT__done_any_hit = 1U;
    }
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__1__KET__ = 0U;
    if ((((::IData)(vlSelfRef.__VprimaryPorts.done_valid) 
          & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__1__KET__)) 
         & (1U == (::IData)(vlSelfRef.__VprimaryPorts.done_slot)))) {
        if ((0U != (::IData)(vlSelfRef.__VprimaryPorts.done_epoch))) {
            if (((::IData)(vlSelfRef.__VprimaryPorts.done_epoch) 
                 == (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__1__KET__))) {
                vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__1__KET__ = 1U;
            }
        } else if (((0U != (::IData)(vlSelfRef.__VprimaryPorts.done_id)) 
                    & ((::IData)(vlSelfRef.__VprimaryPorts.done_id) 
                       == (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__1__KET__)))) {
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__1__KET__ = 1U;
        }
    }
    if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__1__KET__) {
        if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__1__KET__) {
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__released_mask 
                = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__released_mask) 
                   | (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__1__KET__));
        }
        ResourceBoard___05Fb67b53f72221a4f3__DOT__done_any_hit = 1U;
    }
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__2__KET__ = 0U;
    if ((((::IData)(vlSelfRef.__VprimaryPorts.done_valid) 
          & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__2__KET__)) 
         & (2U == (::IData)(vlSelfRef.__VprimaryPorts.done_slot)))) {
        if ((0U != (::IData)(vlSelfRef.__VprimaryPorts.done_epoch))) {
            if (((::IData)(vlSelfRef.__VprimaryPorts.done_epoch) 
                 == (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__2__KET__))) {
                vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__2__KET__ = 1U;
            }
        } else if (((0U != (::IData)(vlSelfRef.__VprimaryPorts.done_id)) 
                    & ((::IData)(vlSelfRef.__VprimaryPorts.done_id) 
                       == (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__2__KET__)))) {
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__2__KET__ = 1U;
        }
    }
    if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__2__KET__) {
        if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__2__KET__) {
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__released_mask 
                = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__released_mask) 
                   | (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__2__KET__));
        }
        ResourceBoard___05Fb67b53f72221a4f3__DOT__done_any_hit = 1U;
    }
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__effective_busy 
        = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__busy_r) 
           & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__released_mask)));
    vlSelfRef.__VprimaryPorts.done_ok = ((::IData)(ResourceBoard___05Fb67b53f72221a4f3__DOT__done_any_hit) 
                                         & (::IData)(vlSelfRef.__VprimaryPorts.done_valid));
    vlSelfRef.__VprimaryPorts.done_drop = ((~ (::IData)(ResourceBoard___05Fb67b53f72221a4f3__DOT__done_any_hit)) 
                                           & (::IData)(vlSelfRef.__VprimaryPorts.done_valid));
    __Vdfg_Regularize_676 = (1U & ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__0__KET__)) 
                                   | (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__0__KET__)));
    __Vdfg_Regularize_701 = (1U & ((~ (::IData)(__Vdfg_Regularize_676)) 
                                   & ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__1__KET__)) 
                                      | (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__1__KET__))));
    __Vdfg_Regularize_702 = ((::IData)(__Vdfg_Regularize_701) 
                             | (::IData)(__Vdfg_Regularize_676));
    __Vdfg_Regularize_700 = (1U & ((~ (::IData)(__Vdfg_Regularize_702)) 
                                   & ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__2__KET__)) 
                                      | (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__2__KET__))));
    vlSelfRef.__VprimaryPorts.req_slot = ((::IData)(__Vdfg_Regularize_700)
                                           ? 2U : (1U 
                                                   & (- (::IData)((::IData)(__Vdfg_Regularize_701)))));
    vlSelfRef.__VprimaryPorts.req_ready = ((::IData)(__Vdfg_Regularize_700) 
                                           | (::IData)(__Vdfg_Regularize_702));
}

void VResourceBoard___05Fb67b53f72221a4f3___024root___ico_comb__TOP__4(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___ico_comb__TOP__4\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Locals
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__0__KET__;
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__1__KET__;
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__2__KET__;
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__immediate_grant;
    ::CData/*0:0*/ __Vdfg_Regularize_667;
    ::CData/*0:0*/ __Vdfg_Regularize_672;
    ::CData/*0:0*/ __Vdfg_Regularize_674;
    ::CData/*0:0*/ __Vdfg_Regularize_681;
    ::CData/*0:0*/ __Vdfg_Regularize_683;
    ::CData/*0:0*/ __Vdfg_Regularize_684;
    ::CData/*0:0*/ __Vdfg_Regularize_685;
    ::CData/*3:0*/ __Vdfg_Regularize_687;
    ::CData/*3:0*/ __Vdfg_Regularize_688;
    ::CData/*3:0*/ __Vdfg_Regularize_689;
    ::CData/*0:0*/ __Vdfg_Regularize_690;
    ::CData/*0:0*/ __Vdfg_Regularize_691;
    ::CData/*0:0*/ __Vdfg_Regularize_692;
    ::CData/*3:0*/ __Vdfg_Regularize_694;
    ::CData/*0:0*/ __Vdfg_Regularize_695;
    ::CData/*3:0*/ __Vdfg_Regularize_696;
    ::CData/*0:0*/ __Vdfg_Regularize_697;
    ::CData/*3:0*/ __Vdfg_Regularize_698;
    ::CData/*0:0*/ __Vdfg_Regularize_699;
    // Body
    ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__0__KET__ = 0;
    ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__1__KET__ = 0;
    ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__2__KET__ = 0;
    ResourceBoard___05Fb67b53f72221a4f3__DOT__immediate_grant = 0;
    __Vdfg_Regularize_667 = 0;
    __Vdfg_Regularize_672 = 0;
    __Vdfg_Regularize_674 = 0;
    __Vdfg_Regularize_681 = 0;
    __Vdfg_Regularize_683 = 0;
    __Vdfg_Regularize_684 = 0;
    __Vdfg_Regularize_685 = 0;
    __Vdfg_Regularize_687 = 0;
    __Vdfg_Regularize_688 = 0;
    __Vdfg_Regularize_689 = 0;
    __Vdfg_Regularize_690 = 0;
    __Vdfg_Regularize_691 = 0;
    __Vdfg_Regularize_692 = 0;
    __Vdfg_Regularize_694 = 0;
    __Vdfg_Regularize_695 = 0;
    __Vdfg_Regularize_696 = 0;
    __Vdfg_Regularize_697 = 0;
    __Vdfg_Regularize_698 = 0;
    __Vdfg_Regularize_699 = 0;
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__2__KET__ 
        = ((::IData)(vlSelfRef.__VprimaryPorts.req_accept) 
           & (2U == (::IData)(vlSelfRef.__VprimaryPorts.req_slot)));
    ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__2__KET__ = 0U;
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__2__KET__ = 0U;
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__2__KET__ = 0U;
    if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__2__KET__) {
        ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__2__KET__ = 1U;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__2__KET__ 
            = vlSelfRef.__VprimaryPorts.req_mask;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__2__KET__ 
            = vlSelfRef.__VprimaryPorts.req_id;
    } else if ((((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__2__KET__) 
                 & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__2__KET__))) 
                & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__2__KET__)))) {
        ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__2__KET__ = 1U;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__2__KET__ 
            = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__2__KET__;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__2__KET__ 
            = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__2__KET__;
    }
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__1__KET__ 
        = ((::IData)(vlSelfRef.__VprimaryPorts.req_accept) 
           & (1U == (::IData)(vlSelfRef.__VprimaryPorts.req_slot)));
    ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__1__KET__ = 0U;
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__1__KET__ = 0U;
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__1__KET__ = 0U;
    if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__1__KET__) {
        ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__1__KET__ = 1U;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__1__KET__ 
            = vlSelfRef.__VprimaryPorts.req_mask;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__1__KET__ 
            = vlSelfRef.__VprimaryPorts.req_id;
    } else if ((((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__1__KET__) 
                 & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__1__KET__))) 
                & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__1__KET__)))) {
        ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__1__KET__ = 1U;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__1__KET__ 
            = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__1__KET__;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__1__KET__ 
            = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__1__KET__;
    }
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__0__KET__ 
        = ((::IData)(vlSelfRef.__VprimaryPorts.req_accept) 
           & (0U == (::IData)(vlSelfRef.__VprimaryPorts.req_slot)));
    ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__0__KET__ = 0U;
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__ = 0U;
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__0__KET__ = 0U;
    if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__0__KET__) {
        ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__0__KET__ = 1U;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__ 
            = vlSelfRef.__VprimaryPorts.req_mask;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__0__KET__ 
            = vlSelfRef.__VprimaryPorts.req_id;
    } else if ((((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__0__KET__) 
                 & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__0__KET__))) 
                & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__0__KET__)))) {
        ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__0__KET__ = 1U;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__ 
            = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__0__KET__;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__0__KET__ 
            = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__0__KET__;
    }
    vlSelfRef.__VprimaryPorts.grant_id[2U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__2__KET__;
    __Vdfg_Regularize_695 = ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__2__KET__)) 
                             & (::IData)(ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__2__KET__));
    vlSelfRef.__Vdfg_Regularize_673 = (0U != ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__effective_busy)) 
                                              & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__2__KET__)));
    vlSelfRef.__VprimaryPorts.grant_id[1U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__1__KET__;
    __Vdfg_Regularize_697 = ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__1__KET__)) 
                             & (::IData)(ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__1__KET__));
    __Vdfg_Regularize_672 = (0U != ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__effective_busy)) 
                                    & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__1__KET__)));
    vlSelfRef.__VprimaryPorts.grant_id[0U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__0__KET__;
    __Vdfg_Regularize_674 = ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__0__KET__)) 
                             & (::IData)(ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__0__KET__));
    __Vdfg_Regularize_667 = (0U != ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__effective_busy)) 
                                    & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__)));
    __Vdfg_Regularize_699 = ((::IData)(__Vdfg_Regularize_667) 
                             & (0U != (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__)));
    __Vdfg_Regularize_681 = (0U != ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__1__KET__) 
                                    & ((- (::IData)(
                                                    (1U 
                                                     & (~ (::IData)(__Vdfg_Regularize_674))))) 
                                       | ((- (::IData)(
                                                       (1U 
                                                        & (~ (::IData)(__Vdfg_Regularize_667))))) 
                                          | ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__)) 
                                             | (- (::IData)(
                                                            (0U 
                                                             == (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__)))))))));
    __Vdfg_Regularize_698 = (((- (::IData)((::IData)(__Vdfg_Regularize_672))) 
                              & ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__1__KET__) 
                                 & ((- (::IData)((::IData)(__Vdfg_Regularize_681))) 
                                    & (- (::IData)((::IData)(__Vdfg_Regularize_697)))))) 
                             | ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__) 
                                & (- (::IData)(((::IData)(__Vdfg_Regularize_674) 
                                                & (::IData)(__Vdfg_Regularize_699))))));
    __Vdfg_Regularize_683 = (0U != ((~ (::IData)(__Vdfg_Regularize_698)) 
                                    & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__2__KET__)));
    __Vdfg_Regularize_696 = (((- (::IData)((::IData)(vlSelfRef.__Vdfg_Regularize_673))) 
                              & ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__2__KET__) 
                                 & ((- (::IData)((::IData)(__Vdfg_Regularize_683))) 
                                    & (- (::IData)((::IData)(__Vdfg_Regularize_695)))))) 
                             | (::IData)(__Vdfg_Regularize_698));
    __Vdfg_Regularize_684 = (0U != ((~ (::IData)(__Vdfg_Regularize_696)) 
                                    & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__)));
    __Vdfg_Regularize_692 = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__0__KET__) 
                             & ((::IData)(__Vdfg_Regularize_667) 
                                & (::IData)(__Vdfg_Regularize_684)));
    __Vdfg_Regularize_694 = (((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__) 
                              & ((- (::IData)((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__0__KET__))) 
                                 & ((- (::IData)((::IData)(__Vdfg_Regularize_684))) 
                                    & (- (::IData)((::IData)(__Vdfg_Regularize_667)))))) 
                             | (::IData)(__Vdfg_Regularize_696));
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__0__KET__ 
        = ((::IData)(__Vdfg_Regularize_692) | ((::IData)(__Vdfg_Regularize_699) 
                                               & (::IData)(__Vdfg_Regularize_674)));
    __Vdfg_Regularize_685 = (0U != ((~ (::IData)(__Vdfg_Regularize_694)) 
                                    & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__1__KET__)));
    vlSelfRef.__VprimaryPorts.grant_valid[0U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__0__KET__;
    vlSelfRef.__VprimaryPorts.grant_epoch[0U] = (0x000003ffU 
                                                 & (((::IData)(1U) 
                                                     + (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__0__KET__)) 
                                                    & (- (::IData)((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__0__KET__)))));
    __Vdfg_Regularize_689 = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__) 
                             & (- (::IData)((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__0__KET__))));
    __Vdfg_Regularize_691 = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__1__KET__) 
                             & ((::IData)(__Vdfg_Regularize_672) 
                                & (::IData)(__Vdfg_Regularize_685)));
    vlSelfRef.__Vdfg_Regularize_693 = (((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__1__KET__) 
                                        & ((- (::IData)((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__1__KET__))) 
                                           & ((- (::IData)((::IData)(__Vdfg_Regularize_685))) 
                                              & (- (::IData)((::IData)(__Vdfg_Regularize_672)))))) 
                                       | (::IData)(__Vdfg_Regularize_694));
    vlSelfRef.__VprimaryPorts.grant_mask[0U] = __Vdfg_Regularize_689;
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__1__KET__ 
        = ((::IData)(__Vdfg_Regularize_691) | ((::IData)(__Vdfg_Regularize_672) 
                                               & ((::IData)(__Vdfg_Regularize_681) 
                                                  & (::IData)(__Vdfg_Regularize_697))));
    vlSelfRef.__Vdfg_Regularize_686 = (0U != ((~ (::IData)(vlSelfRef.__Vdfg_Regularize_693)) 
                                              & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__2__KET__)));
    vlSelfRef.__VprimaryPorts.grant_valid[1U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__1__KET__;
    vlSelfRef.__VprimaryPorts.grant_epoch[1U] = (0x000003ffU 
                                                 & (((::IData)(1U) 
                                                     + (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__1__KET__)) 
                                                    & (- (::IData)((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__1__KET__)))));
    __Vdfg_Regularize_688 = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__1__KET__) 
                             & (- (::IData)((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__1__KET__))));
    __Vdfg_Regularize_690 = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__2__KET__) 
                             & ((::IData)(vlSelfRef.__Vdfg_Regularize_673) 
                                & (::IData)(vlSelfRef.__Vdfg_Regularize_686)));
    vlSelfRef.__VprimaryPorts.grant_mask[1U] = __Vdfg_Regularize_688;
    ResourceBoard___05Fb67b53f72221a4f3__DOT__immediate_grant 
        = ((::IData)(__Vdfg_Regularize_691) | ((::IData)(__Vdfg_Regularize_690) 
                                               | (::IData)(__Vdfg_Regularize_692)));
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__2__KET__ 
        = ((::IData)(__Vdfg_Regularize_690) | ((::IData)(vlSelfRef.__Vdfg_Regularize_673) 
                                               & ((::IData)(__Vdfg_Regularize_683) 
                                                  & (::IData)(__Vdfg_Regularize_695))));
    vlSelfRef.__VprimaryPorts.req_waiting = ((~ (::IData)(ResourceBoard___05Fb67b53f72221a4f3__DOT__immediate_grant)) 
                                             & (::IData)(vlSelfRef.__VprimaryPorts.req_accept));
    vlSelfRef.__VprimaryPorts.req_granted = ((::IData)(ResourceBoard___05Fb67b53f72221a4f3__DOT__immediate_grant) 
                                             & (::IData)(vlSelfRef.__VprimaryPorts.req_accept));
    vlSelfRef.__VprimaryPorts.grant_any = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__2__KET__) 
                                           | ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__0__KET__) 
                                              | (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__1__KET__)));
    vlSelfRef.__VprimaryPorts.grant_valid[2U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__2__KET__;
    vlSelfRef.__VprimaryPorts.grant_epoch[2U] = (0x000003ffU 
                                                 & (((::IData)(1U) 
                                                     + (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__2__KET__)) 
                                                    & (- (::IData)((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__2__KET__)))));
    __Vdfg_Regularize_687 = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__2__KET__) 
                             & (- (::IData)((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__2__KET__))));
    vlSelfRef.__VprimaryPorts.req_grant_mask = ((::IData)(vlSelfRef.__VprimaryPorts.req_mask) 
                                                & (- (::IData)((::IData)(vlSelfRef.__VprimaryPorts.req_granted))));
    vlSelfRef.__VprimaryPorts.req_status = (((::IData)(vlSelfRef.__VprimaryPorts.req_valid) 
                                             & (::IData)(vlSelfRef.__VprimaryPorts.req_granted))
                                             ? 1U : 
                                            (((::IData)(vlSelfRef.__VprimaryPorts.req_valid) 
                                              & (::IData)(vlSelfRef.__VprimaryPorts.req_waiting))
                                              ? 2U : 
                                             (3U & 
                                              (- (::IData)((::IData)(vlSelfRef.__VprimaryPorts.req_failed))))));
    vlSelfRef.__VprimaryPorts.grant_all_mask = ((::IData)(__Vdfg_Regularize_687) 
                                                | ((::IData)(__Vdfg_Regularize_688) 
                                                   | (::IData)(__Vdfg_Regularize_689)));
    vlSelfRef.__VprimaryPorts.grant_mask[2U] = __Vdfg_Regularize_687;
}

bool VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_anySet__act(const ::VlUnpacked<::QData/*63:0*/, 1> &in) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_anySet__act\n"); );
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

void VResourceBoard___05Fb67b53f72221a4f3___024root___nba_sequent__TOP__0(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___nba_sequent__TOP__0\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Locals
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__0__KET__;
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__1__KET__;
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__2__KET__;
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__done_any_hit;
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__immediate_grant;
    ::CData/*0:0*/ __Vdfg_Regularize_667;
    ::CData/*0:0*/ __Vdfg_Regularize_672;
    ::CData/*0:0*/ __Vdfg_Regularize_674;
    ::CData/*0:0*/ __Vdfg_Regularize_676;
    ::CData/*0:0*/ __Vdfg_Regularize_681;
    ::CData/*0:0*/ __Vdfg_Regularize_683;
    ::CData/*0:0*/ __Vdfg_Regularize_684;
    ::CData/*0:0*/ __Vdfg_Regularize_685;
    ::CData/*3:0*/ __Vdfg_Regularize_687;
    ::CData/*3:0*/ __Vdfg_Regularize_688;
    ::CData/*3:0*/ __Vdfg_Regularize_689;
    ::CData/*0:0*/ __Vdfg_Regularize_690;
    ::CData/*0:0*/ __Vdfg_Regularize_691;
    ::CData/*0:0*/ __Vdfg_Regularize_692;
    ::CData/*3:0*/ __Vdfg_Regularize_694;
    ::CData/*0:0*/ __Vdfg_Regularize_695;
    ::CData/*3:0*/ __Vdfg_Regularize_696;
    ::CData/*0:0*/ __Vdfg_Regularize_697;
    ::CData/*3:0*/ __Vdfg_Regularize_698;
    ::CData/*0:0*/ __Vdfg_Regularize_699;
    ::CData/*0:0*/ __Vdfg_Regularize_700;
    ::CData/*0:0*/ __Vdfg_Regularize_701;
    ::CData/*0:0*/ __Vdfg_Regularize_702;
    // Body
    ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__0__KET__ = 0;
    ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__1__KET__ = 0;
    ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__2__KET__ = 0;
    ResourceBoard___05Fb67b53f72221a4f3__DOT__done_any_hit = 0;
    ResourceBoard___05Fb67b53f72221a4f3__DOT__immediate_grant = 0;
    __Vdfg_Regularize_667 = 0;
    __Vdfg_Regularize_672 = 0;
    __Vdfg_Regularize_674 = 0;
    __Vdfg_Regularize_676 = 0;
    __Vdfg_Regularize_681 = 0;
    __Vdfg_Regularize_683 = 0;
    __Vdfg_Regularize_684 = 0;
    __Vdfg_Regularize_685 = 0;
    __Vdfg_Regularize_687 = 0;
    __Vdfg_Regularize_688 = 0;
    __Vdfg_Regularize_689 = 0;
    __Vdfg_Regularize_690 = 0;
    __Vdfg_Regularize_691 = 0;
    __Vdfg_Regularize_692 = 0;
    __Vdfg_Regularize_694 = 0;
    __Vdfg_Regularize_695 = 0;
    __Vdfg_Regularize_696 = 0;
    __Vdfg_Regularize_697 = 0;
    __Vdfg_Regularize_698 = 0;
    __Vdfg_Regularize_699 = 0;
    __Vdfg_Regularize_700 = 0;
    __Vdfg_Regularize_701 = 0;
    __Vdfg_Regularize_702 = 0;
    if (vlSelfRef.__VprimaryPorts.reset) {
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__0__KET__ = 0U;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__1__KET__ = 0U;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__2__KET__ = 0U;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__busy_r = 0U;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__2__KET__ = 0U;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__2__KET__ = 0U;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__1__KET__ = 0U;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__1__KET__ = 0U;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__0__KET__ = 0U;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__0__KET__ = 0U;
    } else {
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__0__KET__ 
            = (0x000003ffU & ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__0__KET__) 
                              + (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__0__KET__)));
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__1__KET__ 
            = (0x000003ffU & ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__1__KET__) 
                              + (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__1__KET__)));
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__2__KET__ 
            = (0x000003ffU & ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__2__KET__) 
                              + (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__2__KET__)));
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__busy_r 
            = (((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__released_mask)) 
                & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__busy_r)) 
               | (((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__2__KET__) 
                   & ((- (::IData)((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__2__KET__))) 
                      & ((- (::IData)((::IData)(vlSelfRef.__Vdfg_Regularize_686))) 
                         & (- (::IData)((::IData)(vlSelfRef.__Vdfg_Regularize_673)))))) 
                  | (::IData)(vlSelfRef.__Vdfg_Regularize_693)));
        if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__2__KET__) {
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__2__KET__ 
                = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__2__KET__;
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__2__KET__ 
                = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__2__KET__;
        } else if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__2__KET__) {
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__2__KET__ 
                = vlSelfRef.__VprimaryPorts.req_id;
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__2__KET__ 
                = vlSelfRef.__VprimaryPorts.req_mask;
        } else {
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__2__KET__ 
                = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__2__KET__) 
                   & (- (::IData)((1U & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__2__KET__))))));
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__2__KET__ 
                = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__2__KET__) 
                   & (- (::IData)((1U & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__2__KET__))))));
        }
        if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__1__KET__) {
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__1__KET__ 
                = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__1__KET__;
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__1__KET__ 
                = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__1__KET__;
        } else if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__1__KET__) {
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__1__KET__ 
                = vlSelfRef.__VprimaryPorts.req_mask;
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__1__KET__ 
                = vlSelfRef.__VprimaryPorts.req_id;
        } else {
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__1__KET__ 
                = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__1__KET__) 
                   & (- (::IData)((1U & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__1__KET__))))));
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__1__KET__ 
                = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__1__KET__) 
                   & (- (::IData)((1U & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__1__KET__))))));
        }
        if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__0__KET__) {
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__0__KET__ 
                = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__;
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__0__KET__ 
                = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__0__KET__;
        } else if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__0__KET__) {
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__0__KET__ 
                = vlSelfRef.__VprimaryPorts.req_mask;
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__0__KET__ 
                = vlSelfRef.__VprimaryPorts.req_id;
        } else {
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__0__KET__ 
                = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__0__KET__) 
                   & (- (::IData)((1U & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__0__KET__))))));
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__0__KET__ 
                = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__0__KET__) 
                   & (- (::IData)((1U & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__0__KET__))))));
        }
    }
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__2__KET__ 
        = ((1U & (~ (::IData)(vlSelfRef.__VprimaryPorts.reset))) 
           && (((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__2__KET__)) 
                & ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__2__KET__)) 
                   & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__2__KET__))) 
               | (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__2__KET__)));
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__1__KET__ 
        = ((1U & (~ (::IData)(vlSelfRef.__VprimaryPorts.reset))) 
           && (((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__1__KET__)) 
                & ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__1__KET__)) 
                   & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__1__KET__))) 
               | (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__1__KET__)));
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__0__KET__ 
        = ((1U & (~ (::IData)(vlSelfRef.__VprimaryPorts.reset))) 
           && (((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__0__KET__)) 
                & ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__0__KET__)) 
                   & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__0__KET__))) 
               | (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__0__KET__)));
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__2__KET__ 
        = ((1U & (~ (::IData)(vlSelfRef.__VprimaryPorts.reset))) 
           && ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__2__KET__) 
               | ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__2__KET__) 
                  | ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__2__KET__)) 
                     & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__2__KET__)))));
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__1__KET__ 
        = ((1U & (~ (::IData)(vlSelfRef.__VprimaryPorts.reset))) 
           && ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__1__KET__) 
               | ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__1__KET__) 
                  | ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__1__KET__)) 
                     & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__1__KET__)))));
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__0__KET__ 
        = ((1U & (~ (::IData)(vlSelfRef.__VprimaryPorts.reset))) 
           && ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__0__KET__) 
               | ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__0__KET__) 
                  | ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__0__KET__)) 
                     & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__0__KET__)))));
    vlSelfRef.__VprimaryPorts.slot_epoch[0U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__0__KET__;
    vlSelfRef.__VprimaryPorts.slot_epoch[1U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__1__KET__;
    vlSelfRef.__VprimaryPorts.slot_epoch[2U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__2__KET__;
    vlSelfRef.__VprimaryPorts.busy = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__busy_r;
    vlSelfRef.__VprimaryPorts.query_available = (0U 
                                                 == 
                                                 ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__busy_r) 
                                                  & (::IData)(vlSelfRef.__VprimaryPorts.query_mask)));
    vlSelfRef.__VprimaryPorts.free = (0x0000000fU & 
                                      (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__busy_r)));
    vlSelfRef.__VprimaryPorts.slot_granted[2U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__2__KET__;
    vlSelfRef.__VprimaryPorts.slot_id[2U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__2__KET__;
    vlSelfRef.__VprimaryPorts.slot_mask[2U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__2__KET__;
    vlSelfRef.__VprimaryPorts.slot_granted[1U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__1__KET__;
    vlSelfRef.__VprimaryPorts.slot_mask[1U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__1__KET__;
    vlSelfRef.__VprimaryPorts.slot_id[1U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__1__KET__;
    vlSelfRef.__VprimaryPorts.slot_granted[0U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__0__KET__;
    vlSelfRef.__VprimaryPorts.slot_mask[0U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__0__KET__;
    vlSelfRef.__VprimaryPorts.slot_id[0U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__0__KET__;
    vlSelfRef.__VprimaryPorts.slot_empty[2U] = (1U 
                                                & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__2__KET__)));
    vlSelfRef.__VprimaryPorts.slot_valid[2U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__2__KET__;
    vlSelfRef.__VprimaryPorts.slot_waiting[2U] = ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__2__KET__)) 
                                                  & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__2__KET__));
    vlSelfRef.__VprimaryPorts.slot_empty[1U] = (1U 
                                                & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__1__KET__)));
    vlSelfRef.__VprimaryPorts.slot_valid[1U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__1__KET__;
    vlSelfRef.__VprimaryPorts.slot_waiting[1U] = ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__1__KET__)) 
                                                  & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__1__KET__));
    vlSelfRef.__VprimaryPorts.slot_empty[0U] = (1U 
                                                & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__0__KET__)));
    vlSelfRef.__VprimaryPorts.slot_valid[0U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__0__KET__;
    vlSelfRef.__VprimaryPorts.slot_waiting[0U] = ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__0__KET__)) 
                                                  & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__0__KET__));
    ResourceBoard___05Fb67b53f72221a4f3__DOT__done_any_hit = 0U;
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__released_mask = 0U;
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__0__KET__ = 0U;
    if ((((::IData)(vlSelfRef.__VprimaryPorts.done_valid) 
          & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__0__KET__)) 
         & (0U == (::IData)(vlSelfRef.__VprimaryPorts.done_slot)))) {
        if ((0U != (::IData)(vlSelfRef.__VprimaryPorts.done_epoch))) {
            if (((::IData)(vlSelfRef.__VprimaryPorts.done_epoch) 
                 == (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__0__KET__))) {
                vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__0__KET__ = 1U;
            }
        } else if (((0U != (::IData)(vlSelfRef.__VprimaryPorts.done_id)) 
                    & ((::IData)(vlSelfRef.__VprimaryPorts.done_id) 
                       == (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__0__KET__)))) {
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__0__KET__ = 1U;
        }
    }
    if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__0__KET__) {
        if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__0__KET__) {
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__released_mask 
                = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__released_mask) 
                   | (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__0__KET__));
        }
        ResourceBoard___05Fb67b53f72221a4f3__DOT__done_any_hit = 1U;
    }
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__1__KET__ = 0U;
    if ((((::IData)(vlSelfRef.__VprimaryPorts.done_valid) 
          & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__1__KET__)) 
         & (1U == (::IData)(vlSelfRef.__VprimaryPorts.done_slot)))) {
        if ((0U != (::IData)(vlSelfRef.__VprimaryPorts.done_epoch))) {
            if (((::IData)(vlSelfRef.__VprimaryPorts.done_epoch) 
                 == (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__1__KET__))) {
                vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__1__KET__ = 1U;
            }
        } else if (((0U != (::IData)(vlSelfRef.__VprimaryPorts.done_id)) 
                    & ((::IData)(vlSelfRef.__VprimaryPorts.done_id) 
                       == (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__1__KET__)))) {
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__1__KET__ = 1U;
        }
    }
    if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__1__KET__) {
        if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__1__KET__) {
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__released_mask 
                = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__released_mask) 
                   | (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__1__KET__));
        }
        ResourceBoard___05Fb67b53f72221a4f3__DOT__done_any_hit = 1U;
    }
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__2__KET__ = 0U;
    if ((((::IData)(vlSelfRef.__VprimaryPorts.done_valid) 
          & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__2__KET__)) 
         & (2U == (::IData)(vlSelfRef.__VprimaryPorts.done_slot)))) {
        if ((0U != (::IData)(vlSelfRef.__VprimaryPorts.done_epoch))) {
            if (((::IData)(vlSelfRef.__VprimaryPorts.done_epoch) 
                 == (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__2__KET__))) {
                vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__2__KET__ = 1U;
            }
        } else if (((0U != (::IData)(vlSelfRef.__VprimaryPorts.done_id)) 
                    & ((::IData)(vlSelfRef.__VprimaryPorts.done_id) 
                       == (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__2__KET__)))) {
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__2__KET__ = 1U;
        }
    }
    if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__2__KET__) {
        if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__2__KET__) {
            vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__released_mask 
                = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__released_mask) 
                   | (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__2__KET__));
        }
        ResourceBoard___05Fb67b53f72221a4f3__DOT__done_any_hit = 1U;
    }
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__effective_busy 
        = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__busy_r) 
           & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__released_mask)));
    vlSelfRef.__VprimaryPorts.query_free = vlSelfRef.__VprimaryPorts.free;
    vlSelfRef.__VprimaryPorts.done_ok = ((::IData)(ResourceBoard___05Fb67b53f72221a4f3__DOT__done_any_hit) 
                                         & (::IData)(vlSelfRef.__VprimaryPorts.done_valid));
    vlSelfRef.__VprimaryPorts.done_drop = ((~ (::IData)(ResourceBoard___05Fb67b53f72221a4f3__DOT__done_any_hit)) 
                                           & (::IData)(vlSelfRef.__VprimaryPorts.done_valid));
    __Vdfg_Regularize_676 = (1U & ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__0__KET__)) 
                                   | (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__0__KET__)));
    __Vdfg_Regularize_701 = (1U & ((~ (::IData)(__Vdfg_Regularize_676)) 
                                   & ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__1__KET__)) 
                                      | (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__1__KET__))));
    __Vdfg_Regularize_702 = ((::IData)(__Vdfg_Regularize_701) 
                             | (::IData)(__Vdfg_Regularize_676));
    __Vdfg_Regularize_700 = (1U & ((~ (::IData)(__Vdfg_Regularize_702)) 
                                   & ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__2__KET__)) 
                                      | (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__2__KET__))));
    vlSelfRef.__VprimaryPorts.req_slot = ((::IData)(__Vdfg_Regularize_700)
                                           ? 2U : (1U 
                                                   & (- (::IData)((::IData)(__Vdfg_Regularize_701)))));
    vlSelfRef.__VprimaryPorts.req_ready = ((::IData)(__Vdfg_Regularize_700) 
                                           | (::IData)(__Vdfg_Regularize_702));
    vlSelfRef.__VprimaryPorts.req_accept = ((::IData)(vlSelfRef.__VprimaryPorts.req_valid) 
                                            & ((~ (::IData)(vlSelfRef.__VprimaryPorts.req_invalid)) 
                                               & (::IData)(vlSelfRef.__VprimaryPorts.req_ready)));
    vlSelfRef.__VprimaryPorts.req_failed = ((~ (::IData)(vlSelfRef.__VprimaryPorts.req_accept)) 
                                            & (::IData)(vlSelfRef.__VprimaryPorts.req_valid));
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__2__KET__ 
        = ((::IData)(vlSelfRef.__VprimaryPorts.req_accept) 
           & (2U == (::IData)(vlSelfRef.__VprimaryPorts.req_slot)));
    ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__2__KET__ = 0U;
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__2__KET__ = 0U;
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__2__KET__ = 0U;
    if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__2__KET__) {
        ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__2__KET__ = 1U;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__2__KET__ 
            = vlSelfRef.__VprimaryPorts.req_mask;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__2__KET__ 
            = vlSelfRef.__VprimaryPorts.req_id;
    } else if ((((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__2__KET__) 
                 & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__2__KET__))) 
                & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__2__KET__)))) {
        ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__2__KET__ = 1U;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__2__KET__ 
            = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__2__KET__;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__2__KET__ 
            = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__2__KET__;
    }
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__1__KET__ 
        = ((::IData)(vlSelfRef.__VprimaryPorts.req_accept) 
           & (1U == (::IData)(vlSelfRef.__VprimaryPorts.req_slot)));
    ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__1__KET__ = 0U;
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__1__KET__ = 0U;
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__1__KET__ = 0U;
    if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__1__KET__) {
        ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__1__KET__ = 1U;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__1__KET__ 
            = vlSelfRef.__VprimaryPorts.req_mask;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__1__KET__ 
            = vlSelfRef.__VprimaryPorts.req_id;
    } else if ((((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__1__KET__) 
                 & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__1__KET__))) 
                & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__1__KET__)))) {
        ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__1__KET__ = 1U;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__1__KET__ 
            = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__1__KET__;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__1__KET__ 
            = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__1__KET__;
    }
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__0__KET__ 
        = ((::IData)(vlSelfRef.__VprimaryPorts.req_accept) 
           & (0U == (::IData)(vlSelfRef.__VprimaryPorts.req_slot)));
    ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__0__KET__ = 0U;
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__ = 0U;
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__0__KET__ = 0U;
    if (vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__0__KET__) {
        ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__0__KET__ = 1U;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__ 
            = vlSelfRef.__VprimaryPorts.req_mask;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__0__KET__ 
            = vlSelfRef.__VprimaryPorts.req_id;
    } else if ((((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__0__KET__) 
                 & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__0__KET__))) 
                & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__0__KET__)))) {
        ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__0__KET__ = 1U;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__ 
            = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__0__KET__;
        vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__0__KET__ 
            = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__0__KET__;
    }
    vlSelfRef.__VprimaryPorts.grant_id[2U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__2__KET__;
    __Vdfg_Regularize_695 = ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__2__KET__)) 
                             & (::IData)(ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__2__KET__));
    vlSelfRef.__Vdfg_Regularize_673 = (0U != ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__effective_busy)) 
                                              & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__2__KET__)));
    vlSelfRef.__VprimaryPorts.grant_id[1U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__1__KET__;
    __Vdfg_Regularize_697 = ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__1__KET__)) 
                             & (::IData)(ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__1__KET__));
    __Vdfg_Regularize_672 = (0U != ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__effective_busy)) 
                                    & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__1__KET__)));
    vlSelfRef.__VprimaryPorts.grant_id[0U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__0__KET__;
    __Vdfg_Regularize_674 = ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__0__KET__)) 
                             & (::IData)(ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_valid__BRA__0__KET__));
    __Vdfg_Regularize_667 = (0U != ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__effective_busy)) 
                                    & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__)));
    __Vdfg_Regularize_699 = ((::IData)(__Vdfg_Regularize_667) 
                             & (0U != (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__)));
    __Vdfg_Regularize_681 = (0U != ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__1__KET__) 
                                    & ((- (::IData)(
                                                    (1U 
                                                     & (~ (::IData)(__Vdfg_Regularize_674))))) 
                                       | ((- (::IData)(
                                                       (1U 
                                                        & (~ (::IData)(__Vdfg_Regularize_667))))) 
                                          | ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__)) 
                                             | (- (::IData)(
                                                            (0U 
                                                             == (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__)))))))));
    __Vdfg_Regularize_698 = (((- (::IData)((::IData)(__Vdfg_Regularize_672))) 
                              & ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__1__KET__) 
                                 & ((- (::IData)((::IData)(__Vdfg_Regularize_681))) 
                                    & (- (::IData)((::IData)(__Vdfg_Regularize_697)))))) 
                             | ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__) 
                                & (- (::IData)(((::IData)(__Vdfg_Regularize_674) 
                                                & (::IData)(__Vdfg_Regularize_699))))));
    __Vdfg_Regularize_683 = (0U != ((~ (::IData)(__Vdfg_Regularize_698)) 
                                    & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__2__KET__)));
    __Vdfg_Regularize_696 = (((- (::IData)((::IData)(vlSelfRef.__Vdfg_Regularize_673))) 
                              & ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__2__KET__) 
                                 & ((- (::IData)((::IData)(__Vdfg_Regularize_683))) 
                                    & (- (::IData)((::IData)(__Vdfg_Regularize_695)))))) 
                             | (::IData)(__Vdfg_Regularize_698));
    __Vdfg_Regularize_684 = (0U != ((~ (::IData)(__Vdfg_Regularize_696)) 
                                    & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__)));
    __Vdfg_Regularize_692 = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__0__KET__) 
                             & ((::IData)(__Vdfg_Regularize_667) 
                                & (::IData)(__Vdfg_Regularize_684)));
    __Vdfg_Regularize_694 = (((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__) 
                              & ((- (::IData)((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__0__KET__))) 
                                 & ((- (::IData)((::IData)(__Vdfg_Regularize_684))) 
                                    & (- (::IData)((::IData)(__Vdfg_Regularize_667)))))) 
                             | (::IData)(__Vdfg_Regularize_696));
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__0__KET__ 
        = ((::IData)(__Vdfg_Regularize_692) | ((::IData)(__Vdfg_Regularize_699) 
                                               & (::IData)(__Vdfg_Regularize_674)));
    __Vdfg_Regularize_685 = (0U != ((~ (::IData)(__Vdfg_Regularize_694)) 
                                    & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__1__KET__)));
    vlSelfRef.__VprimaryPorts.grant_valid[0U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__0__KET__;
    vlSelfRef.__VprimaryPorts.grant_epoch[0U] = (0x000003ffU 
                                                 & (((::IData)(1U) 
                                                     + (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__0__KET__)) 
                                                    & (- (::IData)((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__0__KET__)))));
    __Vdfg_Regularize_689 = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__) 
                             & (- (::IData)((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__0__KET__))));
    __Vdfg_Regularize_691 = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__1__KET__) 
                             & ((::IData)(__Vdfg_Regularize_672) 
                                & (::IData)(__Vdfg_Regularize_685)));
    vlSelfRef.__Vdfg_Regularize_693 = (((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__1__KET__) 
                                        & ((- (::IData)((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__1__KET__))) 
                                           & ((- (::IData)((::IData)(__Vdfg_Regularize_685))) 
                                              & (- (::IData)((::IData)(__Vdfg_Regularize_672)))))) 
                                       | (::IData)(__Vdfg_Regularize_694));
    vlSelfRef.__VprimaryPorts.grant_mask[0U] = __Vdfg_Regularize_689;
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__1__KET__ 
        = ((::IData)(__Vdfg_Regularize_691) | ((::IData)(__Vdfg_Regularize_672) 
                                               & ((::IData)(__Vdfg_Regularize_681) 
                                                  & (::IData)(__Vdfg_Regularize_697))));
    vlSelfRef.__Vdfg_Regularize_686 = (0U != ((~ (::IData)(vlSelfRef.__Vdfg_Regularize_693)) 
                                              & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__2__KET__)));
    vlSelfRef.__VprimaryPorts.grant_valid[1U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__1__KET__;
    vlSelfRef.__VprimaryPorts.grant_epoch[1U] = (0x000003ffU 
                                                 & (((::IData)(1U) 
                                                     + (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__1__KET__)) 
                                                    & (- (::IData)((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__1__KET__)))));
    __Vdfg_Regularize_688 = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__1__KET__) 
                             & (- (::IData)((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__1__KET__))));
    __Vdfg_Regularize_690 = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__2__KET__) 
                             & ((::IData)(vlSelfRef.__Vdfg_Regularize_673) 
                                & (::IData)(vlSelfRef.__Vdfg_Regularize_686)));
    vlSelfRef.__VprimaryPorts.grant_mask[1U] = __Vdfg_Regularize_688;
    ResourceBoard___05Fb67b53f72221a4f3__DOT__immediate_grant 
        = ((::IData)(__Vdfg_Regularize_691) | ((::IData)(__Vdfg_Regularize_690) 
                                               | (::IData)(__Vdfg_Regularize_692)));
    vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__2__KET__ 
        = ((::IData)(__Vdfg_Regularize_690) | ((::IData)(vlSelfRef.__Vdfg_Regularize_673) 
                                               & ((::IData)(__Vdfg_Regularize_683) 
                                                  & (::IData)(__Vdfg_Regularize_695))));
    vlSelfRef.__VprimaryPorts.req_waiting = ((~ (::IData)(ResourceBoard___05Fb67b53f72221a4f3__DOT__immediate_grant)) 
                                             & (::IData)(vlSelfRef.__VprimaryPorts.req_accept));
    vlSelfRef.__VprimaryPorts.req_granted = ((::IData)(ResourceBoard___05Fb67b53f72221a4f3__DOT__immediate_grant) 
                                             & (::IData)(vlSelfRef.__VprimaryPorts.req_accept));
    vlSelfRef.__VprimaryPorts.grant_any = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__2__KET__) 
                                           | ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__0__KET__) 
                                              | (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__1__KET__)));
    vlSelfRef.__VprimaryPorts.grant_valid[2U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__2__KET__;
    vlSelfRef.__VprimaryPorts.grant_epoch[2U] = (0x000003ffU 
                                                 & (((::IData)(1U) 
                                                     + (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__2__KET__)) 
                                                    & (- (::IData)((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__2__KET__)))));
    __Vdfg_Regularize_687 = ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__2__KET__) 
                             & (- (::IData)((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__2__KET__))));
    vlSelfRef.__VprimaryPorts.req_grant_mask = ((::IData)(vlSelfRef.__VprimaryPorts.req_mask) 
                                                & (- (::IData)((::IData)(vlSelfRef.__VprimaryPorts.req_granted))));
    vlSelfRef.__VprimaryPorts.req_status = (((::IData)(vlSelfRef.__VprimaryPorts.req_valid) 
                                             & (::IData)(vlSelfRef.__VprimaryPorts.req_granted))
                                             ? 1U : 
                                            (((::IData)(vlSelfRef.__VprimaryPorts.req_valid) 
                                              & (::IData)(vlSelfRef.__VprimaryPorts.req_waiting))
                                              ? 2U : 
                                             (3U & 
                                              (- (::IData)((::IData)(vlSelfRef.__VprimaryPorts.req_failed))))));
    vlSelfRef.__VprimaryPorts.grant_all_mask = ((::IData)(__Vdfg_Regularize_687) 
                                                | ((::IData)(__Vdfg_Regularize_688) 
                                                   | (::IData)(__Vdfg_Regularize_689)));
    vlSelfRef.__VprimaryPorts.grant_mask[2U] = __Vdfg_Regularize_687;
}

void VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_orInto__act_vec_vec(::VlUnpacked<::QData/*63:0*/, 1> &out, const ::VlUnpacked<::QData/*63:0*/, 1> &in) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_orInto__act_vec_vec\n"); );
    // Locals
    ::IData/*31:0*/ n;
    // Body
    n = 0U;
    do {
        out[n] = (out[n] | in[n]);
        n = ((::IData)(1U) + n);
    } while ((0U >= n));
}

void VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_clear__act(::VlUnpacked<::QData/*63:0*/, 1> &out) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_clear__act\n"); );
    // Locals
    ::IData/*31:0*/ n;
    // Body
    n = 0U;
    do {
        out[n] = 0ULL;
        n = ((::IData)(1U) + n);
    } while ((1U > n));
}

#ifdef VL_DEBUG
void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_debug_assertions(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_debug_assertions\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    if (VL_UNLIKELY(((vlSelfRef.__VprimaryPorts.clk 
                      & 0xfeU)))) {
        Verilated::overWidthError("clk");
    }
    if (VL_UNLIKELY(((vlSelfRef.__VprimaryPorts.done_epoch 
                      & 0xfc00U)))) {
        Verilated::overWidthError("done_epoch");
    }
    if (VL_UNLIKELY(((vlSelfRef.__VprimaryPorts.done_id 
                      & 0xf8U)))) {
        Verilated::overWidthError("done_id");
    }
    if (VL_UNLIKELY(((vlSelfRef.__VprimaryPorts.done_slot 
                      & 0xfcU)))) {
        Verilated::overWidthError("done_slot");
    }
    if (VL_UNLIKELY(((vlSelfRef.__VprimaryPorts.done_valid 
                      & 0xfeU)))) {
        Verilated::overWidthError("done_valid");
    }
    if (VL_UNLIKELY(((vlSelfRef.__VprimaryPorts.query_mask 
                      & 0xf0U)))) {
        Verilated::overWidthError("query_mask");
    }
    if (VL_UNLIKELY(((vlSelfRef.__VprimaryPorts.req_id 
                      & 0xf8U)))) {
        Verilated::overWidthError("req_id");
    }
    if (VL_UNLIKELY(((vlSelfRef.__VprimaryPorts.req_mask 
                      & 0xf0U)))) {
        Verilated::overWidthError("req_mask");
    }
    if (VL_UNLIKELY(((vlSelfRef.__VprimaryPorts.req_valid 
                      & 0xfeU)))) {
        Verilated::overWidthError("req_valid");
    }
    if (VL_UNLIKELY(((vlSelfRef.__VprimaryPorts.reset 
                      & 0xfeU)))) {
        Verilated::overWidthError("reset");
    }
}
#endif  // VL_DEBUG
