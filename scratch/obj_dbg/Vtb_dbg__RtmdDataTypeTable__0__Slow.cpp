// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: RTMD data type table

#include "Vtb_dbg__pch.h"

#include "verilated_rtmd.h"

#if defined(__GNUC__)
# pragma GCC diagnostic push
# pragma GCC diagnostic ignored "-Winvalid-offsetof"
#endif

VL_CONSTINIT_CXX20 extern const VlRtmdDataTypeRow Vtb_dbg__RtmdDataTypeTable__chunk__0[] = {
    /*0*/ VlRtmdDataTypeRow::Atom{VlRtmdDataTypeRow::Atom::Kind::LOGIC, false, 1}, // logic
    /*1*/ VlRtmdDataTypeRow::PackedArray{3, 0, 0, false}, // [3:0] of #0
    /*2*/ VlRtmdDataTypeRow::PackedArray{2, 0, 0, false}, // [2:0] of #0
    /*3*/ VlRtmdDataTypeRow::PackedArray{31, 0, 0, false}, // [31:0] of #0
    /*4*/ VlRtmdDataTypeRow::PackedArray{1, 0, 0, false}, // [1:0] of #0
    /*5*/ VlRtmdDataTypeRow::Atom{VlRtmdDataTypeRow::Atom::Kind::INTEGER, true, 32}, // integer signed
    /*6*/ VlRtmdDataTypeRow::Atom{VlRtmdDataTypeRow::Atom::Kind::BIT, false, 1}, // bit
    /*7*/ VlRtmdDataTypeRow::PackedArray{31, 0, 6, true}, // signed [31:0] of #6
    /*8*/ VlRtmdDataTypeRow::PackedArray{31, 0, 6, false}, // [31:0] of #6
    /*9*/ VlRtmdDataTypeRow::UnpackedArray{0, 3, 0, sizeof(::CData/*0:0*/)}, // [0:3] of #0
    /*10*/ VlRtmdDataTypeRow::UnpackedArray{0, 3, 3, sizeof(::IData/*31:0*/)}, // [0:3] of #3
    /*11*/ VlRtmdDataTypeRow::UnpackedStruct{3}, // struct
    /*12*/ VlRtmdDataTypeRow::Member{"data", 0, offsetof(Vtb_dbg_tb_dbg__DOT__dut__DOT__decoded_reg_strb_t__struct__0, __PVT__data)}, // member data of #0
    /*13*/ VlRtmdDataTypeRow::Member{"side_effect", 0, offsetof(Vtb_dbg_tb_dbg__DOT__dut__DOT__decoded_reg_strb_t__struct__0, __PVT__side_effect)}, // member side_effect of #0
    /*14*/ VlRtmdDataTypeRow::Member{"readonly_reg", 0, offsetof(Vtb_dbg_tb_dbg__DOT__dut__DOT__decoded_reg_strb_t__struct__0, __PVT__readonly_reg)}, // member readonly_reg of #0
    /*15*/ VlRtmdDataTypeRow::UnpackedStruct{2}, // struct
    /*16*/ VlRtmdDataTypeRow::Member{"next", 3, offsetof(Vtb_dbg___struct__1, __PVT__next)}, // member next of #3
    /*17*/ VlRtmdDataTypeRow::Member{"load_next", 0, offsetof(Vtb_dbg___struct__1, __PVT__load_next)}, // member load_next of #0
    /*18*/ VlRtmdDataTypeRow::UnpackedStruct{1}, // struct
    /*19*/ VlRtmdDataTypeRow::Member{"value", 15, offsetof(Vtb_dbg___struct__0, __PVT__value)}, // member value of #15
    /*20*/ VlRtmdDataTypeRow::UnpackedStruct{2}, // struct
    /*21*/ VlRtmdDataTypeRow::Member{"next", 3, offsetof(Vtb_dbg___struct__3, __PVT__next)}, // member next of #3
    /*22*/ VlRtmdDataTypeRow::Member{"load_next", 0, offsetof(Vtb_dbg___struct__3, __PVT__load_next)}, // member load_next of #0
    /*23*/ VlRtmdDataTypeRow::UnpackedStruct{1}, // struct
    /*24*/ VlRtmdDataTypeRow::Member{"consume", 20, offsetof(Vtb_dbg___struct__2, __PVT__consume)}, // member consume of #20
    /*25*/ VlRtmdDataTypeRow::UnpackedStruct{2}, // struct
    /*26*/ VlRtmdDataTypeRow::Member{"data", 18, offsetof(Vtb_dbg_tb_dbg__DOT__dut__DOT__field_combo_t__struct__0, __PVT__data)}, // member data of #18
    /*27*/ VlRtmdDataTypeRow::Member{"side_effect", 23, offsetof(Vtb_dbg_tb_dbg__DOT__dut__DOT__field_combo_t__struct__0, __PVT__side_effect)}, // member side_effect of #23
    /*28*/ VlRtmdDataTypeRow::UnpackedStruct{1}, // struct
    /*29*/ VlRtmdDataTypeRow::Member{"value", 3, offsetof(Vtb_dbg___struct__5, __PVT__value)}, // member value of #3
    /*30*/ VlRtmdDataTypeRow::UnpackedStruct{1}, // struct
    /*31*/ VlRtmdDataTypeRow::Member{"value", 28, offsetof(Vtb_dbg___struct__4, __PVT__value)}, // member value of #28
    /*32*/ VlRtmdDataTypeRow::UnpackedStruct{1}, // struct
    /*33*/ VlRtmdDataTypeRow::Member{"value", 3, offsetof(Vtb_dbg___struct__7, __PVT__value)}, // member value of #3
    /*34*/ VlRtmdDataTypeRow::UnpackedStruct{1}, // struct
    /*35*/ VlRtmdDataTypeRow::Member{"consume", 32, offsetof(Vtb_dbg___struct__6, __PVT__consume)}, // member consume of #32
    /*36*/ VlRtmdDataTypeRow::UnpackedStruct{2}, // struct
    /*37*/ VlRtmdDataTypeRow::Member{"data", 30, offsetof(Vtb_dbg_tb_dbg__DOT__dut__DOT__field_storage_t__struct__0, __PVT__data)}, // member data of #30
    /*38*/ VlRtmdDataTypeRow::Member{"side_effect", 34, offsetof(Vtb_dbg_tb_dbg__DOT__dut__DOT__field_storage_t__struct__0, __PVT__side_effect)}, // member side_effect of #34
    /*39*/ VlRtmdDataTypeRow::UnpackedArray{0, 1, 3, sizeof(::IData/*31:0*/)}, // [0:1] of #3
    /*40*/ VlRtmdDataTypeRow::End{}, // end of table
};

#if defined(__GNUC__)
# pragma GCC diagnostic pop
#endif
