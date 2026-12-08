// A file system selection is passed directly to the worker, never through a shell.
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <shlobj.h>
#include <shlwapi.h>
#include <shlguid.h>
#include <wrl.h>
#include <string>
#include <filesystem>
#include <set>
#include <new>
#include <vector>

using Microsoft::WRL::ComPtr;
using Microsoft::WRL::RuntimeClass;
using Microsoft::WRL::RuntimeClassFlags;
using Microsoft::WRL::ClassicCom;
extern "C" IMAGE_DOS_HEADER __ImageBase;
enum class Scope { SelectedPhotos, Folder, Recursive, More };
struct MenuAction {
    CLSID clsid;
    const wchar_t* id;
    const wchar_t* title;
    const wchar_t* preference;
    Scope scope;
};
static const MenuAction actions[] = {
    {{0x9cd20018, 0xbd08, 0x439d, {0xa0,0xc1,0x1f,0x95,0x39,0x47,0x34,0x07}}, L"focal-stats-selected", L"统计焦距（所选照片）", L"focal-stats", Scope::SelectedPhotos},
    {{0x7fde7152, 0xb042, 0x41b3, {0xb9,0x28,0x54,0xe5,0x2a,0x32,0x4c,0x91}}, L"clear-hdr-selected", L"移除 HDR 增益图（所选照片）", L"clear-hdr", Scope::SelectedPhotos},
    {{0x70794007, 0x3260, 0x4bbd, {0xb8,0x7c,0x63,0x81,0x9e,0xbd,0x0d,0xb1}}, L"remove-body-serial-selected", L"移除机身序列号（所选照片）", L"remove-body-serial", Scope::SelectedPhotos},
    {{0xd9f3a8a9, 0x03c7, 0x4c21, {0xa4,0x6b,0x64,0x96,0x06,0x13,0x90,0xc5}}, L"focal-stats-folder", L"统计焦距（仅当前文件夹）", L"focal-stats", Scope::Folder},
    {{0x6403e9cf, 0xfb0c, 0x464c, {0x9f,0x27,0xe2,0x0b,0x02,0x24,0x2d,0x64}}, L"clear-hdr-folder", L"移除 HDR 增益图（仅当前文件夹）", L"clear-hdr", Scope::Folder},
    {{0x28f9c84f, 0x2386, 0x4ab4, {0xb6,0xd9,0xde,0xfa,0xc4,0x4f,0xbc,0x73}}, L"remove-body-serial-folder", L"移除机身序列号（仅当前文件夹）", L"remove-body-serial", Scope::Folder},
    {{0x8492daf4, 0x70b3, 0x4ba6, {0xbb,0x00,0x99,0x75,0x1e,0x52,0xc0,0x73}}, L"focal-stats-recursive", L"统计焦距（当前文件夹及子文件夹）", L"focal-stats", Scope::Recursive},
    {{0xce2a089b, 0x00e7, 0x4345, {0xb9,0x8b,0xf1,0x1d,0x80,0xf5,0x30,0x09}}, L"clear-hdr-recursive", L"移除 HDR 增益图（当前文件夹及子文件夹）", L"clear-hdr", Scope::Recursive},
    {{0x7bda0ef7, 0xc100, 0x4871, {0x85,0x42,0x2d,0xb6,0x43,0x7a,0x0f,0xe9}}, L"remove-body-serial-recursive", L"移除机身序列号（当前文件夹及子文件夹）", L"remove-body-serial", Scope::Recursive},
    {{0x3ff59214, 0x797f, 0x49a2, {0x80,0x50,0x9a,0x3c,0x8c,0xdf,0x42,0x52}}, L"more", L"更多操作", nullptr, Scope::More}
};
static LONG objects;

static bool readFlag(const wchar_t* key, const wchar_t* name, bool fallback) {
    DWORD value = 0, size = sizeof(value);
    return RegGetValueW(HKEY_CURRENT_USER, key, name, RRF_RT_REG_DWORD, nullptr, &value, &size)
        == ERROR_SUCCESS ? value != 0 : fallback;
}

static bool enabled(const MenuAction& action) {
    constexpr auto prefs = L"Software\\ClearJPGHDR";
    return readFlag(L"Software\\ClearJPGHDR\\Explorer", L"Enabled", false) &&
           readFlag(prefs, action.preference, readFlag(prefs, L"MenuEnabled", true));
}

static bool direct(Scope scope) {
    const wchar_t* pref = scope == Scope::SelectedPhotos ? L"DirectSelectedPhotos" :
                          scope == Scope::Folder ? L"DirectFolder" : L"DirectRecursive";
    return readFlag(L"Software\\ClearJPGHDR", pref, scope == Scope::Folder);
}

