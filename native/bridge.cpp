#include "StdAfx.h"
#include <sddl.h>
#include "crxdocman.h"
#include "crxutcds.h"
#include <concrt.h>
#include <cstdio>
#include <cstdlib>
#include <process.h>
#include <string>
#include <utility>
#include <vector>
#include <deque>
#pragma comment(lib, "advapi32.lib")
#if !defined(_M_X64) || _MSC_VER < 1920 || _MSC_VER >= 1930 || !defined(_AFXDLL)
#error This CAXA 2025/2027 probe requires MSVC v142 x64 and shared MFC.
#endif

std::string query_current_circles();
std::string read_sheet(const std::wstring& path);
std::string advance_plot();
UINT_PTR plot_owner();
UINT_PTR plot_child();
std::string sheet_copy(HWND dispatcher, const std::string& key, const std::wstring& changes, const std::string& op);
std::string open_exb(const std::wstring& path);
namespace {
const wchar_t* kClass = L"CaxaMcpProbe.Dispatch.2";
const UINT kRun = WM_APP + 1;
constexpr size_t kMaxRequest = 4096;
const std::string zero(32, '0');
HWND window = nullptr;
HANDLE pipe = INVALID_HANDLE_VALUE, stopping = nullptr;
HANDLE worker = nullptr;
Concurrency::critical_section guard;
std::string activeId, receipt;
std::wstring activePayload;
std::string activeOp;
// A page inventory or a second preview must not discard a completed driver's receipt.
std::deque<std::pair<std::string,std::string>> pastPlots, pastCopies;
size_t pastCopyBytes = 0;
constexpr size_t kMaxCopyReceipts = 32, kMaxCopyReceiptBytes = 4 * 1024 * 1024;
struct Phase { enum Value { none, queued, running, final }; };
Phase::Value phase = Phase::none;
UINT_PTR generation = 0;
unsigned pendingCallbacks = 0;

std::string field(const char* state) {return std::string("\"state\":\"") + state + "\"";}
std::string wrap(const std::string& key, const std::string& body) {
    char pid[11]; _ultoa_s(GetCurrentProcessId(), pid, _countof(pid), 10);
    return "{\"protocol\":2,\"pid\":" + std::string(pid) + ",\"request_id\":\"" + key + "\"," + body + "}";
}
std::wstring decode_utf8(const std::string& utf8) {
    if (utf8.empty()) return {};
    const int size = static_cast<int>(utf8.size());
    const int chars = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, utf8.data(), size, nullptr, 0);
    if (!chars) return {};
    std::wstring path(chars, L'\0');
    if (!MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, utf8.data(), size, &path[0], chars)) return {};
    if (path.find(L'\0') != std::wstring::npos) return {};
    return path;
}
bool valid_path(const std::wstring& path) {
    const bool drive = path.size() > 3 && ((path[0] >= L'A' && path[0] <= L'Z') ||
        (path[0] >= L'a' && path[0] <= L'z')) && path[1] == L':' && path[2] == L'\\';
    const bool unc = path.compare(0, 2, L"\\\\") == 0 && path.compare(0, 4, L"\\\\.\\") != 0;
    if ((!drive && !unc) || path.size() < 5 || path.find_first_of(L"/:*?\"<>|", 2) != std::wstring::npos ||
        _wcsicmp(path.c_str() + path.size() - 4, L".exb") != 0) return {};
    for (auto ch : path) if (ch < 0x20) return {};
    return true;
}
std::string dispatch(const std::string& msg) {
    // Detached operation paths are never supplied by callers: only a UUID and typed field data.
    const auto newline = msg.find('\n');
    const auto header = msg.substr(0, newline);
    const auto split = header.find("\",\"");
    if (header.compare(0,2,"[\"") || split == std::string::npos || header.size() != split + 37 ||
        header.compare(header.size()-2,2,"\"]")) return wrap(zero, field("bad_request"));
    const auto op = header.substr(2,split-2), key = header.substr(split+3,32);
    if (key.find_first_not_of("0123456789abcdef") != std::string::npos ||
        (key != zero && (key[12] != '4' || std::string("89ab").find(key[16]) == std::string::npos)))
        return wrap(zero, field("bad_request"));
    const bool needsPath = op == "open" || op == "sheet";
    const bool writeCopy = op == "edit_text_copy" || op == "replace_title_copy" || op == "transform_copy" || op == "draw_copy" || op == "fill_copy" || op == "edit_bom_copy" || op == "resize_circles_copy" || op == "replace_frame_copy" || op == "edit_rows_copy" || op == "audit_links_copy" || op == "convert_version_copy";
    const bool copy = op == "inspect_pages_copy" || op == "inspect_text_copy" || op == "plot_pdf_copy" || op == "inspect_paper_copy" || op == "inspect_profile_copy" || op == "inspect_copy" || op == "inspect_design_copy" || op == "inspect_title_copy" || writeCopy;
    if ((needsPath || writeCopy) != (newline != std::string::npos)) return wrap(key, field("bad_request"));
    auto path = newline != std::string::npos ? decode_utf8(msg.substr(newline + 1)) : std::wstring();
    if (writeCopy && (path.empty() || path.find(L'\r') != std::wstring::npos)) return wrap(key, field("bad_request"));
    if (needsPath && !valid_path(path)) return wrap(key, field("bad_request") + ",\"reason\":\"invalid_exb_path\"");
    Concurrency::critical_section::scoped_lock lock(guard);
    if (op == "status" && key == zero) return wrap(key, field("ready") + ",\"capabilities\":[\"query_current_circles\",\"open_exb\",\"read_sheet\",\"inspect_copy\",\"fill_copy\",\"edit_bom_copy\",\"inspect_design_copy\",\"resize_circles_copy\",\"replace_frame_copy\",\"edit_rows_copy\",\"audit_links_copy\",\"draw_copy\",\"draft_annotations\",\"inspect_profile_copy\",\"explicit_clear\",\"inspect_paper_copy\",\"plot_pdf_copy\",\"plot_original_guard\",\"inspect_pages_copy\",\"inspect_text_copy\",\"edit_text_copy\",\"replace_title_copy\",\"transform_copy\",\"convert_version_copy\",\"conversion_page_inventory\",\"inspect_title_copy\",\"plot_recovery_v2\",\"profile_xy_guard\"],\"plugin_version\":\"1.5\"");
    if (key == zero || (op != "status" && op != "query" && op != "cancel_queued" && !needsPath && !copy)) return wrap(key,field("bad_request"));
    if (activeId == key) {
        if (op == "cancel_queued" && phase == Phase::queued) { phase = Phase::final; receipt = field("not_started"); }
        if (activeOp == "plot_pdf_copy" && phase == Phase::running) {
            const auto owner = plot_owner();
            if (owner) return wrap(key, field("running") + ",\"pdf_owner\":" + std::to_string(owner) +
                                   ",\"pdf_child\":" + std::to_string(plot_child()));
        }
        return wrap(key,phase == Phase::final ? receipt : field(phase == Phase::queued ? "queued" : "running"));
    }
    for (const auto& item : pastPlots) if (item.first == key) return wrap(key, item.second);
    for (const auto& item : pastCopies) if (item.first == key) return wrap(key, item.second);
    if (op != "query" && !needsPath && !copy) return wrap(key, field("unknown_request"));
    if (pendingCallbacks || phase == Phase::queued || phase == Phase::running) return wrap(key,field("not_started") + ",\"reason\":\"other_operation_busy\"");
    if (phase == Phase::final && activeOp == "plot_pdf_copy") {
        pastPlots.emplace_back(activeId,receipt);
        if (pastPlots.size()>128) pastPlots.pop_front();
    } else if (phase == Phase::final && receipt.size() <= kMaxCopyReceiptBytes) {
        pastCopyBytes += receipt.size();
        pastCopies.emplace_back(activeId, std::move(receipt));
        while (pastCopies.size() > kMaxCopyReceipts || pastCopyBytes > kMaxCopyReceiptBytes) {
            pastCopyBytes -= pastCopies.front().second.size();
            pastCopies.pop_front();
        }
    }
    activeId = key; activeOp = op; activePayload = std::move(path); receipt.clear(); phase = Phase::queued;
    if (!PostMessageW(window,kRun,++generation,0)) {phase = Phase::final; receipt = field("not_started"); return wrap(key,receipt);}
    return wrap(key,field("queued"));
}
void execute_job(void* cookie) {
    const auto stamp = reinterpret_cast<UINT_PTR>(cookie);
    std::wstring path; std::string op, key;
    {Concurrency::critical_section::scoped_lock lock(guard);
        if (stamp != generation || phase != Phase::queued) {--pendingCallbacks; return;}
        phase=Phase::running;
        path = std::move(activePayload); op = activeOp; key = activeId;
    }
    std::string result;
    if (op == "query") result = query_current_circles();
    else if (op == "open") result = open_exb(path);
    else if (op == "sheet") result = read_sheet(path);
    else result = sheet_copy(window, key, path, op);
    if (op == "plot_pdf_copy" && result.empty()) return;
    {Concurrency::critical_section::scoped_lock lock(guard); receipt=std::move(result); phase=Phase::final; --pendingCallbacks;}
}
LRESULT CALLBACK process(HWND hwnd, UINT msg, WPARAM stamp, LPARAM arg) {
    if (msg == WM_TIMER && stamp == 1) {
        auto result = advance_plot();
        if (!result.empty()) {
            KillTimer(hwnd, 1);
            Concurrency::critical_section::scoped_lock lock(guard);
            receipt = std::move(result); phase = Phase::final; --pendingCallbacks;
        }
        return 0;
    }
    if (msg != kRun) return DefWindowProcW(hwnd,msg,stamp,arg);
    {Concurrency::critical_section::scoped_lock lock(guard); if (stamp != generation || phase != Phase::queued || pendingCallbacks) return 0; ++pendingCallbacks;}
    try {
        auto dm=crxDocManager;
        if (!dm) throw 0;
        if (dm->isApplicationContext()) execute_job(reinterpret_cast<void*>(stamp));
        else dm->executeInApplicationContext(execute_job,reinterpret_cast<void*>(stamp));
    } catch (...) {
        Concurrency::critical_section::scoped_lock lock(guard); if (pendingCallbacks) --pendingCallbacks;
        if (stamp == generation && phase == Phase::queued) {receipt=field("not_started"); phase=Phase::final;}
    }
    return 0;
}
HANDLE create_pipe() {
    HANDLE token = nullptr;
    if (!OpenProcessToken(GetCurrentProcess(),TOKEN_QUERY,&token)) return INVALID_HANDLE_VALUE;
    DWORD bytes = 0; GetTokenInformation(token,TokenGroups,nullptr,0,&bytes);
    std::vector<BYTE> data(bytes);
    bool ok = bytes && GetTokenInformation(token,TokenGroups,&data[0],bytes,&bytes);
    CloseHandle(token); if (!ok) return INVALID_HANDLE_VALUE;
    LPWSTR sid = nullptr; auto groups = reinterpret_cast<TOKEN_GROUPS*>(&data[0]);
    for (DWORD i=0;i<groups->GroupCount;i++) if ((groups->Groups[i].Attributes & SE_GROUP_LOGON_ID) == SE_GROUP_LOGON_ID) {
        if (!ConvertSidToStringSidW(groups->Groups[i].Sid,&sid)) return INVALID_HANDLE_VALUE;
        break;
    }
    if (!sid) return INVALID_HANDLE_VALUE;
    std::wstring dacl = std::wstring(L"D:P(A;;0x00100083;;;") + sid + L")"; LocalFree(sid);
    PSECURITY_DESCRIPTOR sd = nullptr;
    if (!ConvertStringSecurityDescriptorToSecurityDescriptorW(dacl.c_str(),SDDL_REVISION_1,&sd,nullptr)) return INVALID_HANDLE_VALUE;
    SECURITY_ATTRIBUTES sa = {sizeof(sa),sd,FALSE};
    wchar_t pid[11]; _ultow_s(GetCurrentProcessId(), pid, _countof(pid), 10);
    auto name = std::wstring(L"\\\\.\\pipe\\caxa-mcp-crx-v2-") + pid;
    HANDLE h = CreateNamedPipeW(name.c_str(),PIPE_ACCESS_DUPLEX|FILE_FLAG_FIRST_PIPE_INSTANCE,
        PIPE_TYPE_MESSAGE|PIPE_READMODE_MESSAGE|PIPE_NOWAIT|PIPE_REJECT_REMOTE_CLIENTS,1,262144,static_cast<DWORD>(kMaxRequest),100,&sa);
    LocalFree(sd); return h;
}
unsigned __stdcall serve(void*) {
    bool connected = false, answered = false; ULONGLONG since = 0;
    while (WaitForSingleObject(stopping,10) == WAIT_TIMEOUT) {
        if (!connected) {
            BOOL got = ConnectNamedPipe(pipe,nullptr); auto e = got ? ERROR_SUCCESS : GetLastError();
            if (!got && e != ERROR_PIPE_CONNECTED) { if (e == ERROR_NO_DATA) DisconnectNamedPipe(pipe); continue; }
            connected = true; answered = false; since = GetTickCount64();
        }
        DWORD available=0;
        if (!PeekNamedPipe(pipe,nullptr,0,nullptr,&available,nullptr) || GetTickCount64()-since > 1800 || available > kMaxRequest) {
            DisconnectNamedPipe(pipe); connected = false; continue;
        }
        if (available && !answered) {
            char buf[kMaxRequest]; DWORD nr=0, nw=0;
            if (ReadFile(pipe,buf,sizeof(buf),&nr,nullptr)) {
                auto reply = dispatch(std::string(buf,nr));
                if (WriteFile(pipe,reply.data(),static_cast<DWORD>(reply.size()),&nw,nullptr) && nw == reply.size()) {answered = true; continue;}
            }
            DisconnectNamedPipe(pipe); connected = false;
        }
    }
    return 0;
}
void trace_init(const char* stage, DWORD code = 0) {
    wchar_t temp[MAX_PATH + 1] = {};
    DWORD n = GetTempPathW(MAX_PATH, temp);
    if (!n || n >= MAX_PATH) return;
    std::wstring logPath = std::wstring(temp) + L"caxa_mcp_crx_trace.log";
    FILE* f = nullptr;
    if (_wfopen_s(&f, logPath.c_str(), L"a") == 0 && f) {
        SYSTEMTIME st = {};
        GetLocalTime(&st);
        fprintf(f, "[%02u:%02u:%02u.%03u] pid=%lu %s (code=%lu)\n",
                st.wHour, st.wMinute, st.wSecond, st.wMilliseconds,
                GetCurrentProcessId(), stage, code);
        fclose(f);
    }
}
void stop() {
    trace_init("stop");
    if (stopping) SetEvent(stopping);
    if (worker) {WaitForSingleObject(worker,INFINITE); CloseHandle(worker); worker=nullptr;} // NOWAIT; worker never waits for the UI
    if (pipe != INVALID_HANDLE_VALUE) {CloseHandle(pipe); pipe=INVALID_HANDLE_VALUE;}
    if (stopping) {CloseHandle(stopping); stopping=nullptr;}
    if (window) {DestroyWindow(window); window=nullptr;}
    UnregisterClassW(kClass,_hdllInstance);
}
bool start() {
    trace_init("start:enter", _hdllInstance ? 1 : 0);
    WNDCLASSW wc = {}; wc.hInstance=_hdllInstance; wc.lpszClassName=kClass; wc.lpfnWndProc=process;
    if (!RegisterClassW(&wc)) {
        DWORD err = GetLastError();
        trace_init("start:RegisterClassW_failed", err);
        if (err != ERROR_CLASS_ALREADY_EXISTS) return false;
    }
    window=CreateWindowExW(0,kClass,L"",0,0,0,0,0,HWND_MESSAGE,nullptr,_hdllInstance,nullptr);
    if (!window) { trace_init("start:CreateWindowExW_failed", GetLastError()); return false; }
    stopping=CreateEventW(nullptr,TRUE,FALSE,nullptr); pipe=create_pipe();
    if (!stopping || pipe==INVALID_HANDLE_VALUE) { trace_init("start:create_pipe_failed", GetLastError()); return false; }
    worker=reinterpret_cast<HANDLE>(_beginthreadex(nullptr,0,serve,nullptr,0,nullptr));
    if (!worker) { trace_init("start:beginthreadex_failed", GetLastError()); return false; }
    trace_init("start:ok");
    return true;
}
}
class ProbeApp : public AcRxArxApp {
public:
    AcRx::AppRetCode On_kInitAppMsg(void* p) override {
        trace_init("On_kInitAppMsg:enter");
        auto rc = AcRxArxApp::On_kInitAppMsg(p);
        if (rc != AcRx::kRetOK) { trace_init("On_kInitAppMsg:base_failed", static_cast<DWORD>(rc)); return rc; }
        try {
            if (start()) {
                crxutPrintf(L"\n[CAXA-MCP] CRX 1.5 ready (PID=%lu)\n", GetCurrentProcessId());
                return rc;
            }
        } catch (...) { trace_init("On_kInitAppMsg:exception"); }
        stop(); AcRxArxApp::On_kUnloadAppMsg(p); return AcRx::kRetError;
    }
    AcRx::AppRetCode On_kUnloadAppMsg(void* p) override {
        trace_init("On_kUnloadAppMsg:enter");
        {Concurrency::critical_section::scoped_lock lock(guard); if (phase == Phase::running || pendingCallbacks) return AcRx::kRetError;}
        stop(); return AcRxArxApp::On_kUnloadAppMsg(p);
    }
    void RegisterServerComponents() override {}
};
IMPLEMENT_ARX_ENTRYPOINT(ProbeApp)
