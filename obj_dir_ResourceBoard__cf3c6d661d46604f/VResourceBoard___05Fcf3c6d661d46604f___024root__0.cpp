// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Design implementation internals
// See VResourceBoard___05Fcf3c6d661d46604f.h for the primary calling header

#include "VResourceBoard___05Fcf3c6d661d46604f__pch.h"

void VResourceBoard___05Fcf3c6d661d46604f___024root___eval_sample(VResourceBoard___05Fcf3c6d661d46604f___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fcf3c6d661d46604f___024root___eval_sample\n"); );
    VResourceBoard___05Fcf3c6d661d46604f__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
}

#ifdef VL_DEBUG
VL_ATTR_COLD void VResourceBoard___05Fcf3c6d661d46604f___024root___dump_triggers__ico(const ::VlUnpacked<::QData/*63:0*/, 2> &triggers, const ::std::string &tag);
#endif  // VL_DEBUG
bool VResourceBoard___05Fcf3c6d661d46604f___024root___trigger_anySet__ico(const ::VlUnpacked<::QData/*63:0*/, 2> &in);
void VResourceBoard___05Fcf3c6d661d46604f___024root___eval_body__ico(VResourceBoard___05Fcf3c6d661d46604f___024root* vlSelf);

bool VResourceBoard___05Fcf3c6d661d46604f___024root___eval_ico(VResourceBoard___05Fcf3c6d661d46604f___024root* vlSelf, ::CData/*0:0*/ firstIteration) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fcf3c6d661d46604f___024root___eval_ico\n"); );
    VResourceBoard___05Fcf3c6d661d46604f__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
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
        VResourceBoard___05Fcf3c6d661d46604f___024root___dump_triggers__ico(vlSelfRef.__VicoTriggered, "ico"s);
    }
#endif
    __VicoExecute = VResourceBoard___05Fcf3c6d661d46604f___024root___trigger_anySet__ico(vlSelfRef.__VicoTriggered);
    if (__VicoExecute) {
        VResourceBoard___05Fcf3c6d661d46604f___024root___eval_body__ico(vlSelf);
    }
    return (__VicoExecute);
}

#ifdef VL_DEBUG
VL_ATTR_COLD void VResourceBoard___05Fcf3c6d661d46604f___024root___dump_triggers__act(const ::VlUnpacked<::QData/*63:0*/, 1> &triggers, const ::std::string &tag);
#endif  // VL_DEBUG
void VResourceBoard___05Fcf3c6d661d46604f___024root___trigger_orInto__act_vec_vec(::VlUnpacked<::QData/*63:0*/, 1> &out, const ::VlUnpacked<::QData/*63:0*/, 1> &in);

bool VResourceBoard___05Fcf3c6d661d46604f___024root___eval_act(VResourceBoard___05Fcf3c6d661d46604f___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fcf3c6d661d46604f___024root___eval_act\n"); );
    VResourceBoard___05Fcf3c6d661d46604f__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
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
        VResourceBoard___05Fcf3c6d661d46604f___024root___dump_triggers__act(vlSelfRef.__VactTriggered, "act"s);
    }
#endif
    VResourceBoard___05Fcf3c6d661d46604f___024root___trigger_orInto__act_vec_vec(vlSelfRef.__VnbaTriggered, vlSelfRef.__VactTriggered);
    return (0U);
}

bool VResourceBoard___05Fcf3c6d661d46604f___024root___eval_inact(VResourceBoard___05Fcf3c6d661d46604f___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fcf3c6d661d46604f___024root___eval_inact\n"); );
    VResourceBoard___05Fcf3c6d661d46604f__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    return (0U);
}

bool VResourceBoard___05Fcf3c6d661d46604f___024root___trigger_anySet__act(const ::VlUnpacked<::QData/*63:0*/, 1> &in);
void VResourceBoard___05Fcf3c6d661d46604f___024root___nba_sequent__TOP__0(VResourceBoard___05Fcf3c6d661d46604f___024root* vlSelf);
void VResourceBoard___05Fcf3c6d661d46604f___024root___trigger_clear__act(::VlUnpacked<::QData/*63:0*/, 1> &out);

