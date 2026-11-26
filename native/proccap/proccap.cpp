// =============================================================================
// proccap.exe — capture audio « loopback » PAR PROCESSUS (Windows 10 2004+)
// -----------------------------------------------------------------------------
// Capture uniquement le son produit par un processus donné (et ses enfants),
// via ActivateAudioInterfaceAsync + AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK.
// Le son du reste du système (navigateur, musique…) n'est PAS capté.
//
// Utilisation :
//   proccap.exe --pid 1234 [--exclude] [--rate 48000] [--channels 2]
//
// Sortie (stdout, binaire) : une suite de paquets
//   struct En-tête (24 octets, little-endian)
//     char     magic[4]   = "RPMA"
//     uint32   frames     = nombre de trames audio dans le paquet
//     uint64   qpc100ns   = horodatage QPC du 1er échantillon, en unités de 100 ns
//                           (même horloge que time.perf_counter() en Python)
//     uint32   flags      = drapeaux WASAPI (2 = silence, 1 = discontinuité)
//     uint32   reserved   = 0
//   suivi de frames * channels * 2 octets (PCM 16 bits signé, entrelacé).
//
// Messages d'état : une ligne JSON par événement sur stderr.
// Arrêt : fermeture de stdin (le processus Python parent meurt ou ferme le
// tube) ou Ctrl+C.
//
// Compilation :
//   MSVC   : cl /O2 /EHsc proccap.cpp ole32.lib
//   MinGW  : x86_64-w64-mingw32-g++ -O2 -static -municode proccap.cpp -lole32 -o proccap.exe
// =============================================================================

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <initguid.h>
#include <mmdeviceapi.h>
#include <audioclient.h>
#include <fcntl.h>
#include <io.h>
#include <stdio.h>
#include <stdint.h>
#include <wchar.h>
#include <atomic>
#include <vector>

// --- Définitions de audioclientactivationparams.h (absentes de certains SDK/MinGW)
#if defined(__has_include)
#if __has_include(<audioclientactivationparams.h>)
#include <audioclientactivationparams.h>
#define RPMA_HAVE_ACTIVATION_PARAMS 1
#endif
#endif

#ifndef RPMA_HAVE_ACTIVATION_PARAMS
typedef enum AUDIOCLIENT_ACTIVATION_TYPE {
    AUDIOCLIENT_ACTIVATION_TYPE_DEFAULT = 0,
    AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK = 1
} AUDIOCLIENT_ACTIVATION_TYPE;

typedef enum PROCESS_LOOPBACK_MODE {
    PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE = 0,
    PROCESS_LOOPBACK_MODE_EXCLUDE_TARGET_PROCESS_TREE = 1
} PROCESS_LOOPBACK_MODE;

typedef struct AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS {
    DWORD TargetProcessId;
    PROCESS_LOOPBACK_MODE ProcessLoopbackMode;
} AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS;

typedef struct AUDIOCLIENT_ACTIVATION_PARAMS {
    AUDIOCLIENT_ACTIVATION_TYPE ActivationType;
    union {
        AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS ProcessLoopbackParams;
    };
} AUDIOCLIENT_ACTIVATION_PARAMS;

#define VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK L"VAD\\Process_Loopback"
#endif

// IID définis localement pour ne dépendre d'aucune bibliothèque d'import spécifique.
static const IID RPMA_IID_IAudioClient =
    {0x1CB9AD4C, 0xDBFA, 0x4c32, {0xB1, 0x78, 0xC2, 0xF5, 0x68, 0xA7, 0x03, 0xB2}};
static const IID RPMA_IID_IAudioCaptureClient =
    {0xC8ADBD64, 0xE71E, 0x48a0, {0xA4, 0xDE, 0x18, 0x5C, 0x39, 0x5C, 0xD3, 0x17}};
static const IID RPMA_IID_IActivateAudioInterfaceCompletionHandler =
    {0x41D949AB, 0x9862, 0x444A, {0x80, 0xF6, 0xC2, 0x61, 0x33, 0x4D, 0xA5, 0xEB}};
static const IID RPMA_IID_IUnknown =
    {0x00000000, 0x0000, 0x0000, {0xC0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x46}};
static const IID RPMA_IID_IAgileObject =
    {0x94ea2b94, 0xe9cc, 0x49e0, {0xc0, 0xff, 0xee, 0x64, 0xca, 0x8f, 0x5b, 0x90}};

