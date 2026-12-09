// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Design implementation internals
// See Vtb.h for the primary calling header

#include "Vtb__pch.h"

void Vtb___024root___ctor_var_reset(Vtb___024root* vlSelf);

void Vtb___024root__ctor(Vtb___024root* vlSelf, Vtb__Syms* symsp, const char* namep) {
    vlSelf->vlSymsp = symsp;
    vlSelf->vlNamep = strdup(namep);
    // Construct members
    VL_INPLACE_CONSTRUCT(vlSelf->__Vnontrivs.__VdlySched, *vlSelf->vlSymsp->_vm_contextp__);
    VL_INPLACE_CONSTRUCT(vlSelf->__Vnontrivs.__VtrigSched_h08253fb4__0);
    VL_INPLACE_CONSTRUCT(vlSelf->__Vnontrivs.__VtrigSched_h08253edd__0);
    // Reset structure values
    Vtb___024root___ctor_var_reset(vlSelf);
}

Vtb___024root::Vtb___024root(Vtb__Syms* symsp, const char* namep) {
    Vtb___024root__ctor(this, symsp, namep);
}

void Vtb___024root__dtor(Vtb___024root* vlSelf) {
    // Destroy members
    VL_INPLACE_DESTRUCT(vlSelf->__Vnontrivs.__VtrigSched_h08253edd__0);
    VL_INPLACE_DESTRUCT(vlSelf->__Vnontrivs.__VtrigSched_h08253fb4__0);
    VL_INPLACE_DESTRUCT(vlSelf->__Vnontrivs.__VdlySched);
    VL_DO_DANGLING(std::free(const_cast<char*>(vlSelf->vlNamep)), vlSelf->vlNamep);
}

Vtb___024root::~Vtb___024root() {
    Vtb___024root__dtor(this);
}
