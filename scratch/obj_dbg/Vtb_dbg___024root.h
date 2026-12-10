// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Design internal header
// See Vtb_dbg.h for the primary calling header

#ifndef VERILATED_VTB_DBG___024ROOT_H_
#define VERILATED_VTB_DBG___024ROOT_H_  // guard

#include "verilated.h"
#include "verilated_timing.h"
#include "Vtb_dbg___024root.h"


class Vtb_dbg__Syms;
struct Vtb_dbg_tb_dbg__DOT__dut__DOT__decoded_reg_strb_t__struct__0 {
    ::CData/*0:0*/ __PVT__data;
    ::CData/*0:0*/ __PVT__side_effect;
    ::CData/*0:0*/ __PVT__readonly_reg;

    bool operator==(const Vtb_dbg_tb_dbg__DOT__dut__DOT__decoded_reg_strb_t__struct__0& rhs) const {
        return __PVT__data == rhs.__PVT__data
            && __PVT__side_effect == rhs.__PVT__side_effect
            && __PVT__readonly_reg == rhs.__PVT__readonly_reg;
    }
    bool operator!=(const Vtb_dbg_tb_dbg__DOT__dut__DOT__decoded_reg_strb_t__struct__0& rhs) const {
        return !(*this == rhs);
    }

    bool operator<(const Vtb_dbg_tb_dbg__DOT__dut__DOT__decoded_reg_strb_t__struct__0& rhs) const {
        if (__PVT__data < rhs.__PVT__data) return true;
        if (rhs.__PVT__data < __PVT__data) return false;
        if (__PVT__side_effect < rhs.__PVT__side_effect) return true;
        if (rhs.__PVT__side_effect < __PVT__side_effect) return false;
        if (__PVT__readonly_reg < rhs.__PVT__readonly_reg) return true;
        if (rhs.__PVT__readonly_reg < __PVT__readonly_reg) return false;
        return false;
    }
};
template <>
struct VlIsCustomStruct<Vtb_dbg_tb_dbg__DOT__dut__DOT__decoded_reg_strb_t__struct__0> : public std::true_type {};
struct Vtb_dbg___struct__1 {
    ::IData/*31:0*/ __PVT__next;
    ::CData/*0:0*/ __PVT__load_next;

    bool operator==(const Vtb_dbg___struct__1& rhs) const {
        return __PVT__next == rhs.__PVT__next
            && __PVT__load_next == rhs.__PVT__load_next;
    }
    bool operator!=(const Vtb_dbg___struct__1& rhs) const {
        return !(*this == rhs);
    }

    bool operator<(const Vtb_dbg___struct__1& rhs) const {
        if (__PVT__next < rhs.__PVT__next) return true;
        if (rhs.__PVT__next < __PVT__next) return false;
        if (__PVT__load_next < rhs.__PVT__load_next) return true;
        if (rhs.__PVT__load_next < __PVT__load_next) return false;
        return false;
    }
};
template <>
struct VlIsCustomStruct<Vtb_dbg___struct__1> : public std::true_type {};

struct Vtb_dbg___struct__0 {
    Vtb_dbg___struct__1 __PVT__value;

    bool operator==(const Vtb_dbg___struct__0& rhs) const {
        return __PVT__value == rhs.__PVT__value;
    }
    bool operator!=(const Vtb_dbg___struct__0& rhs) const {
        return !(*this == rhs);
    }

    bool operator<(const Vtb_dbg___struct__0& rhs) const {
        if (__PVT__value < rhs.__PVT__value) return true;
        if (rhs.__PVT__value < __PVT__value) return false;
        return false;
    }
};
template <>
struct VlIsCustomStruct<Vtb_dbg___struct__0> : public std::true_type {};

struct Vtb_dbg___struct__3 {
    ::IData/*31:0*/ __PVT__next;
    ::CData/*0:0*/ __PVT__load_next;

    bool operator==(const Vtb_dbg___struct__3& rhs) const {
        return __PVT__next == rhs.__PVT__next
            && __PVT__load_next == rhs.__PVT__load_next;
    }
    bool operator!=(const Vtb_dbg___struct__3& rhs) const {
        return !(*this == rhs);
    }

    bool operator<(const Vtb_dbg___struct__3& rhs) const {
        if (__PVT__next < rhs.__PVT__next) return true;
        if (rhs.__PVT__next < __PVT__next) return false;
        if (__PVT__load_next < rhs.__PVT__load_next) return true;
        if (rhs.__PVT__load_next < __PVT__load_next) return false;
        return false;
    }
};
template <>
struct VlIsCustomStruct<Vtb_dbg___struct__3> : public std::true_type {};

