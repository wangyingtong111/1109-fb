// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Design internal header
// See VResourceBoard___05Fb67b53f72221a4f3.h for the primary calling header

#ifndef VERILATED_VRESOURCEBOARD___05FB67B53F72221A4F3___024ROOT_H_
#define VERILATED_VRESOURCEBOARD___05FB67B53F72221A4F3___024ROOT_H_  // guard

#include "verilated.h"


class VResourceBoard___05Fb67b53f72221a4f3__Syms;

class alignas(VL_CACHE_LINE_BYTES) VResourceBoard___05Fb67b53f72221a4f3___024root final {
  public:

    // TOP LEVEL PORTS
    union {
        struct {
            VL_OUT8(busy,3,0);
            VL_IN8(clk,0,0);
            VL_OUT8(done_drop,0,0);
            VL_IN16(done_epoch,9,0);
            VL_IN8(done_id,2,0);
            VL_OUT8(done_ok,0,0);
            VL_IN8(done_slot,1,0);
            VL_IN8(done_valid,0,0);
            VL_OUT8(free,3,0);
            VL_OUT8(grant_all_mask,3,0);
            VL_OUT8(grant_any,0,0);
            ::VlUnpacked<::SData/*9:0*/, 3> grant_epoch;
            ::VlUnpacked<::CData/*2:0*/, 3> grant_id;
            ::VlUnpacked<::CData/*3:0*/, 3> grant_mask;
            ::VlUnpacked<::CData/*0:0*/, 3> grant_valid;
            VL_OUT8(query_available,0,0);
            VL_OUT8(query_free,3,0);
            VL_IN8(query_mask,3,0);
            VL_OUT8(req_accept,0,0);
            VL_OUT8(req_failed,0,0);
            VL_OUT8(req_grant_mask,3,0);
            VL_OUT8(req_granted,0,0);
            VL_IN8(req_id,2,0);
            VL_OUT8(req_invalid,0,0);
            VL_IN8(req_mask,3,0);
            VL_OUT8(req_ready,0,0);
            VL_OUT8(req_slot,1,0);
            VL_OUT8(req_status,1,0);
            VL_IN8(req_valid,0,0);
            VL_OUT8(req_waiting,0,0);
            VL_IN8(reset,0,0);
            ::VlUnpacked<::CData/*0:0*/, 3> slot_empty;
            ::VlUnpacked<::SData/*9:0*/, 3> slot_epoch;
            ::VlUnpacked<::CData/*0:0*/, 3> slot_granted;
            ::VlUnpacked<::CData/*2:0*/, 3> slot_id;
            ::VlUnpacked<::CData/*3:0*/, 3> slot_mask;
            ::VlUnpacked<::CData/*0:0*/, 3> slot_valid;
            ::VlUnpacked<::CData/*0:0*/, 3> slot_waiting;
        } __VprimaryPorts;
    };

    // TRIVIALLY CONSTRUCTIBLE STATE
    ::CData/*3:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__busy_r;
    ::CData/*2:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__0__KET__;
    ::CData/*2:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__1__KET__;
    ::CData/*2:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_id__BRA__2__KET__;
    ::CData/*3:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__0__KET__;
    ::CData/*3:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__1__KET__;
    ::CData/*3:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__cand_mask__BRA__2__KET__;
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__0__KET__;
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__1__KET__;
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__done_hit__BRA__2__KET__;
    ::CData/*3:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__effective_busy;
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__0__KET__;
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__1__KET__;
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__grant_now__BRA__2__KET__;
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__0__KET__;
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__1__KET__;
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__is_new_slot__BRA__2__KET__;
    ::CData/*3:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__released_mask;
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__0__KET__;
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__1__KET__;
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_granted_r__BRA__2__KET__;
    ::CData/*2:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__0__KET__;
    ::CData/*2:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__1__KET__;
    ::CData/*2:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_id_r__BRA__2__KET__;
    ::CData/*3:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__0__KET__;
    ::CData/*3:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__1__KET__;
    ::CData/*3:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_mask_r__BRA__2__KET__;
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__0__KET__;
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__1__KET__;
    ::CData/*0:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_valid_r__BRA__2__KET__;
    ::CData/*0:0*/ __Vdfg_Regularize_673;
    ::CData/*0:0*/ __Vdfg_Regularize_686;
    ::CData/*3:0*/ __Vdfg_Regularize_693;
    ::CData/*0:0*/ __Vtrigprevexpr___TOP__clk__0;
    ::CData/*2:0*/ __Vtrigprevexpr___TOP__done_id__0;
    ::CData/*1:0*/ __Vtrigprevexpr___TOP__done_slot__0;
    ::CData/*0:0*/ __Vtrigprevexpr___TOP__done_valid__0;
    ::CData/*3:0*/ __Vtrigprevexpr___TOP__query_mask__0;
    ::CData/*2:0*/ __Vtrigprevexpr___TOP__req_id__0;
    ::CData/*3:0*/ __Vtrigprevexpr___TOP__req_mask__0;
    ::CData/*0:0*/ __Vtrigprevexpr___TOP__req_valid__0;
    ::CData/*0:0*/ __Vtrigprevexpr___TOP__reset__0;
    ::CData/*0:0*/ __Vtrigprevexpr___TOP__clk__1;
    ::SData/*9:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__0__KET__;
    ::SData/*9:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__1__KET__;
    ::SData/*9:0*/ ResourceBoard___05Fb67b53f72221a4f3__DOT__slot_epoch_r__BRA__2__KET__;
    ::SData/*9:0*/ __Vtrigprevexpr___TOP__done_epoch__0;
    ::VlUnpacked<::QData/*63:0*/, 1> __VstlTriggered;
    ::VlUnpacked<::QData/*63:0*/, 2> __VicoTriggered;
    ::VlUnpacked<::QData/*63:0*/, 1> __VactTriggered;
    ::VlUnpacked<::QData/*63:0*/, 1> __VnbaTriggered;

    // INTERNAL VARIABLES
    VResourceBoard___05Fb67b53f72221a4f3__Syms* vlSymsp;
    const char* vlNamep;

    // CONSTRUCTORS
    VResourceBoard___05Fb67b53f72221a4f3___024root(VResourceBoard___05Fb67b53f72221a4f3__Syms* symsp, const char* namep);
    ~VResourceBoard___05Fb67b53f72221a4f3___024root();
    VL_UNCOPYABLE(VResourceBoard___05Fb67b53f72221a4f3___024root);
    VL_UNMOVABLE(VResourceBoard___05Fb67b53f72221a4f3___024root);

    // INTERNAL METHODS
};


#endif  // guard
