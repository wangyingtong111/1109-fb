//========================================================================
// VResourceBoard__cf3c6d661d46604f_v.cpp
//========================================================================
// This file provides a template for the C wrapper used in the import
// pass. The wrapper exposes a C interface to CFFI so that a
// Verilator-generated C++ model can be driven from Python.
// This templated is based on PyMTL v2.

#include "obj_dir_ResourceBoard__cf3c6d661d46604f/VResourceBoard__cf3c6d661d46604f.h"
#include "stdio.h"
#include "stdint.h"
#include "verilated.h"
#include "verilated_vcd_c.h"

// set to true if the model has clk signal
#define HAS_CLK 1

// set to true when VCD tracing is enabled in Verilator
#define DUMP_VCD 0

// set to true to enable on-demand VCD dumping
#define ON_DEMAND_DUMP_VCD 0

// top level port to be used in on-demand VCD dumping; only dump vars when
// that port has a non-zero value.
#define ON_DEMAND_VCD_ENABLE 0

// set to true when Verilog module has line tracing
#define VLINETRACE 0

#if VLINETRACE
#include "obj_dir_ResourceBoard__cf3c6d661d46604f/VResourceBoard__cf3c6d661d46604f__Syms.h"
#include "svdpi.h"
#endif

//------------------------------------------------------------------------
// CFFI Interface
//------------------------------------------------------------------------
// simulation methods and model interface ports exposed to CFFI

extern "C" {
  typedef struct {

    // Exposed port interface
    unsigned char * busy;
    unsigned char * clk;
    unsigned char * done_drop;
    unsigned short * done_epoch;
    unsigned char * done_id;
    unsigned char * done_ok;
    unsigned char * done_slot;
    unsigned char * done_valid;
    unsigned char * free;
    unsigned char * grant_all_mask;
    unsigned char * grant_any;
    unsigned short * grant_epoch[1];
    unsigned char * grant_id[1];
    unsigned char * grant_mask[1];
    unsigned char * grant_valid[1];
    unsigned char * query_available;
    unsigned char * query_free;
    unsigned char * query_mask;
    unsigned char * req_accept;
    unsigned char * req_failed;
    unsigned char * req_grant_mask;
    unsigned char * req_granted;
    unsigned char * req_id;
    unsigned char * req_invalid;
    unsigned char * req_mask;
    unsigned char * req_ready;
    unsigned char * req_slot;
    unsigned char * req_status;
    unsigned char * req_valid;
    unsigned char * req_waiting;
    unsigned char * reset;
    unsigned char * slot_empty[1];
    unsigned short * slot_epoch[1];
    unsigned char * slot_granted[1];
    unsigned char * slot_id[1];
    unsigned char * slot_mask[1];
    unsigned char * slot_valid[1];
    unsigned char * slot_waiting[1];

    // Verilator model
    void * model;

    // VCD state
    int _vcd_en;

    // VCD tracing helpers
    #if DUMP_VCD
    void *        tfp;
    unsigned int  trace_time;
    #endif

  } VResourceBoard__cf3c6d661d46604f_t;

  // Exposed methods
  VResourceBoard__cf3c6d661d46604f_t * create_model( const char * );
  void destroy_model( VResourceBoard__cf3c6d661d46604f_t *);
  void comb_eval( VResourceBoard__cf3c6d661d46604f_t * );
  void seq_eval( VResourceBoard__cf3c6d661d46604f_t * );
  void assert_en( bool en );

  #if VLINETRACE
  void trace( VResourceBoard__cf3c6d661d46604f_t *, char * );
  #endif

}

//------------------------------------------------------------------------
// sc_time_stamp
//------------------------------------------------------------------------
// Must be defined so the simulator knows the current time. Called by
// $time in Verilog. See:
// http://www.veripool.org/projects/verilator/wiki/Faq

vluint64_t g_main_time = 0;

double sc_time_stamp()
{

  return g_main_time;

}

//------------------------------------------------------------------------
// create_model()
//------------------------------------------------------------------------
// Construct a new verilator simulation, initialize interface signals
// exposed via CFFI, and setup VCD tracing if enabled.

