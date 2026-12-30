#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <wchar.h>
#include <process.h>
#include <stdlib.h>

// Use absolute paths independent of shortcuts and the caller's working directory.
int wmain(int argc, wchar_t **argv) {
    wchar_t base[32768], runtime[32768];
    DWORD n = GetModuleFileNameW(NULL, base, 32768);
    if (!n || n >= 32700) return 2;
    wchar_t *end = wcsrchr(base, L'\\');
    if (!end) return 2;
    *end = 0;
#ifdef UNIVERSAL
    // GetNativeSystemInfo can describe the emulated CPU on Windows on ARM.
    typedef BOOL (WINAPI *QueryMachine)(HANDLE, USHORT*, USHORT*);
    QueryMachine query=(QueryMachine)GetProcAddress(GetModuleHandleW(L"kernel32.dll"),"IsWow64Process2");
    USHORT process=0,native=0;
    if (!query || !query(GetCurrentProcess(),&process,&native)) {
        SYSTEM_INFO info;
        GetNativeSystemInfo(&info);
        if (info.wProcessorArchitecture==PROCESSOR_ARCHITECTURE_ARM64) native=IMAGE_FILE_MACHINE_ARM64;
        if (info.wProcessorArchitecture==PROCESSOR_ARCHITECTURE_AMD64) native=IMAGE_FILE_MACHINE_AMD64;
    }
    if (native==IMAGE_FILE_MACHINE_ARM64)
        wcscat(base,L"\\arm64");
    else if (native==IMAGE_FILE_MACHINE_AMD64)
        wcscat(base,L"\\x64");
    else {fputs("Requires x64 or Arm64 Windows.\n",stderr);return 1;}
#endif
    swprintf(runtime, 32768, L"%ls\\runtime\\python.exe",base);
    if (!SetCurrentDirectoryW(base)) return 2;
    const wchar_t **args = calloc((size_t)argc+6, sizeof(*args));
    if (!args) return 2;
    args[0] = L"python.exe";
    args[1] = L"-B";
    args[2] = L"-X";
    args[3] = L"utf8";
    args[4] = L"app.pyc";
    for(int i=1;i<argc;i++) args[i+4] = argv[i];
    end = wcsrchr(runtime,L'\\');
    *end=0;
    if(!SetCurrentDirectoryW(runtime)) return 2;
    *end=L'\\';
    intptr_t status = _wspawnv(_P_WAIT, runtime, args);
    free(args);
    if(status == -1) {fputs("Cannot start bundled runtime. Extract the entire ZIP first.\n",stderr);return 1;}
    return (int)status;
}
