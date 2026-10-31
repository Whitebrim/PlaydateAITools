cmake_minimum_required(VERSION 3.19)
set(CMAKE_C_STANDARD 11)

set(ENVSDK $ENV{PLAYDATE_SDK_PATH})
if (NOT "${ENVSDK}" STREQUAL "")
	file(TO_CMAKE_PATH ${ENVSDK} SDK)
endif()
if (NOT EXISTS "${SDK}")
	message(FATAL_ERROR "Playdate SDK not found; set PLAYDATE_SDK_PATH")
endif()

set(CMAKE_CONFIGURATION_TYPES "Debug;Release")

# Same name for both so one .pdx holds the Simulator and the device binary.
set(PLAYDATE_GAME_NAME PdtSelftest)
set(PLAYDATE_GAME_DEVICE PdtSelftest)
set(PRODUCT_DIR ${CMAKE_CURRENT_SOURCE_DIR}/build CACHE STRING "Built PDX directory")

project(${PLAYDATE_GAME_NAME} C ASM)

if (TOOLCHAIN STREQUAL "armgcc")
	add_executable(${PLAYDATE_GAME_DEVICE} src/main.c src/membench.c)
	target_include_directories(${PLAYDATE_GAME_DEVICE} PRIVATE ../../runtime)
else()
	add_library(${PLAYDATE_GAME_NAME} SHARED src/main.c src/membench.c)
	target_include_directories(${PLAYDATE_GAME_NAME} PRIVATE ../../runtime)
endif()

include(${SDK}/C_API/buildsupport/playdate_game.cmake)
