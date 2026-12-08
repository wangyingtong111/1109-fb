cmake_minimum_required(VERSION 3.16)
project(fsm_native LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

add_executable(fsm_native fsm_native.cpp)

option(FSM_ENABLE_ASAN "Build the native sweep mini-app with ASan/UBSan" ON)
if(FSM_ENABLE_ASAN)
    if(MSVC)
        target_compile_options(fsm_native PRIVATE /fsanitize=address)
    else()
        target_compile_options(fsm_native PRIVATE
            -g -O1 -fsanitize=address,undefined -fno-omit-frame-pointer)
        target_link_options(fsm_native PRIVATE -fsanitize=address,undefined)
    endif()
endif()
