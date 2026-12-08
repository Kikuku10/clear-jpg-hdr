// Build in an isolated test folder, next to the DLL; copy this exe as ClearJPGHDR.exe.
// The fake worker records each selected path instead of processing photographs.
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <shlobj.h>
#include <wrl.h>
#include <cstdio>
#include <string>
#include <vector>
using Microsoft::WRL::ComPtr;
static const struct { const wchar_t* clsid; const wchar_t* action; const wchar_t* title; const wchar_t* preference; bool photosOnly; } commands[] = {
    {L"{9CD20018-BD08-439D-A0C1-1F9539473407}", L"focal-stats-selected", L"统计焦距（所选照片）", L"focal-stats", true},
    {L"{7FDE7152-B042-41B3-B928-54E52A324C91}", L"clear-hdr-selected", L"移除 HDR 增益图（所选照片）", L"clear-hdr", true},
    {L"{70794007-3260-4BBD-B87C-63819EBD0DB1}", L"remove-body-serial-selected", L"移除机身序列号（所选照片）", L"remove-body-serial", true},
    {L"{D9F3A8A9-03C7-4C21-A46B-6496061390C5}", L"focal-stats-folder", L"统计焦距（仅当前文件夹）", L"focal-stats", false},
    {L"{6403E9CF-FB0C-464C-9F27-E20B02242D64}", L"clear-hdr-folder", L"移除 HDR 增益图（仅当前文件夹）", L"clear-hdr", false},
    {L"{28F9C84F-2386-4AB4-B6D9-DEFAC44FBC73}", L"remove-body-serial-folder", L"移除机身序列号（仅当前文件夹）", L"remove-body-serial", false},
    {L"{8492DAF4-70B3-4BA6-BB00-99751E52C073}", L"focal-stats-recursive", L"统计焦距（当前文件夹及子文件夹）", L"focal-stats", false},
    {L"{CE2A089B-00E7-4345-B98B-F11D80F53009}", L"clear-hdr-recursive", L"移除 HDR 增益图（当前文件夹及子文件夹）", L"clear-hdr", false},
    {L"{7BDA0EF7-C100-4871-8542-2DB6437A0FE9}", L"remove-body-serial-recursive", L"移除机身序列号（当前文件夹及子文件夹）", L"remove-body-serial", false}
};

#define CHECK(x) do { if (!(x)) { fwprintf(stderr,L"Check at line %d failed\n",__LINE__);return 1; } } while (0)

static bool receivedPaths(const std::wstring& expected) {
    for (int attempt = 0; attempt < 100; ++attempt) {
        FILE* f = nullptr;
        if (!_wfopen_s(&f, L"argv.txt", L"rb") && f) {
            std::vector<wchar_t> bytes(expected.size() + 1);
            size_t count = fread(bytes.data(), sizeof(wchar_t), bytes.size(), f);
            fclose(f);
            if (count == expected.size() && !memcmp(bytes.data(), expected.data(), count * sizeof(wchar_t)))
                return true;
        }
        Sleep(50);
    }
    return false;
}

