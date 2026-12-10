// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Model implementation (design independent parts)

#include "VResourceBoard___05Fb67b53f72221a4f3__pch.h"

//============================================================
// Constructors

VResourceBoard___05Fb67b53f72221a4f3::VResourceBoard___05Fb67b53f72221a4f3(VerilatedContext* _vcontextp__, const char* _vcname__)
    : VResourceBoard___05Fb67b53f72221a4f3{_vcontextp__, _vcname__, true} {}

VResourceBoard___05Fb67b53f72221a4f3::VResourceBoard___05Fb67b53f72221a4f3(VerilatedContext* _vcontextp__, const char* _vcname__, bool _vcisRoot__)
    : VerilatedModel{*_vcontextp__}
    , vlSymsp{new VResourceBoard___05Fb67b53f72221a4f3__Syms(contextp(), this, _vcname__, _vcisRoot__)}
    , m_evalLoop{*this, /*convergeLimit:*/ 10000}
    , busy{vlSymsp->vlInst.TOP.__VprimaryPorts.busy}
    , clk{vlSymsp->vlInst.TOP.__VprimaryPorts.clk}
    , done_drop{vlSymsp->vlInst.TOP.__VprimaryPorts.done_drop}
    , done_epoch{vlSymsp->vlInst.TOP.__VprimaryPorts.done_epoch}
    , done_id{vlSymsp->vlInst.TOP.__VprimaryPorts.done_id}
    , done_ok{vlSymsp->vlInst.TOP.__VprimaryPorts.done_ok}
    , done_slot{vlSymsp->vlInst.TOP.__VprimaryPorts.done_slot}
    , done_valid{vlSymsp->vlInst.TOP.__VprimaryPorts.done_valid}
    , free{vlSymsp->vlInst.TOP.__VprimaryPorts.free}
    , grant_all_mask{vlSymsp->vlInst.TOP.__VprimaryPorts.grant_all_mask}
    , grant_any{vlSymsp->vlInst.TOP.__VprimaryPorts.grant_any}
    , grant_epoch{vlSymsp->vlInst.TOP.__VprimaryPorts.grant_epoch}
    , grant_id{vlSymsp->vlInst.TOP.__VprimaryPorts.grant_id}
    , grant_mask{vlSymsp->vlInst.TOP.__VprimaryPorts.grant_mask}
    , grant_valid{vlSymsp->vlInst.TOP.__VprimaryPorts.grant_valid}
    , query_available{vlSymsp->vlInst.TOP.__VprimaryPorts.query_available}
    , query_free{vlSymsp->vlInst.TOP.__VprimaryPorts.query_free}
    , query_mask{vlSymsp->vlInst.TOP.__VprimaryPorts.query_mask}
    , req_accept{vlSymsp->vlInst.TOP.__VprimaryPorts.req_accept}
    , req_failed{vlSymsp->vlInst.TOP.__VprimaryPorts.req_failed}
    , req_grant_mask{vlSymsp->vlInst.TOP.__VprimaryPorts.req_grant_mask}
    , req_granted{vlSymsp->vlInst.TOP.__VprimaryPorts.req_granted}
    , req_id{vlSymsp->vlInst.TOP.__VprimaryPorts.req_id}
    , req_invalid{vlSymsp->vlInst.TOP.__VprimaryPorts.req_invalid}
    , req_mask{vlSymsp->vlInst.TOP.__VprimaryPorts.req_mask}
    , req_ready{vlSymsp->vlInst.TOP.__VprimaryPorts.req_ready}
    , req_slot{vlSymsp->vlInst.TOP.__VprimaryPorts.req_slot}
    , req_status{vlSymsp->vlInst.TOP.__VprimaryPorts.req_status}
    , req_valid{vlSymsp->vlInst.TOP.__VprimaryPorts.req_valid}
    , req_waiting{vlSymsp->vlInst.TOP.__VprimaryPorts.req_waiting}
    , reset{vlSymsp->vlInst.TOP.__VprimaryPorts.reset}
    , slot_empty{vlSymsp->vlInst.TOP.__VprimaryPorts.slot_empty}
    , slot_epoch{vlSymsp->vlInst.TOP.__VprimaryPorts.slot_epoch}
    , slot_granted{vlSymsp->vlInst.TOP.__VprimaryPorts.slot_granted}
    , slot_id{vlSymsp->vlInst.TOP.__VprimaryPorts.slot_id}
    , slot_mask{vlSymsp->vlInst.TOP.__VprimaryPorts.slot_mask}
    , slot_valid{vlSymsp->vlInst.TOP.__VprimaryPorts.slot_valid}
    , slot_waiting{vlSymsp->vlInst.TOP.__VprimaryPorts.slot_waiting}
    , rootp{&(vlSymsp->vlInst.TOP)}
{
    // Register model with the context
    contextp()->addModel(this);
}

