// Lean compiler output
// Module: ScratchLean.Basic
// Imports: public import Init public meta import Init public import Lean public import Lean.Server.FileWorker public import Lean.Util.CollectAxioms
#include <lean/lean.h>
#if defined(__clang__)
#pragma clang diagnostic ignored "-Wunused-parameter"
#pragma clang diagnostic ignored "-Wunused-label"
#elif defined(__GNUC__) && !defined(__CLANG__)
#pragma GCC diagnostic ignored "-Wunused-parameter"
#pragma GCC diagnostic ignored "-Wunused-label"
#pragma GCC diagnostic ignored "-Wunused-but-set-variable"
#endif
#ifdef __cplusplus
extern "C" {
#endif
lean_object* l_List_reverse___redArg(lean_object*);
lean_object* l_Lean_instReprLevel_repr(lean_object*, lean_object*);
lean_object* l_Std_Format_pretty(lean_object*, lean_object*, lean_object*, lean_object*);
lean_object* l_Std_DTreeMap_Internal_Impl_Const_get_x3f___at___00Lean_Server_FileWorker_handleRpcRelease_spec__0___redArg(lean_object*, uint64_t);
lean_object* lean_st_ref_get(lean_object*);
lean_object* l_Lean_Name_fromJson_x3f(lean_object*);
lean_object* l_Lean_Name_toStringWithToken___at___00Lean_Name_toString_spec__0(lean_object*, uint8_t);
lean_object* lean_string_append(lean_object*, lean_object*);
lean_object* l_Lean_Json_compress(lean_object*);
lean_object* lean_st_ref_take(lean_object*);
lean_object* l_Prod_map___redArg(lean_object*, lean_object*, lean_object*);
lean_object* lean_st_ref_set(lean_object*, lean_object*);
lean_object* l_Lean_Server_RequestM_mapTaskCheap___redArg(lean_object*, lean_object*, lean_object*);
lean_object* l_Lean_Environment_find_x3f(lean_object*, lean_object*, uint8_t);
lean_object* l_Lean_Json_mkObj(lean_object*);
lean_object* l_Lean_ConstantInfo_type(lean_object*);
lean_object* l_Lean_Expr_getUsedConstants(lean_object*);
lean_object* l_Lean_JsonNumber_fromNat(lean_object*);
lean_object* lean_array_mk(lean_object*);
lean_object* l_Lean_Array_toJson___at___00Lean_Server_Test_Runner_Client_instToJsonHyp_toJson_spec__1(lean_object*);
lean_object* lean_mk_empty_array_with_capacity(lean_object*);
lean_object* lean_array_push(lean_object*, lean_object*);
lean_object* l_Lean_instReprBinderInfo_repr(uint8_t, lean_object*);
lean_object* l_Lean_instReprLiteral_repr(lean_object*, lean_object*);
lean_object* lean_array_to_list(lean_object*);
lean_object* l_Lean_ConstantInfo_value_x3f(lean_object*, uint8_t);
extern lean_object* l___private_Lean_Util_CollectAxioms_0__Lean_instInhabitedExportedAxiomsState;
lean_object* l_Lean_Environment_setExporting(lean_object*, uint8_t);
extern lean_object* l___private_Lean_Util_CollectAxioms_0__Lean_exportedAxiomsExt;
lean_object* l_Lean_PersistentEnvExtension_getState___redArg(lean_object*, lean_object*, lean_object*, lean_object*, lean_object*);
lean_object* l___private_Lean_Util_CollectAxioms_0__Lean_ExportedAxiomsState_find_x3f___boxed(lean_object*, lean_object*, lean_object*);
lean_object* l___private_Lean_Util_CollectAxioms_0__Lean_CollectAxioms_collectAndGet___boxed(lean_object*, lean_object*, lean_object*, lean_object*);
lean_object* l___private_Lean_Util_CollectAxioms_0__Lean_CollectAxioms_runM___redArg(lean_object*, lean_object*);
lean_object* l_Lean_Server_RequestM_readDoc___at___00Lean_Server_FileWorker_handlePostRequestSpecialCases_spec__0(lean_object*);
lean_object* l_Lean_AsyncList_waitAll___redArg(lean_object*);
lean_object* lean_io_wait(lean_object*);
lean_object* l_List_getLast_x3f___redArg(lean_object*);
lean_object* l_Lean_Server_RequestM_runCoreM___redArg(lean_object*, lean_object*, lean_object*);
lean_object* l_Lean_Server_RequestM_pureTask___redArg(lean_object*, lean_object*);
lean_object* l_Lean_Name_mkStr1(lean_object*);
LEAN_EXPORT lean_object* lp_ScratchLean_List_mapTR_loop___at___00exprJson_spec__0(lean_object*, lean_object*);
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_List_toJson___at___00exprJson_spec__1(lean_object*);
static const lean_string_object lp_ScratchLean_exprJson___closed__0_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 5, .m_capacity = 5, .m_length = 4, .m_data = "bvar"};
static const lean_object* lp_ScratchLean_exprJson___closed__0 = (const lean_object*)&lp_ScratchLean_exprJson___closed__0_value;
static const lean_string_object lp_ScratchLean_exprJson___closed__1_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 5, .m_capacity = 5, .m_length = 4, .m_data = "fvar"};
static const lean_object* lp_ScratchLean_exprJson___closed__1 = (const lean_object*)&lp_ScratchLean_exprJson___closed__1_value;
static const lean_string_object lp_ScratchLean_exprJson___closed__2_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 5, .m_capacity = 5, .m_length = 4, .m_data = "mvar"};
static const lean_object* lp_ScratchLean_exprJson___closed__2 = (const lean_object*)&lp_ScratchLean_exprJson___closed__2_value;
static const lean_string_object lp_ScratchLean_exprJson___closed__3_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 5, .m_capacity = 5, .m_length = 4, .m_data = "sort"};
static const lean_object* lp_ScratchLean_exprJson___closed__3 = (const lean_object*)&lp_ScratchLean_exprJson___closed__3_value;
static const lean_string_object lp_ScratchLean_exprJson___closed__4_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 6, .m_capacity = 6, .m_length = 5, .m_data = "const"};
static const lean_object* lp_ScratchLean_exprJson___closed__4 = (const lean_object*)&lp_ScratchLean_exprJson___closed__4_value;
static const lean_string_object lp_ScratchLean_exprJson___closed__5_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 7, .m_capacity = 7, .m_length = 6, .m_data = "levels"};
static const lean_object* lp_ScratchLean_exprJson___closed__5 = (const lean_object*)&lp_ScratchLean_exprJson___closed__5_value;
static const lean_string_object lp_ScratchLean_exprJson___closed__6_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 4, .m_capacity = 4, .m_length = 3, .m_data = "app"};
static const lean_object* lp_ScratchLean_exprJson___closed__6 = (const lean_object*)&lp_ScratchLean_exprJson___closed__6_value;
static const lean_string_object lp_ScratchLean_exprJson___closed__7_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 4, .m_capacity = 4, .m_length = 3, .m_data = "lam"};
static const lean_object* lp_ScratchLean_exprJson___closed__7 = (const lean_object*)&lp_ScratchLean_exprJson___closed__7_value;
static const lean_string_object lp_ScratchLean_exprJson___closed__8_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 5, .m_capacity = 5, .m_length = 4, .m_data = "type"};
static const lean_object* lp_ScratchLean_exprJson___closed__8 = (const lean_object*)&lp_ScratchLean_exprJson___closed__8_value;
static const lean_string_object lp_ScratchLean_exprJson___closed__9_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 5, .m_capacity = 5, .m_length = 4, .m_data = "body"};
static const lean_object* lp_ScratchLean_exprJson___closed__9 = (const lean_object*)&lp_ScratchLean_exprJson___closed__9_value;
static const lean_string_object lp_ScratchLean_exprJson___closed__10_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 3, .m_capacity = 3, .m_length = 2, .m_data = "bi"};
static const lean_object* lp_ScratchLean_exprJson___closed__10 = (const lean_object*)&lp_ScratchLean_exprJson___closed__10_value;
static const lean_string_object lp_ScratchLean_exprJson___closed__11_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 8, .m_capacity = 8, .m_length = 7, .m_data = "forallE"};
static const lean_object* lp_ScratchLean_exprJson___closed__11 = (const lean_object*)&lp_ScratchLean_exprJson___closed__11_value;
static const lean_string_object lp_ScratchLean_exprJson___closed__12_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 5, .m_capacity = 5, .m_length = 4, .m_data = "letE"};
static const lean_object* lp_ScratchLean_exprJson___closed__12 = (const lean_object*)&lp_ScratchLean_exprJson___closed__12_value;
static const lean_string_object lp_ScratchLean_exprJson___closed__13_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 6, .m_capacity = 6, .m_length = 5, .m_data = "value"};
static const lean_object* lp_ScratchLean_exprJson___closed__13 = (const lean_object*)&lp_ScratchLean_exprJson___closed__13_value;
static const lean_string_object lp_ScratchLean_exprJson___closed__14_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 7, .m_capacity = 7, .m_length = 6, .m_data = "nondep"};
static const lean_object* lp_ScratchLean_exprJson___closed__14 = (const lean_object*)&lp_ScratchLean_exprJson___closed__14_value;
static const lean_string_object lp_ScratchLean_exprJson___closed__15_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 4, .m_capacity = 4, .m_length = 3, .m_data = "lit"};
static const lean_object* lp_ScratchLean_exprJson___closed__15 = (const lean_object*)&lp_ScratchLean_exprJson___closed__15_value;
static const lean_string_object lp_ScratchLean_exprJson___closed__16_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 5, .m_capacity = 5, .m_length = 4, .m_data = "proj"};
static const lean_object* lp_ScratchLean_exprJson___closed__16 = (const lean_object*)&lp_ScratchLean_exprJson___closed__16_value;
static const lean_string_object lp_ScratchLean_exprJson___closed__17_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 9, .m_capacity = 9, .m_length = 8, .m_data = "typeName"};
static const lean_object* lp_ScratchLean_exprJson___closed__17 = (const lean_object*)&lp_ScratchLean_exprJson___closed__17_value;
static const lean_string_object lp_ScratchLean_exprJson___closed__18_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 4, .m_capacity = 4, .m_length = 3, .m_data = "idx"};
static const lean_object* lp_ScratchLean_exprJson___closed__18 = (const lean_object*)&lp_ScratchLean_exprJson___closed__18_value;
static const lean_string_object lp_ScratchLean_exprJson___closed__19_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 7, .m_capacity = 7, .m_length = 6, .m_data = "struct"};
static const lean_object* lp_ScratchLean_exprJson___closed__19 = (const lean_object*)&lp_ScratchLean_exprJson___closed__19_value;
LEAN_EXPORT lean_object* lp_ScratchLean_exprJson(lean_object*);
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_collectAxioms___at___00scratchSnapshot_spec__0___redArg(lean_object*, lean_object*);
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_collectAxioms___at___00scratchSnapshot_spec__0___redArg___boxed(lean_object*, lean_object*, lean_object*);
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_collectAxioms___at___00scratchSnapshot_spec__0(lean_object*, lean_object*, lean_object*, lean_object*);
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_collectAxioms___at___00scratchSnapshot_spec__0___boxed(lean_object*, lean_object*, lean_object*, lean_object*, lean_object*);
LEAN_EXPORT lean_object* lp_ScratchLean_List_mapTR_loop___at___00scratchSnapshot_spec__1(lean_object*, lean_object*);
static const lean_string_object lp_ScratchLean_scratchSnapshot___lam__0___closed__0_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 6, .m_capacity = 6, .m_length = 5, .m_data = "found"};
static const lean_object* lp_ScratchLean_scratchSnapshot___lam__0___closed__0 = (const lean_object*)&lp_ScratchLean_scratchSnapshot___lam__0___closed__0_value;
static const lean_ctor_object lp_ScratchLean_scratchSnapshot___lam__0___closed__1_value = {.m_header = {.m_rc = 0, .m_cs_sz = sizeof(lean_ctor_object) + sizeof(void*)*0 + 8, .m_other = 0, .m_tag = 1}, .m_objs = {LEAN_SCALAR_PTR_LITERAL(0, 0, 0, 0, 0, 0, 0, 0)}};
static const lean_object* lp_ScratchLean_scratchSnapshot___lam__0___closed__1 = (const lean_object*)&lp_ScratchLean_scratchSnapshot___lam__0___closed__1_value;
static const lean_ctor_object lp_ScratchLean_scratchSnapshot___lam__0___closed__2_value = {.m_header = {.m_rc = 0, .m_cs_sz = sizeof(lean_ctor_object) + sizeof(void*)*2 + 0, .m_other = 2, .m_tag = 0}, .m_objs = {((lean_object*)&lp_ScratchLean_scratchSnapshot___lam__0___closed__0_value),((lean_object*)&lp_ScratchLean_scratchSnapshot___lam__0___closed__1_value)}};
static const lean_object* lp_ScratchLean_scratchSnapshot___lam__0___closed__2 = (const lean_object*)&lp_ScratchLean_scratchSnapshot___lam__0___closed__2_value;
static const lean_string_object lp_ScratchLean_scratchSnapshot___lam__0___closed__3_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 5, .m_capacity = 5, .m_length = 4, .m_data = "name"};
static const lean_object* lp_ScratchLean_scratchSnapshot___lam__0___closed__3 = (const lean_object*)&lp_ScratchLean_scratchSnapshot___lam__0___closed__3_value;
static const lean_ctor_object lp_ScratchLean_scratchSnapshot___lam__0___closed__4_value = {.m_header = {.m_rc = 0, .m_cs_sz = sizeof(lean_ctor_object) + sizeof(void*)*0 + 8, .m_other = 0, .m_tag = 1}, .m_objs = {LEAN_SCALAR_PTR_LITERAL(1, 0, 0, 0, 0, 0, 0, 0)}};
static const lean_object* lp_ScratchLean_scratchSnapshot___lam__0___closed__4 = (const lean_object*)&lp_ScratchLean_scratchSnapshot___lam__0___closed__4_value;
static const lean_ctor_object lp_ScratchLean_scratchSnapshot___lam__0___closed__5_value = {.m_header = {.m_rc = 0, .m_cs_sz = sizeof(lean_ctor_object) + sizeof(void*)*2 + 0, .m_other = 2, .m_tag = 0}, .m_objs = {((lean_object*)&lp_ScratchLean_scratchSnapshot___lam__0___closed__0_value),((lean_object*)&lp_ScratchLean_scratchSnapshot___lam__0___closed__4_value)}};
static const lean_object* lp_ScratchLean_scratchSnapshot___lam__0___closed__5 = (const lean_object*)&lp_ScratchLean_scratchSnapshot___lam__0___closed__5_value;
static const lean_string_object lp_ScratchLean_scratchSnapshot___lam__0___closed__6_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 14, .m_capacity = 14, .m_length = 13, .m_data = "usedConstants"};
static const lean_object* lp_ScratchLean_scratchSnapshot___lam__0___closed__6 = (const lean_object*)&lp_ScratchLean_scratchSnapshot___lam__0___closed__6_value;
static const lean_string_object lp_ScratchLean_scratchSnapshot___lam__0___closed__7_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 15, .m_capacity = 15, .m_length = 14, .m_data = "valueConstants"};
static const lean_object* lp_ScratchLean_scratchSnapshot___lam__0___closed__7 = (const lean_object*)&lp_ScratchLean_scratchSnapshot___lam__0___closed__7_value;
static const lean_string_object lp_ScratchLean_scratchSnapshot___lam__0___closed__8_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 7, .m_capacity = 7, .m_length = 6, .m_data = "axioms"};
static const lean_object* lp_ScratchLean_scratchSnapshot___lam__0___closed__8 = (const lean_object*)&lp_ScratchLean_scratchSnapshot___lam__0___closed__8_value;
static const lean_array_object lp_ScratchLean_scratchSnapshot___lam__0___closed__9_value = {.m_header = {.m_rc = 0, .m_cs_sz = sizeof(lean_array_object) + sizeof(void*)*0, .m_other = 0, .m_tag = 246}, .m_size = 0, .m_capacity = 0, .m_data = {}};
static const lean_object* lp_ScratchLean_scratchSnapshot___lam__0___closed__9 = (const lean_object*)&lp_ScratchLean_scratchSnapshot___lam__0___closed__9_value;
LEAN_EXPORT lean_object* lp_ScratchLean_scratchSnapshot___lam__0(lean_object*, lean_object*, lean_object*, lean_object*);
LEAN_EXPORT lean_object* lp_ScratchLean_scratchSnapshot___lam__0___boxed(lean_object*, lean_object*, lean_object*, lean_object*, lean_object*);
LEAN_EXPORT lean_object* lp_ScratchLean_scratchSnapshot___lam__1(lean_object*, lean_object*, lean_object*);
LEAN_EXPORT lean_object* lp_ScratchLean_scratchSnapshot___lam__1___boxed(lean_object*, lean_object*, lean_object*, lean_object*);
LEAN_EXPORT lean_object* lp_ScratchLean_scratchSnapshot(lean_object*, lean_object*);
LEAN_EXPORT lean_object* lp_ScratchLean_scratchSnapshot___boxed(lean_object*, lean_object*, lean_object*);
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__0(lean_object*);
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__0___boxed(lean_object*);
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__1(lean_object*, lean_object*);
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__2(lean_object*, lean_object*, lean_object*, lean_object*);
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__2___boxed(lean_object*, lean_object*, lean_object*, lean_object*, lean_object*);
static const lean_string_object lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___closed__0_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 35, .m_capacity = 35, .m_length = 34, .m_data = "Cannot decode params in RPC call '"};
static const lean_object* lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___closed__0 = (const lean_object*)&lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___closed__0_value;
static const lean_string_object lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___closed__1_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 2, .m_capacity = 2, .m_length = 1, .m_data = "("};
static const lean_object* lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___closed__1 = (const lean_object*)&lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___closed__1_value;
static const lean_string_object lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___closed__2_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 4, .m_capacity = 4, .m_length = 3, .m_data = ")'\n"};
static const lean_object* lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___closed__2 = (const lean_object*)&lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___closed__2_value;
static const lean_string_object lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___closed__3_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 21, .m_capacity = 21, .m_length = 20, .m_data = "Outdated RPC session"};
static const lean_object* lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___closed__3 = (const lean_object*)&lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___closed__3_value;
static const lean_ctor_object lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___closed__4_value = {.m_header = {.m_rc = 0, .m_cs_sz = sizeof(lean_ctor_object) + sizeof(void*)*1 + 8, .m_other = 1, .m_tag = 0}, .m_objs = {((lean_object*)&lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___closed__3_value),LEAN_SCALAR_PTR_LITERAL(9, 0, 0, 0, 0, 0, 0, 0)}};
static const lean_object* lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___closed__4 = (const lean_object*)&lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___closed__4_value;
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3(lean_object*, lean_object*, lean_object*, uint64_t, lean_object*, lean_object*);
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___boxed(lean_object*, lean_object*, lean_object*, lean_object*, lean_object*, lean_object*, lean_object*);
static const lean_closure_object lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___closed__0_value = {.m_header = {.m_rc = 0, .m_cs_sz = sizeof(lean_closure_object) + sizeof(void*)*0, .m_other = 0, .m_tag = 245}, .m_fun = (void*)lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__0___boxed, .m_arity = 1, .m_num_fixed = 0, .m_objs = {} };
static const lean_object* lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___closed__0 = (const lean_object*)&lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___closed__0_value;
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0(lean_object*, lean_object*);
static const lean_string_object lp_ScratchLean_scratchSnapshot___rpc__wrapped___closed__0_value = {.m_header = {.m_rc = 0, .m_cs_sz = 0, .m_other = 0, .m_tag = 249}, .m_size = 16, .m_capacity = 16, .m_length = 15, .m_data = "scratchSnapshot"};
static const lean_object* lp_ScratchLean_scratchSnapshot___rpc__wrapped___closed__0 = (const lean_object*)&lp_ScratchLean_scratchSnapshot___rpc__wrapped___closed__0_value;
static const lean_ctor_object lp_ScratchLean_scratchSnapshot___rpc__wrapped___closed__1_value = {.m_header = {.m_rc = 0, .m_cs_sz = sizeof(lean_ctor_object) + sizeof(void*)*2 + 8, .m_other = 2, .m_tag = 1}, .m_objs = {((lean_object*)(((size_t)(0) << 1) | 1)),((lean_object*)&lp_ScratchLean_scratchSnapshot___rpc__wrapped___closed__0_value),LEAN_SCALAR_PTR_LITERAL(42, 107, 160, 113, 205, 91, 2, 31)}};
static const lean_object* lp_ScratchLean_scratchSnapshot___rpc__wrapped___closed__1 = (const lean_object*)&lp_ScratchLean_scratchSnapshot___rpc__wrapped___closed__1_value;
static const lean_closure_object lp_ScratchLean_scratchSnapshot___rpc__wrapped___closed__2_value = {.m_header = {.m_rc = 0, .m_cs_sz = sizeof(lean_closure_object) + sizeof(void*)*0, .m_other = 0, .m_tag = 245}, .m_fun = (void*)lp_ScratchLean_scratchSnapshot___boxed, .m_arity = 3, .m_num_fixed = 0, .m_objs = {} };
static const lean_object* lp_ScratchLean_scratchSnapshot___rpc__wrapped___closed__2 = (const lean_object*)&lp_ScratchLean_scratchSnapshot___rpc__wrapped___closed__2_value;
static lean_once_cell_t lp_ScratchLean_scratchSnapshot___rpc__wrapped___closed__3_once = LEAN_ONCE_CELL_INITIALIZER;
static lean_object* lp_ScratchLean_scratchSnapshot___rpc__wrapped___closed__3;
LEAN_EXPORT lean_object* lp_ScratchLean_scratchSnapshot___rpc__wrapped;
LEAN_EXPORT lean_object* lp_ScratchLean_List_mapTR_loop___at___00exprJson_spec__0(lean_object* v_a_1_, lean_object* v_a_2_){
_start:
{
if (lean_obj_tag(v_a_1_) == 0)
{
lean_object* v___x_3_; 
v___x_3_ = l_List_reverse___redArg(v_a_2_);
return v___x_3_;
}
else
{
lean_object* v_head_4_; lean_object* v_tail_5_; lean_object* v___x_7_; uint8_t v_isShared_8_; uint8_t v_isSharedCheck_17_; 
v_head_4_ = lean_ctor_get(v_a_1_, 0);
v_tail_5_ = lean_ctor_get(v_a_1_, 1);
v_isSharedCheck_17_ = !lean_is_exclusive(v_a_1_);
if (v_isSharedCheck_17_ == 0)
{
v___x_7_ = v_a_1_;
v_isShared_8_ = v_isSharedCheck_17_;
goto v_resetjp_6_;
}
else
{
lean_inc(v_tail_5_);
lean_inc(v_head_4_);
lean_dec(v_a_1_);
v___x_7_ = lean_box(0);
v_isShared_8_ = v_isSharedCheck_17_;
goto v_resetjp_6_;
}
v_resetjp_6_:
{
lean_object* v___x_9_; lean_object* v___x_10_; lean_object* v___x_11_; lean_object* v___x_12_; lean_object* v___x_14_; 
v___x_9_ = lean_unsigned_to_nat(0u);
v___x_10_ = l_Lean_instReprLevel_repr(v_head_4_, v___x_9_);
v___x_11_ = lean_unsigned_to_nat(120u);
v___x_12_ = l_Std_Format_pretty(v___x_10_, v___x_11_, v___x_9_, v___x_9_);
if (v_isShared_8_ == 0)
{
lean_ctor_set(v___x_7_, 1, v_a_2_);
lean_ctor_set(v___x_7_, 0, v___x_12_);
v___x_14_ = v___x_7_;
goto v_reusejp_13_;
}
else
{
lean_object* v_reuseFailAlloc_16_; 
v_reuseFailAlloc_16_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v_reuseFailAlloc_16_, 0, v___x_12_);
lean_ctor_set(v_reuseFailAlloc_16_, 1, v_a_2_);
v___x_14_ = v_reuseFailAlloc_16_;
goto v_reusejp_13_;
}
v_reusejp_13_:
{
v_a_1_ = v_tail_5_;
v_a_2_ = v___x_14_;
goto _start;
}
}
}
}
}
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_List_toJson___at___00exprJson_spec__1(lean_object* v_a_18_){
_start:
{
lean_object* v___x_19_; lean_object* v___x_20_; 
v___x_19_ = lean_array_mk(v_a_18_);
v___x_20_ = l_Lean_Array_toJson___at___00Lean_Server_Test_Runner_Client_instToJsonHyp_toJson_spec__1(v___x_19_);
return v___x_20_;
}
}
LEAN_EXPORT lean_object* lp_ScratchLean_exprJson(lean_object* v_x_41_){
_start:
{
switch(lean_obj_tag(v_x_41_))
{
case 0:
{
lean_object* v_deBruijnIndex_42_; lean_object* v___x_43_; lean_object* v___x_44_; lean_object* v___x_45_; lean_object* v___x_46_; lean_object* v___x_47_; lean_object* v___x_48_; lean_object* v___x_49_; 
v_deBruijnIndex_42_ = lean_ctor_get(v_x_41_, 0);
lean_inc(v_deBruijnIndex_42_);
lean_dec_ref_known(v_x_41_, 1);
v___x_43_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__0));
v___x_44_ = l_Lean_JsonNumber_fromNat(v_deBruijnIndex_42_);
v___x_45_ = lean_alloc_ctor(2, 1, 0);
lean_ctor_set(v___x_45_, 0, v___x_44_);
v___x_46_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_46_, 0, v___x_43_);
lean_ctor_set(v___x_46_, 1, v___x_45_);
v___x_47_ = lean_box(0);
v___x_48_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_48_, 0, v___x_46_);
lean_ctor_set(v___x_48_, 1, v___x_47_);
v___x_49_ = l_Lean_Json_mkObj(v___x_48_);
lean_dec_ref_known(v___x_48_, 2);
return v___x_49_;
}
case 1:
{
lean_object* v_fvarId_50_; lean_object* v___x_51_; uint8_t v___x_52_; lean_object* v___x_53_; lean_object* v___x_54_; lean_object* v___x_55_; lean_object* v___x_56_; lean_object* v___x_57_; lean_object* v___x_58_; 
v_fvarId_50_ = lean_ctor_get(v_x_41_, 0);
lean_inc(v_fvarId_50_);
lean_dec_ref_known(v_x_41_, 1);
v___x_51_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__1));
v___x_52_ = 1;
v___x_53_ = l_Lean_Name_toStringWithToken___at___00Lean_Name_toString_spec__0(v_fvarId_50_, v___x_52_);
v___x_54_ = lean_alloc_ctor(3, 1, 0);
lean_ctor_set(v___x_54_, 0, v___x_53_);
v___x_55_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_55_, 0, v___x_51_);
lean_ctor_set(v___x_55_, 1, v___x_54_);
v___x_56_ = lean_box(0);
v___x_57_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_57_, 0, v___x_55_);
lean_ctor_set(v___x_57_, 1, v___x_56_);
v___x_58_ = l_Lean_Json_mkObj(v___x_57_);
lean_dec_ref_known(v___x_57_, 2);
return v___x_58_;
}
case 2:
{
lean_object* v_mvarId_59_; lean_object* v___x_60_; uint8_t v___x_61_; lean_object* v___x_62_; lean_object* v___x_63_; lean_object* v___x_64_; lean_object* v___x_65_; lean_object* v___x_66_; lean_object* v___x_67_; 
v_mvarId_59_ = lean_ctor_get(v_x_41_, 0);
lean_inc(v_mvarId_59_);
lean_dec_ref_known(v_x_41_, 1);
v___x_60_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__2));
v___x_61_ = 1;
v___x_62_ = l_Lean_Name_toStringWithToken___at___00Lean_Name_toString_spec__0(v_mvarId_59_, v___x_61_);
v___x_63_ = lean_alloc_ctor(3, 1, 0);
lean_ctor_set(v___x_63_, 0, v___x_62_);
v___x_64_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_64_, 0, v___x_60_);
lean_ctor_set(v___x_64_, 1, v___x_63_);
v___x_65_ = lean_box(0);
v___x_66_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_66_, 0, v___x_64_);
lean_ctor_set(v___x_66_, 1, v___x_65_);
v___x_67_ = l_Lean_Json_mkObj(v___x_66_);
lean_dec_ref_known(v___x_66_, 2);
return v___x_67_;
}
case 3:
{
lean_object* v_u_68_; lean_object* v___x_69_; lean_object* v___x_70_; lean_object* v___x_71_; lean_object* v___x_72_; lean_object* v___x_73_; lean_object* v___x_74_; lean_object* v___x_75_; lean_object* v___x_76_; lean_object* v___x_77_; lean_object* v___x_78_; 
v_u_68_ = lean_ctor_get(v_x_41_, 0);
lean_inc(v_u_68_);
lean_dec_ref_known(v_x_41_, 1);
v___x_69_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__3));
v___x_70_ = lean_unsigned_to_nat(0u);
v___x_71_ = l_Lean_instReprLevel_repr(v_u_68_, v___x_70_);
v___x_72_ = lean_unsigned_to_nat(120u);
v___x_73_ = l_Std_Format_pretty(v___x_71_, v___x_72_, v___x_70_, v___x_70_);
v___x_74_ = lean_alloc_ctor(3, 1, 0);
lean_ctor_set(v___x_74_, 0, v___x_73_);
v___x_75_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_75_, 0, v___x_69_);
lean_ctor_set(v___x_75_, 1, v___x_74_);
v___x_76_ = lean_box(0);
v___x_77_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_77_, 0, v___x_75_);
lean_ctor_set(v___x_77_, 1, v___x_76_);
v___x_78_ = l_Lean_Json_mkObj(v___x_77_);
lean_dec_ref_known(v___x_77_, 2);
return v___x_78_;
}
case 4:
{
lean_object* v_declName_79_; lean_object* v_us_80_; lean_object* v___x_81_; uint8_t v___x_82_; lean_object* v___x_83_; lean_object* v___x_84_; lean_object* v___x_85_; lean_object* v___x_86_; lean_object* v___x_87_; lean_object* v___x_88_; lean_object* v___x_89_; lean_object* v___x_90_; lean_object* v___x_91_; lean_object* v___x_92_; lean_object* v___x_93_; 
v_declName_79_ = lean_ctor_get(v_x_41_, 0);
lean_inc(v_declName_79_);
v_us_80_ = lean_ctor_get(v_x_41_, 1);
lean_inc(v_us_80_);
lean_dec_ref_known(v_x_41_, 2);
v___x_81_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__4));
v___x_82_ = 1;
v___x_83_ = l_Lean_Name_toStringWithToken___at___00Lean_Name_toString_spec__0(v_declName_79_, v___x_82_);
v___x_84_ = lean_alloc_ctor(3, 1, 0);
lean_ctor_set(v___x_84_, 0, v___x_83_);
v___x_85_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_85_, 0, v___x_81_);
lean_ctor_set(v___x_85_, 1, v___x_84_);
v___x_86_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__5));
v___x_87_ = lean_box(0);
v___x_88_ = lp_ScratchLean_List_mapTR_loop___at___00exprJson_spec__0(v_us_80_, v___x_87_);
v___x_89_ = lp_ScratchLean_Lean_List_toJson___at___00exprJson_spec__1(v___x_88_);
v___x_90_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_90_, 0, v___x_86_);
lean_ctor_set(v___x_90_, 1, v___x_89_);
v___x_91_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_91_, 0, v___x_90_);
lean_ctor_set(v___x_91_, 1, v___x_87_);
v___x_92_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_92_, 0, v___x_85_);
lean_ctor_set(v___x_92_, 1, v___x_91_);
v___x_93_ = l_Lean_Json_mkObj(v___x_92_);
lean_dec_ref_known(v___x_92_, 2);
return v___x_93_;
}
case 5:
{
lean_object* v_fn_94_; lean_object* v_arg_95_; lean_object* v___x_96_; lean_object* v___x_97_; lean_object* v___x_98_; lean_object* v___x_99_; lean_object* v___x_100_; lean_object* v___x_101_; lean_object* v___x_102_; lean_object* v___x_103_; lean_object* v___x_104_; lean_object* v___x_105_; lean_object* v___x_106_; lean_object* v___x_107_; 
v_fn_94_ = lean_ctor_get(v_x_41_, 0);
lean_inc_ref(v_fn_94_);
v_arg_95_ = lean_ctor_get(v_x_41_, 1);
lean_inc_ref(v_arg_95_);
lean_dec_ref_known(v_x_41_, 2);
v___x_96_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__6));
v___x_97_ = lp_ScratchLean_exprJson(v_fn_94_);
v___x_98_ = lp_ScratchLean_exprJson(v_arg_95_);
v___x_99_ = lean_unsigned_to_nat(2u);
v___x_100_ = lean_mk_empty_array_with_capacity(v___x_99_);
v___x_101_ = lean_array_push(v___x_100_, v___x_97_);
v___x_102_ = lean_array_push(v___x_101_, v___x_98_);
v___x_103_ = lean_alloc_ctor(4, 1, 0);
lean_ctor_set(v___x_103_, 0, v___x_102_);
v___x_104_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_104_, 0, v___x_96_);
lean_ctor_set(v___x_104_, 1, v___x_103_);
v___x_105_ = lean_box(0);
v___x_106_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_106_, 0, v___x_104_);
lean_ctor_set(v___x_106_, 1, v___x_105_);
v___x_107_ = l_Lean_Json_mkObj(v___x_106_);
lean_dec_ref_known(v___x_106_, 2);
return v___x_107_;
}
case 6:
{
lean_object* v_binderType_108_; lean_object* v_body_109_; uint8_t v_binderInfo_110_; lean_object* v___x_111_; lean_object* v___x_112_; lean_object* v___x_113_; lean_object* v___x_114_; lean_object* v___x_115_; lean_object* v___x_116_; lean_object* v___x_117_; lean_object* v___x_118_; lean_object* v___x_119_; lean_object* v___x_120_; lean_object* v___x_121_; lean_object* v___x_122_; lean_object* v___x_123_; lean_object* v___x_124_; lean_object* v___x_125_; lean_object* v___x_126_; lean_object* v___x_127_; lean_object* v___x_128_; lean_object* v___x_129_; lean_object* v___x_130_; lean_object* v___x_131_; lean_object* v___x_132_; 
v_binderType_108_ = lean_ctor_get(v_x_41_, 1);
lean_inc_ref(v_binderType_108_);
v_body_109_ = lean_ctor_get(v_x_41_, 2);
lean_inc_ref(v_body_109_);
v_binderInfo_110_ = lean_ctor_get_uint8(v_x_41_, sizeof(void*)*3 + 8);
lean_dec_ref_known(v_x_41_, 3);
v___x_111_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__7));
v___x_112_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__8));
v___x_113_ = lp_ScratchLean_exprJson(v_binderType_108_);
v___x_114_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_114_, 0, v___x_112_);
lean_ctor_set(v___x_114_, 1, v___x_113_);
v___x_115_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__9));
v___x_116_ = lp_ScratchLean_exprJson(v_body_109_);
v___x_117_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_117_, 0, v___x_115_);
lean_ctor_set(v___x_117_, 1, v___x_116_);
v___x_118_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__10));
v___x_119_ = lean_unsigned_to_nat(0u);
v___x_120_ = l_Lean_instReprBinderInfo_repr(v_binderInfo_110_, v___x_119_);
v___x_121_ = lean_unsigned_to_nat(120u);
v___x_122_ = l_Std_Format_pretty(v___x_120_, v___x_121_, v___x_119_, v___x_119_);
v___x_123_ = lean_alloc_ctor(3, 1, 0);
lean_ctor_set(v___x_123_, 0, v___x_122_);
v___x_124_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_124_, 0, v___x_118_);
lean_ctor_set(v___x_124_, 1, v___x_123_);
v___x_125_ = lean_box(0);
v___x_126_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_126_, 0, v___x_124_);
lean_ctor_set(v___x_126_, 1, v___x_125_);
v___x_127_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_127_, 0, v___x_117_);
lean_ctor_set(v___x_127_, 1, v___x_126_);
v___x_128_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_128_, 0, v___x_114_);
lean_ctor_set(v___x_128_, 1, v___x_127_);
v___x_129_ = l_Lean_Json_mkObj(v___x_128_);
lean_dec_ref_known(v___x_128_, 2);
v___x_130_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_130_, 0, v___x_111_);
lean_ctor_set(v___x_130_, 1, v___x_129_);
v___x_131_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_131_, 0, v___x_130_);
lean_ctor_set(v___x_131_, 1, v___x_125_);
v___x_132_ = l_Lean_Json_mkObj(v___x_131_);
lean_dec_ref_known(v___x_131_, 2);
return v___x_132_;
}
case 7:
{
lean_object* v_binderType_133_; lean_object* v_body_134_; uint8_t v_binderInfo_135_; lean_object* v___x_136_; lean_object* v___x_137_; lean_object* v___x_138_; lean_object* v___x_139_; lean_object* v___x_140_; lean_object* v___x_141_; lean_object* v___x_142_; lean_object* v___x_143_; lean_object* v___x_144_; lean_object* v___x_145_; lean_object* v___x_146_; lean_object* v___x_147_; lean_object* v___x_148_; lean_object* v___x_149_; lean_object* v___x_150_; lean_object* v___x_151_; lean_object* v___x_152_; lean_object* v___x_153_; lean_object* v___x_154_; lean_object* v___x_155_; lean_object* v___x_156_; lean_object* v___x_157_; 
v_binderType_133_ = lean_ctor_get(v_x_41_, 1);
lean_inc_ref(v_binderType_133_);
v_body_134_ = lean_ctor_get(v_x_41_, 2);
lean_inc_ref(v_body_134_);
v_binderInfo_135_ = lean_ctor_get_uint8(v_x_41_, sizeof(void*)*3 + 8);
lean_dec_ref_known(v_x_41_, 3);
v___x_136_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__11));
v___x_137_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__8));
v___x_138_ = lp_ScratchLean_exprJson(v_binderType_133_);
v___x_139_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_139_, 0, v___x_137_);
lean_ctor_set(v___x_139_, 1, v___x_138_);
v___x_140_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__9));
v___x_141_ = lp_ScratchLean_exprJson(v_body_134_);
v___x_142_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_142_, 0, v___x_140_);
lean_ctor_set(v___x_142_, 1, v___x_141_);
v___x_143_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__10));
v___x_144_ = lean_unsigned_to_nat(0u);
v___x_145_ = l_Lean_instReprBinderInfo_repr(v_binderInfo_135_, v___x_144_);
v___x_146_ = lean_unsigned_to_nat(120u);
v___x_147_ = l_Std_Format_pretty(v___x_145_, v___x_146_, v___x_144_, v___x_144_);
v___x_148_ = lean_alloc_ctor(3, 1, 0);
lean_ctor_set(v___x_148_, 0, v___x_147_);
v___x_149_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_149_, 0, v___x_143_);
lean_ctor_set(v___x_149_, 1, v___x_148_);
v___x_150_ = lean_box(0);
v___x_151_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_151_, 0, v___x_149_);
lean_ctor_set(v___x_151_, 1, v___x_150_);
v___x_152_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_152_, 0, v___x_142_);
lean_ctor_set(v___x_152_, 1, v___x_151_);
v___x_153_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_153_, 0, v___x_139_);
lean_ctor_set(v___x_153_, 1, v___x_152_);
v___x_154_ = l_Lean_Json_mkObj(v___x_153_);
lean_dec_ref_known(v___x_153_, 2);
v___x_155_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_155_, 0, v___x_136_);
lean_ctor_set(v___x_155_, 1, v___x_154_);
v___x_156_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_156_, 0, v___x_155_);
lean_ctor_set(v___x_156_, 1, v___x_150_);
v___x_157_ = l_Lean_Json_mkObj(v___x_156_);
lean_dec_ref_known(v___x_156_, 2);
return v___x_157_;
}
case 8:
{
lean_object* v_type_158_; lean_object* v_value_159_; lean_object* v_body_160_; uint8_t v_nondep_161_; lean_object* v___x_162_; lean_object* v___x_163_; lean_object* v___x_164_; lean_object* v___x_165_; lean_object* v___x_166_; lean_object* v___x_167_; lean_object* v___x_168_; lean_object* v___x_169_; lean_object* v___x_170_; lean_object* v___x_171_; lean_object* v___x_172_; lean_object* v___x_173_; lean_object* v___x_174_; lean_object* v___x_175_; lean_object* v___x_176_; lean_object* v___x_177_; lean_object* v___x_178_; lean_object* v___x_179_; lean_object* v___x_180_; lean_object* v___x_181_; lean_object* v___x_182_; lean_object* v___x_183_; 
v_type_158_ = lean_ctor_get(v_x_41_, 1);
lean_inc_ref(v_type_158_);
v_value_159_ = lean_ctor_get(v_x_41_, 2);
lean_inc_ref(v_value_159_);
v_body_160_ = lean_ctor_get(v_x_41_, 3);
lean_inc_ref(v_body_160_);
v_nondep_161_ = lean_ctor_get_uint8(v_x_41_, sizeof(void*)*4 + 8);
lean_dec_ref_known(v_x_41_, 4);
v___x_162_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__12));
v___x_163_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__8));
v___x_164_ = lp_ScratchLean_exprJson(v_type_158_);
v___x_165_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_165_, 0, v___x_163_);
lean_ctor_set(v___x_165_, 1, v___x_164_);
v___x_166_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__13));
v___x_167_ = lp_ScratchLean_exprJson(v_value_159_);
v___x_168_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_168_, 0, v___x_166_);
lean_ctor_set(v___x_168_, 1, v___x_167_);
v___x_169_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__9));
v___x_170_ = lp_ScratchLean_exprJson(v_body_160_);
v___x_171_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_171_, 0, v___x_169_);
lean_ctor_set(v___x_171_, 1, v___x_170_);
v___x_172_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__14));
v___x_173_ = lean_alloc_ctor(1, 0, 1);
lean_ctor_set_uint8(v___x_173_, 0, v_nondep_161_);
v___x_174_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_174_, 0, v___x_172_);
lean_ctor_set(v___x_174_, 1, v___x_173_);
v___x_175_ = lean_box(0);
v___x_176_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_176_, 0, v___x_174_);
lean_ctor_set(v___x_176_, 1, v___x_175_);
v___x_177_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_177_, 0, v___x_171_);
lean_ctor_set(v___x_177_, 1, v___x_176_);
v___x_178_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_178_, 0, v___x_168_);
lean_ctor_set(v___x_178_, 1, v___x_177_);
v___x_179_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_179_, 0, v___x_165_);
lean_ctor_set(v___x_179_, 1, v___x_178_);
v___x_180_ = l_Lean_Json_mkObj(v___x_179_);
lean_dec_ref_known(v___x_179_, 2);
v___x_181_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_181_, 0, v___x_162_);
lean_ctor_set(v___x_181_, 1, v___x_180_);
v___x_182_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_182_, 0, v___x_181_);
lean_ctor_set(v___x_182_, 1, v___x_175_);
v___x_183_ = l_Lean_Json_mkObj(v___x_182_);
lean_dec_ref_known(v___x_182_, 2);
return v___x_183_;
}
case 9:
{
lean_object* v_a_184_; lean_object* v___x_185_; lean_object* v___x_186_; lean_object* v___x_187_; lean_object* v___x_188_; lean_object* v___x_189_; lean_object* v___x_190_; lean_object* v___x_191_; lean_object* v___x_192_; lean_object* v___x_193_; lean_object* v___x_194_; 
v_a_184_ = lean_ctor_get(v_x_41_, 0);
lean_inc_ref(v_a_184_);
lean_dec_ref_known(v_x_41_, 1);
v___x_185_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__15));
v___x_186_ = lean_unsigned_to_nat(0u);
v___x_187_ = l_Lean_instReprLiteral_repr(v_a_184_, v___x_186_);
v___x_188_ = lean_unsigned_to_nat(120u);
v___x_189_ = l_Std_Format_pretty(v___x_187_, v___x_188_, v___x_186_, v___x_186_);
v___x_190_ = lean_alloc_ctor(3, 1, 0);
lean_ctor_set(v___x_190_, 0, v___x_189_);
v___x_191_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_191_, 0, v___x_185_);
lean_ctor_set(v___x_191_, 1, v___x_190_);
v___x_192_ = lean_box(0);
v___x_193_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_193_, 0, v___x_191_);
lean_ctor_set(v___x_193_, 1, v___x_192_);
v___x_194_ = l_Lean_Json_mkObj(v___x_193_);
lean_dec_ref_known(v___x_193_, 2);
return v___x_194_;
}
case 10:
{
lean_object* v_expr_195_; 
v_expr_195_ = lean_ctor_get(v_x_41_, 1);
lean_inc_ref(v_expr_195_);
lean_dec_ref_known(v_x_41_, 2);
v_x_41_ = v_expr_195_;
goto _start;
}
default: 
{
lean_object* v_typeName_197_; lean_object* v_idx_198_; lean_object* v_struct_199_; lean_object* v___x_200_; lean_object* v___x_201_; uint8_t v___x_202_; lean_object* v___x_203_; lean_object* v___x_204_; lean_object* v___x_205_; lean_object* v___x_206_; lean_object* v___x_207_; lean_object* v___x_208_; lean_object* v___x_209_; lean_object* v___x_210_; lean_object* v___x_211_; lean_object* v___x_212_; lean_object* v___x_213_; lean_object* v___x_214_; lean_object* v___x_215_; lean_object* v___x_216_; lean_object* v___x_217_; lean_object* v___x_218_; lean_object* v___x_219_; lean_object* v___x_220_; 
v_typeName_197_ = lean_ctor_get(v_x_41_, 0);
lean_inc(v_typeName_197_);
v_idx_198_ = lean_ctor_get(v_x_41_, 1);
lean_inc(v_idx_198_);
v_struct_199_ = lean_ctor_get(v_x_41_, 2);
lean_inc_ref(v_struct_199_);
lean_dec_ref_known(v_x_41_, 3);
v___x_200_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__16));
v___x_201_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__17));
v___x_202_ = 1;
v___x_203_ = l_Lean_Name_toStringWithToken___at___00Lean_Name_toString_spec__0(v_typeName_197_, v___x_202_);
v___x_204_ = lean_alloc_ctor(3, 1, 0);
lean_ctor_set(v___x_204_, 0, v___x_203_);
v___x_205_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_205_, 0, v___x_201_);
lean_ctor_set(v___x_205_, 1, v___x_204_);
v___x_206_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__18));
v___x_207_ = l_Lean_JsonNumber_fromNat(v_idx_198_);
v___x_208_ = lean_alloc_ctor(2, 1, 0);
lean_ctor_set(v___x_208_, 0, v___x_207_);
v___x_209_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_209_, 0, v___x_206_);
lean_ctor_set(v___x_209_, 1, v___x_208_);
v___x_210_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__19));
v___x_211_ = lp_ScratchLean_exprJson(v_struct_199_);
v___x_212_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_212_, 0, v___x_210_);
lean_ctor_set(v___x_212_, 1, v___x_211_);
v___x_213_ = lean_box(0);
v___x_214_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_214_, 0, v___x_212_);
lean_ctor_set(v___x_214_, 1, v___x_213_);
v___x_215_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_215_, 0, v___x_209_);
lean_ctor_set(v___x_215_, 1, v___x_214_);
v___x_216_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_216_, 0, v___x_205_);
lean_ctor_set(v___x_216_, 1, v___x_215_);
v___x_217_ = l_Lean_Json_mkObj(v___x_216_);
lean_dec_ref_known(v___x_216_, 2);
v___x_218_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_218_, 0, v___x_200_);
lean_ctor_set(v___x_218_, 1, v___x_217_);
v___x_219_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_219_, 0, v___x_218_);
lean_ctor_set(v___x_219_, 1, v___x_213_);
v___x_220_ = l_Lean_Json_mkObj(v___x_219_);
lean_dec_ref_known(v___x_219_, 2);
return v___x_220_;
}
}
}
}
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_collectAxioms___at___00scratchSnapshot_spec__0___redArg(lean_object* v_constName_221_, lean_object* v___y_222_){
_start:
{
lean_object* v___x_224_; lean_object* v_env_225_; lean_object* v___x_226_; uint8_t v___x_227_; lean_object* v_privateEnv_228_; lean_object* v___x_229_; lean_object* v___x_230_; lean_object* v___x_231_; lean_object* v_s_232_; lean_object* v___x_233_; lean_object* v___x_234_; lean_object* v___x_235_; lean_object* v___x_236_; lean_object* v___x_237_; 
v___x_224_ = lean_st_ref_get(v___y_222_);
v_env_225_ = lean_ctor_get(v___x_224_, 0);
lean_inc_ref_n(v_env_225_, 2);
lean_dec(v___x_224_);
v___x_226_ = l___private_Lean_Util_CollectAxioms_0__Lean_instInhabitedExportedAxiomsState;
v___x_227_ = 0;
v_privateEnv_228_ = l_Lean_Environment_setExporting(v_env_225_, v___x_227_);
v___x_229_ = l___private_Lean_Util_CollectAxioms_0__Lean_exportedAxiomsExt;
v___x_230_ = lean_box(2);
v___x_231_ = lean_box(0);
v_s_232_ = l_Lean_PersistentEnvExtension_getState___redArg(v___x_226_, v___x_229_, v_env_225_, v___x_230_, v___x_231_);
v___x_233_ = lean_alloc_closure((void*)(l___private_Lean_Util_CollectAxioms_0__Lean_ExportedAxiomsState_find_x3f___boxed), 3, 1);
lean_closure_set(v___x_233_, 0, v_s_232_);
v___x_234_ = lean_alloc_closure((void*)(l___private_Lean_Util_CollectAxioms_0__Lean_CollectAxioms_collectAndGet___boxed), 4, 2);
lean_closure_set(v___x_234_, 0, v___x_233_);
lean_closure_set(v___x_234_, 1, v_constName_221_);
v___x_235_ = l___private_Lean_Util_CollectAxioms_0__Lean_CollectAxioms_runM___redArg(v_privateEnv_228_, v___x_234_);
v___x_236_ = lean_alloc_ctor(1, 1, 0);
lean_ctor_set(v___x_236_, 0, v___x_235_);
v___x_237_ = lean_alloc_ctor(0, 1, 0);
lean_ctor_set(v___x_237_, 0, v___x_236_);
return v___x_237_;
}
}
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_collectAxioms___at___00scratchSnapshot_spec__0___redArg___boxed(lean_object* v_constName_238_, lean_object* v___y_239_, lean_object* v___y_240_){
_start:
{
lean_object* v_res_241_; 
v_res_241_ = lp_ScratchLean_Lean_collectAxioms___at___00scratchSnapshot_spec__0___redArg(v_constName_238_, v___y_239_);
lean_dec(v___y_239_);
return v_res_241_;
}
}
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_collectAxioms___at___00scratchSnapshot_spec__0(lean_object* v_constName_242_, lean_object* v___y_243_, lean_object* v___y_244_, lean_object* v___y_245_){
_start:
{
lean_object* v___x_247_; 
v___x_247_ = lp_ScratchLean_Lean_collectAxioms___at___00scratchSnapshot_spec__0___redArg(v_constName_242_, v___y_245_);
return v___x_247_;
}
}
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_collectAxioms___at___00scratchSnapshot_spec__0___boxed(lean_object* v_constName_248_, lean_object* v___y_249_, lean_object* v___y_250_, lean_object* v___y_251_, lean_object* v___y_252_){
_start:
{
lean_object* v_res_253_; 
v_res_253_ = lp_ScratchLean_Lean_collectAxioms___at___00scratchSnapshot_spec__0(v_constName_248_, v___y_249_, v___y_250_, v___y_251_);
lean_dec(v___y_251_);
lean_dec_ref(v___y_250_);
lean_dec_ref(v___y_249_);
return v_res_253_;
}
}
LEAN_EXPORT lean_object* lp_ScratchLean_List_mapTR_loop___at___00scratchSnapshot_spec__1(lean_object* v_a_254_, lean_object* v_a_255_){
_start:
{
if (lean_obj_tag(v_a_254_) == 0)
{
lean_object* v___x_256_; 
v___x_256_ = l_List_reverse___redArg(v_a_255_);
return v___x_256_;
}
else
{
lean_object* v_head_257_; lean_object* v_tail_258_; lean_object* v___x_260_; uint8_t v_isShared_261_; uint8_t v_isSharedCheck_268_; 
v_head_257_ = lean_ctor_get(v_a_254_, 0);
v_tail_258_ = lean_ctor_get(v_a_254_, 1);
v_isSharedCheck_268_ = !lean_is_exclusive(v_a_254_);
if (v_isSharedCheck_268_ == 0)
{
v___x_260_ = v_a_254_;
v_isShared_261_ = v_isSharedCheck_268_;
goto v_resetjp_259_;
}
else
{
lean_inc(v_tail_258_);
lean_inc(v_head_257_);
lean_dec(v_a_254_);
v___x_260_ = lean_box(0);
v_isShared_261_ = v_isSharedCheck_268_;
goto v_resetjp_259_;
}
v_resetjp_259_:
{
uint8_t v___x_262_; lean_object* v___x_263_; lean_object* v___x_265_; 
v___x_262_ = 1;
v___x_263_ = l_Lean_Name_toStringWithToken___at___00Lean_Name_toString_spec__0(v_head_257_, v___x_262_);
if (v_isShared_261_ == 0)
{
lean_ctor_set(v___x_260_, 1, v_a_255_);
lean_ctor_set(v___x_260_, 0, v___x_263_);
v___x_265_ = v___x_260_;
goto v_reusejp_264_;
}
else
{
lean_object* v_reuseFailAlloc_267_; 
v_reuseFailAlloc_267_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v_reuseFailAlloc_267_, 0, v___x_263_);
lean_ctor_set(v_reuseFailAlloc_267_, 1, v_a_255_);
v___x_265_ = v_reuseFailAlloc_267_;
goto v_reusejp_264_;
}
v_reusejp_264_:
{
v_a_254_ = v_tail_258_;
v_a_255_ = v___x_265_;
goto _start;
}
}
}
}
}
LEAN_EXPORT lean_object* lp_ScratchLean_scratchSnapshot___lam__0(lean_object* v_declName_286_, lean_object* v___y_287_, lean_object* v___y_288_, lean_object* v___y_289_){
_start:
{
lean_object* v___x_291_; lean_object* v_env_292_; uint8_t v___x_293_; lean_object* v___x_294_; 
v___x_291_ = lean_st_ref_get(v___y_289_);
v_env_292_ = lean_ctor_get(v___x_291_, 0);
lean_inc_ref(v_env_292_);
lean_dec(v___x_291_);
v___x_293_ = 0;
lean_inc(v_declName_286_);
v___x_294_ = l_Lean_Environment_find_x3f(v_env_292_, v_declName_286_, v___x_293_);
if (lean_obj_tag(v___x_294_) == 0)
{
lean_object* v___x_295_; lean_object* v___x_296_; uint8_t v___x_297_; lean_object* v___x_298_; lean_object* v___x_299_; lean_object* v___x_300_; lean_object* v___x_301_; lean_object* v___x_302_; lean_object* v___x_303_; lean_object* v___x_304_; lean_object* v___x_305_; lean_object* v___x_306_; 
v___x_295_ = ((lean_object*)(lp_ScratchLean_scratchSnapshot___lam__0___closed__2));
v___x_296_ = ((lean_object*)(lp_ScratchLean_scratchSnapshot___lam__0___closed__3));
v___x_297_ = 1;
v___x_298_ = l_Lean_Name_toStringWithToken___at___00Lean_Name_toString_spec__0(v_declName_286_, v___x_297_);
v___x_299_ = lean_alloc_ctor(3, 1, 0);
lean_ctor_set(v___x_299_, 0, v___x_298_);
v___x_300_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_300_, 0, v___x_296_);
lean_ctor_set(v___x_300_, 1, v___x_299_);
v___x_301_ = lean_box(0);
v___x_302_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_302_, 0, v___x_300_);
lean_ctor_set(v___x_302_, 1, v___x_301_);
v___x_303_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_303_, 0, v___x_295_);
lean_ctor_set(v___x_303_, 1, v___x_302_);
v___x_304_ = l_Lean_Json_mkObj(v___x_303_);
lean_dec_ref_known(v___x_303_, 2);
v___x_305_ = lean_alloc_ctor(1, 1, 0);
lean_ctor_set(v___x_305_, 0, v___x_304_);
v___x_306_ = lean_alloc_ctor(0, 1, 0);
lean_ctor_set(v___x_306_, 0, v___x_305_);
return v___x_306_;
}
else
{
lean_object* v_val_307_; lean_object* v___x_309_; uint8_t v_isShared_310_; uint8_t v_isSharedCheck_369_; 
v_val_307_ = lean_ctor_get(v___x_294_, 0);
v_isSharedCheck_369_ = !lean_is_exclusive(v___x_294_);
if (v_isSharedCheck_369_ == 0)
{
v___x_309_ = v___x_294_;
v_isShared_310_ = v_isSharedCheck_369_;
goto v_resetjp_308_;
}
else
{
lean_inc(v_val_307_);
lean_dec(v___x_294_);
v___x_309_ = lean_box(0);
v_isShared_310_ = v_isSharedCheck_369_;
goto v_resetjp_308_;
}
v_resetjp_308_:
{
lean_object* v___x_311_; lean_object* v___x_312_; uint8_t v___x_313_; lean_object* v___y_315_; lean_object* v___y_316_; lean_object* v___y_317_; lean_object* v___x_356_; lean_object* v___y_358_; 
v___x_311_ = l_Lean_ConstantInfo_type(v_val_307_);
lean_inc_ref(v___x_311_);
v___x_312_ = l_Lean_Expr_getUsedConstants(v___x_311_);
v___x_313_ = 1;
v___x_356_ = l_Lean_ConstantInfo_value_x3f(v_val_307_, v___x_313_);
if (lean_obj_tag(v___x_356_) == 0)
{
lean_object* v___x_366_; 
v___x_366_ = ((lean_object*)(lp_ScratchLean_scratchSnapshot___lam__0___closed__9));
v___y_358_ = v___x_366_;
goto v___jp_357_;
}
else
{
lean_object* v_val_367_; lean_object* v___x_368_; 
v_val_367_ = lean_ctor_get(v___x_356_, 0);
lean_inc(v_val_367_);
v___x_368_ = l_Lean_Expr_getUsedConstants(v_val_367_);
v___y_358_ = v___x_368_;
goto v___jp_357_;
}
v___jp_314_:
{
lean_object* v___x_318_; lean_object* v___x_319_; lean_object* v___x_320_; lean_object* v___x_322_; 
v___x_318_ = ((lean_object*)(lp_ScratchLean_scratchSnapshot___lam__0___closed__5));
v___x_319_ = ((lean_object*)(lp_ScratchLean_scratchSnapshot___lam__0___closed__3));
v___x_320_ = l_Lean_Name_toStringWithToken___at___00Lean_Name_toString_spec__0(v_declName_286_, v___x_313_);
if (v_isShared_310_ == 0)
{
lean_ctor_set_tag(v___x_309_, 3);
lean_ctor_set(v___x_309_, 0, v___x_320_);
v___x_322_ = v___x_309_;
goto v_reusejp_321_;
}
else
{
lean_object* v_reuseFailAlloc_355_; 
v_reuseFailAlloc_355_ = lean_alloc_ctor(3, 1, 0);
lean_ctor_set(v_reuseFailAlloc_355_, 0, v___x_320_);
v___x_322_ = v_reuseFailAlloc_355_;
goto v_reusejp_321_;
}
v_reusejp_321_:
{
lean_object* v___x_323_; lean_object* v___x_324_; lean_object* v___x_325_; lean_object* v___x_326_; lean_object* v___x_327_; lean_object* v___x_328_; lean_object* v___x_329_; lean_object* v___x_330_; lean_object* v___x_331_; lean_object* v___x_332_; lean_object* v___x_333_; lean_object* v___x_334_; lean_object* v___x_335_; lean_object* v___x_336_; lean_object* v___x_337_; lean_object* v___x_338_; lean_object* v___x_339_; lean_object* v___x_340_; lean_object* v___x_341_; lean_object* v___x_342_; lean_object* v___x_343_; lean_object* v___x_344_; lean_object* v___x_345_; lean_object* v___x_346_; lean_object* v___x_347_; lean_object* v___x_348_; lean_object* v___x_349_; lean_object* v___x_350_; lean_object* v___x_351_; lean_object* v___x_352_; lean_object* v___x_353_; lean_object* v___x_354_; 
v___x_323_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_323_, 0, v___x_319_);
lean_ctor_set(v___x_323_, 1, v___x_322_);
v___x_324_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__8));
v___x_325_ = lp_ScratchLean_exprJson(v___x_311_);
v___x_326_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_326_, 0, v___x_324_);
lean_ctor_set(v___x_326_, 1, v___x_325_);
v___x_327_ = ((lean_object*)(lp_ScratchLean_exprJson___closed__13));
v___x_328_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_328_, 0, v___x_327_);
lean_ctor_set(v___x_328_, 1, v___y_317_);
v___x_329_ = ((lean_object*)(lp_ScratchLean_scratchSnapshot___lam__0___closed__6));
v___x_330_ = lean_array_to_list(v___x_312_);
v___x_331_ = lean_box(0);
v___x_332_ = lp_ScratchLean_List_mapTR_loop___at___00scratchSnapshot_spec__1(v___x_330_, v___x_331_);
v___x_333_ = lp_ScratchLean_Lean_List_toJson___at___00exprJson_spec__1(v___x_332_);
v___x_334_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_334_, 0, v___x_329_);
lean_ctor_set(v___x_334_, 1, v___x_333_);
v___x_335_ = ((lean_object*)(lp_ScratchLean_scratchSnapshot___lam__0___closed__7));
v___x_336_ = lean_array_to_list(v___y_316_);
v___x_337_ = lp_ScratchLean_List_mapTR_loop___at___00scratchSnapshot_spec__1(v___x_336_, v___x_331_);
v___x_338_ = lp_ScratchLean_Lean_List_toJson___at___00exprJson_spec__1(v___x_337_);
v___x_339_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_339_, 0, v___x_335_);
lean_ctor_set(v___x_339_, 1, v___x_338_);
v___x_340_ = ((lean_object*)(lp_ScratchLean_scratchSnapshot___lam__0___closed__8));
v___x_341_ = lean_array_to_list(v___y_315_);
v___x_342_ = lp_ScratchLean_List_mapTR_loop___at___00scratchSnapshot_spec__1(v___x_341_, v___x_331_);
v___x_343_ = lp_ScratchLean_Lean_List_toJson___at___00exprJson_spec__1(v___x_342_);
v___x_344_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_344_, 0, v___x_340_);
lean_ctor_set(v___x_344_, 1, v___x_343_);
v___x_345_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_345_, 0, v___x_344_);
lean_ctor_set(v___x_345_, 1, v___x_331_);
v___x_346_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_346_, 0, v___x_339_);
lean_ctor_set(v___x_346_, 1, v___x_345_);
v___x_347_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_347_, 0, v___x_334_);
lean_ctor_set(v___x_347_, 1, v___x_346_);
v___x_348_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_348_, 0, v___x_328_);
lean_ctor_set(v___x_348_, 1, v___x_347_);
v___x_349_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_349_, 0, v___x_326_);
lean_ctor_set(v___x_349_, 1, v___x_348_);
v___x_350_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_350_, 0, v___x_323_);
lean_ctor_set(v___x_350_, 1, v___x_349_);
v___x_351_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_351_, 0, v___x_318_);
lean_ctor_set(v___x_351_, 1, v___x_350_);
v___x_352_ = l_Lean_Json_mkObj(v___x_351_);
lean_dec_ref_known(v___x_351_, 2);
v___x_353_ = lean_alloc_ctor(1, 1, 0);
lean_ctor_set(v___x_353_, 0, v___x_352_);
v___x_354_ = lean_alloc_ctor(0, 1, 0);
lean_ctor_set(v___x_354_, 0, v___x_353_);
return v___x_354_;
}
}
v___jp_357_:
{
lean_object* v___x_359_; lean_object* v_a_360_; 
lean_inc(v_declName_286_);
v___x_359_ = lp_ScratchLean_Lean_collectAxioms___at___00scratchSnapshot_spec__0___redArg(v_declName_286_, v___y_289_);
v_a_360_ = lean_ctor_get(v___x_359_, 0);
lean_inc(v_a_360_);
lean_dec_ref(v___x_359_);
if (lean_obj_tag(v___x_356_) == 0)
{
lean_object* v_a_361_; lean_object* v___x_362_; 
v_a_361_ = lean_ctor_get(v_a_360_, 0);
lean_inc(v_a_361_);
lean_dec(v_a_360_);
v___x_362_ = lean_box(0);
v___y_315_ = v_a_361_;
v___y_316_ = v___y_358_;
v___y_317_ = v___x_362_;
goto v___jp_314_;
}
else
{
lean_object* v_a_363_; lean_object* v_val_364_; lean_object* v___x_365_; 
v_a_363_ = lean_ctor_get(v_a_360_, 0);
lean_inc(v_a_363_);
lean_dec(v_a_360_);
v_val_364_ = lean_ctor_get(v___x_356_, 0);
lean_inc(v_val_364_);
lean_dec_ref_known(v___x_356_, 1);
v___x_365_ = lp_ScratchLean_exprJson(v_val_364_);
v___y_315_ = v_a_363_;
v___y_316_ = v___y_358_;
v___y_317_ = v___x_365_;
goto v___jp_314_;
}
}
}
}
}
}
LEAN_EXPORT lean_object* lp_ScratchLean_scratchSnapshot___lam__0___boxed(lean_object* v_declName_370_, lean_object* v___y_371_, lean_object* v___y_372_, lean_object* v___y_373_, lean_object* v___y_374_){
_start:
{
lean_object* v_res_375_; 
v_res_375_ = lp_ScratchLean_scratchSnapshot___lam__0(v_declName_370_, v___y_371_, v___y_372_, v___y_373_);
lean_dec(v___y_373_);
lean_dec_ref(v___y_372_);
lean_dec_ref(v___y_371_);
return v_res_375_;
}
}
LEAN_EXPORT lean_object* lp_ScratchLean_scratchSnapshot___lam__1(lean_object* v_declName_376_, lean_object* v___f_377_, lean_object* v___y_378_){
_start:
{
lean_object* v___x_380_; lean_object* v_a_381_; lean_object* v___x_383_; uint8_t v_isShared_384_; uint8_t v_isSharedCheck_420_; 
v___x_380_ = l_Lean_Server_RequestM_readDoc___at___00Lean_Server_FileWorker_handlePostRequestSpecialCases_spec__0(v___y_378_);
v_a_381_ = lean_ctor_get(v___x_380_, 0);
v_isSharedCheck_420_ = !lean_is_exclusive(v___x_380_);
if (v_isSharedCheck_420_ == 0)
{
v___x_383_ = v___x_380_;
v_isShared_384_ = v_isSharedCheck_420_;
goto v_resetjp_382_;
}
else
{
lean_inc(v_a_381_);
lean_dec(v___x_380_);
v___x_383_ = lean_box(0);
v_isShared_384_ = v_isSharedCheck_420_;
goto v_resetjp_382_;
}
v_resetjp_382_:
{
lean_object* v_toEditableDocumentCore_385_; lean_object* v___x_387_; uint8_t v_isShared_388_; uint8_t v_isSharedCheck_418_; 
v_toEditableDocumentCore_385_ = lean_ctor_get(v_a_381_, 0);
v_isSharedCheck_418_ = !lean_is_exclusive(v_a_381_);
if (v_isSharedCheck_418_ == 0)
{
lean_object* v_unused_419_; 
v_unused_419_ = lean_ctor_get(v_a_381_, 1);
lean_dec(v_unused_419_);
v___x_387_ = v_a_381_;
v_isShared_388_ = v_isSharedCheck_418_;
goto v_resetjp_386_;
}
else
{
lean_inc(v_toEditableDocumentCore_385_);
lean_dec(v_a_381_);
v___x_387_ = lean_box(0);
v_isShared_388_ = v_isSharedCheck_418_;
goto v_resetjp_386_;
}
v_resetjp_386_:
{
lean_object* v_cmdSnaps_389_; lean_object* v___x_390_; lean_object* v___x_391_; lean_object* v_fst_392_; lean_object* v___x_394_; uint8_t v_isShared_395_; uint8_t v_isSharedCheck_416_; 
v_cmdSnaps_389_ = lean_ctor_get(v_toEditableDocumentCore_385_, 2);
lean_inc(v_cmdSnaps_389_);
lean_dec_ref(v_toEditableDocumentCore_385_);
v___x_390_ = l_Lean_AsyncList_waitAll___redArg(v_cmdSnaps_389_);
v___x_391_ = lean_io_wait(v___x_390_);
v_fst_392_ = lean_ctor_get(v___x_391_, 0);
v_isSharedCheck_416_ = !lean_is_exclusive(v___x_391_);
if (v_isSharedCheck_416_ == 0)
{
lean_object* v_unused_417_; 
v_unused_417_ = lean_ctor_get(v___x_391_, 1);
lean_dec(v_unused_417_);
v___x_394_ = v___x_391_;
v_isShared_395_ = v_isSharedCheck_416_;
goto v_resetjp_393_;
}
else
{
lean_inc(v_fst_392_);
lean_dec(v___x_391_);
v___x_394_ = lean_box(0);
v_isShared_395_ = v_isSharedCheck_416_;
goto v_resetjp_393_;
}
v_resetjp_393_:
{
lean_object* v___x_396_; 
v___x_396_ = l_List_getLast_x3f___redArg(v_fst_392_);
lean_dec(v_fst_392_);
if (lean_obj_tag(v___x_396_) == 0)
{
lean_object* v___x_397_; lean_object* v___x_398_; uint8_t v___x_399_; lean_object* v___x_400_; lean_object* v___x_401_; lean_object* v___x_403_; 
lean_dec_ref(v___f_377_);
v___x_397_ = ((lean_object*)(lp_ScratchLean_scratchSnapshot___lam__0___closed__2));
v___x_398_ = ((lean_object*)(lp_ScratchLean_scratchSnapshot___lam__0___closed__3));
v___x_399_ = 1;
v___x_400_ = l_Lean_Name_toStringWithToken___at___00Lean_Name_toString_spec__0(v_declName_376_, v___x_399_);
v___x_401_ = lean_alloc_ctor(3, 1, 0);
lean_ctor_set(v___x_401_, 0, v___x_400_);
if (v_isShared_395_ == 0)
{
lean_ctor_set(v___x_394_, 1, v___x_401_);
lean_ctor_set(v___x_394_, 0, v___x_398_);
v___x_403_ = v___x_394_;
goto v_reusejp_402_;
}
else
{
lean_object* v_reuseFailAlloc_413_; 
v_reuseFailAlloc_413_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v_reuseFailAlloc_413_, 0, v___x_398_);
lean_ctor_set(v_reuseFailAlloc_413_, 1, v___x_401_);
v___x_403_ = v_reuseFailAlloc_413_;
goto v_reusejp_402_;
}
v_reusejp_402_:
{
lean_object* v___x_404_; lean_object* v___x_406_; 
v___x_404_ = lean_box(0);
if (v_isShared_388_ == 0)
{
lean_ctor_set_tag(v___x_387_, 1);
lean_ctor_set(v___x_387_, 1, v___x_404_);
lean_ctor_set(v___x_387_, 0, v___x_403_);
v___x_406_ = v___x_387_;
goto v_reusejp_405_;
}
else
{
lean_object* v_reuseFailAlloc_412_; 
v_reuseFailAlloc_412_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v_reuseFailAlloc_412_, 0, v___x_403_);
lean_ctor_set(v_reuseFailAlloc_412_, 1, v___x_404_);
v___x_406_ = v_reuseFailAlloc_412_;
goto v_reusejp_405_;
}
v_reusejp_405_:
{
lean_object* v___x_407_; lean_object* v___x_408_; lean_object* v___x_410_; 
v___x_407_ = lean_alloc_ctor(1, 2, 0);
lean_ctor_set(v___x_407_, 0, v___x_397_);
lean_ctor_set(v___x_407_, 1, v___x_406_);
v___x_408_ = l_Lean_Json_mkObj(v___x_407_);
lean_dec_ref_known(v___x_407_, 2);
if (v_isShared_384_ == 0)
{
lean_ctor_set(v___x_383_, 0, v___x_408_);
v___x_410_ = v___x_383_;
goto v_reusejp_409_;
}
else
{
lean_object* v_reuseFailAlloc_411_; 
v_reuseFailAlloc_411_ = lean_alloc_ctor(0, 1, 0);
lean_ctor_set(v_reuseFailAlloc_411_, 0, v___x_408_);
v___x_410_ = v_reuseFailAlloc_411_;
goto v_reusejp_409_;
}
v_reusejp_409_:
{
return v___x_410_;
}
}
}
}
else
{
lean_object* v_val_414_; lean_object* v___x_415_; 
lean_del_object(v___x_394_);
lean_del_object(v___x_387_);
lean_del_object(v___x_383_);
lean_dec(v_declName_376_);
v_val_414_ = lean_ctor_get(v___x_396_, 0);
lean_inc(v_val_414_);
lean_dec_ref_known(v___x_396_, 1);
v___x_415_ = l_Lean_Server_RequestM_runCoreM___redArg(v_val_414_, v___f_377_, v___y_378_);
return v___x_415_;
}
}
}
}
}
}
LEAN_EXPORT lean_object* lp_ScratchLean_scratchSnapshot___lam__1___boxed(lean_object* v_declName_421_, lean_object* v___f_422_, lean_object* v___y_423_, lean_object* v___y_424_){
_start:
{
lean_object* v_res_425_; 
v_res_425_ = lp_ScratchLean_scratchSnapshot___lam__1(v_declName_421_, v___f_422_, v___y_423_);
lean_dec_ref(v___y_423_);
return v_res_425_;
}
}
LEAN_EXPORT lean_object* lp_ScratchLean_scratchSnapshot(lean_object* v_declName_426_, lean_object* v_a_427_){
_start:
{
lean_object* v___f_429_; lean_object* v___f_430_; lean_object* v___x_431_; 
lean_inc(v_declName_426_);
v___f_429_ = lean_alloc_closure((void*)(lp_ScratchLean_scratchSnapshot___lam__0___boxed), 5, 1);
lean_closure_set(v___f_429_, 0, v_declName_426_);
v___f_430_ = lean_alloc_closure((void*)(lp_ScratchLean_scratchSnapshot___lam__1___boxed), 4, 2);
lean_closure_set(v___f_430_, 0, v_declName_426_);
lean_closure_set(v___f_430_, 1, v___f_429_);
v___x_431_ = l_Lean_Server_RequestM_pureTask___redArg(v___f_430_, v_a_427_);
return v___x_431_;
}
}
LEAN_EXPORT lean_object* lp_ScratchLean_scratchSnapshot___boxed(lean_object* v_declName_432_, lean_object* v_a_433_, lean_object* v_a_434_){
_start:
{
lean_object* v_res_435_; 
v_res_435_ = lp_ScratchLean_scratchSnapshot(v_declName_432_, v_a_433_);
lean_dec_ref(v_a_433_);
return v_res_435_;
}
}
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__0(lean_object* v___y_436_){
_start:
{
lean_inc(v___y_436_);
return v___y_436_;
}
}
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__0___boxed(lean_object* v___y_437_){
_start:
{
lean_object* v_res_438_; 
v_res_438_ = lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__0(v___y_437_);
lean_dec(v___y_437_);
return v_res_438_;
}
}
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__1(lean_object* v_expireTime_439_, lean_object* v_x_440_){
_start:
{
lean_object* v___x_441_; 
v___x_441_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v___x_441_, 0, v_x_440_);
lean_ctor_set(v___x_441_, 1, v_expireTime_439_);
return v___x_441_;
}
}
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__2(lean_object* v_val_442_, lean_object* v___f_443_, lean_object* v_x_444_, lean_object* v___y_445_){
_start:
{
if (lean_obj_tag(v_x_444_) == 0)
{
lean_object* v_a_447_; lean_object* v___x_449_; uint8_t v_isShared_450_; uint8_t v_isSharedCheck_454_; 
lean_dec_ref(v___f_443_);
v_a_447_ = lean_ctor_get(v_x_444_, 0);
v_isSharedCheck_454_ = !lean_is_exclusive(v_x_444_);
if (v_isSharedCheck_454_ == 0)
{
v___x_449_ = v_x_444_;
v_isShared_450_ = v_isSharedCheck_454_;
goto v_resetjp_448_;
}
else
{
lean_inc(v_a_447_);
lean_dec(v_x_444_);
v___x_449_ = lean_box(0);
v_isShared_450_ = v_isSharedCheck_454_;
goto v_resetjp_448_;
}
v_resetjp_448_:
{
lean_object* v___x_452_; 
if (v_isShared_450_ == 0)
{
lean_ctor_set_tag(v___x_449_, 1);
v___x_452_ = v___x_449_;
goto v_reusejp_451_;
}
else
{
lean_object* v_reuseFailAlloc_453_; 
v_reuseFailAlloc_453_ = lean_alloc_ctor(1, 1, 0);
lean_ctor_set(v_reuseFailAlloc_453_, 0, v_a_447_);
v___x_452_ = v_reuseFailAlloc_453_;
goto v_reusejp_451_;
}
v_reusejp_451_:
{
return v___x_452_;
}
}
}
else
{
lean_object* v_a_455_; lean_object* v___x_457_; uint8_t v_isShared_458_; uint8_t v_isSharedCheck_477_; 
v_a_455_ = lean_ctor_get(v_x_444_, 0);
v_isSharedCheck_477_ = !lean_is_exclusive(v_x_444_);
if (v_isSharedCheck_477_ == 0)
{
v___x_457_ = v_x_444_;
v_isShared_458_ = v_isSharedCheck_477_;
goto v_resetjp_456_;
}
else
{
lean_inc(v_a_455_);
lean_dec(v_x_444_);
v___x_457_ = lean_box(0);
v_isShared_458_ = v_isSharedCheck_477_;
goto v_resetjp_456_;
}
v_resetjp_456_:
{
lean_object* v___x_459_; lean_object* v_objects_460_; lean_object* v_expireTime_461_; lean_object* v___x_463_; uint8_t v_isShared_464_; uint8_t v_isSharedCheck_476_; 
v___x_459_ = lean_st_ref_take(v_val_442_);
v_objects_460_ = lean_ctor_get(v___x_459_, 0);
v_expireTime_461_ = lean_ctor_get(v___x_459_, 1);
v_isSharedCheck_476_ = !lean_is_exclusive(v___x_459_);
if (v_isSharedCheck_476_ == 0)
{
v___x_463_ = v___x_459_;
v_isShared_464_ = v_isSharedCheck_476_;
goto v_resetjp_462_;
}
else
{
lean_inc(v_expireTime_461_);
lean_inc(v_objects_460_);
lean_dec(v___x_459_);
v___x_463_ = lean_box(0);
v_isShared_464_ = v_isSharedCheck_476_;
goto v_resetjp_462_;
}
v_resetjp_462_:
{
lean_object* v___f_465_; lean_object* v___x_467_; 
v___f_465_ = lean_alloc_closure((void*)(lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__1), 2, 1);
lean_closure_set(v___f_465_, 0, v_expireTime_461_);
if (v_isShared_464_ == 0)
{
lean_ctor_set(v___x_463_, 1, v_objects_460_);
lean_ctor_set(v___x_463_, 0, v_a_455_);
v___x_467_ = v___x_463_;
goto v_reusejp_466_;
}
else
{
lean_object* v_reuseFailAlloc_475_; 
v_reuseFailAlloc_475_ = lean_alloc_ctor(0, 2, 0);
lean_ctor_set(v_reuseFailAlloc_475_, 0, v_a_455_);
lean_ctor_set(v_reuseFailAlloc_475_, 1, v_objects_460_);
v___x_467_ = v_reuseFailAlloc_475_;
goto v_reusejp_466_;
}
v_reusejp_466_:
{
lean_object* v___x_468_; lean_object* v_fst_469_; lean_object* v_snd_470_; lean_object* v___x_471_; lean_object* v___x_473_; 
v___x_468_ = l_Prod_map___redArg(v___f_443_, v___f_465_, v___x_467_);
v_fst_469_ = lean_ctor_get(v___x_468_, 0);
lean_inc(v_fst_469_);
v_snd_470_ = lean_ctor_get(v___x_468_, 1);
lean_inc(v_snd_470_);
lean_dec_ref(v___x_468_);
v___x_471_ = lean_st_ref_set(v_val_442_, v_snd_470_);
if (v_isShared_458_ == 0)
{
lean_ctor_set_tag(v___x_457_, 0);
lean_ctor_set(v___x_457_, 0, v_fst_469_);
v___x_473_ = v___x_457_;
goto v_reusejp_472_;
}
else
{
lean_object* v_reuseFailAlloc_474_; 
v_reuseFailAlloc_474_ = lean_alloc_ctor(0, 1, 0);
lean_ctor_set(v_reuseFailAlloc_474_, 0, v_fst_469_);
v___x_473_ = v_reuseFailAlloc_474_;
goto v_reusejp_472_;
}
v_reusejp_472_:
{
return v___x_473_;
}
}
}
}
}
}
}
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__2___boxed(lean_object* v_val_478_, lean_object* v___f_479_, lean_object* v_x_480_, lean_object* v___y_481_, lean_object* v___y_482_){
_start:
{
lean_object* v_res_483_; 
v_res_483_ = lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__2(v_val_478_, v___f_479_, v_x_480_, v___y_481_);
lean_dec_ref(v___y_481_);
lean_dec(v_val_478_);
return v_res_483_;
}
}
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3(lean_object* v_method_491_, lean_object* v_handler_492_, lean_object* v___f_493_, uint64_t v_seshId_494_, lean_object* v_j_495_, lean_object* v___y_496_){
_start:
{
lean_object* v_rpcSessions_498_; lean_object* v___x_499_; 
v_rpcSessions_498_ = lean_ctor_get(v___y_496_, 0);
v___x_499_ = l_Std_DTreeMap_Internal_Impl_Const_get_x3f___at___00Lean_Server_FileWorker_handleRpcRelease_spec__0___redArg(v_rpcSessions_498_, v_seshId_494_);
if (lean_obj_tag(v___x_499_) == 1)
{
lean_object* v_val_500_; lean_object* v___x_501_; lean_object* v___x_502_; 
v_val_500_ = lean_ctor_get(v___x_499_, 0);
lean_inc(v_val_500_);
lean_dec_ref_known(v___x_499_, 1);
v___x_501_ = lean_st_ref_get(v_val_500_);
lean_dec(v___x_501_);
lean_inc(v_j_495_);
v___x_502_ = l_Lean_Name_fromJson_x3f(v_j_495_);
if (lean_obj_tag(v___x_502_) == 0)
{
lean_object* v_a_503_; lean_object* v___x_505_; uint8_t v_isShared_506_; uint8_t v_isSharedCheck_523_; 
lean_dec(v_val_500_);
lean_dec_ref(v___f_493_);
lean_dec_ref(v_handler_492_);
v_a_503_ = lean_ctor_get(v___x_502_, 0);
v_isSharedCheck_523_ = !lean_is_exclusive(v___x_502_);
if (v_isSharedCheck_523_ == 0)
{
v___x_505_ = v___x_502_;
v_isShared_506_ = v_isSharedCheck_523_;
goto v_resetjp_504_;
}
else
{
lean_inc(v_a_503_);
lean_dec(v___x_502_);
v___x_505_ = lean_box(0);
v_isShared_506_ = v_isSharedCheck_523_;
goto v_resetjp_504_;
}
v_resetjp_504_:
{
uint8_t v___x_507_; lean_object* v___x_508_; uint8_t v___x_509_; lean_object* v___x_510_; lean_object* v___x_511_; lean_object* v___x_512_; lean_object* v___x_513_; lean_object* v___x_514_; lean_object* v___x_515_; lean_object* v___x_516_; lean_object* v___x_517_; lean_object* v___x_518_; lean_object* v___x_519_; lean_object* v___x_521_; 
v___x_507_ = 3;
v___x_508_ = ((lean_object*)(lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___closed__0));
v___x_509_ = 1;
v___x_510_ = l_Lean_Name_toStringWithToken___at___00Lean_Name_toString_spec__0(v_method_491_, v___x_509_);
v___x_511_ = lean_string_append(v___x_508_, v___x_510_);
lean_dec_ref(v___x_510_);
v___x_512_ = ((lean_object*)(lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___closed__1));
v___x_513_ = lean_string_append(v___x_511_, v___x_512_);
v___x_514_ = l_Lean_Json_compress(v_j_495_);
v___x_515_ = lean_string_append(v___x_513_, v___x_514_);
lean_dec_ref(v___x_514_);
v___x_516_ = ((lean_object*)(lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___closed__2));
v___x_517_ = lean_string_append(v___x_515_, v___x_516_);
v___x_518_ = lean_string_append(v___x_517_, v_a_503_);
lean_dec(v_a_503_);
v___x_519_ = lean_alloc_ctor(0, 1, 1);
lean_ctor_set(v___x_519_, 0, v___x_518_);
lean_ctor_set_uint8(v___x_519_, sizeof(void*)*1, v___x_507_);
if (v_isShared_506_ == 0)
{
lean_ctor_set_tag(v___x_505_, 1);
lean_ctor_set(v___x_505_, 0, v___x_519_);
v___x_521_ = v___x_505_;
goto v_reusejp_520_;
}
else
{
lean_object* v_reuseFailAlloc_522_; 
v_reuseFailAlloc_522_ = lean_alloc_ctor(1, 1, 0);
lean_ctor_set(v_reuseFailAlloc_522_, 0, v___x_519_);
v___x_521_ = v_reuseFailAlloc_522_;
goto v_reusejp_520_;
}
v_reusejp_520_:
{
return v___x_521_;
}
}
}
else
{
lean_object* v_a_524_; lean_object* v___x_525_; 
lean_dec(v_j_495_);
lean_dec(v_method_491_);
v_a_524_ = lean_ctor_get(v___x_502_, 0);
lean_inc(v_a_524_);
lean_dec_ref_known(v___x_502_, 1);
lean_inc_ref(v___y_496_);
v___x_525_ = lean_apply_3(v_handler_492_, v_a_524_, v___y_496_, lean_box(0));
if (lean_obj_tag(v___x_525_) == 0)
{
lean_object* v_a_526_; lean_object* v___f_527_; lean_object* v___x_528_; 
v_a_526_ = lean_ctor_get(v___x_525_, 0);
lean_inc(v_a_526_);
lean_dec_ref_known(v___x_525_, 1);
v___f_527_ = lean_alloc_closure((void*)(lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__2___boxed), 5, 2);
lean_closure_set(v___f_527_, 0, v_val_500_);
lean_closure_set(v___f_527_, 1, v___f_493_);
v___x_528_ = l_Lean_Server_RequestM_mapTaskCheap___redArg(v_a_526_, v___f_527_, v___y_496_);
return v___x_528_;
}
else
{
lean_dec(v_val_500_);
lean_dec_ref(v___f_493_);
return v___x_525_;
}
}
}
else
{
lean_object* v___x_529_; lean_object* v___x_530_; 
lean_dec(v___x_499_);
lean_dec(v_j_495_);
lean_dec_ref(v___f_493_);
lean_dec_ref(v_handler_492_);
lean_dec(v_method_491_);
v___x_529_ = ((lean_object*)(lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___closed__4));
v___x_530_ = lean_alloc_ctor(1, 1, 0);
lean_ctor_set(v___x_530_, 0, v___x_529_);
return v___x_530_;
}
}
}
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___boxed(lean_object* v_method_531_, lean_object* v_handler_532_, lean_object* v___f_533_, lean_object* v_seshId_534_, lean_object* v_j_535_, lean_object* v___y_536_, lean_object* v___y_537_){
_start:
{
uint64_t v_seshId_boxed_538_; lean_object* v_res_539_; 
v_seshId_boxed_538_ = lean_unbox_uint64(v_seshId_534_);
lean_dec_ref(v_seshId_534_);
v_res_539_ = lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3(v_method_531_, v_handler_532_, v___f_533_, v_seshId_boxed_538_, v_j_535_, v___y_536_);
lean_dec_ref(v___y_536_);
return v_res_539_;
}
}
LEAN_EXPORT lean_object* lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0(lean_object* v_method_541_, lean_object* v_handler_542_){
_start:
{
lean_object* v___f_543_; lean_object* v___f_544_; 
v___f_543_ = ((lean_object*)(lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___closed__0));
v___f_544_ = lean_alloc_closure((void*)(lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0___lam__3___boxed), 7, 3);
lean_closure_set(v___f_544_, 0, v_method_541_);
lean_closure_set(v___f_544_, 1, v_handler_542_);
lean_closure_set(v___f_544_, 2, v___f_543_);
return v___f_544_;
}
}
static lean_object* _init_lp_ScratchLean_scratchSnapshot___rpc__wrapped___closed__3(void){
_start:
{
lean_object* v___x_549_; lean_object* v___x_550_; lean_object* v___x_551_; 
v___x_549_ = ((lean_object*)(lp_ScratchLean_scratchSnapshot___rpc__wrapped___closed__2));
v___x_550_ = ((lean_object*)(lp_ScratchLean_scratchSnapshot___rpc__wrapped___closed__1));
v___x_551_ = lp_ScratchLean_Lean_Server_wrapRpcProcedure___at___00scratchSnapshot___rpc__wrapped_spec__0(v___x_550_, v___x_549_);
return v___x_551_;
}
}
static lean_object* _init_lp_ScratchLean_scratchSnapshot___rpc__wrapped(void){
_start:
{
lean_object* v___x_552_; 
v___x_552_ = lean_obj_once(&lp_ScratchLean_scratchSnapshot___rpc__wrapped___closed__3, &lp_ScratchLean_scratchSnapshot___rpc__wrapped___closed__3_once, _init_lp_ScratchLean_scratchSnapshot___rpc__wrapped___closed__3);
return v___x_552_;
}
}
lean_object* initialize_Init(uint8_t builtin);
lean_object* initialize_Init(uint8_t builtin);
lean_object* initialize_Lean(uint8_t builtin);
lean_object* initialize_Lean_Server_FileWorker(uint8_t builtin);
lean_object* initialize_Lean_Util_CollectAxioms(uint8_t builtin);
static bool _G_initialized = false;
LEAN_EXPORT lean_object* initialize_ScratchLean_ScratchLean_Basic(uint8_t builtin) {
lean_object * res;
if (_G_initialized) return lean_io_result_mk_ok(lean_box(0));
_G_initialized = true;
res = initialize_Init(builtin);
if (lean_io_result_is_error(res)) return res;
lean_dec_ref(res);
res = initialize_Init(builtin);
if (lean_io_result_is_error(res)) return res;
lean_dec_ref(res);
res = initialize_Lean(builtin);
if (lean_io_result_is_error(res)) return res;
lean_dec_ref(res);
res = initialize_Lean_Server_FileWorker(builtin);
if (lean_io_result_is_error(res)) return res;
lean_dec_ref(res);
res = initialize_Lean_Util_CollectAxioms(builtin);
if (lean_io_result_is_error(res)) return res;
lean_dec_ref(res);
lp_ScratchLean_scratchSnapshot___rpc__wrapped = _init_lp_ScratchLean_scratchSnapshot___rpc__wrapped();
lean_mark_persistent(lp_ScratchLean_scratchSnapshot___rpc__wrapped);
return lean_io_result_mk_ok(lean_box(0));
}
#ifdef __cplusplus
}
#endif
