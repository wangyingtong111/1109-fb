// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Symbol table internal header
//
// Internal details; most calling programs do not need this header,
// unless using verilator public meta comments.

#ifndef VERILATED_VRESOURCEBOARD___05FE25DD282218BC29D__SYMS_H_
#define VERILATED_VRESOURCEBOARD___05FE25DD282218BC29D__SYMS_H_  // guard

#include "verilated.h"

// INCLUDE MODEL CLASS

#include "VResourceBoard___05Fe25dd282218bc29d.h"

// INCLUDE MODULE CLASSES
#include "VResourceBoard___05Fe25dd282218bc29d___024root.h"

// SYMS CLASS (contains all model state)
class alignas(VL_CACHE_LINE_BYTES) VResourceBoard___05Fe25dd282218bc29d__Syms final : public VerilatedSyms {
  public:
    // INTERNAL STATE
    VResourceBoard___05Fe25dd282218bc29d* const __Vm_modelp;
    const bool __Vm_isRoot;
    std::string __Vm_topNames[2];
    VlDeleter __Vm_deleter;
    bool& __Vm_didInit;

    // MODULE INSTANCE STATE
    union {
        struct {
            VResourceBoard___05Fe25dd282218bc29d___024root TOP;
        } vlInst;
    };

    // CONSTRUCTORS
    VResourceBoard___05Fe25dd282218bc29d__Syms(VerilatedContext* contextp, VResourceBoard___05Fe25dd282218bc29d* modelp, const char* namep, bool isRoot);
    ~VResourceBoard___05Fe25dd282218bc29d__Syms();

    // METHODS
    const char* name() const { return vlInst.TOP.vlNamep; }
};

#endif  // guard
