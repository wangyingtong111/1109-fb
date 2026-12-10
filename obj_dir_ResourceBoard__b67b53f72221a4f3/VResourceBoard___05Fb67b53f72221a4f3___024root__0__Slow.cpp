// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Design implementation internals
// See VResourceBoard___05Fb67b53f72221a4f3.h for the primary calling header

#include "VResourceBoard___05Fb67b53f72221a4f3__pch.h"

VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_static(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_static\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    vlSelfRef.__Vtrigprevexpr___TOP__clk__0 = vlSelfRef.__VprimaryPorts.clk;
    vlSelfRef.__Vtrigprevexpr___TOP__done_epoch__0 
        = vlSelfRef.__VprimaryPorts.done_epoch;
    vlSelfRef.__Vtrigprevexpr___TOP__done_id__0 = vlSelfRef.__VprimaryPorts.done_id;
    vlSelfRef.__Vtrigprevexpr___TOP__done_slot__0 = vlSelfRef.__VprimaryPorts.done_slot;
    vlSelfRef.__Vtrigprevexpr___TOP__done_valid__0 
        = vlSelfRef.__VprimaryPorts.done_valid;
    vlSelfRef.__Vtrigprevexpr___TOP__query_mask__0 
        = vlSelfRef.__VprimaryPorts.query_mask;
    vlSelfRef.__Vtrigprevexpr___TOP__req_id__0 = vlSelfRef.__VprimaryPorts.req_id;
    vlSelfRef.__Vtrigprevexpr___TOP__req_mask__0 = vlSelfRef.__VprimaryPorts.req_mask;
    vlSelfRef.__Vtrigprevexpr___TOP__req_valid__0 = vlSelfRef.__VprimaryPorts.req_valid;
    vlSelfRef.__Vtrigprevexpr___TOP__reset__0 = vlSelfRef.__VprimaryPorts.reset;
    vlSelfRef.__Vtrigprevexpr___TOP__clk__1 = vlSelfRef.__VprimaryPorts.clk;
}

VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_initial(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_initial\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
}

#ifdef VL_DEBUG
VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___dump_triggers__stl(const ::VlUnpacked<::QData/*63:0*/, 1> &triggers, const ::std::string &tag);
#endif  // VL_DEBUG
VL_ATTR_COLD bool VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_anySet__stl(const ::VlUnpacked<::QData/*63:0*/, 1> &in);
VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___stl_comb__TOP__0(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf);

VL_ATTR_COLD bool VResourceBoard___05Fb67b53f72221a4f3___024root___eval_stl(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf, ::CData/*0:0*/ firstIteration) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_stl\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Locals
    ::CData/*0:0*/ __VstlExecute;
    // Body
    vlSelfRef.__VstlTriggered[0U] = ((0xfffffffffffffffeULL 
                                      & vlSelfRef.__VstlTriggered[0U]) 
                                     | (::IData)((::IData)(firstIteration)));
#ifdef VL_DEBUG
    if (VL_UNLIKELY(vlSymsp->_vm_contextp__->debug())) {
        VResourceBoard___05Fb67b53f72221a4f3___024root___dump_triggers__stl(vlSelfRef.__VstlTriggered, "stl"s);
    }
#endif
    __VstlExecute = VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_anySet__stl(vlSelfRef.__VstlTriggered);
    if (__VstlExecute) {
        {
            // Body
            // Inlined CFunc: _eval_body__stl
            if ((((1ULL & vlSelfRef.__VstlTriggered[0U])) != 0ULL)) {
                VResourceBoard___05Fb67b53f72221a4f3___024root___stl_comb__TOP__0(vlSelf);
            }
        }
    }
    return (__VstlExecute);
}

VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__stl(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__stl\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
#ifdef VL_DEBUG
    VResourceBoard___05Fb67b53f72221a4f3___024root___dump_triggers__stl(vlSelfRef.__VstlTriggered, "stl"s);
#endif
}

#ifdef VL_DEBUG
VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___dump_triggers__ico(const ::VlUnpacked<::QData/*63:0*/, 2> &triggers, const ::std::string &tag);
#endif  // VL_DEBUG

VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__ico(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__ico\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
#ifdef VL_DEBUG
    VResourceBoard___05Fb67b53f72221a4f3___024root___dump_triggers__ico(vlSelfRef.__VicoTriggered, "ico"s);
#endif
}

#ifdef VL_DEBUG
VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___dump_triggers__act(const ::VlUnpacked<::QData/*63:0*/, 1> &triggers, const ::std::string &tag);
#endif  // VL_DEBUG

VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__act(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__act\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
#ifdef VL_DEBUG
    VResourceBoard___05Fb67b53f72221a4f3___024root___dump_triggers__act(vlSelfRef.__VactTriggered, "act"s);
#endif
}

VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__nba(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__nba\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
#ifdef VL_DEBUG
    VResourceBoard___05Fb67b53f72221a4f3___024root___dump_triggers__act(vlSelfRef.__VnbaTriggered, "nba"s);
#endif
}

VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__obs(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__obs\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
}

VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__react(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__react\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
}

VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_final(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_final\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
}

#ifdef VL_DEBUG
VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___dump_triggers__stl(const ::VlUnpacked<::QData/*63:0*/, 1> &triggers, const ::std::string &tag) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___dump_triggers__stl\n"); );
    // Body
    if ((1U & (~ (::IData)(VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_anySet__stl(triggers))))) {
        VL_DBG_MSGS("         No '" + tag + "' region triggers active\n");
    }
    if ((1U & (::IData)(triggers[0U]))) {
        VL_DBG_MSGS("         '" + tag + "' region trigger index 0 is active: Internal 'stl' trigger - first iteration\n");
    }
}
#endif  // VL_DEBUG

VL_ATTR_COLD bool VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_anySet__stl(const ::VlUnpacked<::QData/*63:0*/, 1> &in) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_anySet__stl\n"); );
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

VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___stl_comb__TOP__0(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___stl_comb__TOP__0\n"); );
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
    vlSelfRef.__VprimaryPorts.busy = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__busy_r;
    vlSelfRef.__VprimaryPorts.query_available = (0U 
                                                 == 
                                                 ((::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__busy_r) 
                                                  & (::IData)(vlSelfRef.__VprimaryPorts.query_mask)));
    vlSelfRef.__VprimaryPorts.slot_empty[0U] = (1U 
                                                & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__0__KET__)));
    vlSelfRef.__VprimaryPorts.slot_empty[1U] = (1U 
                                                & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__1__KET__)));
    vlSelfRef.__VprimaryPorts.slot_empty[2U] = (1U 
                                                & (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__2__KET__)));
    vlSelfRef.__VprimaryPorts.slot_valid[0U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__0__KET__;
    vlSelfRef.__VprimaryPorts.slot_valid[1U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__1__KET__;
    vlSelfRef.__VprimaryPorts.slot_valid[2U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__2__KET__;
    vlSelfRef.__VprimaryPorts.slot_granted[0U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__0__KET__;
    vlSelfRef.__VprimaryPorts.slot_granted[1U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__1__KET__;
    vlSelfRef.__VprimaryPorts.slot_granted[2U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__2__KET__;
    vlSelfRef.__VprimaryPorts.slot_mask[0U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__0__KET__;
    vlSelfRef.__VprimaryPorts.slot_mask[1U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__1__KET__;
    vlSelfRef.__VprimaryPorts.slot_mask[2U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__2__KET__;
    vlSelfRef.__VprimaryPorts.slot_id[0U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__0__KET__;
    vlSelfRef.__VprimaryPorts.slot_id[1U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__1__KET__;
    vlSelfRef.__VprimaryPorts.slot_id[2U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__2__KET__;
    vlSelfRef.__VprimaryPorts.slot_epoch[0U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__0__KET__;
    vlSelfRef.__VprimaryPorts.slot_epoch[1U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__1__KET__;
    vlSelfRef.__VprimaryPorts.slot_epoch[2U] = vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__2__KET__;
    vlSelfRef.__VprimaryPorts.free = (0x0000000fU & 
                                      (~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__busy_r)));
    vlSelfRef.__VprimaryPorts.slot_waiting[0U] = ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__0__KET__)) 
                                                  & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__0__KET__));
    vlSelfRef.__VprimaryPorts.slot_waiting[1U] = ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__1__KET__)) 
                                                  & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__1__KET__));
    vlSelfRef.__VprimaryPorts.slot_waiting[2U] = ((~ (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__2__KET__)) 
                                                  & (::IData)(vlSelfRef.ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__2__KET__));
    vlSelfRef.__VprimaryPorts.req_invalid = ((::IData)(vlSelfRef.__VprimaryPorts.req_valid) 
                                             & (0U 
                                                == (::IData)(vlSelfRef.__VprimaryPorts.req_mask)));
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

bool VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_anySet__ico(const ::VlUnpacked<::QData/*63:0*/, 2> &in);

#ifdef VL_DEBUG
VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___dump_triggers__ico(const ::VlUnpacked<::QData/*63:0*/, 2> &triggers, const ::std::string &tag) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___dump_triggers__ico\n"); );
    // Body
    if ((1U & (~ (::IData)(VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_anySet__ico(triggers))))) {
        VL_DBG_MSGS("         No '" + tag + "' region triggers active\n");
    }
    if ((1U & (::IData)(triggers[0U]))) {
        VL_DBG_MSGS("         '" + tag + "' region trigger index 0 is active: @( clk)\n");
    }
    if ((1U & (::IData)((triggers[0U] >> 1U)))) {
        VL_DBG_MSGS("         '" + tag + "' region trigger index 1 is active: @( done_epoch)\n");
    }
    if ((1U & (::IData)((triggers[0U] >> 2U)))) {
        VL_DBG_MSGS("         '" + tag + "' region trigger index 2 is active: @( done_id)\n");
    }
    if ((1U & (::IData)((triggers[0U] >> 3U)))) {
        VL_DBG_MSGS("         '" + tag + "' region trigger index 3 is active: @( done_slot)\n");
    }
    if ((1U & (::IData)((triggers[0U] >> 4U)))) {
        VL_DBG_MSGS("         '" + tag + "' region trigger index 4 is active: @( done_valid)\n");
    }
    if ((1U & (::IData)((triggers[0U] >> 5U)))) {
        VL_DBG_MSGS("         '" + tag + "' region trigger index 5 is active: @( query_mask)\n");
    }
    if ((1U & (::IData)((triggers[0U] >> 6U)))) {
        VL_DBG_MSGS("         '" + tag + "' region trigger index 6 is active: @( req_id)\n");
    }
    if ((1U & (::IData)((triggers[0U] >> 7U)))) {
        VL_DBG_MSGS("         '" + tag + "' region trigger index 7 is active: @( req_mask)\n");
    }
    if ((1U & (::IData)((triggers[0U] >> 8U)))) {
        VL_DBG_MSGS("         '" + tag + "' region trigger index 8 is active: @( req_valid)\n");
    }
    if ((1U & (::IData)((triggers[0U] >> 9U)))) {
        VL_DBG_MSGS("         '" + tag + "' region trigger index 9 is active: @( reset)\n");
    }
    if ((1U & (::IData)(triggers[1U]))) {
        VL_DBG_MSGS("         '" + tag + "' region trigger index 64 is active: Internal 'ico' trigger - first iteration\n");
    }
}
#endif  // VL_DEBUG

bool VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_anySet__act(const ::VlUnpacked<::QData/*63:0*/, 1> &in);

#ifdef VL_DEBUG
VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___dump_triggers__act(const ::VlUnpacked<::QData/*63:0*/, 1> &triggers, const ::std::string &tag) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___dump_triggers__act\n"); );
    // Body
    if ((1U & (~ (::IData)(VResourceBoard___05Fb67b53f72221a4f3___024root___trigger_anySet__act(triggers))))) {
        VL_DBG_MSGS("         No '" + tag + "' region triggers active\n");
    }
    if ((1U & (::IData)(triggers[0U]))) {
        VL_DBG_MSGS("         '" + tag + "' region trigger index 0 is active: @(posedge clk)\n");
    }
}
#endif  // VL_DEBUG

VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___ctor_var_reset(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    VResourceBoard___05Fb67b53f72221a4f3___024root___ctor_var_reset\n"); );
    VResourceBoard___05Fb67b53f72221a4f3__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    const uint64_t __VscopeHash = VL_MURMUR64_HASH(vlSelf->vlNamep);
    vlSelf->__VprimaryPorts.busy = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 6386567572483775230ull);
    vlSelf->__VprimaryPorts.clk = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 16707436170211756652ull);
    vlSelf->__VprimaryPorts.done_drop = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 2467785509970692126ull);
    vlSelf->__VprimaryPorts.done_epoch = VL_SCOPED_RAND_RESET_I(10, __VscopeHash, 10975724011490918570ull);
    vlSelf->__VprimaryPorts.done_id = VL_SCOPED_RAND_RESET_I(3, __VscopeHash, 9527643419374237415ull);
    vlSelf->__VprimaryPorts.done_ok = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 68921877343428351ull);
    vlSelf->__VprimaryPorts.done_slot = VL_SCOPED_RAND_RESET_I(2, __VscopeHash, 8523463948601674019ull);
    vlSelf->__VprimaryPorts.done_valid = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 14041563275092647750ull);
    vlSelf->__VprimaryPorts.free = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 1144256295085312092ull);
    vlSelf->__VprimaryPorts.grant_all_mask = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 9066609575788710936ull);
    vlSelf->__VprimaryPorts.grant_any = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 11131014635462961166ull);
    vlSelf->__VprimaryPorts.grant_epoch[0] = VL_SCOPED_RAND_RESET_I(10, __VscopeHash, 2681336507337240847ull);
    VL_UNPACKED_FILL(vlSelf->__VprimaryPorts.grant_epoch.data(), sizeof(vlSelf->__VprimaryPorts.grant_epoch[0]), 3);
    vlSelf->__VprimaryPorts.grant_id[0] = VL_SCOPED_RAND_RESET_I(3, __VscopeHash, 12068297226462965252ull);
    VL_UNPACKED_FILL(vlSelf->__VprimaryPorts.grant_id.data(), sizeof(vlSelf->__VprimaryPorts.grant_id[0]), 3);
    vlSelf->__VprimaryPorts.grant_mask[0] = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 12567401345678014824ull);
    VL_UNPACKED_FILL(vlSelf->__VprimaryPorts.grant_mask.data(), sizeof(vlSelf->__VprimaryPorts.grant_mask[0]), 3);
    vlSelf->__VprimaryPorts.grant_valid[0] = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 13526804512904818558ull);
    VL_UNPACKED_FILL(vlSelf->__VprimaryPorts.grant_valid.data(), sizeof(vlSelf->__VprimaryPorts.grant_valid[0]), 3);
    vlSelf->__VprimaryPorts.query_available = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 2914720391364682064ull);
    vlSelf->__VprimaryPorts.query_free = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 5208803915360620965ull);
    vlSelf->__VprimaryPorts.query_mask = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 1015506019806292818ull);
    vlSelf->__VprimaryPorts.req_accept = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 6092005186305047197ull);
    vlSelf->__VprimaryPorts.req_failed = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 15935848459595273676ull);
    vlSelf->__VprimaryPorts.req_grant_mask = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 12136479214130789301ull);
    vlSelf->__VprimaryPorts.req_granted = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 12233276860277193361ull);
    vlSelf->__VprimaryPorts.req_id = VL_SCOPED_RAND_RESET_I(3, __VscopeHash, 16831241311484204812ull);
    vlSelf->__VprimaryPorts.req_invalid = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 11493026924779022915ull);
    vlSelf->__VprimaryPorts.req_mask = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 11275620668517731339ull);
    vlSelf->__VprimaryPorts.req_ready = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 16539944981316001420ull);
    vlSelf->__VprimaryPorts.req_slot = VL_SCOPED_RAND_RESET_I(2, __VscopeHash, 8264275176820378385ull);
    vlSelf->__VprimaryPorts.req_status = VL_SCOPED_RAND_RESET_I(2, __VscopeHash, 13897331862070782098ull);
    vlSelf->__VprimaryPorts.req_valid = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 12465084953323796564ull);
    vlSelf->__VprimaryPorts.req_waiting = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 5594408399915479148ull);
    vlSelf->__VprimaryPorts.reset = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 9928399931838511862ull);
    vlSelf->__VprimaryPorts.slot_empty[0] = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 17114798421892034038ull);
    VL_UNPACKED_FILL(vlSelf->__VprimaryPorts.slot_empty.data(), sizeof(vlSelf->__VprimaryPorts.slot_empty[0]), 3);
    vlSelf->__VprimaryPorts.slot_epoch[0] = VL_SCOPED_RAND_RESET_I(10, __VscopeHash, 17907847230737950545ull);
    VL_UNPACKED_FILL(vlSelf->__VprimaryPorts.slot_epoch.data(), sizeof(vlSelf->__VprimaryPorts.slot_epoch[0]), 3);
    vlSelf->__VprimaryPorts.slot_granted[0] = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 4540649906219534185ull);
    VL_UNPACKED_FILL(vlSelf->__VprimaryPorts.slot_granted.data(), sizeof(vlSelf->__VprimaryPorts.slot_granted[0]), 3);
    vlSelf->__VprimaryPorts.slot_id[0] = VL_SCOPED_RAND_RESET_I(3, __VscopeHash, 2591042293477078714ull);
    VL_UNPACKED_FILL(vlSelf->__VprimaryPorts.slot_id.data(), sizeof(vlSelf->__VprimaryPorts.slot_id[0]), 3);
    vlSelf->__VprimaryPorts.slot_mask[0] = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 1800598084764408971ull);
    VL_UNPACKED_FILL(vlSelf->__VprimaryPorts.slot_mask.data(), sizeof(vlSelf->__VprimaryPorts.slot_mask[0]), 3);
    vlSelf->__VprimaryPorts.slot_valid[0] = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 1010482398075811156ull);
    VL_UNPACKED_FILL(vlSelf->__VprimaryPorts.slot_valid.data(), sizeof(vlSelf->__VprimaryPorts.slot_valid[0]), 3);
    vlSelf->__VprimaryPorts.slot_waiting[0] = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 4156608017669768743ull);
    VL_UNPACKED_FILL(vlSelf->__VprimaryPorts.slot_waiting.data(), sizeof(vlSelf->__VprimaryPorts.slot_waiting[0]), 3);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__busy_r = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 14602759758286311048ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__0__KET__ = VL_SCOPED_RAND_RESET_I(3, __VscopeHash, 8957395085100585560ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__1__KET__ = VL_SCOPED_RAND_RESET_I(3, __VscopeHash, 13496791853143646958ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__2__KET__ = VL_SCOPED_RAND_RESET_I(3, __VscopeHash, 11944182341190535659ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__ = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 14299723437440749581ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__1__KET__ = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 12072213235037214167ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__2__KET__ = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 12965749861120178685ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__0__KET__ = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 5520466307848015401ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__1__KET__ = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 7870004795121975322ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__2__KET__ = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 17386260151470378110ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__effective_busy = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 16065069446901348129ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__0__KET__ = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 10647863364591588318ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__1__KET__ = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 13708561639541326957ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__2__KET__ = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 2796136891701583535ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__0__KET__ = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 7520191995287028821ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__1__KET__ = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 8876343461889723773ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__2__KET__ = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 12513026136567746985ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__released_mask = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 11569852366435239335ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__0__KET__ = VL_SCOPED_RAND_RESET_I(10, __VscopeHash, 6491989625252120944ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__1__KET__ = VL_SCOPED_RAND_RESET_I(10, __VscopeHash, 4677285755117604275ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__2__KET__ = VL_SCOPED_RAND_RESET_I(10, __VscopeHash, 1480314793252876340ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__0__KET__ = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 9705633142682934693ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__1__KET__ = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 182196473813837882ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__2__KET__ = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 4254888999684364629ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__0__KET__ = VL_SCOPED_RAND_RESET_I(3, __VscopeHash, 4793174383794795978ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__1__KET__ = VL_SCOPED_RAND_RESET_I(3, __VscopeHash, 4597735089301855524ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__2__KET__ = VL_SCOPED_RAND_RESET_I(3, __VscopeHash, 5537967205481867296ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__0__KET__ = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 794695189318950103ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__1__KET__ = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 17770858301130658392ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__2__KET__ = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 5073259445811092238ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__0__KET__ = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 9201360496145849846ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__1__KET__ = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 17351029799840628210ull);
    vlSelf->ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__2__KET__ = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 14084614932082614430ull);
    vlSelf->__Vdfg_Regularize_673 = 0;
    vlSelf->__Vdfg_Regularize_686 = 0;
    vlSelf->__Vdfg_Regularize_693 = 0;
    vlSelf->__VstlTriggered[0] = 0;
    VL_UNPACKED_FILL(vlSelf->__VstlTriggered.data(), sizeof(vlSelf->__VstlTriggered[0]), 1);
    vlSelf->__VicoTriggered[0] = 0;
    VL_UNPACKED_FILL(vlSelf->__VicoTriggered.data(), sizeof(vlSelf->__VicoTriggered[0]), 2);
    vlSelf->__Vtrigprevexpr___TOP__clk__0 = 0;
    vlSelf->__Vtrigprevexpr___TOP__done_epoch__0 = 0;
    vlSelf->__Vtrigprevexpr___TOP__done_id__0 = 0;
    vlSelf->__Vtrigprevexpr___TOP__done_slot__0 = 0;
    vlSelf->__Vtrigprevexpr___TOP__done_valid__0 = 0;
    vlSelf->__Vtrigprevexpr___TOP__query_mask__0 = 0;
    vlSelf->__Vtrigprevexpr___TOP__req_id__0 = 0;
    vlSelf->__Vtrigprevexpr___TOP__req_mask__0 = 0;
    vlSelf->__Vtrigprevexpr___TOP__req_valid__0 = 0;
    vlSelf->__Vtrigprevexpr___TOP__reset__0 = 0;
    vlSelf->__VactTriggered[0] = 0;
    VL_UNPACKED_FILL(vlSelf->__VactTriggered.data(), sizeof(vlSelf->__VactTriggered[0]), 1);
    vlSelf->__Vtrigprevexpr___TOP__clk__1 = 0;
    vlSelf->__VnbaTriggered[0] = 0;
    VL_UNPACKED_FILL(vlSelf->__VnbaTriggered.data(), sizeof(vlSelf->__VnbaTriggered[0]), 1);
}
