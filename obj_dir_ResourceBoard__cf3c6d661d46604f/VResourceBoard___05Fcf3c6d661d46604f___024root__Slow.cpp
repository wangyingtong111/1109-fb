// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Design implementation internals
// See VResourceBoard___05Fcf3c6d661d46604f.h for the primary calling header

#include "VResourceBoard___05Fcf3c6d661d46604f__pch.h"

void VResourceBoard___05Fcf3c6d661d46604f___024root___ctor_var_reset(VResourceBoard___05Fcf3c6d661d46604f___024root* vlSelf);

void VResourceBoard___05Fcf3c6d661d46604f___024root__ctor(VResourceBoard___05Fcf3c6d661d46604f___024root* vlSelf, VResourceBoard___05Fcf3c6d661d46604f__Syms* symsp, const char* namep) {
    vlSelf->vlSymsp = symsp;
    vlSelf->vlNamep = strdup(namep);
    // Construct members
    // Reset structure values
    VResourceBoard___05Fcf3c6d661d46604f___024root___ctor_var_reset(vlSelf);
}

VResourceBoard___05Fcf3c6d661d46604f___024root::VResourceBoard___05Fcf3c6d661d46604f___024root(VResourceBoard___05Fcf3c6d661d46604f__Syms* symsp, const char* namep) {
    VResourceBoard___05Fcf3c6d661d46604f___024root__ctor(this, symsp, namep);
}

void VResourceBoard___05Fcf3c6d661d46604f___024root__dtor(VResourceBoard___05Fcf3c6d661d46604f___024root* vlSelf) {
    // Destroy members
    VL_DO_DANGLING(std::free(const_cast<char*>(vlSelf->vlNamep)), vlSelf->vlNamep);
}

VResourceBoard___05Fcf3c6d661d46604f___024root::~VResourceBoard___05Fcf3c6d661d46604f___024root() {
    VResourceBoard___05Fcf3c6d661d46604f___024root__dtor(this);
}
