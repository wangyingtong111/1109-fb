// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Symbol table internal header
//
// Internal details; most calling programs do not need this header,
// unless using verilator public meta comments.

#ifndef VERILATED_VRESOURCEBOARD___05FB67B53F72221A4F3__SYMS_H_
#define VERILATED_VRESOURCEBOARD___05FB67B53F72221A4F3__SYMS_H_  // guard

#include "verilated.h"

// INCLUDE MODEL CLASS

#include "VResourceBoard___05Fb67b53f72221a4f3.h"

// INCLUDE MODULE CLASSES
#include "VResourceBoard___05Fb67b53f72221a4f3___024root.h"

// SYMS CLASS (contains all model state)
class alignas(VL_CACHE_LINE_BYTES) VResourceBoard___05Fb67b53f72221a4f3__Syms final : public VerilatedSyms {
  public:
    // INTERNAL STATE
    VResourceBoard___05Fb67b53f72221a4f3* const __Vm_modelp;
    const bool __Vm_isRoot;
    std::string __Vm_topNames[2];
    VlDeleter __Vm_deleter;
    bool& __Vm_didInit;

    // MODULE INSTANCE STATE
    union {
        struct {
            VResourceBoard___05Fb67b53f72221a4f3___024root TOP;
        } vlInst;
    };

    // CONSTRUCTORS
    VResourceBoard___05Fb67b53f72221a4f3__Syms(VerilatedContext* contextp, VResourceBoard___05Fb67b53f72221a4f3* modelp, const char* namep, bool isRoot);
    ~VResourceBoard___05Fb67b53f72221a4f3__Syms();

    // METHODS
    const char* name() const { return vlInst.TOP.vlNamep; }
};

#endif  // guard
