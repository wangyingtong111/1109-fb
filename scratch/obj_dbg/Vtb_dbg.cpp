// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Model implementation (design independent parts)

#include "Vtb_dbg__pch.h"
#include "verilated_rtmd.h"

extern const VlRtmdActSetRow* const Vtb_dbg__RtmdActSetTable[];
extern const VlRtmdDataTypeRow* const Vtb_dbg__RtmdDataTypeTable[];
extern const VlRtmdGlobalSymRow* const Vtb_dbg__RtmdGlobalTable[];
extern const VlRtmdHierRow* const Vtb_dbg__RtmdHierTable[];
extern const VlRtmdVarTypeRow* const Vtb_dbg__RtmdVarTypeTable[];


//============================================================
// Constructors

Vtb_dbg::Vtb_dbg(VerilatedContext* _vcontextp__, const char* _vcname__)
    : Vtb_dbg{_vcontextp__, _vcname__, true} {}

Vtb_dbg::Vtb_dbg(VerilatedContext* _vcontextp__, const char* _vcname__, bool _vcisRoot__)
    : VerilatedModel{*_vcontextp__}
    , vlSymsp{new Vtb_dbg__Syms(contextp(), this, _vcname__, _vcisRoot__)}
    , m_evalLoop{*this, /*convergeLimit:*/ 10000}
    , rootp{&(vlSymsp->vlInst.TOP)}
{
    // Initialize RTMD
    VlRtmd* const rtmdp = new VlRtmd;
    rtmdp->m_modelp = this;
    rtmdp->m_symsp = vlSymsp;
    rtmdp->m_activityFlagsp = vlSymsp->vlInst.TOP.__Vactivity.data();
    rtmdp->m_actSetsTabp = Vtb_dbg__RtmdActSetTable[0];
    rtmdp->m_opt.m_trace = true;
    rtmdp->m_opt.m_traceParallel = false;
    rtmdp->m_opt.m_traceStructs = false;
    rtmdp->m_opt.m_traceUnderscore = false;
    rtmdp->m_opt.m_traceMaxArray = 32;
    rtmdp->m_opt.m_traceMaxWidth = 4096;
    rtmdp->m_chunkShift = 14;
    rtmdp->m_dataTypesTabpp = Vtb_dbg__RtmdDataTypeTable;
    rtmdp->m_globalSymsTabpp = Vtb_dbg__RtmdGlobalTable;
    rtmdp->m_hierTabpp = Vtb_dbg__RtmdHierTable;
    rtmdp->m_varTypesTabpp = Vtb_dbg__RtmdVarTypeTable;
    m_rtmdp = rtmdp;
    // Register model with the context
    contextp()->addModel(this);
}

Vtb_dbg::Vtb_dbg(const char* _vcname__)
    : Vtb_dbg(Verilated::threadContextp(), _vcname__)
{
}

//============================================================
// Destructor

Vtb_dbg::~Vtb_dbg() {
    delete vlSymsp;
}

//============================================================
// Evaluation function

#ifdef VL_DEBUG
void Vtb_dbg___024root___eval_debug_assertions(Vtb_dbg___024root* vlSelf);
#endif  // VL_DEBUG
VL_ATTR_COLD void Vtb_dbg___024root___eval_static(Vtb_dbg___024root* vlSelf);
void Vtb_dbg___024root___eval_initial(Vtb_dbg___024root* vlSelf);
VL_ATTR_COLD bool Vtb_dbg___024root___eval_stl(Vtb_dbg___024root* vlSelf, ::CData/*0:0*/ firstIteration);
void Vtb_dbg___024root___eval_sample(Vtb_dbg___024root* vlSelf);
bool Vtb_dbg___024root___eval_ico(Vtb_dbg___024root* vlSelf, ::CData/*0:0*/ firstIteration);
bool Vtb_dbg___024root___eval_act(Vtb_dbg___024root* vlSelf);
bool Vtb_dbg___024root___eval_inact(Vtb_dbg___024root* vlSelf);
bool Vtb_dbg___024root___eval_nba(Vtb_dbg___024root* vlSelf);
bool Vtb_dbg___024root___eval_obs(Vtb_dbg___024root* vlSelf);
bool Vtb_dbg___024root___eval_react(Vtb_dbg___024root* vlSelf);
void Vtb_dbg___024root___eval_postponed(Vtb_dbg___024root* vlSelf);
VL_ATTR_COLD void Vtb_dbg___024root___eval_final(Vtb_dbg___024root* vlSelf);
VL_ATTR_COLD void Vtb_dbg___024root___eval_dump_triggers__stl(Vtb_dbg___024root* vlSelf);
VL_ATTR_COLD void Vtb_dbg___024root___eval_dump_triggers__ico(Vtb_dbg___024root* vlSelf);
VL_ATTR_COLD void Vtb_dbg___024root___eval_dump_triggers__act(Vtb_dbg___024root* vlSelf);
VL_ATTR_COLD void Vtb_dbg___024root___eval_dump_triggers__nba(Vtb_dbg___024root* vlSelf);
VL_ATTR_COLD void Vtb_dbg___024root___eval_dump_triggers__obs(Vtb_dbg___024root* vlSelf);
VL_ATTR_COLD void Vtb_dbg___024root___eval_dump_triggers__react(Vtb_dbg___024root* vlSelf);

void Vtb_dbg::eval_step() {
    VL_DEBUG_IF(VL_DBG_MSGF("+++++TOP Evaluate Vtb_dbg::eval_step\n"); );
    m_evalLoop.eval();
}

