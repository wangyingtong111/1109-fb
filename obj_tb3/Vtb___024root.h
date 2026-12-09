// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Design internal header
// See Vtb.h for the primary calling header

#ifndef VERILATED_VTB___024ROOT_H_
#define VERILATED_VTB___024ROOT_H_  // guard

#include "verilated.h"
#include "verilated_timing.h"


class Vtb__Syms;

class alignas(VL_CACHE_LINE_BYTES) Vtb___024root final {
  public:

    // TRIVIALLY CONSTRUCTIBLE STATE
    ::CData/*0:0*/ tb__DOT__sys_clk;
    ::CData/*0:0*/ tb__DOT__sys_rst;
    ::CData/*0:0*/ tb__DOT__we;
    ::CData/*7:0*/ tb__DOT__din;
    ::CData/*0:0*/ tb__DOT__re;
    ::CData/*0:0*/ tb__DOT__replace;
    ::CData/*1:0*/ tb__DOT__dut__DOT__level;
    ::CData/*1:0*/ tb__DOT__dut__DOT__produce;
    ::CData/*1:0*/ tb__DOT__dut__DOT__consume;
    ::CData/*1:0*/ tb__DOT__dut__DOT__wrport_adr;
    ::CData/*0:0*/ tb__DOT__dut__DOT__do_read;
    ::CData/*7:0*/ tb__DOT__dut__DOT__rdport_dat_r;
    ::CData/*0:0*/ __Vtrigprevexpr___TOP__tb__DOT__sys_clk__0;
    ::IData/*31:0*/ tb__DOT__reads;
    ::VlUnpacked<::CData/*7:0*/, 3> tb__DOT__dut__DOT__storage;
    ::VlUnpacked<::QData/*63:0*/, 1> __VstlTriggered;
    ::VlUnpacked<::QData/*63:0*/, 1> __VicoTriggered;
    ::VlUnpacked<::QData/*63:0*/, 1> __VactTriggered;
    ::VlUnpacked<::QData/*63:0*/, 1> __VactTriggeredAcc;
    ::VlUnpacked<::QData/*63:0*/, 1> __VnbaTriggered;

    // NOT TRIVIALLY CONSTRUCTIBLE STATE
    union {
        struct {
            ::VlDelayScheduler __VdlySched;
            ::VlTriggerScheduler __VtrigSched_h08253fb4__0;
            ::VlTriggerScheduler __VtrigSched_h08253edd__0;
        } __Vnontrivs;
    };

    // INTERNAL VARIABLES
    Vtb__Syms* vlSymsp;
    const char* vlNamep;

    // CONSTRUCTORS
    Vtb___024root(Vtb__Syms* symsp, const char* namep);
    ~Vtb___024root();
    VL_UNCOPYABLE(Vtb___024root);
    VL_UNMOVABLE(Vtb___024root);

    // INTERNAL METHODS
};


#endif  // guard
