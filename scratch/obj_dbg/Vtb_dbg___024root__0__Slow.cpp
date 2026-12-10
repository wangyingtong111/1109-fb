// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Design implementation internals
// See Vtb_dbg.h for the primary calling header

#include "Vtb_dbg__pch.h"

VL_ATTR_COLD void Vtb_dbg___024root___eval_static(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___eval_static\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    vlSelfRef.__Vactivity.fill(1U);
    {
        // Body
        // Inlined CFunc: _eval_static__TOP
        vlSelfRef.tb_dbg__DOT__clk = 0U;
        vlSelfRef.tb_dbg__DOT__rst = 1U;
        vlSelfRef.tb_dbg__DOT__awprot = 0U;
        vlSelfRef.tb_dbg__DOT__awvalid = 0U;
        vlSelfRef.tb_dbg__DOT__wdata = 0U;
        vlSelfRef.tb_dbg__DOT__wstrb = 0x0fU;
        vlSelfRef.tb_dbg__DOT__wvalid = 0U;
        vlSelfRef.tb_dbg__DOT__bready = 1U;
        vlSelfRef.tb_dbg__DOT__arprot = 0U;
        vlSelfRef.tb_dbg__DOT__arvalid = 0U;
        vlSelfRef.tb_dbg__DOT__rready = 0U;
        vlSelfRef.tb_dbg__DOT__cycle = 0U;
    }
    vlSelfRef.__Vtrigprevexpr___TOP__tb_dbg__DOT__clk__0 = 0U;
}

#ifdef VL_DEBUG
VL_ATTR_COLD void Vtb_dbg___024root___dump_triggers__stl(const ::VlUnpacked<::QData/*63:0*/, 1> &triggers, const ::std::string &tag);
#endif  // VL_DEBUG
VL_ATTR_COLD bool Vtb_dbg___024root___trigger_anySet__stl(const ::VlUnpacked<::QData/*63:0*/, 1> &in);
VL_ATTR_COLD void Vtb_dbg___024root___stl_comb__TOP__0(Vtb_dbg___024root* vlSelf);

VL_ATTR_COLD bool Vtb_dbg___024root___eval_stl(Vtb_dbg___024root* vlSelf, ::CData/*0:0*/ firstIteration) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___eval_stl\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Locals
    ::CData/*0:0*/ __VstlExecute;
    // Body
    vlSelfRef.__VstlTriggered[0U] = ((0xfffffffffffffffeULL 
                                      & vlSelfRef.__VstlTriggered[0U]) 
                                     | (::IData)((::IData)(firstIteration)));
#ifdef VL_DEBUG
    if (VL_UNLIKELY(vlSymsp->_vm_contextp__->debug())) {
        Vtb_dbg___024root___dump_triggers__stl(vlSelfRef.__VstlTriggered, "stl"s);
    }
#endif
    __VstlExecute = Vtb_dbg___024root___trigger_anySet__stl(vlSelfRef.__VstlTriggered);
    if (__VstlExecute) {
        {
            // Body
            // Inlined CFunc: _eval_body__stl
            if ((((1ULL & vlSelfRef.__VstlTriggered[0U])) != 0ULL)) {
                vlSelfRef.__Vactivity.fill(1U);
                Vtb_dbg___024root___stl_comb__TOP__0(vlSelf);
            }
        }
    }
    return (__VstlExecute);
}

VL_ATTR_COLD void Vtb_dbg___024root___eval_dump_triggers__stl(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___eval_dump_triggers__stl\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
#ifdef VL_DEBUG
    Vtb_dbg___024root___dump_triggers__stl(vlSelfRef.__VstlTriggered, "stl"s);
#endif
}

#ifdef VL_DEBUG
VL_ATTR_COLD void Vtb_dbg___024root___dump_triggers__ico(const ::VlUnpacked<::QData/*63:0*/, 1> &triggers, const ::std::string &tag);
#endif  // VL_DEBUG

VL_ATTR_COLD void Vtb_dbg___024root___eval_dump_triggers__ico(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___eval_dump_triggers__ico\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
#ifdef VL_DEBUG
    Vtb_dbg___024root___dump_triggers__ico(vlSelfRef.__VicoTriggered, "ico"s);
#endif
}