VResourceBoard__cf3c6d661d46604f_t * create_model( const char *vcd_filename ) {

  VResourceBoard__cf3c6d661d46604f_t * m;
  VResourceBoard__cf3c6d661d46604f   * model;

  Verilated::randReset( 0 );
  Verilated::randSeed( 0 );

  m     = (VResourceBoard__cf3c6d661d46604f_t *) malloc( sizeof(VResourceBoard__cf3c6d661d46604f_t) );
  model = new VResourceBoard__cf3c6d661d46604f();

  m->model = (void *) model;

  // Enable tracing. We have added a feature where if the vcd_filename is
  // "" then we don't do any VCD dumping even if DUMP_VCD is true.

  m->_vcd_en = 0;
  #if DUMP_VCD
  if ( strlen( vcd_filename ) != 0 ) {
    m->_vcd_en = 1;
    Verilated::traceEverOn( true );
    VerilatedVcdC * tfp = new VerilatedVcdC();

    model->trace( tfp, 99 );
    tfp->spTrace()->set_time_resolution( "10ps" );
    tfp->open( vcd_filename );

    m->tfp        = (void *) tfp;
    m->trace_time = 0;
  }
  #endif

  // initialize exposed model interface pointers
  m->busy = &model->busy;
  m->clk = &model->clk;
  m->done_drop = &model->done_drop;
  m->done_epoch = &model->done_epoch;
  m->done_id = &model->done_id;
  m->done_ok = &model->done_ok;
  m->done_slot = &model->done_slot;
  m->done_valid = &model->done_valid;
  m->free = &model->free;
  m->grant_all_mask = &model->grant_all_mask;
  m->grant_any = &model->grant_any;
  for ( int i_0 = 0; i_0 < 1; i_0++ )

    m->grant_epoch[i_0] = &model->grant_epoch[i_0];

  for ( int i_0 = 0; i_0 < 1; i_0++ )

    m->grant_id[i_0] = &model->grant_id[i_0];

  for ( int i_0 = 0; i_0 < 1; i_0++ )

    m->grant_mask[i_0] = &model->grant_mask[i_0];

  for ( int i_0 = 0; i_0 < 1; i_0++ )

    m->grant_valid[i_0] = &model->grant_valid[i_0];

  m->query_available = &model->query_available;
  m->query_free = &model->query_free;
  m->query_mask = &model->query_mask;
  m->req_accept = &model->req_accept;
  m->req_failed = &model->req_failed;
  m->req_grant_mask = &model->req_grant_mask;
  m->req_granted = &model->req_granted;
  m->req_id = &model->req_id;
  m->req_invalid = &model->req_invalid;
  m->req_mask = &model->req_mask;
  m->req_ready = &model->req_ready;
  m->req_slot = &model->req_slot;
  m->req_status = &model->req_status;
  m->req_valid = &model->req_valid;
  m->req_waiting = &model->req_waiting;
  m->reset = &model->reset;
  for ( int i_0 = 0; i_0 < 1; i_0++ )

    m->slot_empty[i_0] = &model->slot_empty[i_0];

  for ( int i_0 = 0; i_0 < 1; i_0++ )

    m->slot_epoch[i_0] = &model->slot_epoch[i_0];

  for ( int i_0 = 0; i_0 < 1; i_0++ )

    m->slot_granted[i_0] = &model->slot_granted[i_0];

  for ( int i_0 = 0; i_0 < 1; i_0++ )

    m->slot_id[i_0] = &model->slot_id[i_0];

  for ( int i_0 = 0; i_0 < 1; i_0++ )

    m->slot_mask[i_0] = &model->slot_mask[i_0];

  for ( int i_0 = 0; i_0 < 1; i_0++ )

    m->slot_valid[i_0] = &model->slot_valid[i_0];

  for ( int i_0 = 0; i_0 < 1; i_0++ )

    m->slot_waiting[i_0] = &model->slot_waiting[i_0];


  return m;

}

//------------------------------------------------------------------------
// destroy_model()
//------------------------------------------------------------------------
// Finalize the Verilator simulation, close files, call destructors.

void destroy_model( VResourceBoard__cf3c6d661d46604f_t * m ) {

  #if VM_COVERAGE
    VerilatedCov::write( "coverage.dat" );
  #endif

  VResourceBoard__cf3c6d661d46604f * model = (VResourceBoard__cf3c6d661d46604f *) m->model;

  // finalize verilator simulation
  model->final();

  #if DUMP_VCD
  if ( m->_vcd_en ) {
    // printf("DESTROYING %d\n", m->trace_time);
    VerilatedVcdC * tfp = (VerilatedVcdC *) m->tfp;
    tfp->close();
  }
  #endif

  delete model;

}

//------------------------------------------------------------------------
// comb_eval()
//------------------------------------------------------------------------
// Simulate one time-step in the Verilated model.

void comb_eval( VResourceBoard__cf3c6d661d46604f_t * m ) {

  VResourceBoard__cf3c6d661d46604f * model = (VResourceBoard__cf3c6d661d46604f *) m->model;

  // evaluate one time step
  model->eval();

  // Shunning: calling dump multiple times leads to unsuppressable warning
  //           under verilator 4.036
  // #if DUMP_VCD
  // if ( m->_vcd_en ) {
  //   // dump current signal values
  //   VerilatedVcdC * tfp = (VerilatedVcdC *) m->tfp;
  //   tfp->dump( m->trace_time );
  //   tfp->flush();
  // }
  // #endif

}