bool VResourceBoard___05Fcf3c6d661d46604f___024root___eval_nba(VResourceBoard___05Fcf3c6d661d46604f___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fcf3c6d661d46604f___024root___eval_nba\n"); );
    VResourceBoard___05Fcf3c6d661d46604f__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Locals
    ::CData/*0:0*/ __VnbaExecute;
    // Body
    __VnbaExecute = VResourceBoard___05Fcf3c6d661d46604f___024root___trigger_anySet__act(vlSelfRef.__VnbaTriggered);
    if (__VnbaExecute) {
        {
            // Body
            // Inlined CFunc: _eval_body__nba
            if ((((1ULL & vlSelfRef.__VnbaTriggered[0U])) != 0ULL)) {
                VResourceBoard___05Fcf3c6d661d46604f___024root___nba_sequent__TOP__0(vlSelf);
            }
        }
        VResourceBoard___05Fcf3c6d661d46604f___024root___trigger_clear__act(vlSelfRef.__VnbaTriggered);
    }
    return (__VnbaExecute);
}

bool VResourceBoard___05Fcf3c6d661d46604f___024root___eval_obs(VResourceBoard___05Fcf3c6d661d46604f___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fcf3c6d661d46604f___024root___eval_obs\n"); );
    VResourceBoard___05Fcf3c6d661d46604f__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    return (0U);
}

bool VResourceBoard___05Fcf3c6d661d46604f___024root___eval_react(VResourceBoard___05Fcf3c6d661d46604f___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fcf3c6d661d46604f___024root___eval_react\n"); );
    VResourceBoard___05Fcf3c6d661d46604f__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    return (0U);
}

void VResourceBoard___05Fcf3c6d661d46604f___024root___eval_postponed(VResourceBoard___05Fcf3c6d661d46604f___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fcf3c6d661d46604f___024root___eval_postponed\n"); );
    VResourceBoard___05Fcf3c6d661d46604f__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
}

bool VResourceBoard___05Fcf3c6d661d46604f___024root___trigger_anySet__ico(const ::VlUnpacked<::QData/*63:0*/, 2> &in) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fcf3c6d661d46604f___024root___trigger_anySet__ico\n"); );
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