struct Vtb_dbg___struct__2 {
    Vtb_dbg___struct__3 __PVT__consume;

    bool operator==(const Vtb_dbg___struct__2& rhs) const {
        return __PVT__consume == rhs.__PVT__consume;
    }
    bool operator!=(const Vtb_dbg___struct__2& rhs) const {
        return !(*this == rhs);
    }

    bool operator<(const Vtb_dbg___struct__2& rhs) const {
        if (__PVT__consume < rhs.__PVT__consume) return true;
        if (rhs.__PVT__consume < __PVT__consume) return false;
        return false;
    }
};
template <>
struct VlIsCustomStruct<Vtb_dbg___struct__2> : public std::true_type {};

struct Vtb_dbg_tb_dbg__DOT__dut__DOT__field_combo_t__struct__0 {
    Vtb_dbg___struct__0 __PVT__data;
    Vtb_dbg___struct__2 __PVT__side_effect;

    bool operator==(const Vtb_dbg_tb_dbg__DOT__dut__DOT__field_combo_t__struct__0& rhs) const {
        return __PVT__data == rhs.__PVT__data
            && __PVT__side_effect == rhs.__PVT__side_effect;
    }
    bool operator!=(const Vtb_dbg_tb_dbg__DOT__dut__DOT__field_combo_t__struct__0& rhs) const {
        return !(*this == rhs);
    }

    bool operator<(const Vtb_dbg_tb_dbg__DOT__dut__DOT__field_combo_t__struct__0& rhs) const {
        if (__PVT__data < rhs.__PVT__data) return true;
        if (rhs.__PVT__data < __PVT__data) return false;
        if (__PVT__side_effect < rhs.__PVT__side_effect) return true;
        if (rhs.__PVT__side_effect < __PVT__side_effect) return false;
        return false;
    }
};
template <>
struct VlIsCustomStruct<Vtb_dbg_tb_dbg__DOT__dut__DOT__field_combo_t__struct__0> : public std::true_type {};
struct Vtb_dbg___struct__5 {
    ::IData/*31:0*/ __PVT__value;

    bool operator==(const Vtb_dbg___struct__5& rhs) const {
        return __PVT__value == rhs.__PVT__value;
    }
    bool operator!=(const Vtb_dbg___struct__5& rhs) const {
        return !(*this == rhs);
    }

    bool operator<(const Vtb_dbg___struct__5& rhs) const {
        if (__PVT__value < rhs.__PVT__value) return true;
        if (rhs.__PVT__value < __PVT__value) return false;
        return false;
    }
};
template <>
struct VlIsCustomStruct<Vtb_dbg___struct__5> : public std::true_type {};

struct Vtb_dbg___struct__4 {
    Vtb_dbg___struct__5 __PVT__value;

    bool operator==(const Vtb_dbg___struct__4& rhs) const {
        return __PVT__value == rhs.__PVT__value;
    }
    bool operator!=(const Vtb_dbg___struct__4& rhs) const {
        return !(*this == rhs);
    }

    bool operator<(const Vtb_dbg___struct__4& rhs) const {
        if (__PVT__value < rhs.__PVT__value) return true;
        if (rhs.__PVT__value < __PVT__value) return false;
        return false;
    }
};
template <>
struct VlIsCustomStruct<Vtb_dbg___struct__4> : public std::true_type {};

struct Vtb_dbg___struct__7 {
    ::IData/*31:0*/ __PVT__value;

    bool operator==(const Vtb_dbg___struct__7& rhs) const {
        return __PVT__value == rhs.__PVT__value;
    }
    bool operator!=(const Vtb_dbg___struct__7& rhs) const {
        return !(*this == rhs);
    }

    bool operator<(const Vtb_dbg___struct__7& rhs) const {
        if (__PVT__value < rhs.__PVT__value) return true;
        if (rhs.__PVT__value < __PVT__value) return false;
        return false;
    }
};
template <>
struct VlIsCustomStruct<Vtb_dbg___struct__7> : public std::true_type {};

struct Vtb_dbg___struct__6 {
    Vtb_dbg___struct__7 __PVT__consume;

    bool operator==(const Vtb_dbg___struct__6& rhs) const {
        return __PVT__consume == rhs.__PVT__consume;
    }
    bool operator!=(const Vtb_dbg___struct__6& rhs) const {
        return !(*this == rhs);
    }