int wmain(int argc, wchar_t** argv) {
    if (argc >= 5 && !wcscmp(argv[1], L"--action")) {
        FILE* f = nullptr;
        if (_wfopen_s(&f, L"argv.txt", L"wb") || !f) return 2;
        fwrite(argv[2], sizeof(wchar_t), wcslen(argv[2])+1, f);
        if (!wcscmp(argv[3], L"--targets")) {
            for (int i = 4; i < argc; ++i) fwrite(argv[i], sizeof(wchar_t), wcslen(argv[i])+1, f);
        } else {
            wchar_t temp[MAX_PATH + 1];
            CHECK(argc == 5 && !wcscmp(argv[3], L"--target-selection") && GetTempPathW(ARRAYSIZE(temp), temp));
            std::wstring path = std::wstring(temp) + L"ClearJPGHDR-" + argv[4] + L".selection";
            FILE* request = nullptr;
            CHECK(!_wfopen_s(&request, path.c_str(), L"rb") && request);
            char buf[4096];
            size_t n;
            while ((n = fread(buf, 1, sizeof(buf), request)) > 0) fwrite(buf, 1, n, f);
            fclose(request);
            CHECK(DeleteFileW(path.c_str()));
        }
        fclose(f);
        return 0;
    }
    CHECK(argc == 2);
    HKEY test = nullptr, state = nullptr;
    wchar_t testKey[100];
    swprintf_s(testKey,L"Software\\ClearJPGHDR-ShellTest-%lu",GetCurrentProcessId());
    CHECK(RegCreateKeyExW(HKEY_CURRENT_USER, testKey,0,nullptr,REG_OPTION_VOLATILE,KEY_ALL_ACCESS,
                          nullptr,&test,nullptr)==ERROR_SUCCESS);
    CHECK(RegOverridePredefKey(HKEY_CURRENT_USER,test)==ERROR_SUCCESS);
    CHECK(RegCreateKeyExW(HKEY_CURRENT_USER,L"Software\\ClearJPGHDR\\Explorer",0,nullptr,REG_OPTION_VOLATILE,
                          KEY_ALL_ACCESS,nullptr,&state,nullptr)==ERROR_SUCCESS);
    DWORD on=1;
    CHECK(RegSetValueExW(state,L"Enabled",0,REG_DWORD,reinterpret_cast<BYTE*>(&on),sizeof(on))==ERROR_SUCCESS);
    CHECK(SUCCEEDED(CoInitializeEx(nullptr,COINIT_APARTMENTTHREADED)));
    HMODULE dll = LoadLibraryW(argv[1]); CHECK(dll);
    auto get = reinterpret_cast<HRESULT(STDAPICALLTYPE*)(REFCLSID,REFIID,void**)>(GetProcAddress(dll,"DllGetClassObject"));
    wchar_t dir[MAX_PATH]; CHECK(GetCurrentDirectoryW(MAX_PATH,dir));
    std::vector<std::wstring> paths;
    std::vector<PCIDLIST_ABSOLUTE> ids;
    for (auto name : { L"空 格.jpg", L"quoted & %name% (2).JPEG", L"file.txt", L"current folder" }) {
        std::wstring path=std::wstring(dir)+L"\\"+name;
        if (!wcscmp(name,L"current folder")) CHECK(CreateDirectoryW(path.c_str(),nullptr));
        else { HANDLE h=CreateFileW(path.c_str(),GENERIC_WRITE,0,nullptr,CREATE_NEW,0,nullptr); CHECK(h!=INVALID_HANDLE_VALUE); CloseHandle(h); }
        PIDLIST_ABSOLUTE id=nullptr;
        CHECK(SUCCEEDED(SHParseDisplayName(path.c_str(),nullptr,&id,0,nullptr)));
        ids.push_back(id); paths.push_back(path);
    }
    ComPtr<IShellItemArray> items, text, directory, photo;
    CHECK(SUCCEEDED(SHCreateShellItemArrayFromIDLists(static_cast<UINT>(ids.size()),ids.data(),&items)));
    CHECK(SUCCEEDED(SHCreateShellItemArrayFromIDLists(1,&ids[2],&text)));
    CHECK(SUCCEEDED(SHCreateShellItemArrayFromIDLists(1,&ids[3],&directory)));
    CHECK(SUCCEEDED(SHCreateShellItemArrayFromIDLists(1,&ids[0],&photo)));
    HKEY prefs;
    CHECK(RegOpenKeyExW(HKEY_CURRENT_USER,L"Software\\ClearJPGHDR",0,KEY_SET_VALUE,&prefs)==ERROR_SUCCESS);
    DWORD off=0;
    auto makeCommand = [&](const wchar_t* id, ComPtr<IExplorerCommand>& command) {
        CLSID clsid; ComPtr<IClassFactory> factory;
        return SUCCEEDED(CLSIDFromString(id,&clsid)) && SUCCEEDED(get(clsid,IID_PPV_ARGS(&factory)))
            && SUCCEEDED(factory->CreateInstance(nullptr,IID_PPV_ARGS(&command)));
    };
    ComPtr<IExplorerCommand> more;
    CHECK(makeCommand(L"{3FF59214-797F-49A2-8050-9A3C8CDF4252}",more));
    EXPCMDFLAGS flags = ECF_DEFAULT;
    CHECK(SUCCEEDED(more->GetFlags(&flags)) && flags==ECF_HASSUBCOMMANDS);
    for (int mask : {2, 0, 1, 3, 4, 5, 6, 7}) {
        // Start with missing placement values to exercise upgrades from 1.4.7.
        if (mask != 2) {
            int bit=1;
            for (auto key : {L"DirectSelectedPhotos",L"DirectFolder",L"DirectRecursive"}) {
                DWORD set=(mask & bit) ? 1 : 0; bit*=2;
                CHECK(RegSetValueExW(prefs,key,0,REG_DWORD,reinterpret_cast<BYTE*>(&set),sizeof(set))==ERROR_SUCCESS);
            }
        }
        for (auto selection : {photo.Get(),directory.Get(),text.Get()}) {
            std::vector<CLSID> expected;
            for (size_t i=0;i<ARRAYSIZE(commands);++i) {
                const auto& entry=commands[i];
                bool applicable=selection!=text.Get() && !(selection==directory.Get() && entry.photosOnly);
                bool pinned=(mask & (1 << (i/3)))!=0;
                ComPtr<IExplorerCommand> top; EXPCMDSTATE state=ECS_HIDDEN;
                CHECK(makeCommand(entry.clsid,top) && SUCCEEDED(top->GetState(selection,FALSE,&state)));
                CHECK((state==ECS_ENABLED)==(pinned && applicable));
                if (!pinned && applicable) { CLSID clsid; CHECK(SUCCEEDED(CLSIDFromString(entry.clsid,&clsid)));expected.push_back(clsid); }
            }
            EXPCMDSTATE state=ECS_HIDDEN;
            CHECK(SUCCEEDED(more->GetState(selection,FALSE,&state)) && (state==ECS_ENABLED)==!expected.empty());
            ComPtr<IEnumExplorerCommand> cursor,clone;CHECK(SUCCEEDED(more->EnumSubCommands(&cursor)));
            for (size_t i=0;i<expected.size();++i) {
                ComPtr<IExplorerCommand> child;GUID id;CHECK(cursor->Next(1,&child,nullptr)==S_OK);
                CHECK(SUCCEEDED(child->GetCanonicalName(&id)) && id==expected[i]);
                CHECK(SUCCEEDED(child->GetState(nullptr,FALSE,&state)) && state==ECS_ENABLED);
                CHECK(SUCCEEDED(child->GetFlags(&flags)) && flags==ECF_DEFAULT);
                if (mask==2 && selection==photo.Get() && i==0) {
                    CHECK(SUCCEEDED(child->Invoke(nullptr,nullptr)));
                    std::wstring wanted=L"focal-stats-selected";wanted.push_back(0);wanted+=paths[0];wanted.push_back(0);CHECK(receivedPaths(wanted));
                }
            }
            ComPtr<IExplorerCommand> end;ULONG count=9;
            CHECK(cursor->Next(1,&end,&count)==S_FALSE && count==0);
            CHECK(SUCCEEDED(cursor->Clone(&clone)) && clone->Skip(1)==S_FALSE && SUCCEEDED(clone->Reset()));
            CHECK(clone->Skip(static_cast<ULONG>(expected.size()))==S_OK);
        }
    }
    CHECK(RegSetValueExW(prefs,L"DirectSelectedPhotos",0,REG_DWORD,reinterpret_cast<BYTE*>(&off),sizeof(off))==ERROR_SUCCESS);
    CHECK(RegSetValueExW(prefs,L"focal-stats",0,REG_DWORD,reinterpret_cast<BYTE*>(&off),sizeof(off))==ERROR_SUCCESS);
    EXPCMDSTATE reducedState;CHECK(SUCCEEDED(more->GetState(photo.Get(),FALSE,&reducedState)) && reducedState==ECS_ENABLED);
    ComPtr<IEnumExplorerCommand> restricted;CHECK(SUCCEEDED(more->EnumSubCommands(&restricted)));
    CHECK(restricted->Skip(2)==S_OK && restricted->Skip(1)==S_FALSE);
    CHECK(RegSetValueExW(prefs,L"DirectSelectedPhotos",0,REG_DWORD,reinterpret_cast<BYTE*>(&on),sizeof(on))==ERROR_SUCCESS);
    for (const auto& entry : commands) {
        bool selectedOnly = entry.photosOnly;
        const wchar_t* preference = entry.preference;
        RegDeleteValueW(prefs,preference);
        ComPtr<IClassFactory> factory;
        ComPtr<IExplorerCommand> command;
        CLSID clsid;
        CHECK(SUCCEEDED(CLSIDFromString(entry.clsid,&clsid)));
        CHECK(get && SUCCEEDED(get(clsid,IID_PPV_ARGS(&factory))));
        CHECK(SUCCEEDED(factory->CreateInstance(nullptr,IID_PPV_ARGS(&command))));
        PWSTR title = nullptr;
        CHECK(SUCCEEDED(command->GetTitle(nullptr,&title)) && !wcscmp(title,entry.title));
        CoTaskMemFree(title);
        for (IShellItemArray* selection : {photo.Get(), directory.Get(), items.Get()}) {
            std::wstring expected = entry.title;
            auto where = expected.find(L"当前文件夹");
            if (where != std::wstring::npos)
                expected.replace(where, wcslen(L"当前文件夹"), selection == photo.Get() ? L"所在文件夹" : L"所选文件夹");
            CHECK(SUCCEEDED(command->GetTitle(selection,&title)) && expected == title);
            CoTaskMemFree(title);
        }
        EXPCMDSTATE enabled;
        CHECK(SUCCEEDED(command->GetState(directory.Get(),FALSE,&enabled)) && enabled==(selectedOnly?ECS_HIDDEN:ECS_ENABLED));
        CHECK(SUCCEEDED(command->GetState(text.Get(),FALSE,&enabled)) && enabled==ECS_HIDDEN);
        CHECK(SUCCEEDED(command->GetState(items.Get(),FALSE,&enabled)) && enabled==ECS_ENABLED);
        CHECK(SUCCEEDED(command->Invoke(items.Get(),nullptr)));
        std::wstring expected=entry.action;
        expected.push_back(0);
        if (selectedOnly) { expected+=paths[0]; expected.push_back(0); expected+=paths[1]; }
        else expected+=paths[3];
        expected.push_back(0);
        CHECK(receivedPaths(expected));

        std::vector<PCIDLIST_ABSOLUTE> many;
        expected=entry.action;
        expected.push_back(0);
        while (expected.size() < 35000) {
            many.push_back(ids[0]);
            expected += paths[0];
            expected.push_back(0);
        }
        if (!selectedOnly) {
            expected=entry.action; expected.push_back(0); expected+=dir; expected.push_back(0);
        }
        ComPtr<IShellItemArray> large;
        CHECK(SUCCEEDED(SHCreateShellItemArrayFromIDLists(static_cast<UINT>(many.size()),many.data(),&large)));
        CHECK(SUCCEEDED(command->Invoke(large.Get(),nullptr)));
        CHECK(receivedPaths(expected));
        CHECK(RegSetValueExW(prefs,L"MenuEnabled",0,REG_DWORD,reinterpret_cast<BYTE*>(&off),sizeof(off))==ERROR_SUCCESS);
        CHECK(SUCCEEDED(command->GetState(items.Get(),FALSE,&enabled)) && enabled==ECS_HIDDEN);
        CHECK(RegSetValueExW(prefs,preference,0,REG_DWORD,reinterpret_cast<BYTE*>(&on),sizeof(on))==ERROR_SUCCESS);
        CHECK(SUCCEEDED(command->GetState(items.Get(),FALSE,&enabled)) && enabled==ECS_ENABLED);
        CHECK(RegSetValueExW(state,L"Enabled",0,REG_DWORD,reinterpret_cast<BYTE*>(&off),sizeof(off))==ERROR_SUCCESS);
        CHECK(SUCCEEDED(command->GetState(items.Get(),FALSE,&enabled)) && enabled==ECS_HIDDEN);
        CHECK(RegSetValueExW(state,L"Enabled",0,REG_DWORD,reinterpret_cast<BYTE*>(&on),sizeof(on))==ERROR_SUCCESS);
        CHECK(RegDeleteValueW(prefs,L"MenuEnabled")==ERROR_SUCCESS);
        CHECK(RegSetValueExW(prefs,preference,0,REG_DWORD,reinterpret_cast<BYTE*>(&off),sizeof(off))==ERROR_SUCCESS);
        CHECK(SUCCEEDED(command->GetState(items.Get(),FALSE,&enabled)) && enabled==ECS_HIDDEN);
    }
    RegCloseKey(prefs);
    for (auto id:ids) CoTaskMemFree(const_cast<PIDLIST_ABSOLUTE>(id));
    restricted.Reset(); more.Reset(); photo.Reset(); directory.Reset(); text.Reset(); items.Reset(); CoUninitialize(); FreeLibrary(dll);
    RegCloseKey(state); RegOverridePredefKey(HKEY_CURRENT_USER,nullptr); RegCloseKey(test);
    RegDeleteTreeW(HKEY_CURRENT_USER,testKey);
    puts("PASS: 9 Explorer actions, 3 shared preferences, file/folder states, mixed and oversized selections");
    return 0;
}