static std::wstring hostPath() {
    wchar_t path[32768];
    DWORD n = GetModuleFileNameW(reinterpret_cast<HMODULE>(&__ImageBase), path, ARRAYSIZE(path));
    if (!n || n >= ARRAYSIZE(path)) return {};
    std::wstring file(path, n);
    return file.substr(0, file.find_last_of(L'\\') + 1) + L"ClearJPGHDR.exe";
}

static bool eligible(IShellItem* item, bool photosOnly, std::wstring& path, bool& folder) {
    SFGAOF flags;
    if (FAILED(item->GetAttributes(SFGAO_FILESYSTEM | SFGAO_FOLDER, &flags))
        || !(flags & SFGAO_FILESYSTEM)) return false;
    PWSTR raw = nullptr;
    if (FAILED(item->GetDisplayName(SIGDN_FILESYSPATH, &raw))) return false;
    path.assign(raw);
    CoTaskMemFree(raw);
    auto ext = PathFindExtensionW(path.c_str());
    folder = (flags & SFGAO_FOLDER) != 0;
    return folder ? !photosOnly : (!_wcsicmp(ext, L".jpg") || !_wcsicmp(ext, L".jpeg"));
}

static HRESULT launch(const std::wstring& exe, std::wstring& args) {
    STARTUPINFOW startup = {sizeof(startup)};
    PROCESS_INFORMATION process = {};
    if (!CreateProcessW(exe.c_str(), &args[0], nullptr, nullptr, FALSE, 0, nullptr, nullptr,
                        &startup, &process)) return HRESULT_FROM_WIN32(GetLastError());
    CloseHandle(process.hThread);
    CloseHandle(process.hProcess);
    return S_OK;
}

// One Explorer invocation must produce a single result, including selections
// that exceed CreateProcessW's 32,767-character command line limit.
static HRESULT launchSelection(const std::wstring& exe, const MenuAction& action, const std::vector<std::wstring>& paths) {
    wchar_t temp[MAX_PATH + 1], id[39];
    DWORD n = GetTempPathW(ARRAYSIZE(temp), temp);
    if (!n) return HRESULT_FROM_WIN32(GetLastError());
    if (n >= ARRAYSIZE(temp)) return HRESULT_FROM_WIN32(ERROR_FILENAME_EXCED_RANGE);
    GUID guid;
    HRESULT hr = CoCreateGuid(&guid);
    if (FAILED(hr)) return hr;
    if (!StringFromGUID2(guid, id, ARRAYSIZE(id))) return E_FAIL;
    std::wstring request = std::wstring(temp) + L"ClearJPGHDR-" + id + L".selection";
    std::wstring args = L"\"" + exe + L"\" --action " + action.id + L" --target-selection " + id;
    HANDLE file = CreateFileW(request.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_NEW,
                              FILE_ATTRIBUTE_TEMPORARY, nullptr);
    if (file == INVALID_HANDLE_VALUE) return HRESULT_FROM_WIN32(GetLastError());
    for (const auto& path : paths) {
        DWORD size = static_cast<DWORD>((path.size() + 1) * sizeof(wchar_t)), written;
        if (!WriteFile(file, path.c_str(), size, &written, nullptr)) {
            hr = HRESULT_FROM_WIN32(GetLastError());
            break;
        }
        if (written != size) { hr = STG_E_WRITEFAULT; break; }
    }
    CloseHandle(file);
    if (SUCCEEDED(hr)) hr = launch(exe, args);
    if (FAILED(hr)) DeleteFileW(request.c_str());
    return hr;
}

class CommandEnumerator final : public RuntimeClass<RuntimeClassFlags<ClassicCom>, IEnumExplorerCommand> {
    std::vector<ComPtr<IExplorerCommand>> entries;
    size_t position;
public:
    CommandEnumerator(std::vector<ComPtr<IExplorerCommand>> entries, size_t position = 0)
        : entries(std::move(entries)), position(position) { InterlockedIncrement(&objects); }
    ~CommandEnumerator() { InterlockedDecrement(&objects); }
    IFACEMETHODIMP Next(ULONG count, IExplorerCommand** out, ULONG* fetched) override {
        if (!out || (!fetched && count != 1)) return E_POINTER;
        ULONG n = 0;
        while (n < count && position < entries.size()) entries[position++].CopyTo(&out[n++]);
        if (fetched) *fetched = n;
        return n == count ? S_OK : S_FALSE;
    }
    IFACEMETHODIMP Skip(ULONG count) override {
        size_t remaining = entries.size() - position;
        if (count > remaining) { position = entries.size(); return S_FALSE; }
        position += count; return S_OK;
    }
    IFACEMETHODIMP Reset() override { position = 0; return S_OK; }
    IFACEMETHODIMP Clone(IEnumExplorerCommand** out) override {
        if (!out) return E_POINTER;
        *out = nullptr;
        try {
            auto copy = Microsoft::WRL::Make<CommandEnumerator>(entries, position);
            return copy ? copy.CopyTo(out) : E_OUTOFMEMORY;
        } catch (...) { return E_OUTOFMEMORY; }
    }
};