VResourceBoard___05Fb67b53f72221a4f3::VResourceBoard___05Fb67b53f72221a4f3(const char* _vcname__)
    : VResourceBoard___05Fb67b53f72221a4f3(Verilated::threadContextp(), _vcname__)
{
}

//============================================================
// Destructor

VResourceBoard___05Fb67b53f72221a4f3::~VResourceBoard___05Fb67b53f72221a4f3() {
    delete vlSymsp;
}

//============================================================
// Evaluation function

#ifdef VL_DEBUG
void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_debug_assertions(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf);
#endif  // VL_DEBUG
VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_static(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf);
VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_initial(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf);
VL_ATTR_COLD bool VResourceBoard___05Fb67b53f72221a4f3___024root___eval_stl(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf, ::CData/*0:0*/ firstIteration);
void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_sample(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf);
bool VResourceBoard___05Fb67b53f72221a4f3___024root___eval_ico(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf, ::CData/*0:0*/ firstIteration);
bool VResourceBoard___05Fb67b53f72221a4f3___024root___eval_act(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf);
bool VResourceBoard___05Fb67b53f72221a4f3___024root___eval_inact(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf);
bool VResourceBoard___05Fb67b53f72221a4f3___024root___eval_nba(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf);
bool VResourceBoard___05Fb67b53f72221a4f3___024root___eval_obs(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf);
bool VResourceBoard___05Fb67b53f72221a4f3___024root___eval_react(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf);
void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_postponed(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf);
VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_final(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf);
VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__stl(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf);
VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__ico(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf);
VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__act(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf);
VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__nba(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf);
VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__obs(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf);
VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__react(VResourceBoard___05Fb67b53f72221a4f3___024root* vlSelf);

void VResourceBoard___05Fb67b53f72221a4f3::eval_step() {
    VL_DEBUG_IF(VL_DBG_MSGF("+++++TOP Evaluate VResourceBoard___05Fb67b53f72221a4f3::eval_step\n"); );
    m_evalLoop.eval();
}

void VResourceBoard___05Fb67b53f72221a4f3::evalBegin() {
#ifdef VL_DEBUG
    // Debug assertions
    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_debug_assertions(&(vlSymsp->vlInst.TOP));
#endif  // VL_DEBUG
    vlSymsp->__Vm_deleter.deleteAll();
}

void VResourceBoard___05Fb67b53f72221a4f3::evalEnd() {
    // Evaluate cleanup
    Verilated::endOfEval(vlSymsp->__Vm_evalMsgQp);
}

void VResourceBoard___05Fb67b53f72221a4f3::evalStatic() {
    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_static(&(vlSymsp->vlInst.TOP));
}

void VResourceBoard___05Fb67b53f72221a4f3::evalInitial() {
    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_initial(&(vlSymsp->vlInst.TOP));
}

bool VResourceBoard___05Fb67b53f72221a4f3::evalStl(bool firstIteration) {
    return VResourceBoard___05Fb67b53f72221a4f3___024root___eval_stl(&(vlSymsp->vlInst.TOP), firstIteration);
}