#ifdef VL_DEBUG
VL_ATTR_COLD void Vtb_dbg___024root___dump_triggers__act(const ::VlUnpacked<::QData/*63:0*/, 1> &triggers, const ::std::string &tag);
#endif  // VL_DEBUG

VL_ATTR_COLD void Vtb_dbg___024root___eval_dump_triggers__act(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___eval_dump_triggers__act\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
#ifdef VL_DEBUG
    Vtb_dbg___024root___dump_triggers__act(vlSelfRef.__VactTriggered, "act"s);
#endif
}

VL_ATTR_COLD void Vtb_dbg___024root___eval_dump_triggers__nba(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___eval_dump_triggers__nba\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
#ifdef VL_DEBUG
    Vtb_dbg___024root___dump_triggers__act(vlSelfRef.__VnbaTriggered, "nba"s);
#endif
}

VL_ATTR_COLD void Vtb_dbg___024root___eval_dump_triggers__obs(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___eval_dump_triggers__obs\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
}

VL_ATTR_COLD void Vtb_dbg___024root___eval_dump_triggers__react(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___eval_dump_triggers__react\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
}

VL_ATTR_COLD void Vtb_dbg___024root___eval_final(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___eval_final\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
}

#ifdef VL_DEBUG
VL_ATTR_COLD void Vtb_dbg___024root___dump_triggers__stl(const ::VlUnpacked<::QData/*63:0*/, 1> &triggers, const ::std::string &tag) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___dump_triggers__stl\n"); );
    // Body
    if ((1U & (~ (::IData)(Vtb_dbg___024root___trigger_anySet__stl(triggers))))) {
        VL_DBG_MSGS("         No '" + tag + "' region triggers active\n");
    }
    if ((1U & (::IData)(triggers[0U]))) {
        VL_DBG_MSGS("         '" + tag + "' region trigger index 0 is active: Internal 'stl' trigger - first iteration\n");
    }
}
#endif  // VL_DEBUG

VL_ATTR_COLD bool Vtb_dbg___024root___trigger_anySet__stl(const ::VlUnpacked<::QData/*63:0*/, 1> &in) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___trigger_anySet__stl\n"); );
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

VL_ATTR_COLD void Vtb_dbg___024root___stl_comb__TOP__0(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___stl_comb__TOP__0\n"); );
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
    vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_stall_wr 
        = (1U & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__cpuif_req_stall_sr));
    vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_rdata = vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata
        [(3U & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_rptr))];
    vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_bresp = 
        (2U & (- (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_err
                           [(3U & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_rptr))])));
    vlSelfRef.tb_dbg__DOT__dut__DOT__readback_data 
        = vlSelfRef.tb_dbg__DOT__dut__DOT__readback_data_rt
        [(1U & ((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__readback_addr_rt) 
                >> 3U))];
    vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__side_effect__DOT____PVT__consume.__PVT__value 
        = vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__side_effect__DOT____PVT__consume__DOT____PVT__value;
    vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__data__DOT____PVT__value.__PVT__value 
        = vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__data__DOT____PVT__value__DOT____PVT__value;
    vlSelfRef.__Vdfg_Regularize_320 = ((::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_wptr) 
                                       != (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_rptr));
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
    vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__side_effect.__PVT__consume 
        = vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__side_effect__DOT____PVT__consume;
    vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__data.__PVT__value 
        = vlSelfRef.tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__data__DOT____PVT__value;
    vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_rvalid 
        = ((~ (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr
                        [(3U & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_rptr))])) 
           & (::IData)(vlSelfRef.__Vdfg_Regularize_320));
    vlSelfRef.tb_dbg__DOT__dut__DOT__s_axil_bvalid 
        = (vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr
           [(3U & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_rptr))] 
           & (::IData)(vlSelfRef.__Vdfg_Regularize_320));
    vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_acked 
        = ((vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr
            [(3U & (::IData)(vlSelfRef.tb_dbg__DOT__dut__DOT__axil_resp_rptr))]
             ? (::IData)(vlSelfRef.tb_dbg__DOT__bready)
             : (::IData)(vlSelfRef.tb_dbg__DOT__rready)) 
           & (::IData)(vlSelfRef.__Vdfg_Regularize_320));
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

bool Vtb_dbg___024root___trigger_anySet__ico(const ::VlUnpacked<::QData/*63:0*/, 1> &in);