    bool operator<(const Vtb_dbg___struct__6& rhs) const {
        if (__PVT__consume < rhs.__PVT__consume) return true;
        if (rhs.__PVT__consume < __PVT__consume) return false;
        return false;
    }
};
template <>
struct VlIsCustomStruct<Vtb_dbg___struct__6> : public std::true_type {};

struct Vtb_dbg_tb_dbg__DOT__dut__DOT__field_storage_t__struct__0 {
    Vtb_dbg___struct__4 __PVT__data;
    Vtb_dbg___struct__6 __PVT__side_effect;

    bool operator==(const Vtb_dbg_tb_dbg__DOT__dut__DOT__field_storage_t__struct__0& rhs) const {
        return __PVT__data == rhs.__PVT__data
            && __PVT__side_effect == rhs.__PVT__side_effect;
    }
    bool operator!=(const Vtb_dbg_tb_dbg__DOT__dut__DOT__field_storage_t__struct__0& rhs) const {
        return !(*this == rhs);
    }

    bool operator<(const Vtb_dbg_tb_dbg__DOT__dut__DOT__field_storage_t__struct__0& rhs) const {
        if (__PVT__data < rhs.__PVT__data) return true;
        if (rhs.__PVT__data < __PVT__data) return false;
        if (__PVT__side_effect < rhs.__PVT__side_effect) return true;
        if (rhs.__PVT__side_effect < __PVT__side_effect) return false;
        return false;
    }
};
template <>
struct VlIsCustomStruct<Vtb_dbg_tb_dbg__DOT__dut__DOT__field_storage_t__struct__0> : public std::true_type {};

class alignas(VL_CACHE_LINE_BYTES) Vtb_dbg___024root final {
  public:

    // TRIVIALLY CONSTRUCTIBLE STATE
    // Anonymous structures to workaround compiler member-count bugs
    struct {
        ::CData/*0:0*/ tb_dbg__DOT__clk;
        ::CData/*0:0*/ tb_dbg__DOT__rst;
        ::CData/*3:0*/ tb_dbg__DOT__awaddr;
        ::CData/*2:0*/ tb_dbg__DOT__awprot;
        ::CData/*0:0*/ tb_dbg__DOT__awvalid;
        ::CData/*3:0*/ tb_dbg__DOT__wstrb;
        ::CData/*0:0*/ tb_dbg__DOT__wvalid;
        ::CData/*0:0*/ tb_dbg__DOT__bready;
        ::CData/*3:0*/ tb_dbg__DOT__araddr;
        ::CData/*2:0*/ tb_dbg__DOT__arprot;
        ::CData/*0:0*/ tb_dbg__DOT__arvalid;
        ::CData/*0:0*/ tb_dbg__DOT__rready;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__s_axil_awready;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__s_axil_wready;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__s_axil_bvalid;
        ::CData/*1:0*/ tb_dbg__DOT__dut__DOT__s_axil_bresp;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__s_axil_arready;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__s_axil_rvalid;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__cpuif_req;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__cpuif_req_is_wr;
        ::CData/*3:0*/ tb_dbg__DOT__dut__DOT__cpuif_addr;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__cpuif_req_stall_wr;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__cpuif_rd_ack;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__cpuif_rd_err;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__cpuif_wr_ack;
        ::CData/*2:0*/ tb_dbg__DOT__dut__DOT__axil_n_in_flight;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__axil_prev_was_rd;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__axil_arvalid;
        ::CData/*3:0*/ tb_dbg__DOT__dut__DOT__axil_araddr;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__axil_ar_accept;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__axil_awvalid;
        ::CData/*3:0*/ tb_dbg__DOT__dut__DOT__axil_awaddr;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__axil_wvalid;
        ::CData/*3:0*/ tb_dbg__DOT__dut__DOT__axil_wstrb;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__axil_aw_accept;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__axil_resp_acked;
        ::CData/*2:0*/ tb_dbg__DOT__dut__DOT__axil_resp_wptr;
        ::CData/*2:0*/ tb_dbg__DOT__dut__DOT__axil_resp_rptr;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__cpuif_req_masked;
        ::CData/*1:0*/ tb_dbg__DOT__dut__DOT__cpuif_req_stall_sr;
        Vtb_dbg_tb_dbg__DOT__dut__DOT__decoded_reg_strb_t__struct__0 tb_dbg__DOT__dut__DOT__decoded_reg_strb;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__decoded_err;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__side_effect__DOT____PVT__consume__DOT____PVT__load_next;
        Vtb_dbg___struct__3 tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__side_effect__DOT____PVT__consume;
        Vtb_dbg___struct__2 tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__side_effect;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data__DOT____PVT__value__DOT____PVT__load_next;
        Vtb_dbg___struct__1 tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data__DOT____PVT__value;
        Vtb_dbg___struct__0 tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data;
        Vtb_dbg_tb_dbg__DOT__dut__DOT__field_combo_t__struct__0 tb_dbg__DOT__dut__DOT__field_combo;
        Vtb_dbg___struct__7 tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__side_effect__DOT____PVT__consume;
        Vtb_dbg___struct__6 tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__side_effect;
        Vtb_dbg___struct__5 tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__data__DOT____PVT__value;
        Vtb_dbg___struct__4 tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__data;
        Vtb_dbg_tb_dbg__DOT__dut__DOT__field_storage_t__struct__0 tb_dbg__DOT__dut__DOT__field_storage;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__readback_done_rt;
        ::CData/*0:0*/ tb_dbg__DOT__dut__DOT__readback_err_rt;
        ::CData/*3:0*/ tb_dbg__DOT__dut__DOT__readback_addr_rt;
        ::CData/*0:0*/ __Vdfg_Regularize_320;
        ::CData/*0:0*/ __Vtrigprevexpr___TOP__tb_dbg__DOT__clk__0;
        ::IData/*31:0*/ tb_dbg__DOT__wdata;
        ::IData/*31:0*/ tb_dbg__DOT__cycle;
        ::IData/*31:0*/ tb_dbg__DOT__dut__DOT__s_axil_rdata;
        ::IData/*31:0*/ tb_dbg__DOT__dut__DOT__cpuif_wr_biten;
        ::IData/*31:0*/ tb_dbg__DOT__dut__DOT__cpuif_rd_data;
    };
    struct {
        ::IData/*31:0*/ tb_dbg__DOT__dut__DOT__axil_wdata;
        ::IData/*31:0*/ tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__side_effect__DOT____PVT__consume__DOT____PVT__next;
        ::IData/*31:0*/ tb_dbg__DOT__dut__DOT__field_combo__DOT____PVT__data__DOT____PVT__value__DOT____PVT__next;
        ::IData/*31:0*/ tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__side_effect__DOT____PVT__consume__DOT____PVT__value;
        ::IData/*31:0*/ tb_dbg__DOT__dut__DOT__field_storage__DOT____PVT__data__DOT____PVT__value__DOT____PVT__value;
        ::IData/*31:0*/ tb_dbg__DOT__dut__DOT__readback_data;
        ::VlUnpacked<::CData/*0:0*/, 4> tb_dbg__DOT__dut__DOT__axil_resp_buffer_is_wr;
        ::VlUnpacked<::CData/*0:0*/, 4> tb_dbg__DOT__dut__DOT__axil_resp_buffer_err;
        ::VlUnpacked<::IData/*31:0*/, 4> tb_dbg__DOT__dut__DOT__axil_resp_buffer_rdata;
        ::VlUnpacked<::IData/*31:0*/, 2> tb_dbg__DOT__dut__DOT__readback_data_rt_c;
        ::VlUnpacked<::IData/*31:0*/, 2> tb_dbg__DOT__dut__DOT__readback_data_rt;
        ::VlUnpacked<::QData/*63:0*/, 1> __VstlTriggered;
        ::VlUnpacked<::QData/*63:0*/, 1> __VicoTriggered;
        ::VlUnpacked<::QData/*63:0*/, 1> __VactTriggered;
        ::VlUnpacked<::QData/*63:0*/, 1> __VactTriggeredAcc;
        ::VlUnpacked<::QData/*63:0*/, 1> __VnbaTriggered;
        ::VlUnpacked<::CData/*0:0*/, 8> __Vactivity;
    };

    // NOT TRIVIALLY CONSTRUCTIBLE STATE
    union {
        struct {
            ::VlDelayScheduler __VdlySched;
            ::VlTriggerScheduler __VtrigSched_h04a07139__0;
            ::VlTriggerScheduler __VtrigSched_h04a07000__0;
        } __Vnontrivs;
    };

    // INTERNAL VARIABLES
    Vtb_dbg__Syms* vlSymsp;
    const char* vlNamep;

    // CONSTRUCTORS
    Vtb_dbg___024root(Vtb_dbg__Syms* symsp, const char* namep);
    ~Vtb_dbg___024root();
    VL_UNCOPYABLE(Vtb_dbg___024root);
    VL_UNMOVABLE(Vtb_dbg___024root);

    // INTERNAL METHODS
};


#endif  // guard
