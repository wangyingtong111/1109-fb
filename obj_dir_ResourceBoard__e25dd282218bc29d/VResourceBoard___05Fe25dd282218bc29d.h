// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Primary model header
//
// This header should be included by all source files instantiating the design.
// The class here is then constructed to instantiate the design.
// See the Verilator manual for examples.

#ifndef VERILATED_VRESOURCEBOARD___05FE25DD282218BC29D_H_
#define VERILATED_VRESOURCEBOARD___05FE25DD282218BC29D_H_  // guard

#include "verilated.h"

class VResourceBoard___05Fe25dd282218bc29d__Syms;
class VResourceBoard___05Fe25dd282218bc29d___024root;

// This class is the main interface to the Verilated model
class alignas(VL_CACHE_LINE_BYTES) VResourceBoard___05Fe25dd282218bc29d VL_NOT_FINAL : public VerilatedModel {
    friend class VResourceBoard___05Fe25dd282218bc29d__Syms;
  private:
    // Symbol table holding complete model state (owned by this class)
    VResourceBoard___05Fe25dd282218bc29d__Syms* const vlSymsp;
    // Evaluation loop
    VerilatedEvalLoop m_evalLoop;

  public:

    // CONSTEXPR CAPABILITIES
    // Verilated with --trace?
    static constexpr bool traceCapable = false;

    // PORTS
    // The application code writes and reads these signals to
    // propagate new values into/out from the Verilated model.
    VL_OUT8(&busy,3,0);
    VL_IN8(&clk,0,0);
    VL_OUT8(&done_drop,0,0);
    VL_IN16(&done_epoch,9,0);
    VL_IN8(&done_id,2,0);
    VL_OUT8(&done_ok,0,0);
    VL_IN8(&done_slot,0,0);
    VL_IN8(&done_valid,0,0);
    VL_OUT8(&free,3,0);
    VL_OUT8(&grant_all_mask,3,0);
    VL_OUT8(&grant_any,0,0);
    ::VlUnpacked<::SData/*9:0*/, 2> &grant_epoch;
    ::VlUnpacked<::CData/*2:0*/, 2> &grant_id;
    ::VlUnpacked<::CData/*3:0*/, 2> &grant_mask;
    ::VlUnpacked<::CData/*0:0*/, 2> &grant_valid;
    VL_OUT8(&query_available,0,0);
    VL_OUT8(&query_free,3,0);
    VL_IN8(&query_mask,3,0);
    VL_OUT8(&req_accept,0,0);
    VL_OUT8(&req_failed,0,0);
    VL_OUT8(&req_grant_mask,3,0);
    VL_OUT8(&req_granted,0,0);
    VL_IN8(&req_id,2,0);
    VL_OUT8(&req_invalid,0,0);
    VL_IN8(&req_mask,3,0);
    VL_OUT8(&req_ready,0,0);
    VL_OUT8(&req_slot,0,0);
    VL_OUT8(&req_status,1,0);
    VL_IN8(&req_valid,0,0);
    VL_OUT8(&req_waiting,0,0);
    VL_IN8(&reset,0,0);
    ::VlUnpacked<::CData/*0:0*/, 2> &slot_empty;
    ::VlUnpacked<::SData/*9:0*/, 2> &slot_epoch;
    ::VlUnpacked<::CData/*0:0*/, 2> &slot_granted;
    ::VlUnpacked<::CData/*2:0*/, 2> &slot_id;
    ::VlUnpacked<::CData/*3:0*/, 2> &slot_mask;
    ::VlUnpacked<::CData/*0:0*/, 2> &slot_valid;
    ::VlUnpacked<::CData/*0:0*/, 2> &slot_waiting;

    // CELLS
    // Public to allow access to /* verilator public */ items.
    // Otherwise the application code can consider these internals.

    // Root instance pointer to allow access to model internals,
    // including inlined /* verilator public_flat_* */ items.
    VResourceBoard___05Fe25dd282218bc29d___024root* const rootp;

    // CONSTRUCTORS
    /// Construct the model; called by application code
    /// If contextp is null, then the model will use the default global context
    /// If name is "", then makes a wrapper with a
    /// single model invisible with respect to DPI scope names.
    explicit VResourceBoard___05Fe25dd282218bc29d(VerilatedContext* contextp, const char* name = "TOP");
    explicit VResourceBoard___05Fe25dd282218bc29d(const char* name = "TOP");
    /// Destroy the model; called (often implicitly) by application code
    virtual ~VResourceBoard___05Fe25dd282218bc29d();
  private:
    VL_UNCOPYABLE(VResourceBoard___05Fe25dd282218bc29d);  ///< Copying not allowed

  protected:
    VResourceBoard___05Fe25dd282218bc29d(VerilatedContext* contextp, const char* name, bool isRoot);

  public:
    // API METHODS
    /// Evaluate the model.  Application must call when inputs change.
    void eval() { eval_step(); }
    /// Evaluate when calling multiple units/models per time step.
    void eval_step();
    /// Evaluate at end of a timestep for tracing, when using eval_step().
    /// Application must call after all eval() and before time changes.
    void eval_end_step() {}
    /// Simulation complete, run final blocks.  Application must call on completion.
    void final();
    /// Are there scheduled events to handle?
    bool eventsPending();
    /// Returns time at next time slot. Aborts if !eventsPending()
    uint64_t nextTimeSlot();
    /// Trace signals in the model; called by application code
    void trace(VerilatedTraceBaseC* tfp, int levels, int options = 0) { contextp()->trace(tfp, levels, options); }
    /// Retrieve name of this model instance (as passed to constructor).
    const char* name() const;

    // Abstract methods from VerilatedModel
    const char* hierName() const override final;
    const char* modelName() const override final;
    unsigned threads() const override final;
    /// Prepare for cloning the model at the process level (e.g. fork in Linux)
    /// Release necessary resources. Called before cloning.
    void prepareClone() const;
    /// Re-init after cloning the model at the process level (e.g. fork in Linux)
    /// Re-allocate necessary resources. Called after cloning.
    void atClone() const;
  private:

    // Internal functions - the model's evaluation entry points
    void evalBegin() override final;
    void evalEnd() override final;
    void evalStatic() override final;
    void evalInitial() override final;
    bool evalStl(bool firstIteration) override final;
    void evalSample() override final;
    bool evalIco(bool firstIteration) override final;
    bool evalAct() override final;
    bool evalInact() override final;
    bool evalNba() override final;
    bool evalObs() override final;
    bool evalReact() override final;
    void evalPostponed() override final;
    void evalFinal() override final;
    void dumpTriggersStl() override final;
    void dumpTriggersIco() override final;
    void dumpTriggersAct() override final;
    void dumpTriggersNba() override final;
    void dumpTriggersObs() override final;
    void dumpTriggersReact() override final;
};

#endif  // guard