#ifdef VL_DEBUG
VL_ATTR_COLD void Vtb_dbg___024root___dump_triggers__ico(const ::VlUnpacked<::QData/*63:0*/, 1> &triggers, const ::std::string &tag) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___dump_triggers__ico\n"); );
    // Body
    if ((1U & (~ (::IData)(Vtb_dbg___024root___trigger_anySet__ico(triggers))))) {
        VL_DBG_MSGS("         No '" + tag + "' region triggers active\n");
    }
    if ((1U & (::IData)(triggers[0U]))) {
        VL_DBG_MSGS("         '" + tag + "' region trigger index 0 is active: Internal 'ico' trigger - first iteration\n");
    }
}
#endif  // VL_DEBUG

bool Vtb_dbg___024root___trigger_anySet__act(const ::VlUnpacked<::QData/*63:0*/, 1> &in);

#ifdef VL_DEBUG
VL_ATTR_COLD void Vtb_dbg___024root___dump_triggers__act(const ::VlUnpacked<::QData/*63:0*/, 1> &triggers, const ::std::string &tag) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___dump_triggers__act\n"); );
    // Body
    if ((1U & (~ (::IData)(Vtb_dbg___024root___trigger_anySet__act(triggers))))) {
        VL_DBG_MSGS("         No '" + tag + "' region triggers active\n");
    }
    if ((1U & (::IData)(triggers[0U]))) {
        VL_DBG_MSGS("         '" + tag + "' region trigger index 0 is active: @(posedge tb_dbg.clk)\n");
    }
    if ((1U & (::IData)((triggers[0U] >> 1U)))) {
        VL_DBG_MSGS("         '" + tag + "' region trigger index 1 is active: @(negedge tb_dbg.clk)\n");
    }
    if ((1U & (::IData)((triggers[0U] >> 2U)))) {
        VL_DBG_MSGS("         '" + tag + "' region trigger index 2 is active: @([true] __VdlySched.awaitingCurrentTime())\n");
    }
}
#endif  // VL_DEBUG

