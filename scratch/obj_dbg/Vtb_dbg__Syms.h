// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Symbol table internal header
//
// Internal details; most calling programs do not need this header,
// unless using verilator public meta comments.

#ifndef VERILATED_VTB_DBG__SYMS_H_
#define VERILATED_VTB_DBG__SYMS_H_  // guard

#include "verilated.h"
#if VM_TRACE_FST
#include "verilated_fst_c.h"
using __VDumper = VerilatedFstC;
#endif
#if VM_TRACE_SAIF
#include "verilated_saif_c.h"
using __VDumper = VerilatedSaifC;
#endif
#if VM_TRACE_VCD
#include "verilated_vcd_c.h"
using __VDumper = VerilatedVcdC;
#endif

// INCLUDE MODEL CLASS

#include "Vtb_dbg.h"

// INCLUDE MODULE CLASSES
#include "Vtb_dbg___024root.h"

// SYMS CLASS (contains all model state)
class alignas(VL_CACHE_LINE_BYTES) Vtb_dbg__Syms final : public VerilatedSyms {
  public:
    // INTERNAL STATE
    Vtb_dbg* const __Vm_modelp;
    const bool __Vm_isRoot;
    std::string __Vm_topNames[2];
    bool __Vm_dumping = false;  // Dumping is active
    VerilatedMutex __Vm_dumperMutex;  // Protect __Vm_dumperp
    __VDumper* __Vm_dumperp VL_GUARDED_BY(__Vm_dumperMutex) = nullptr;  // Trace class for $dump*
    VlDeleter __Vm_deleter;
    bool& __Vm_didInit;

    // MODULE INSTANCE STATE
    union {
        struct {
            Vtb_dbg___024root              TOP;
        } vlInst;
    };

    // CONSTRUCTORS
    Vtb_dbg__Syms(VerilatedContext* contextp, Vtb_dbg* modelp, const char* namep, bool isRoot);
    ~Vtb_dbg__Syms();

    // METHODS
    const char* name() const { return vlInst.TOP.vlNamep; }
    void _traceDump();
    void _traceDumpOpen();
    void _traceDumpClose();
};

#endif  // guard