void VResourceBoard___05Fcf3c6d661d46604f___024root___eval_body__ico(VResourceBoard___05Fcf3c6d661d46604f___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fcf3c6d661d46604f___024root___eval_body__ico\n"); );
    VResourceBoard___05Fcf3c6d661d46604f__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    if ((((0x0000000000000020ULL & vlSelfRef.__VicoTriggered[0U])) != 0ULL)) {
        {
            // Body
            // Inlined CFunc: _ico_comb__TOP__0
            vlSelfRef.__VprimaryPorts.query_available 
                = (0U == ((::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__busy_r) 
                          & (::IData)(vlSelfRef.__VprimaryPorts.query_mask)));
        }
    }
    if ((((0x0000000000000180ULL & vlSelfRef.__VicoTriggered[0U])) != 0ULL)) {
        {
            // Body
            // Inlined CFunc: _ico_comb__TOP__1
            vlSelfRef.__VprimaryPorts.req_invalid = 
                ((::IData)(vlSelfRef.__VprimaryPorts.req_valid) 
                 & (0U == (::IData)(vlSelfRef.__VprimaryPorts.req_mask)));
        }
    }
    if ((((0x000000000000001eULL & vlSelfRef.__VicoTriggered[0U])) != 0ULL)) {
        {
            // Locals
            ::CData/*0:0*/ __Vinline_0__ico_comb__TOP__2_ResourceBoard___05Fcf3c6d661d46604f__DOT__done_any_hit;
            // Body
            __Vinline_0__ico_comb__TOP__2_ResourceBoard___05Fcf3c6d661d46604f__DOT__done_any_hit = 0;
            // Inlined CFunc: _ico_comb__TOP__2
            __Vinline_0__ico_comb__TOP__2_ResourceBoard___05Fcf3c6d661d46604f__DOT__done_any_hit = 0U;
            vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__released_mask = 0U;
            vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__done_hit__BRA__0__KET__ = 0U;
            if ((((::IData)(vlSelfRef.__VprimaryPorts.done_valid) 
                  & (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_valid_r__BRA__0__KET__)) 
                 & (~ (::IData)(vlSelfRef.__VprimaryPorts.done_slot)))) {
                if ((0U != (::IData)(vlSelfRef.__VprimaryPorts.done_epoch))) {
                    if (((::IData)(vlSelfRef.__VprimaryPorts.done_epoch) 
                         == (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_epoch_r__BRA__0__KET__))) {
                        vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__done_hit__BRA__0__KET__ = 1U;
                    }
                } else if (((0U != (::IData)(vlSelfRef.__VprimaryPorts.done_id)) 
                            & ((::IData)(vlSelfRef.__VprimaryPorts.done_id) 
                               == (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_id_r__BRA__0__KET__)))) {
                    vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__done_hit__BRA__0__KET__ = 1U;
                }
            }
            if (vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__done_hit__BRA__0__KET__) {
                if (vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_granted_r__BRA__0__KET__) {
                    vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__released_mask 
                        = ((::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__released_mask) 
                           | (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_mask_r__BRA__0__KET__));
                }
                __Vinline_0__ico_comb__TOP__2_ResourceBoard___05Fcf3c6d661d46604f__DOT__done_any_hit = 1U;
            }
            vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__effective_busy 
                = ((::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__busy_r) 
                   & (~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__released_mask)));
            vlSelfRef.__VprimaryPorts.done_ok = ((::IData)(__Vinline_0__ico_comb__TOP__2_ResourceBoard___05Fcf3c6d661d46604f__DOT__done_any_hit) 
                                                 & (::IData)(vlSelfRef.__VprimaryPorts.done_valid));
            vlSelfRef.__VprimaryPorts.done_drop = (
                                                   (~ (::IData)(__Vinline_0__ico_comb__TOP__2_ResourceBoard___05Fcf3c6d661d46604f__DOT__done_any_hit)) 
                                                   & (::IData)(vlSelfRef.__VprimaryPorts.done_valid));
            vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__accept_slot = 0U;
            vlSelfRef.__VprimaryPorts.req_slot = 0U;
            if ((1U & ((~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_valid_r__BRA__0__KET__)) 
                       | (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__done_hit__BRA__0__KET__)))) {
                vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__accept_slot = 0U;
            }
            vlSelfRef.__VprimaryPorts.req_slot = vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__accept_slot;
            vlSelfRef.__VprimaryPorts.req_ready = (1U 
                                                   & ((~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_valid_r__BRA__0__KET__)) 
                                                      | (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__done_hit__BRA__0__KET__)));
        }
    }
    if ((((0x000000000000019eULL & vlSelfRef.__VicoTriggered[0U])) != 0ULL)) {
        {
            // Body
            // Inlined CFunc: _ico_comb__TOP__3
            vlSelfRef.__VprimaryPorts.req_accept = 
                ((::IData)(vlSelfRef.__VprimaryPorts.req_valid) 
                 & ((~ (::IData)(vlSelfRef.__VprimaryPorts.req_invalid)) 
                    & (::IData)(vlSelfRef.__VprimaryPorts.req_ready)));
            vlSelfRef.__VprimaryPorts.req_failed = 
                ((~ (::IData)(vlSelfRef.__VprimaryPorts.req_accept)) 
                 & (::IData)(vlSelfRef.__VprimaryPorts.req_valid));
        }
    }
    if ((((0x00000000000001deULL & vlSelfRef.__VicoTriggered[0U])) != 0ULL)) {
        {
            // Locals
            ::CData/*0:0*/ __Vinline_0__ico_comb__TOP__4_ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_valid__BRA__0__KET__;
            ::CData/*0:0*/ __Vinline_0__ico_comb__TOP__4_ResourceBoard___05Fcf3c6d661d46604f__DOT__immediate_grant;
            // Body
            __Vinline_0__ico_comb__TOP__4_ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_valid__BRA__0__KET__ = 0;
            __Vinline_0__ico_comb__TOP__4_ResourceBoard___05Fcf3c6d661d46604f__DOT__immediate_grant = 0;
            // Inlined CFunc: _ico_comb__TOP__4
            vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__is_new_slot__BRA__0__KET__ 
                = ((::IData)(vlSelfRef.__VprimaryPorts.req_accept) 
                   & (~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__accept_slot)));
            __Vinline_0__ico_comb__TOP__4_ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_valid__BRA__0__KET__ = 0U;
            vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_mask__BRA__0__KET__ = 0U;
            vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_id__BRA__0__KET__ = 0U;
            if (vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__is_new_slot__BRA__0__KET__) {
                __Vinline_0__ico_comb__TOP__4_ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_valid__BRA__0__KET__ = 1U;
                vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_mask__BRA__0__KET__ 
                    = vlSelfRef.__VprimaryPorts.req_mask;
                vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_id__BRA__0__KET__ 
                    = vlSelfRef.__VprimaryPorts.req_id;
            } else if ((((::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_valid_r__BRA__0__KET__) 
                         & (~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_granted_r__BRA__0__KET__))) 
                        & (~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__done_hit__BRA__0__KET__)))) {
                __Vinline_0__ico_comb__TOP__4_ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_valid__BRA__0__KET__ = 1U;
                vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_mask__BRA__0__KET__ 
                    = vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_mask_r__BRA__0__KET__;
                vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_id__BRA__0__KET__ 
                    = vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_id_r__BRA__0__KET__;
            }
            vlSelfRef.__VprimaryPorts.grant_id[0U] 
                = vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_id__BRA__0__KET__;
            vlSelfRef.__Vdfg_Regularize_238 = ((~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__is_new_slot__BRA__0__KET__)) 
                                               & (::IData)(__Vinline_0__ico_comb__TOP__4_ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_valid__BRA__0__KET__));
            vlSelfRef.__Vdfg_Regularize_236 = (0U != 
                                               ((~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__effective_busy)) 
                                                & (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_mask__BRA__0__KET__)));
            vlSelfRef.__Vdfg_Regularize_242 = ((::IData)(vlSelfRef.__Vdfg_Regularize_236) 
                                               & (0U 
                                                  != (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_mask__BRA__0__KET__)));
            vlSelfRef.__Vdfg_Regularize_241 = (0U != 
                                               ((::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_mask__BRA__0__KET__) 
                                                & ((- (::IData)(
                                                                (1U 
                                                                 & (~ (::IData)(vlSelfRef.__Vdfg_Regularize_238))))) 
                                                   | ((- (::IData)(
                                                                   (1U 
                                                                    & (~ (::IData)(vlSelfRef.__Vdfg_Regularize_236))))) 
                                                      | ((~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_mask__BRA__0__KET__)) 
                                                         | (- (::IData)(
                                                                        (0U 
                                                                         == (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_mask__BRA__0__KET__)))))))));
            __Vinline_0__ico_comb__TOP__4_ResourceBoard___05Fcf3c6d661d46604f__DOT__immediate_grant 
                = ((::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__is_new_slot__BRA__0__KET__) 
                   & ((::IData)(vlSelfRef.__Vdfg_Regularize_236) 
                      & (::IData)(vlSelfRef.__Vdfg_Regularize_241)));
            vlSelfRef.__VprimaryPorts.req_waiting = 
                ((~ (::IData)(__Vinline_0__ico_comb__TOP__4_ResourceBoard___05Fcf3c6d661d46604f__DOT__immediate_grant)) 
                 & (::IData)(vlSelfRef.__VprimaryPorts.req_accept));
            vlSelfRef.__VprimaryPorts.req_granted = 
                ((::IData)(__Vinline_0__ico_comb__TOP__4_ResourceBoard___05Fcf3c6d661d46604f__DOT__immediate_grant) 
                 & (::IData)(vlSelfRef.__VprimaryPorts.req_accept));
            vlSelfRef.__VprimaryPorts.grant_any = ((::IData)(__Vinline_0__ico_comb__TOP__4_ResourceBoard___05Fcf3c6d661d46604f__DOT__immediate_grant) 
                                                   | ((::IData)(vlSelfRef.__Vdfg_Regularize_242) 
                                                      & (::IData)(vlSelfRef.__Vdfg_Regularize_238)));
            vlSelfRef.__VprimaryPorts.req_grant_mask 
                = ((::IData)(vlSelfRef.__VprimaryPorts.req_mask) 
                   & (- (::IData)((::IData)(vlSelfRef.__VprimaryPorts.req_granted))));
            vlSelfRef.__VprimaryPorts.req_status = 
                (((::IData)(vlSelfRef.__VprimaryPorts.req_valid) 
                  & (::IData)(vlSelfRef.__VprimaryPorts.req_granted))
                  ? 1U : (((::IData)(vlSelfRef.__VprimaryPorts.req_valid) 
                           & (::IData)(vlSelfRef.__VprimaryPorts.req_waiting))
                           ? 2U : (3U & (- (::IData)((::IData)(vlSelfRef.__VprimaryPorts.req_failed))))));
            vlSelfRef.__VprimaryPorts.grant_valid[0U] 
                = vlSelfRef.__VprimaryPorts.grant_any;
            vlSelfRef.__VprimaryPorts.grant_epoch[0U] 
                = (0x000001ffU & (((::IData)(1U) + (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_epoch_r__BRA__0__KET__)) 
                                  & (- (::IData)((::IData)(vlSelfRef.__VprimaryPorts.grant_any)))));
            vlSelfRef.__VprimaryPorts.grant_all_mask 
                = ((::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_mask__BRA__0__KET__) 
                   & (- (::IData)((::IData)(vlSelfRef.__VprimaryPorts.grant_any))));
            vlSelfRef.__VprimaryPorts.grant_mask[0U] 
                = vlSelfRef.__VprimaryPorts.grant_all_mask;
        }
    }
}