//------------------------------------------------------------------------
// seq_eval()
//------------------------------------------------------------------------
// Simulate the positive clock edge in the Verilated model.

void seq_eval( VResourceBoard__cf3c6d661d46604f_t * m ) {

  VResourceBoard__cf3c6d661d46604f * model = (VResourceBoard__cf3c6d661d46604f *) m->model;

  // evaluate one time cycle

  #if HAS_CLK
  model->clk = 0;
  #endif

  model->eval();

  #if DUMP_VCD
  if ( m->_vcd_en && (ON_DEMAND_VCD_ENABLE || !ON_DEMAND_DUMP_VCD) ) {

    // update simulation time only on clock toggle
    m->trace_time += 50;
    g_main_time   += 50;

    // dump current signal values
    VerilatedVcdC * tfp = (VerilatedVcdC *) m->tfp;
    tfp->dump( m->trace_time );
    tfp->flush();

  }
  #endif

  #if HAS_CLK
  model->clk = 1;
  #endif

  model->eval();

  #if DUMP_VCD
  if ( m->_vcd_en && (ON_DEMAND_VCD_ENABLE || !ON_DEMAND_DUMP_VCD) ) {

    // update simulation time only on clock toggle
    m->trace_time += 50;
    g_main_time += 50;

    // dump current signal values
    VerilatedVcdC * tfp = (VerilatedVcdC *) m->tfp;
    tfp->dump( m->trace_time );
    tfp->flush();

  }
  #endif
}

//------------------------------------------------------------------------
// assert_en()
//------------------------------------------------------------------------
// Enable or disable assertions controlled by --assert

void assert_en( bool en ) {

  Verilated::assertOn(en);

}

//------------------------------------------------------------------------
// trace()
//------------------------------------------------------------------------
// Note that we assume a trace string buffer of 512 characters. This is
// assumed in a couple of places, including the Python wrapper template
// and the Verilog vc/trace.v code. So if we change it, we need to change
// it everywhere.

#if VLINETRACE
void trace( VResourceBoard__cf3c6d661d46604f_t * m, char* str ) {

  VResourceBoard__cf3c6d661d46604f * model = (VResourceBoard__cf3c6d661d46604f *) m->model;

  const int nchars = 512;
  const int nwords = nchars/4;

  uint32_t words[nwords];
  words[0] = nchars-1;

  // Setup scope for accessing the line tracing function throug DPI.
  // Note, I tried using just this:
  //
  //  svSetScope( svGetScopeFromName("TOP.v.verilog_module") );
  //
  // but it did not seem to work. We would see correct line tracing for
  // the first test case but not any of the remaining tests cases. After
  // digging around a bit, it seemed like the line_trace task was still
  // associated with the very first model as opposed to the newly
  // instantiated models. Directly setting the scope seemed to fix
  // this issue.
  //
  // Note that this issue implies that the mysterious extra .v is no
  // longer present:
  //
  //  https://www.veripool.org/issues/1050-Verilator-Extra-v-in-full-signal-pathnames
  //
  // So now we need to explicitly use the model name instead of
  // Vscope_v__verilog_module.

  // PP: also note that since we add a wrapper around the external Verilog
  // module, the scope we are trying to set is actually the _wrapped_ module
  // which is called `v`.

  svSetScope( &model->__VlSymsp->__Vscope_ResourceBoard___05Fcf3c6d661d46604f__v );
  model->line_trace( words );

  // Note that the way the line tracing works, the line tracing function
  // will store how the last character used in the line trace in the
  // first element of the word array. The line tracing functions store
  // the line trace starting from the most-signicant character due to the
  // way that Verilog handles strings.

  int nchar_last  = words[0];
  int nchars_used = ( nchars - 1 - nchar_last );

  // We subtract since one of the words (i.e., 4 characters) is for
  // storing the nchars_used.

  assert ( nchars_used < (nchars - 4) );

  // Now we need to iterate from the most-significant character to the
  // last character written by the line tracing functions and copy these
  // characters into the given character array. So we are kind of
  // flipping the order of the characters due to the different between
  // how Verilog and C handle strings.

  int j = 0;
  for ( int i = nchars-1; i > nchar_last; i-- ) {
    char c = static_cast<char>( words[i/4] >> (8*(i%4)) );
    str[j] = c;
    j++;
  }
  str[j] = '\0';

}
#endif