VL_ATTR_COLD void Vtb_dbg___024root___ctor_var_reset(Vtb_dbg___024root* vlSelf) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_dbg___024root___ctor_var_reset\n"); );
    Vtb_dbg__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    const uint64_t __VscopeHash = VL_MURMUR64_HASH(vlSelf->vlNamep);
    vlSelf->tb_dbg__DOT__awaddr = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 3433555754759412940ull);
    vlSelf->tb_dbg__DOT__araddr = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 13467857372060225735ull);
    vlSelf->tb_dbg__DOT__dut__DOT__s_axil_awready = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 10286696956836734531ull);
    vlSelf->tb_dbg__DOT__dut__DOT__s_axil_wready = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 4693528671015378305ull);
    vlSelf->tb_dbg__DOT__dut__DOT__s_axil_bvalid = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 9770438641700331287ull);
    vlSelf->tb_dbg__DOT__dut__DOT__s_axil_bresp = VL_SCOPED_RAND_RESET_I(2, __VscopeHash, 18278497417975346041ull);
    vlSelf->tb_dbg__DOT__dut__DOT__s_axil_arready = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 9674920116620954486ull);
    vlSelf->tb_dbg__DOT__dut__DOT__s_axil_rvalid = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 10929771558302578998ull);
    vlSelf->tb_dbg__DOT__dut__DOT__s_axil_rdata = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 14626991821341983881ull);
    vlSelf->tb_dbg__DOT__dut__DOT__cpuif_req = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 17618131513649895128ull);
    vlSelf->tb_dbg__DOT__dut__DOT__cpuif_req_is_wr = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 2763657800227682450ull);
    vlSelf->tb_dbg__DOT__dut__DOT__cpuif_addr = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 3744052009240116094ull);
    vlSelf->tb_dbg__DOT__dut__DOT__cpuif_wr_biten = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 15578259347356952542ull);
    vlSelf->tb_dbg__DOT__dut__DOT__cpuif_req_stall_wr = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 10601772044744969221ull);
    vlSelf->tb_dbg__DOT__dut__DOT__cpuif_rd_ack = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 2849851372472231844ull);
    vlSelf->tb_dbg__DOT__dut__DOT__cpuif_rd_err = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 15699233037463495315ull);
    vlSelf->tb_dbg__DOT__dut__DOT__cpuif_rd_data = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 16226117049120169784ull);
    vlSelf->tb_dbg__DOT__dut__DOT__cpuif_wr_ack = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 12406306648394845904ull);
    vlSelf->tb_dbg__DOT__dut__DOT__axil_n_in_flight = VL_SCOPED_RAND_RESET_I(3, __VscopeHash, 8599992933353272016ull);
    vlSelf->tb_dbg__DOT__dut__DOT__axil_prev_was_rd = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 5617140993073760982ull);
    vlSelf->tb_dbg__DOT__dut__DOT__axil_arvalid = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 616315104608144505ull);
    vlSelf->tb_dbg__DOT__dut__DOT__axil_araddr = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 10963875878938056850ull);
    vlSelf->tb_dbg__DOT__dut__DOT__axil_ar_accept = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 3601150556737212550ull);
    vlSelf->tb_dbg__DOT__dut__DOT__axil_awvalid = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 9861028918574256166ull);
    vlSelf->tb_dbg__DOT__dut__DOT__axil_awaddr = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 510564635508016674ull);
    vlSelf->tb_dbg__DOT__dut__DOT__axil_wvalid = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 7226544527385313663ull);
    vlSelf->tb_dbg__DOT__dut__DOT__axil_wdata = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 12684315340792680272ull);
    vlSelf->tb_dbg__DOT__dut__DOT__axil_wstrb = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 1365863384301285269ull);
    vlSelf->tb_dbg__DOT__dut__DOT__axil_aw_accept = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 4491252287993254097ull);
    vlSelf->tb_dbg__DOT__dut__DOT__axil_resp_acked = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 15012521475276154412ull);
    vlSelf->tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr[0] = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 2745097297052393858ull);
    VL_UNPACKED_FILL(vlSelf->tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr.data(), sizeof(vlSelf->tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr[0]), 4);
    vlSelf->tb_dbg__DOT__dut__DOT__axil_resp_buffer_err[0] = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 6568317031599468988ull);
    VL_UNPACKED_FILL(vlSelf->tb_dbg__DOT__dut__DOT__axil_resp_buffer_err.data(), sizeof(vlSelf->tb_dbg__DOT__dut__DOT__axil_resp_buffer_err[0]), 4);
    vlSelf->tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata[0] = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 8819422464071071389ull);
    VL_UNPACKED_FILL(vlSelf->tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata.data(), sizeof(vlSelf->tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata[0]), 4);
    vlSelf->tb_dbg__DOT__dut__DOT__axil_resp_wptr = VL_SCOPED_RAND_RESET_I(3, __VscopeHash, 10580569703389086280ull);
    vlSelf->tb_dbg__DOT__dut__DOT__axil_resp_rptr = VL_SCOPED_RAND_RESET_I(3, __VscopeHash, 6743050014876150737ull);
    vlSelf->tb_dbg__DOT__dut__DOT__cpuif_req_masked = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 5913195971418502625ull);
    vlSelf->tb_dbg__DOT__dut__DOT__cpuif_req_stall_sr = VL_SCOPED_RAND_RESET_I(2, __VscopeHash, 17163863228775568928ull);
    vlSelf->tb_dbg__DOT__dut__DOT__decoded_reg_strb.__PVT__data = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 13100141687400174175ull);
    vlSelf->tb_dbg__DOT__dut__DOT__decoded_reg_strb.__PVT__side_effect = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 13100141687400174175ull);
    vlSelf->tb_dbg__DOT__dut__DOT__decoded_reg_strb.__PVT__readonly_reg = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 13100141687400174175ull);
    vlSelf->tb_dbg__DOT__dut__DOT__decoded_err = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 13057331145674742649ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__side_effect__DOT____PVT__consume__DOT____PVT__load_next = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 8958468181194879579ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__side_effect__DOT____PVT__consume__DOT____PVT__next = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 3720479048309088576ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__side_effect__DOT____PVT__consume.__PVT__next = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 9285190888902867439ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__side_effect__DOT____PVT__consume.__PVT__load_next = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 9285190888902867439ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__side_effect.__PVT__consume.__PVT__next = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 16034418152085144111ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__side_effect.__PVT__consume.__PVT__load_next = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 16034418152085144111ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data__DOT____PVT__value__DOT____PVT__load_next = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 8998041259485209003ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data__DOT____PVT__value__DOT____PVT__next = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 10493605647999125362ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data__DOT____PVT__value.__PVT__next = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 2375514506090931330ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data__DOT____PVT__value.__PVT__load_next = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 2375514506090931330ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data.__PVT__value.__PVT__next = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 5764165053760532082ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data.__PVT__value.__PVT__load_next = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 5764165053760532082ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_combo.__PVT__data.__PVT__value.__PVT__next = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 205867065568528555ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_combo.__PVT__data.__PVT__value.__PVT__load_next = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 205867065568528555ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_combo.__PVT__side_effect.__PVT__consume.__PVT__next = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 205867065568528555ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_combo.__PVT__side_effect.__PVT__consume.__PVT__load_next = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 205867065568528555ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__side_effect__DOT____PVT__consume__DOT____PVT__value = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 3742571852383969002ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__side_effect__DOT____PVT__consume.__PVT__value = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 16226015836945404414ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__side_effect.__PVT__consume.__PVT__value = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 17341458097283494883ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__data__DOT____PVT__value__DOT____PVT__value = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 15701864778482647617ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__data__DOT____PVT__value.__PVT__value = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 2282073378801554942ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__data.__PVT__value.__PVT__value = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 6526322373581578708ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_storage.__PVT__data.__PVT__value.__PVT__value = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 5214052768491839887ull);
    vlSelf->tb_dbg__DOT__dut__DOT__field_storage.__PVT__side_effect.__PVT__consume.__PVT__value = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 5214052768491839887ull);
    vlSelf->tb_dbg__DOT__dut__DOT__readback_data = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 10743826211569207107ull);
    vlSelf->tb_dbg__DOT__dut__DOT__readback_data_rt_c[0] = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 6451699955037528664ull);
    VL_UNPACKED_FILL(vlSelf->tb_dbg__DOT__dut__DOT__readback_data_rt_c.data(), sizeof(vlSelf->tb_dbg__DOT__dut__DOT__readback_data_rt_c[0]), 2);
    vlSelf->tb_dbg__DOT__dut__DOT__readback_data_rt[0] = VL_SCOPED_RAND_RESET_I(32, __VscopeHash, 6638763142758709751ull);
    VL_UNPACKED_FILL(vlSelf->tb_dbg__DOT__dut__DOT__readback_data_rt.data(), sizeof(vlSelf->tb_dbg__DOT__dut__DOT__readback_data_rt[0]), 2);
    vlSelf->tb_dbg__DOT__dut__DOT__readback_done_rt = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 16838199635555343626ull);
    vlSelf->tb_dbg__DOT__dut__DOT__readback_err_rt = VL_SCOPED_RAND_RESET_I(1, __VscopeHash, 13396522530175057181ull);
    vlSelf->tb_dbg__DOT__dut__DOT__readback_addr_rt = VL_SCOPED_RAND_RESET_I(4, __VscopeHash, 7145745711645836697ull);
    vlSelf->__Vdfg_Regularize_320 = 0;
    vlSelf->__VstlTriggered[0] = 0;
    VL_UNPACKED_FILL(vlSelf->__VstlTriggered.data(), sizeof(vlSelf->__VstlTriggered[0]), 1);
    vlSelf->__VicoTriggered[0] = 0;
    VL_UNPACKED_FILL(vlSelf->__VicoTriggered.data(), sizeof(vlSelf->__VicoTriggered[0]), 1);
    vlSelf->__VactTriggered[0] = 0;
    VL_UNPACKED_FILL(vlSelf->__VactTriggered.data(), sizeof(vlSelf->__VactTriggered[0]), 1);
    vlSelf->__VactTriggeredAcc[0] = 0;
    VL_UNPACKED_FILL(vlSelf->__VactTriggeredAcc.data(), sizeof(vlSelf->__VactTriggeredAcc[0]), 1);
    vlSelf->__Vtrigprevexpr___TOP__tb_dbg__DOT__clk__0 = 0;
    vlSelf->__VnbaTriggered[0] = 0;
    VL_UNPACKED_FILL(vlSelf->__VnbaTriggered.data(), sizeof(vlSelf->__VnbaTriggered[0]), 1);
    vlSelf->__Vactivity[0] = 0;
    VL_UNPACKED_FILL(vlSelf->__Vactivity.data(), sizeof(vlSelf->__Vactivity[0]), 8);
}