bool VResourceBoard___05Fcf3c6d661d46604f___024root___trigger_anySet__act(const ::VlUnpacked<::QData/*63:0*/, 1> &in) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fcf3c6d661d46604f___024root___trigger_anySet__act\n"); );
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

void VResourceBoard___05Fcf3c6d661d46604f___024root___nba_sequent__TOP__0(VResourceBoard___05Fcf3c6d661d46604f___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fcf3c6d661d46604f___024root___nba_sequent__TOP__0\n"); );
    VResourceBoard___05Fcf3c6d661d46604f__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Locals
    ::CData/*0:0*/ ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_valid__BRA__0__KET__;
    ::CData/*0:0*/ ResourceBoard___05Fcf3c6d661d46604f__DOT__done_any_hit;
    ::CData/*0:0*/ ResourceBoard___05Fcf3c6d661d46604f__DOT__immediate_grant;
    // Body
    ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_valid__BRA__0__KET__ = 0;
    ResourceBoard___05Fcf3c6d661d46604f__DOT__done_any_hit = 0;
    ResourceBoard___05Fcf3c6d661d46604f__DOT__immediate_grant = 0;
    if (vlSelfRef.__VprimaryPorts.reset) {
        vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_epoch_r__BRA__0__KET__ = 0U;
        vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__busy_r = 0U;
        vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_id_r__BRA__0__KET__ = 0U;
        vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_mask_r__BRA__0__KET__ = 0U;
    } else {
        vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_epoch_r__BRA__0__KET__ 
            = (0x000001ffU & ((::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_epoch_r__BRA__0__KET__) 
                              + (::IData)(vlSelfRef.__VprimaryPorts.grant_any)));
        vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__busy_r 
            = (((~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__released_mask)) 
                & (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__busy_r)) 
               | ((::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_mask__BRA__0__KET__) 
                  & (((- (::IData)((::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__is_new_slot__BRA__0__KET__))) 
                      & ((- (::IData)((::IData)(vlSelfRef.__Vdfg_Regularize_241))) 
                         & (- (::IData)((::IData)(vlSelfRef.__Vdfg_Regularize_236))))) 
                     | (- (::IData)(((::IData)(vlSelfRef.__Vdfg_Regularize_238) 
                                     & (::IData)(vlSelfRef.__Vdfg_Regularize_242)))))));
        if (vlSelfRef.__VprimaryPorts.grant_any) {
            vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_id_r__BRA__0__KET__ 
                = vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_id__BRA__0__KET__;
            vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_mask_r__BRA__0__KET__ 
                = vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_mask__BRA__0__KET__;
        } else if (vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__is_new_slot__BRA__0__KET__) {
            vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_id_r__BRA__0__KET__ 
                = vlSelfRef.__VprimaryPorts.req_id;
            vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_mask_r__BRA__0__KET__ 
                = vlSelfRef.__VprimaryPorts.req_mask;
        } else {
            vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_id_r__BRA__0__KET__ 
                = ((::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_id_r__BRA__0__KET__) 
                   & (- (::IData)((1U & (~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__done_hit__BRA__0__KET__))))));
            vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_mask_r__BRA__0__KET__ 
                = ((::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_mask_r__BRA__0__KET__) 
                   & (- (::IData)((1U & (~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__done_hit__BRA__0__KET__))))));
        }
    }
    vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_granted_r__BRA__0__KET__ 
        = ((1U & (~ (::IData)(vlSelfRef.__VprimaryPorts.reset))) 
           && (((~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__is_new_slot__BRA__0__KET__)) 
                & ((~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__done_hit__BRA__0__KET__)) 
                   & (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_granted_r__BRA__0__KET__))) 
               | (::IData)(vlSelfRef.__VprimaryPorts.grant_any)));
    vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_valid_r__BRA__0__KET__ 
        = ((1U & (~ (::IData)(vlSelfRef.__VprimaryPorts.reset))) 
           && ((::IData)(vlSelfRef.__VprimaryPorts.grant_any) 
               | ((::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__is_new_slot__BRA__0__KET__) 
                  | ((~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__done_hit__BRA__0__KET__)) 
                     & (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_valid_r__BRA__0__KET__)))));
    vlSelfRef.__VprimaryPorts.slot_epoch[0U] = vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_epoch_r__BRA__0__KET__;
    vlSelfRef.__VprimaryPorts.busy = vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__busy_r;
    vlSelfRef.__VprimaryPorts.query_available = (0U 
                                                 == 
                                                 ((::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__busy_r) 
                                                  & (::IData)(vlSelfRef.__VprimaryPorts.query_mask)));
    vlSelfRef.__VprimaryPorts.free = (0x0000000fU & 
                                      (~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__busy_r)));
    vlSelfRef.__VprimaryPorts.slot_granted[0U] = vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_granted_r__BRA__0__KET__;
    vlSelfRef.__VprimaryPorts.slot_id[0U] = vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_id_r__BRA__0__KET__;
    vlSelfRef.__VprimaryPorts.slot_mask[0U] = vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_mask_r__BRA__0__KET__;
    vlSelfRef.__VprimaryPorts.slot_empty[0U] = (1U 
                                                & (~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_valid_r__BRA__0__KET__)));
    vlSelfRef.__VprimaryPorts.slot_valid[0U] = vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_valid_r__BRA__0__KET__;
    vlSelfRef.__VprimaryPorts.slot_waiting[0U] = ((~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_granted_r__BRA__0__KET__)) 
                                                  & (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_valid_r__BRA__0__KET__));
    ResourceBoard___05Fcf3c6d661d46604f__DOT__done_any_hit = 0U;
    vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__released_mask = 0U;
    vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__done_hit__BRA__0__KET__ = 0U;
    if ((((::IData)(vlSelfRef.__VprimaryPorts.done_valid) 
          & (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_valid_r__BRA__0__KET__)) 
         & (~ (::IData)(vlSelfRef.__VprimaryPorts.done_slot)))) {
        if ((0U != (::IData)(vlSelfRef.__VprimaryPorts.done_epoch))) {
            if (((::IData)(vlSelfRef.__VprimaryPorts.done_epoch) 
                 == (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_epoch_r__BRA__0__KET__))) {
                vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__done_hit__BRA__0__KET__ = 1U;
            }
        } else if (((0U != (::IData)(vlSelfRef.__VprimaryPorts.done_id)) 
                    & ((::IData)(vlSelfRef.__VprimaryPorts.done_id) 
                       == (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_id_r__BRA__0__KET__)))) {
            vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__done_hit__BRA__0__KET__ = 1U;
        }
    }
    if (vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__done_hit__BRA__0__KET__) {
        if (vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_granted_r__BRA__0__KET__) {
            vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__released_mask 
                = ((::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__released_mask) 
                   | (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_mask_r__BRA__0__KET__));
        }
        ResourceBoard___05Fcf3c6d661d46604f__DOT__done_any_hit = 1U;
    }
    vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__effective_busy 
        = ((::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__busy_r) 
           & (~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__released_mask)));
    vlSelfRef.__VprimaryPorts.query_free = vlSelfRef.__VprimaryPorts.free;
    vlSelfRef.__VprimaryPorts.done_ok = ((::IData)(ResourceBoard___05Fcf3c6d661d46604f__DOT__done_any_hit) 
                                         & (::IData)(vlSelfRef.__VprimaryPorts.done_valid));
    vlSelfRef.__VprimaryPorts.done_drop = ((~ (::IData)(ResourceBoard___05Fcf3c6d661d46604f__DOT__done_any_hit)) 
                                           & (::IData)(vlSelfRef.__VprimaryPorts.done_valid));
    vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__accept_slot = 0U;
    vlSelfRef.__VprimaryPorts.req_slot = 0U;
    if ((1U & ((~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_valid_r__BRA__0__KET__)) 
               | (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__done_hit__BRA__0__KET__)))) {
        vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__accept_slot = 0U;
    }
    vlSelfRef.__VprimaryPorts.req_slot = vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__accept_slot;
    vlSelfRef.__VprimaryPorts.req_ready = (1U & ((~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_valid_r__BRA__0__KET__)) 
                                                 | (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__done_hit__BRA__0__KET__)));
    vlSelfRef.__VprimaryPorts.req_accept = ((::IData)(vlSelfRef.__VprimaryPorts.req_valid) 
                                            & ((~ (::IData)(vlSelfRef.__VprimaryPorts.req_invalid)) 
                                               & (::IData)(vlSelfRef.__VprimaryPorts.req_ready)));
    vlSelfRef.__VprimaryPorts.req_failed = ((~ (::IData)(vlSelfRef.__VprimaryPorts.req_accept)) 
                                            & (::IData)(vlSelfRef.__VprimaryPorts.req_valid));
    vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__is_new_slot__BRA__0__KET__ 
        = ((::IData)(vlSelfRef.__VprimaryPorts.req_accept) 
           & (~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__accept_slot)));
    ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_valid__BRA__0__KET__ = 0U;
    vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_mask__BRA__0__KET__ = 0U;
    vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_id__BRA__0__KET__ = 0U;
    if (vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__is_new_slot__BRA__0__KET__) {
        ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_valid__BRA__0__KET__ = 1U;
        vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_mask__BRA__0__KET__ 
            = vlSelfRef.__VprimaryPorts.req_mask;
        vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_id__BRA__0__KET__ 
            = vlSelfRef.__VprimaryPorts.req_id;
    } else if ((((::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_valid_r__BRA__0__KET__) 
                 & (~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_granted_r__BRA__0__KET__))) 
                & (~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__done_hit__BRA__0__KET__)))) {
        ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_valid__BRA__0__KET__ = 1U;
        vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_mask__BRA__0__KET__ 
            = vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_mask_r__BRA__0__KET__;
        vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_id__BRA__0__KET__ 
            = vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_id_r__BRA__0__KET__;
    }
    vlSelfRef.__VprimaryPorts.grant_id[0U] = vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_id__BRA__0__KET__;
    vlSelfRef.__Vdfg_Regularize_238 = ((~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__is_new_slot__BRA__0__KET__)) 
                                       & (::IData)(ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_valid__BRA__0__KET__));
    vlSelfRef.__Vdfg_Regularize_236 = (0U != ((~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__effective_busy)) 
                                              & (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_mask__BRA__0__KET__)));
    vlSelfRef.__Vdfg_Regularize_242 = ((::IData)(vlSelfRef.__Vdfg_Regularize_236) 
                                       & (0U != (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_mask__BRA__0__KET__)));
    vlSelfRef.__Vdfg_Regularize_241 = (0U != ((::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_mask__BRA__0__KET__) 
                                              & ((- (::IData)(
                                                              (1U 
                                                               & (~ (::IData)(vlSelfRef.__Vdfg_Regularize_238))))) 
                                                 | ((- (::IData)(
                                                                 (1U 
                                                                  & (~ (::IData)(vlSelfRef.__Vdfg_Regularize_236))))) 
                                                    | ((~ (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_mask__BRA__0__KET__)) 
                                                       | (- (::IData)(
                                                                      (0U 
                                                                       == (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_mask__BRA__0__KET__)))))))));
    ResourceBoard___05Fcf3c6d661d46604f__DOT__immediate_grant 
        = ((::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__is_new_slot__BRA__0__KET__) 
           & ((::IData)(vlSelfRef.__Vdfg_Regularize_236) 
              & (::IData)(vlSelfRef.__Vdfg_Regularize_241)));
    vlSelfRef.__VprimaryPorts.req_waiting = ((~ (::IData)(ResourceBoard___05Fcf3c6d661d46604f__DOT__immediate_grant)) 
                                             & (::IData)(vlSelfRef.__VprimaryPorts.req_accept));
    vlSelfRef.__VprimaryPorts.req_granted = ((::IData)(ResourceBoard___05Fcf3c6d661d46604f__DOT__immediate_grant) 
                                             & (::IData)(vlSelfRef.__VprimaryPorts.req_accept));
    vlSelfRef.__VprimaryPorts.grant_any = ((::IData)(ResourceBoard___05Fcf3c6d661d46604f__DOT__immediate_grant) 
                                           | ((::IData)(vlSelfRef.__Vdfg_Regularize_242) 
                                              & (::IData)(vlSelfRef.__Vdfg_Regularize_238)));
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
    vlSelfRef.__VprimaryPorts.grant_valid[0U] = vlSelfRef.__VprimaryPorts.grant_any;
    vlSelfRef.__VprimaryPorts.grant_epoch[0U] = (0x000001ffU 
                                                 & (((::IData)(1U) 
                                                     + (::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__slot_epoch_r__BRA__0__KET__)) 
                                                    & (- (::IData)((::IData)(vlSelfRef.__VprimaryPorts.grant_any)))));
    vlSelfRef.__VprimaryPorts.grant_all_mask = ((::IData)(vlSelfRef.ResourceBoard___05Fcf3c6d661d46604f__DOT__cand_mask__BRA__0__KET__) 
                                                & (- (::IData)((::IData)(vlSelfRef.__VprimaryPorts.grant_any))));
    vlSelfRef.__VprimaryPorts.grant_mask[0U] = vlSelfRef.__VprimaryPorts.grant_all_mask;
}