typedef HRESULT(WINAPI* PFN_ActivateAudioInterfaceAsync)(
    LPCWSTR, REFIID, PROPVARIANT*, IActivateAudioInterfaceCompletionHandler*,
    IActivateAudioInterfaceAsyncOperation**);

static std::atomic<bool> g_stop(false);

// Ligne JSON sur stderr (le parent Python la lit pour l'état / les erreurs).
static void log_event(const char* event, const char* extra_json = nullptr) {
    if (extra_json)
        fprintf(stderr, "{\"event\":\"%s\",%s}\n", event, extra_json);
    else
        fprintf(stderr, "{\"event\":\"%s\"}\n", event);
    fflush(stderr);
}

static void log_error(const char* where, HRESULT hr) {
    char buf[256];
    snprintf(buf, sizeof(buf), "\"where\":\"%s\",\"hresult\":\"0x%08lX\"", where,
             (unsigned long)hr);
    log_event("error", buf);
}

// -----------------------------------------------------------------------------
// Gestionnaire de fin d'activation asynchrone (COM, agile = appelable depuis
// n'importe quel thread, exigé par ActivateAudioInterfaceAsync).
// -----------------------------------------------------------------------------
class CompletionHandler : public IActivateAudioInterfaceCompletionHandler, public IAgileObject {
public:
    CompletionHandler() : hr_(E_FAIL), client_(nullptr), ref_(1) {
        done_ = CreateEventW(nullptr, TRUE, FALSE, nullptr);
    }
    virtual ~CompletionHandler() { CloseHandle(done_); }

    // IUnknown
    STDMETHODIMP QueryInterface(REFIID riid, void** ppv) override {
        if (!ppv) return E_POINTER;
        if (IsEqualIID(riid, RPMA_IID_IUnknown) ||
            IsEqualIID(riid, RPMA_IID_IActivateAudioInterfaceCompletionHandler)) {
            *ppv = static_cast<IActivateAudioInterfaceCompletionHandler*>(this);
        } else if (IsEqualIID(riid, RPMA_IID_IAgileObject)) {
            *ppv = static_cast<IAgileObject*>(this);
        } else {
            *ppv = nullptr;
            return E_NOINTERFACE;
        }
        AddRef();
        return S_OK;
    }
    STDMETHODIMP_(ULONG) AddRef() override { return InterlockedIncrement(&ref_); }
    STDMETHODIMP_(ULONG) Release() override {
        ULONG r = InterlockedDecrement(&ref_);
        if (r == 0) delete this;
        return r;
    }

    // IActivateAudioInterfaceCompletionHandler
    STDMETHODIMP ActivateCompleted(IActivateAudioInterfaceAsyncOperation* op) override {
        HRESULT hrActivate = E_FAIL;
        IUnknown* punk = nullptr;
        HRESULT hr = op->GetActivateResult(&hrActivate, &punk);
        if (SUCCEEDED(hr) && SUCCEEDED(hrActivate) && punk) {
            hr_ = punk->QueryInterface(RPMA_IID_IAudioClient, (void**)&client_);
        } else {
            hr_ = FAILED(hr) ? hr : hrActivate;
        }
        if (punk) punk->Release();
        SetEvent(done_);
        return S_OK;
    }

    HANDLE done_;
    HRESULT hr_;
    IAudioClient* client_;

private:
    LONG ref_;
};

// Thread qui surveille stdin : sa fermeture signifie « arrête-toi ».
static DWORD WINAPI stdin_watch(LPVOID) {
    HANDLE h = GetStdHandle(STD_INPUT_HANDLE);
    char buf[64];
    DWORD n = 0;
    while (!g_stop.load()) {
        if (!ReadFile(h, buf, sizeof(buf), &n, nullptr) || n == 0) {
            g_stop.store(true);
            break;
        }
        // Toute ligne contenant 'q' demande l'arrêt.
        for (DWORD i = 0; i < n; ++i)
            if (buf[i] == 'q') g_stop.store(true);
    }
    return 0;
}

static BOOL WINAPI ctrl_handler(DWORD) {
    g_stop.store(true);
    return TRUE;
}

static bool write_all(const void* data, size_t len) {
    const char* p = (const char*)data;
    while (len > 0) {
        size_t w = fwrite(p, 1, len, stdout);
        if (w == 0) return false;
        p += w;
        len -= w;
    }
    return true;
}