void Vtb_dbg::evalBegin() {
#ifdef VL_DEBUG
    // Debug assertions
    Vtb_dbg___024root___eval_debug_assertions(&(vlSymsp->vlInst.TOP));
#endif  // VL_DEBUG
    if (m_didDump) {
        m_didDump = false;
        vlSymsp->vlInst.TOP.__Vactivity.fill(0);
    }
    vlSymsp->vlInst.TOP.__Vactivity[0] = 1;
    vlSymsp->__Vm_deleter.deleteAll();
}

void Vtb_dbg::evalEnd() {
    // Evaluate cleanup
    Verilated::endOfEval(vlSymsp->__Vm_evalMsgQp);
    vlSymsp->vlInst.TOP.__Vnontrivs.__VdlySched.cleanupForevered();
}

void Vtb_dbg::evalStatic() {
    Vtb_dbg___024root___eval_static(&(vlSymsp->vlInst.TOP));
}

void Vtb_dbg::evalInitial() {
    Vtb_dbg___024root___eval_initial(&(vlSymsp->vlInst.TOP));
}

bool Vtb_dbg::evalStl(bool firstIteration) {
    return Vtb_dbg___024root___eval_stl(&(vlSymsp->vlInst.TOP), firstIteration);
}

void Vtb_dbg::evalSample() {
    Vtb_dbg___024root___eval_sample(&(vlSymsp->vlInst.TOP));
}

bool Vtb_dbg::evalIco(bool firstIteration) {
    return Vtb_dbg___024root___eval_ico(&(vlSymsp->vlInst.TOP), firstIteration);
}

bool Vtb_dbg::evalAct() {
    return Vtb_dbg___024root___eval_act(&(vlSymsp->vlInst.TOP));
}

bool Vtb_dbg::evalInact() {
    return Vtb_dbg___024root___eval_inact(&(vlSymsp->vlInst.TOP));
}

bool Vtb_dbg::evalNba() {
    return Vtb_dbg___024root___eval_nba(&(vlSymsp->vlInst.TOP));
}

bool Vtb_dbg::evalObs() {
    return Vtb_dbg___024root___eval_obs(&(vlSymsp->vlInst.TOP));
}

bool Vtb_dbg::evalReact() {
    return Vtb_dbg___024root___eval_react(&(vlSymsp->vlInst.TOP));
}

void Vtb_dbg::evalPostponed() {
    Vtb_dbg___024root___eval_postponed(&(vlSymsp->vlInst.TOP));
}

void Vtb_dbg::evalFinal() {
    Vtb_dbg___024root___eval_final(&(vlSymsp->vlInst.TOP));
}

VL_ATTR_COLD void Vtb_dbg::dumpTriggersStl() {
    Vtb_dbg___024root___eval_dump_triggers__stl(&(vlSymsp->vlInst.TOP));
}

VL_ATTR_COLD void Vtb_dbg::dumpTriggersIco() {
    Vtb_dbg___024root___eval_dump_triggers__ico(&(vlSymsp->vlInst.TOP));
}

VL_ATTR_COLD void Vtb_dbg::dumpTriggersAct() {
    Vtb_dbg___024root___eval_dump_triggers__act(&(vlSymsp->vlInst.TOP));
}

VL_ATTR_COLD void Vtb_dbg::dumpTriggersNba() {
    Vtb_dbg___024root___eval_dump_triggers__nba(&(vlSymsp->vlInst.TOP));
}

VL_ATTR_COLD void Vtb_dbg::dumpTriggersObs() {
    Vtb_dbg___024root___eval_dump_triggers__obs(&(vlSymsp->vlInst.TOP));
}

VL_ATTR_COLD void Vtb_dbg::dumpTriggersReact() {
    Vtb_dbg___024root___eval_dump_triggers__react(&(vlSymsp->vlInst.TOP));
}

void Vtb_dbg::eval_end_step() {
    VL_DEBUG_IF(VL_DBG_MSGF("+eval_end_step Vtb_dbg::eval_end_step\n"); );
#ifdef VM_TRACE
    // Tracing
    if (VL_UNLIKELY(vlSymsp->__Vm_dumping)) vlSymsp->_traceDump();
#endif  // VM_TRACE
}

//============================================================
// Events and timing
bool Vtb_dbg::eventsPending() { return !vlSymsp->vlInst.TOP.__Vnontrivs.__VdlySched.empty() && !contextp()->gotFinish(); }

uint64_t Vtb_dbg::nextTimeSlot() { return vlSymsp->vlInst.TOP.__Vnontrivs.__VdlySched.nextTimeSlot(); }

//============================================================
// Utilities

const char* Vtb_dbg::name() const {
    return vlSymsp->name();
}

//============================================================
// Invoke final blocks

VL_ATTR_COLD void Vtb_dbg::final() {
    contextp()->executingFinal(true);
    evalFinal();
    contextp()->executingFinal(false);
}

//============================================================
// Implementations of abstract methods from VerilatedModel

const char* Vtb_dbg::hierName() const { return vlSymsp->name(); }
const char* Vtb_dbg::modelName() const { return "Vtb_dbg"; }
unsigned Vtb_dbg::threads() const { return 1; }
void Vtb_dbg::prepareClone() const { contextp()->prepareClone(); }
void Vtb_dbg::atClone() const {
    contextp()->threadPoolpOnClone();
}
