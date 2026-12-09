// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Model implementation (design independent parts)

#include "Vtb__pch.h"

//============================================================
// Constructors

Vtb::Vtb(VerilatedContext* _vcontextp__, const char* _vcname__)
    : Vtb{_vcontextp__, _vcname__, true} {}

Vtb::Vtb(VerilatedContext* _vcontextp__, const char* _vcname__, bool _vcisRoot__)
    : VerilatedModel{*_vcontextp__}
    , vlSymsp{new Vtb__Syms(contextp(), this, _vcname__, _vcisRoot__)}
    , m_evalLoop{*this, /*convergeLimit:*/ 10000}
    , rootp{&(vlSymsp->vlInst.TOP)}
{
    // Register model with the context
    contextp()->addModel(this);
}

Vtb::Vtb(const char* _vcname__)
    : Vtb(Verilated::threadContextp(), _vcname__)
{
}

//============================================================
// Destructor

Vtb::~Vtb() {
    delete vlSymsp;
}

//============================================================
// Evaluation function

#ifdef VL_DEBUG
void Vtb___024root___eval_debug_assertions(Vtb___024root* vlSelf);
#endif  // VL_DEBUG
VL_ATTR_COLD void Vtb___024root___eval_static(Vtb___024root* vlSelf);
void Vtb___024root___eval_initial(Vtb___024root* vlSelf);
VL_ATTR_COLD bool Vtb___024root___eval_stl(Vtb___024root* vlSelf, ::CData/*0:0*/ firstIteration);
void Vtb___024root___eval_sample(Vtb___024root* vlSelf);
bool Vtb___024root___eval_ico(Vtb___024root* vlSelf, ::CData/*0:0*/ firstIteration);
bool Vtb___024root___eval_act(Vtb___024root* vlSelf);
bool Vtb___024root___eval_inact(Vtb___024root* vlSelf);
bool Vtb___024root___eval_nba(Vtb___024root* vlSelf);
bool Vtb___024root___eval_obs(Vtb___024root* vlSelf);
bool Vtb___024root___eval_react(Vtb___024root* vlSelf);
void Vtb___024root___eval_postponed(Vtb___024root* vlSelf);
VL_ATTR_COLD void Vtb___024root___eval_final(Vtb___024root* vlSelf);
VL_ATTR_COLD void Vtb___024root___eval_dump_triggers__stl(Vtb___024root* vlSelf);
VL_ATTR_COLD void Vtb___024root___eval_dump_triggers__ico(Vtb___024root* vlSelf);
VL_ATTR_COLD void Vtb___024root___eval_dump_triggers__act(Vtb___024root* vlSelf);
VL_ATTR_COLD void Vtb___024root___eval_dump_triggers__nba(Vtb___024root* vlSelf);
VL_ATTR_COLD void Vtb___024root___eval_dump_triggers__obs(Vtb___024root* vlSelf);
VL_ATTR_COLD void Vtb___024root___eval_dump_triggers__react(Vtb___024root* vlSelf);

void Vtb::eval_step() {
    VL_DEBUG_IF(VL_DBG_MSGF("+++++TOP Evaluate Vtb::eval_step\n"); );
    m_evalLoop.eval();
}

void Vtb::evalBegin() {
#ifdef VL_DEBUG
    // Debug assertions
    Vtb___024root___eval_debug_assertions(&(vlSymsp->vlInst.TOP));
#endif  // VL_DEBUG
    vlSymsp->__Vm_deleter.deleteAll();
}

void Vtb::evalEnd() {
    // Evaluate cleanup
    Verilated::endOfEval(vlSymsp->__Vm_evalMsgQp);
    vlSymsp->vlInst.TOP.__Vnontrivs.__VdlySched.cleanupForevered();
}

void Vtb::evalStatic() {
    Vtb___024root___eval_static(&(vlSymsp->vlInst.TOP));
}

void Vtb::evalInitial() {
    Vtb___024root___eval_initial(&(vlSymsp->vlInst.TOP));
}

bool Vtb::evalStl(bool firstIteration) {
    return Vtb___024root___eval_stl(&(vlSymsp->vlInst.TOP), firstIteration);
}

void Vtb::evalSample() {
    Vtb___024root___eval_sample(&(vlSymsp->vlInst.TOP));
}

bool Vtb::evalIco(bool firstIteration) {
    return Vtb___024root___eval_ico(&(vlSymsp->vlInst.TOP), firstIteration);
}

bool Vtb::evalAct() {
    return Vtb___024root___eval_act(&(vlSymsp->vlInst.TOP));
}

bool Vtb::evalInact() {
    return Vtb___024root___eval_inact(&(vlSymsp->vlInst.TOP));
}

bool Vtb::evalNba() {
    return Vtb___024root___eval_nba(&(vlSymsp->vlInst.TOP));
}

bool Vtb::evalObs() {
    return Vtb___024root___eval_obs(&(vlSymsp->vlInst.TOP));
}

bool Vtb::evalReact() {
    return Vtb___024root___eval_react(&(vlSymsp->vlInst.TOP));
}

void Vtb::evalPostponed() {
    Vtb___024root___eval_postponed(&(vlSymsp->vlInst.TOP));
}

void Vtb::evalFinal() {
    Vtb___024root___eval_final(&(vlSymsp->vlInst.TOP));
}

VL_ATTR_COLD void Vtb::dumpTriggersStl() {
    Vtb___024root___eval_dump_triggers__stl(&(vlSymsp->vlInst.TOP));
}

VL_ATTR_COLD void Vtb::dumpTriggersIco() {
    Vtb___024root___eval_dump_triggers__ico(&(vlSymsp->vlInst.TOP));
}

VL_ATTR_COLD void Vtb::dumpTriggersAct() {
    Vtb___024root___eval_dump_triggers__act(&(vlSymsp->vlInst.TOP));
}

VL_ATTR_COLD void Vtb::dumpTriggersNba() {
    Vtb___024root___eval_dump_triggers__nba(&(vlSymsp->vlInst.TOP));
}

VL_ATTR_COLD void Vtb::dumpTriggersObs() {
    Vtb___024root___eval_dump_triggers__obs(&(vlSymsp->vlInst.TOP));
}

VL_ATTR_COLD void Vtb::dumpTriggersReact() {
    Vtb___024root___eval_dump_triggers__react(&(vlSymsp->vlInst.TOP));
}

//============================================================
// Events and timing
bool Vtb::eventsPending() { return !vlSymsp->vlInst.TOP.__Vnontrivs.__VdlySched.empty() && !contextp()->gotFinish(); }

uint64_t Vtb::nextTimeSlot() { return vlSymsp->vlInst.TOP.__Vnontrivs.__VdlySched.nextTimeSlot(); }

//============================================================
// Utilities

const char* Vtb::name() const {
    return vlSymsp->name();
}

//============================================================
// Invoke final blocks

VL_ATTR_COLD void Vtb::final() {
    contextp()->executingFinal(true);
    evalFinal();
    contextp()->executingFinal(false);
}

//============================================================
// Implementations of abstract methods from VerilatedModel

const char* Vtb::hierName() const { return vlSymsp->name(); }
const char* Vtb::modelName() const { return "Vtb"; }
unsigned Vtb::threads() const { return 1; }
void Vtb::prepareClone() const { contextp()->prepareClone(); }
void Vtb::atClone() const {
    contextp()->threadPoolpOnClone();
}