class Command final : public RuntimeClass<RuntimeClassFlags<ClassicCom>, IExplorerCommand, IObjectWithSite> {
    const MenuAction& action;
    bool inMore;
    ComPtr<IUnknown> site;
    ComPtr<IShellItemArray> context;
    bool contextKnown = false;
    HRESULT background(ComPtr<IShellItem>& item) {
        ComPtr<IFolderView> view;
        HRESULT hr = site ? IUnknown_QueryService(site.Get(), SID_SFolderView, IID_PPV_ARGS(&view)) : E_FAIL;
        if (FAILED(hr)) return hr;
        ComPtr<IPersistFolder2> folder;
        hr = view->GetFolder(IID_PPV_ARGS(&folder));
        if (FAILED(hr)) return hr;
        PIDLIST_ABSOLUTE pidl = nullptr;
        hr = folder->GetCurFolder(&pidl);
        if (SUCCEEDED(hr)) hr = SHCreateItemFromIDList(pidl, IID_PPV_ARGS(&item));
        CoTaskMemFree(pidl);
        return hr;
    }
    // A Windows filesystem name cannot contain a quote. Double trailing backslashes
    // (drive roots) before the closing quote, following CommandLineToArgvW rules.
    static std::wstring argument(const std::wstring& path) {
        size_t last = path.find_last_not_of(L'\\');
        size_t trailing = last == std::wstring::npos ? path.size() : path.size() - 1 - last;
        return L" \"" + path + std::wstring(trailing, L'\\') + L"\"";
    }
    HRESULT selection(const MenuAction& target, IShellItemArray* items, bool perform, bool& found) {
        if (!enabled(target)) return S_FALSE;
        const bool photosOnly = target.scope == Scope::SelectedPhotos;
        DWORD count = 0;
        HRESULT hr = items ? items->GetCount(&count) : S_OK;
        if (FAILED(hr)) return hr;
        std::vector<std::wstring> paths;
        std::set<std::wstring> roots;
        bool hasSelectedFolder = false;
        for (DWORD i = 0; i < (count ? count : 1); ++i) {
            ComPtr<IShellItem> item;
            hr = count ? items->GetItemAt(i, &item) : background(item);
            if (FAILED(hr)) continue;
            std::wstring path;
            bool folder = false;
            if (!eligible(item.Get(), photosOnly, path, folder)) continue;
            found = true;
            if (!perform) return S_OK;
            // Resolve the scope exactly once while the Shell still knows which items were folders.
            if (photosOnly) paths.push_back(std::move(path));
            else if (folder) {
                if (!hasSelectedFolder) { roots.clear(); hasSelectedFolder = true; }
                roots.insert(std::move(path));
            } else if (!hasSelectedFolder) {
                roots.insert(std::filesystem::path(path).parent_path().wstring());
            }
        }
        if (!perform || !found) return S_OK;
        if (!photosOnly) paths.assign(roots.begin(), roots.end());
        std::wstring exe = hostPath();
        if (exe.empty()) return E_FAIL;
        std::wstring args = L"\"" + exe + L"\" --action " + target.id + L" --targets";
        for (const auto& path : paths) {
            auto arg = argument(path);
            if (args.size() + arg.size() > 32766) return launchSelection(exe, target, paths);
            args += arg;
        }
        return launch(exe, args);
    }
    bool overflowAvailable(const MenuAction& candidate) {
        if (candidate.scope == Scope::More || direct(candidate.scope) || !enabled(candidate)) return false;
        if (!contextKnown) return true;
        bool found = false;
        selection(candidate, context.Get(), false, found);
        return found;
    }
public:
    explicit Command(const MenuAction& action, bool inMore = false) : action(action), inMore(inMore) { InterlockedIncrement(&objects); }
    ~Command() { InterlockedDecrement(&objects); }
    IFACEMETHODIMP GetTitle(IShellItemArray* items, PWSTR* value) override {
        DWORD count = 0;
        if (inMore && !items) items = context.Get();
        if (action.scope == Scope::More || action.scope == Scope::SelectedPhotos || !items || FAILED(items->GetCount(&count)) || !count)
            return SHStrDupW(action.title, value);
        try {
            SFGAOF flags = 0;
            std::wstring title = action.title;
            const std::wstring context = L"当前文件夹";
            auto pos = title.find(context);
            if (pos != std::wstring::npos && SUCCEEDED(items->GetAttributes(SIATTRIBFLAGS_OR, SFGAO_FOLDER, &flags)))
                title.replace(pos, context.size(), (flags & SFGAO_FOLDER) ? L"所选文件夹" : L"所在文件夹");
            return SHStrDupW(title.c_str(), value);
        } catch (...) { return E_OUTOFMEMORY; }
    }
    IFACEMETHODIMP GetIcon(IShellItemArray*, PWSTR* value) override {
        try { return SHStrDupW((hostPath() + L",0").c_str(), value); } catch (...) { return E_OUTOFMEMORY; }
    }
    IFACEMETHODIMP GetToolTip(IShellItemArray*, PWSTR* value) override { *value = nullptr; return E_NOTIMPL; }
    IFACEMETHODIMP GetCanonicalName(GUID* value) override { *value = action.clsid; return S_OK; }
    IFACEMETHODIMP GetState(IShellItemArray* items, BOOL, EXPCMDSTATE* value) override {
        *value = ECS_HIDDEN;
        bool found = false;
        try {
            if (action.scope == Scope::More) {
                context = items;
                contextKnown = true;
                for (const auto& candidate : actions) {
                    if (overflowAvailable(candidate)) { found = true; break; }
                }
            } else if (inMore != direct(action.scope)) {
                selection(action, items ? items : context.Get(), false, found);
            }
        } catch (...) { return E_OUTOFMEMORY; }
        if (found) *value = ECS_ENABLED;
        return S_OK;
    }
    IFACEMETHODIMP Invoke(IShellItemArray* items, IBindCtx*) override {
        bool found = false;
        if (action.scope == Scope::More || inMore == direct(action.scope)) return S_FALSE;
        try { return selection(action, items ? items : context.Get(), true, found); } catch (...) { return E_OUTOFMEMORY; }
    }
    IFACEMETHODIMP GetFlags(EXPCMDFLAGS* flags) override {
        *flags = action.scope == Scope::More ? ECF_HASSUBCOMMANDS : ECF_DEFAULT;
        return S_OK;
    }
    IFACEMETHODIMP EnumSubCommands(IEnumExplorerCommand** commands) override {
        if (!commands) return E_POINTER;
        *commands = nullptr;
        if (action.scope != Scope::More) return E_NOTIMPL;
        try {
            std::vector<ComPtr<IExplorerCommand>> entries;
            for (const auto& candidate : actions) {
                if (!overflowAvailable(candidate)) continue;
                auto child = Microsoft::WRL::Make<Command>(candidate, true);
                if (!child) return E_OUTOFMEMORY;
                child->context = context;
                child->site = site;
                entries.emplace_back(child);
            }
            auto enumerator = Microsoft::WRL::Make<CommandEnumerator>(std::move(entries), 0);
            return enumerator ? enumerator.CopyTo(commands) : E_OUTOFMEMORY;
        } catch (...) { return E_OUTOFMEMORY; }
    }
    IFACEMETHODIMP SetSite(IUnknown* value) override { site = value; return S_OK; }
    IFACEMETHODIMP GetSite(REFIID iid, void** value) override {
        *value = nullptr;
        return site ? site->QueryInterface(iid, value) : E_FAIL;
    }
};

