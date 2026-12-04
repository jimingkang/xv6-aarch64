// ImGui compile-time configuration for xv6 (IMGUI_USER_CONFIG).
#pragma once

// No files (no imgui.ini), no shell, no OS clipboard; formatting comes from
// imgui_xv6_rt.cpp's vsnprintf through stdio.h's macro.
#define IMGUI_DISABLE_FILE_FUNCTIONS
#define IMGUI_DISABLE_DEFAULT_SHELL_FUNCTIONS
#define IMGUI_DISABLE_OBSOLETE_FUNCTIONS

// ImU32 colours are 0xAABBGGRR, i.e. a Win32 COLORREF in the low 24 bits:
// the software renderer writes them to the window bitmap unchanged.