void VResourceBoard___05Fb67b53f72221a4f3::evalSample() {
    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_sample(&(vlSymsp->vlInst.TOP));
}

bool VResourceBoard___05Fb67b53f72221a4f3::evalIco(bool firstIteration) {
    return VResourceBoard___05Fb67b53f72221a4f3___024root___eval_ico(&(vlSymsp->vlInst.TOP), firstIteration);
}

bool VResourceBoard___05Fb67b53f72221a4f3::evalAct() {
    return VResourceBoard___05Fb67b53f72221a4f3___024root___eval_act(&(vlSymsp->vlInst.TOP));
}

bool VResourceBoard___05Fb67b53f72221a4f3::evalInact() {
    return VResourceBoard___05Fb67b53f72221a4f3___024root___eval_inact(&(vlSymsp->vlInst.TOP));
}

bool VResourceBoard___05Fb67b53f72221a4f3::evalNba() {
    return VResourceBoard___05Fb67b53f72221a4f3___024root___eval_nba(&(vlSymsp->vlInst.TOP));
}

bool VResourceBoard___05Fb67b53f72221a4f3::evalObs() {
    return VResourceBoard___05Fb67b53f72221a4f3___024root___eval_obs(&(vlSymsp->vlInst.TOP));
}

bool VResourceBoard___05Fb67b53f72221a4f3::evalReact() {
    return VResourceBoard___05Fb67b53f72221a4f3___024root___eval_react(&(vlSymsp->vlInst.TOP));
}

void VResourceBoard___05Fb67b53f72221a4f3::evalPostponed() {
    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_postponed(&(vlSymsp->vlInst.TOP));
}

void VResourceBoard___05Fb67b53f72221a4f3::evalFinal() {
    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_final(&(vlSymsp->vlInst.TOP));
}

VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3::dumpTriggersStl() {
    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__stl(&(vlSymsp->vlInst.TOP));
}

VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3::dumpTriggersIco() {
    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__ico(&(vlSymsp->vlInst.TOP));
}

VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3::dumpTriggersAct() {
    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__act(&(vlSymsp->vlInst.TOP));
}

VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3::dumpTriggersNba() {
    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__nba(&(vlSymsp->vlInst.TOP));
}

VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3::dumpTriggersObs() {
    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__obs(&(vlSymsp->vlInst.TOP));
}

VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3::dumpTriggersReact() {
    VResourceBoard___05Fb67b53f72221a4f3___024root___eval_dump_triggers__react(&(vlSymsp->vlInst.TOP));
}

//============================================================
// Events and timing
bool VResourceBoard___05Fb67b53f72221a4f3::eventsPending() { return false; }

uint64_t VResourceBoard___05Fb67b53f72221a4f3::nextTimeSlot() {
    VL_FATAL_MT(__FILE__, __LINE__, "", "No delays in the design");
    return 0;
}

//============================================================
// Utilities

const char* VResourceBoard___05Fb67b53f72221a4f3::name() const {
    return vlSymsp->name();
}

//============================================================
// Invoke final blocks

VL_ATTR_COLD void VResourceBoard___05Fb67b53f72221a4f3::final() {
    contextp()->executingFinal(true);
    evalFinal();
    contextp()->executingFinal(false);
}

//============================================================
// Implementations of abstract methods from VerilatedModel

const char* VResourceBoard___05Fb67b53f72221a4f3::hierName() const { return vlSymsp->name(); }
const char* VResourceBoard___05Fb67b53f72221a4f3::modelName() const { return "VResourceBoard___05Fb67b53f72221a4f3"; }
unsigned VResourceBoard___05Fb67b53f72221a4f3::threads() const { return 1; }
void VResourceBoard___05Fb67b53f72221a4f3::prepareClone() const { contextp()->prepareClone(); }
void VResourceBoard___05Fb67b53f72221a4f3::atClone() const {
    contextp()->threadPoolpOnClone();
}
