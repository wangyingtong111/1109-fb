// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Symbol table internal header
//
// Internal details; most calling programs do not need this header,
// unless using verilator public meta comments.

#ifndef VERILATED_VRESOURCEBOARD___05FCF3C6D661D46604F__SYMS_H_
#define VERILATED_VRESOURCEBOARD___05FCF3C6D661D46604F__SYMS_H_  // guard

#include "verilated.h"

// INCLUDE MODEL CLASS

#include "VResourceBoard___05Fcf3c6d661d46604f.h"

// INCLUDE MODULE CLASSES
#include "VResourceBoard___05Fcf3c6d661d46604f___024root.h"

// SYMS CLASS (contains all model state)
class alignas(VL_CACHE_LINE_BYTES) VResourceBoard___05Fcf3c6d661d46604f__Syms final : public VerilatedSyms {
  public:
    // INTERNAL STATE
    VResourceBoard___05Fcf3c6d661d46604f* const __Vm_modelp;
    const bool __Vm_isRoot;
    std::string __Vm_topNames[2];
    VlDeleter __Vm_deleter;
    bool& __Vm_didInit;

    // MODULE INSTANCE STATE
    union {
        struct {
            VResourceBoard___05Fcf3c6d661d46604f___024root TOP;
        } vlInst;
    };

    // CONSTRUCTORS
    VResourceBoard___05Fcf3c6d661d46604f__Syms(VerilatedContext* contextp, VResourceBoard___05Fcf3c6d661d46604f* modelp, const char* namep, bool isRoot);
    ~VResourceBoard___05Fcf3c6d661d46604f__Syms();

    // METHODS
    const char* name() const { return vlInst.TOP.vlNamep; }
};

#endif  // guard
