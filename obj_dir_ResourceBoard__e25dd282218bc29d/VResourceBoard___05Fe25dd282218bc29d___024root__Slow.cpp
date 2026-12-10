// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Design implementation internals
// See VResourceBoard___05Fe25dd282218bc29d.h for the primary calling header

#include "VResourceBoard___05Fe25dd282218bc29d__pch.h"

void VResourceBoard___05Fe25dd282218bc29d___024root___ctor_var_reset(VResourceBoard___05Fe25dd282218bc29d___024root* vlSelf);

void VResourceBoard___05Fe25dd282218bc29d___024root__ctor(VResourceBoard___05Fe25dd282218bc29d___024root* vlSelf, VResourceBoard___05Fe25dd282218bc29d__Syms* symsp, const char* namep) {
    vlSelf->vlSymsp = symsp;
    vlSelf->vlNamep = strdup(namep);
    // Construct members
    // Reset structure values
    VResourceBoard___05Fe25dd282218bc29d___024root___ctor_var_reset(vlSelf);
}

VResourceBoard___05Fe25dd282218bc29d___024root::VResourceBoard___05Fe25dd282218bc29d___024root(VResourceBoard___05Fe25dd282218bc29d__Syms* symsp, const char* namep) {
    VResourceBoard___05Fe25dd282218bc29d___024root__ctor(this, symsp, namep);
}

void VResourceBoard___05Fe25dd282218bc29d___024root__dtor(VResourceBoard___05Fe25dd282218bc29d___024root* vlSelf) {
    // Destroy members
    VL_DO_DANGLING(std::free(const_cast<char*>(vlSelf->vlNamep)), vlSelf->vlNamep);
}

VResourceBoard___05Fe25dd282218bc29d___024root::~VResourceBoard___05Fe25dd282218bc29d___024root() {
    VResourceBoard___05Fe25dd282218bc29d___024root__dtor(this);
}
