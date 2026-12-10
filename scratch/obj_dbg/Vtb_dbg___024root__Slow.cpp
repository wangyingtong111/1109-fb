// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Design implementation internals
// See Vtb_dbg.h for the primary calling header

#include "Vtb_dbg__pch.h"

void Vtb_dbg___024root___ctor_var_reset(Vtb_dbg___024root* vlSelf);

void Vtb_dbg___024root__ctor(Vtb_dbg___024root* vlSelf, Vtb_dbg__Syms* symsp, const char* namep) {
    vlSelf->vlSymsp = symsp;
    vlSelf->vlNamep = strdup(namep);
    // Construct members
    VL_INPLACE_CONSTRUCT(vlSelf->__Vnontrivs.__VdlySched, *vlSelf->vlSymsp->_vm_contextp__);
    VL_INPLACE_CONSTRUCT(vlSelf->__Vnontrivs.__VtrigSched_h04a07139__0);
    VL_INPLACE_CONSTRUCT(vlSelf->__Vnontrivs.__VtrigSched_h04a07000__0);
    // Reset structure values
    Vtb_dbg___024root___ctor_var_reset(vlSelf);
}

Vtb_dbg___024root::Vtb_dbg___024root(Vtb_dbg__Syms* symsp, const char* namep) {
    Vtb_dbg___024root__ctor(this, symsp, namep);
}

void Vtb_dbg___024root__dtor(Vtb_dbg___024root* vlSelf) {
    // Destroy members
    VL_INPLACE_DESTRUCT(vlSelf->__Vnontrivs.__VtrigSched_h04a07000__0);
    VL_INPLACE_DESTRUCT(vlSelf->__Vnontrivs.__VtrigSched_h04a07139__0);
    VL_INPLACE_DESTRUCT(vlSelf->__Vnontrivs.__VdlySched);
    VL_DO_DANGLING(std::free(const_cast<char*>(vlSelf->vlNamep)), vlSelf->vlNamep);
}

Vtb_dbg___024root::~Vtb_dbg___024root() {
    Vtb_dbg___024root__dtor(this);
}