class Factory final : public RuntimeClass<RuntimeClassFlags<ClassicCom>, IClassFactory> {
    const MenuAction& action;
public:
    explicit Factory(const MenuAction& action) : action(action) { InterlockedIncrement(&objects); }
    ~Factory() { InterlockedDecrement(&objects); }
    IFACEMETHODIMP CreateInstance(IUnknown* outer, REFIID iid, void** value) override {
        *value = nullptr;
        if (outer) return CLASS_E_NOAGGREGATION;
        auto cmd = Microsoft::WRL::Make<Command>(action);
        return cmd ? cmd->QueryInterface(iid, value) : E_OUTOFMEMORY;
    }
    IFACEMETHODIMP LockServer(BOOL lock) override {
        if (lock) InterlockedIncrement(&objects); else InterlockedDecrement(&objects);
        return S_OK;
    }
};

STDAPI DllGetClassObject(REFCLSID clsid, REFIID iid, void** value) {
    *value = nullptr;
    for (const auto& action : actions) {
        if (clsid == action.clsid) {
            auto factory = Microsoft::WRL::Make<Factory>(action);
            return factory ? factory->QueryInterface(iid, value) : E_OUTOFMEMORY;
        }
    }
    return CLASS_E_CLASSNOTAVAILABLE;
}
STDAPI DllCanUnloadNow() { return InterlockedCompareExchange(&objects, 0, 0) == 0 ? S_OK : S_FALSE; }