#pragma pack(push, 1)
struct PacketHeader {
    char magic[4];
    uint32_t frames;
    uint64_t qpc100ns;
    uint32_t flags;
    uint32_t reserved;
};
#pragma pack(pop)

static void usage() {
    fwprintf(stderr,
             L"proccap --pid <PID> [--exclude] [--rate 48000] [--channels 2]\n"
             L"  --pid       PID racine du processus à capturer (ses enfants sont inclus)\n"
             L"  --exclude   capture tout SAUF ce processus (mode inverse)\n"
             L"  --rate      fréquence d'échantillonnage demandée (défaut 48000)\n"
             L"  --channels  1 ou 2 (défaut 2)\n");
}

int wmain(int argc, wchar_t** argv) {
    DWORD pid = 0;
    bool exclude = false;
    DWORD rate = 48000;
    WORD channels = 2;

    for (int i = 1; i < argc; ++i) {
        if (!wcscmp(argv[i], L"--pid") && i + 1 < argc) pid = (DWORD)_wtoi(argv[++i]);
        else if (!wcscmp(argv[i], L"--exclude")) exclude = true;
        else if (!wcscmp(argv[i], L"--rate") && i + 1 < argc) rate = (DWORD)_wtoi(argv[++i]);
        else if (!wcscmp(argv[i], L"--channels") && i + 1 < argc) channels = (WORD)_wtoi(argv[++i]);
        else if (!wcscmp(argv[i], L"--version")) { printf("proccap 1.0\n"); return 0; }
        else { usage(); return 2; }
    }
    if (pid == 0 || (channels != 1 && channels != 2) || rate < 8000 || rate > 192000) {
        usage();
        return 2;
    }

    _setmode(_fileno(stdout), _O_BINARY);
    setvbuf(stdout, nullptr, _IOFBF, 1 << 16);
    SetConsoleCtrlHandler(ctrl_handler, TRUE);
    // Priorité « audio » raisonnable sans gêner le jeu.
    SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_ABOVE_NORMAL);

    HRESULT hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    if (FAILED(hr)) { log_error("CoInitializeEx", hr); return 1; }

    HMODULE mmdev = LoadLibraryW(L"Mmdevapi.dll");
    PFN_ActivateAudioInterfaceAsync activate =
        mmdev ? (PFN_ActivateAudioInterfaceAsync)GetProcAddress(mmdev, "ActivateAudioInterfaceAsync")
              : nullptr;
    if (!activate) {
        log_event("error", "\"where\":\"ActivateAudioInterfaceAsync introuvable (Windows 10 2004+ requis)\"");
        return 1;
    }

    AUDIOCLIENT_ACTIVATION_PARAMS params = {};
    params.ActivationType = AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK;
    params.ProcessLoopbackParams.TargetProcessId = pid;
    params.ProcessLoopbackParams.ProcessLoopbackMode =
        exclude ? PROCESS_LOOPBACK_MODE_EXCLUDE_TARGET_PROCESS_TREE
                : PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE;

    PROPVARIANT pv;
    PropVariantInit(&pv);
    pv.vt = VT_BLOB;
    pv.blob.cbSize = sizeof(params);
    pv.blob.pBlobData = (BYTE*)&params;

    CompletionHandler* handler = new CompletionHandler();
    IActivateAudioInterfaceAsyncOperation* op = nullptr;
    hr = activate(VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK, RPMA_IID_IAudioClient, &pv, handler, &op);
    if (FAILED(hr)) { log_error("ActivateAudioInterfaceAsync", hr); return 1; }
    if (WaitForSingleObject(handler->done_, 10000) != WAIT_OBJECT_0) {
        log_event("error", "\"where\":\"activation timeout\"");
        return 1;
    }
    if (op) op->Release();
    if (FAILED(handler->hr_) || !handler->client_) {
        log_error("ActivateCompleted", handler->hr_);
        return 1;
    }
    IAudioClient* client = handler->client_;

    // Le mode process-loopback n'accepte pas GetMixFormat : on impose le format,
    // et AUTOCONVERTPCM laisse Windows convertir/rééchantillonner pour nous.
    WAVEFORMATEX fmt = {};
    fmt.wFormatTag = WAVE_FORMAT_PCM;
    fmt.nChannels = channels;
    fmt.nSamplesPerSec = rate;
    fmt.wBitsPerSample = 16;
    fmt.nBlockAlign = (WORD)(fmt.nChannels * fmt.wBitsPerSample / 8);
    fmt.nAvgBytesPerSec = fmt.nSamplesPerSec * fmt.nBlockAlign;

    const REFERENCE_TIME bufferDuration = 200000;  // 20 ms (unités de 100 ns)
    hr = client->Initialize(AUDCLNT_SHAREMODE_SHARED,
                            AUDCLNT_STREAMFLAGS_LOOPBACK | AUDCLNT_STREAMFLAGS_EVENTCALLBACK |
                                AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM |
                                AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY,
                            bufferDuration, 0, &fmt, nullptr);
    if (FAILED(hr)) { log_error("IAudioClient::Initialize", hr); return 1; }

    HANDLE evt = CreateEventW(nullptr, FALSE, FALSE, nullptr);
    hr = client->SetEventHandle(evt);
    if (FAILED(hr)) { log_error("SetEventHandle", hr); return 1; }

    IAudioCaptureClient* capture = nullptr;
    hr = client->GetService(RPMA_IID_IAudioCaptureClient, (void**)&capture);
    if (FAILED(hr)) { log_error("GetService(IAudioCaptureClient)", hr); return 1; }

    hr = client->Start();
    if (FAILED(hr)) { log_error("IAudioClient::Start", hr); return 1; }

    LARGE_INTEGER qpf;
    QueryPerformanceFrequency(&qpf);
    {
        char buf[256];
        LARGE_INTEGER now;
        QueryPerformanceCounter(&now);
        snprintf(buf, sizeof(buf),
                 "\"pid\":%lu,\"mode\":\"%s\",\"rate\":%lu,\"channels\":%u,\"bits\":16,"
                 "\"qpc100ns\":%llu",
                 (unsigned long)pid, exclude ? "exclude" : "include", (unsigned long)rate,
                 (unsigned)channels,
                 (unsigned long long)((now.QuadPart * 10000000ULL) / (uint64_t)qpf.QuadPart));
        log_event("started", buf);
    }

    CreateThread(nullptr, 0, stdin_watch, nullptr, 0, nullptr);

    std::vector<char> zeros;
    while (!g_stop.load()) {
        DWORD w = WaitForSingleObject(evt, 200);
        if (w != WAIT_OBJECT_0 && w != WAIT_TIMEOUT) break;

        UINT32 packet = 0;
        hr = capture->GetNextPacketSize(&packet);
        if (FAILED(hr)) { log_error("GetNextPacketSize", hr); break; }

        while (packet > 0 && !g_stop.load()) {
            BYTE* data = nullptr;
            UINT32 frames = 0;
            DWORD flags = 0;
            UINT64 devpos = 0, qpcpos = 0;
            hr = capture->GetBuffer(&data, &frames, &flags, &devpos, &qpcpos);
            if (FAILED(hr)) { log_error("GetBuffer", hr); g_stop.store(true); break; }

            if (qpcpos == 0) {
                // Certains pilotes ne fournissent pas l'horodatage : on prend « maintenant ».
                LARGE_INTEGER now;
                QueryPerformanceCounter(&now);
                qpcpos = (now.QuadPart * 10000000ULL) / (uint64_t)qpf.QuadPart;
            }

            PacketHeader h;
            memcpy(h.magic, "RPMA", 4);
            h.frames = frames;
            h.qpc100ns = qpcpos;
            h.flags = flags;
            h.reserved = 0;
            size_t bytes = (size_t)frames * fmt.nBlockAlign;
            bool ok = write_all(&h, sizeof(h));
            if (ok) {
                if ((flags & AUDCLNT_BUFFERFLAGS_SILENT) || data == nullptr) {
                    if (zeros.size() < bytes) zeros.assign(bytes, 0);
                    ok = write_all(zeros.data(), bytes);
                } else {
                    ok = write_all(data, bytes);
                }
            }
            capture->ReleaseBuffer(frames);
            if (!ok) { g_stop.store(true); break; }  // tube fermé côté Python

            hr = capture->GetNextPacketSize(&packet);
            if (FAILED(hr)) { log_error("GetNextPacketSize", hr); g_stop.store(true); break; }
        }
        fflush(stdout);
    }

    client->Stop();
    capture->Release();
    client->Release();
    CloseHandle(evt);
    log_event("stopped");
    CoUninitialize();
    return 0;
}