void VResourceBoard___05Fcf3c6d661d46604f___024root___trigger_orInto__act_vec_vec(::VlUnpacked<::QData/*63:0*/, 1> &out, const ::VlUnpacked<::QData/*63:0*/, 1> &in) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fcf3c6d661d46604f___024root___trigger_orInto__act_vec_vec\n"); );
    // Locals
    ::IData/*31:0*/ n;
    // Body
    n = 0U;
    do {
        out[n] = (out[n] | in[n]);
        n = ((::IData)(1U) + n);
    } while ((0U >= n));
}

void VResourceBoard___05Fcf3c6d661d46604f___024root___trigger_clear__act(::VlUnpacked<::QData/*63:0*/, 1> &out) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fcf3c6d661d46604f___024root___trigger_clear__act\n"); );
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
void VResourceBoard___05Fcf3c6d661d46604f___024root___eval_debug_assertions(VResourceBoard___05Fcf3c6d661d46604f___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fcf3c6d661d46604f___024root___eval_debug_assertions\n"); );
    VResourceBoard___05Fcf3c6d661d46604f__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    if (VL_UNLIKELY(((vlSelfRef.__VprimaryPorts.clk 
                      & 0xfeU)))) {
        Verilated::overWidthError("clk");
    }
    if (VL_UNLIKELY(((vlSelfRef.__VprimaryPorts.done_epoch 
                      & 0xfe00U)))) {
        Verilated::overWidthError("done_epoch");
    }
    if (VL_UNLIKELY(((vlSelfRef.__VprimaryPorts.done_id 
                      & 0xfcU)))) {
        Verilated::overWidthError("done_id");
    }
    if (VL_UNLIKELY(((vlSelfRef.__VprimaryPorts.done_slot 
                      & 0xfeU)))) {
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
                      & 0xfcU)))) {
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
