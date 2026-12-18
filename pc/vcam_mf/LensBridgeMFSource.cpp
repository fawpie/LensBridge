// LensBridgeMFSource.cpp — Native Windows 11 Media Foundation Virtual Camera COM Source
// Exposes "LensBridge Virtual Camera" across Media Foundation (UWP/Modern) and DirectShow apps.
// Reads NV12 frames from C:\ProgramData\LensBridge\frame.shm (file-backed shared memory).

#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#define INITGUID

#include <windows.h>
#include <objbase.h>
#include <initguid.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mfobjects.h>
#include <mferror.h>
#include <ks.h>
#include <ksmedia.h>
#include <ksproxy.h>

#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

static inline double lb_min_d(double a, double b) { return a < b ? a : b; }
static inline uint32_t lb_min_u32(uint32_t a, uint32_t b) { return a < b ? a : b; }
static inline uint32_t lb_max_u32(uint32_t a, uint32_t b) { return a > b ? a : b; }
static inline size_t lb_min_sz(size_t a, size_t b) { return a < b ? a : b; }

void* operator new(size_t sz) noexcept { return malloc(sz ? sz : 1); }
void operator delete(void* p) noexcept { free(p); }
void operator delete(void* p, size_t) noexcept { free(p); }
extern "C" void __cxa_pure_virtual() { TerminateProcess(GetCurrentProcess(), 1); }

// -----------------------------------------------------------------------------
// LensBridge Unique Virtual Camera Source CLSID:
// {8F4B91C2-5E1A-4D73-B906-2C8E4F1A37D5}
// -----------------------------------------------------------------------------
static const GUID CLSID_LensBridgeVCam = {
    0x8f4b91c2, 0x5e1a, 0x4d73, {0xb9, 0x06, 0x2c, 0x8e, 0x4f, 0x1a, 0x37, 0xd5}
};
static const wchar_t* kClsidString = L"{8F4B91C2-5E1A-4D73-B906-2C8E4F1A37D5}";
static const wchar_t* kShmFilePath = L"C:\\ProgramData\\LensBridge\\frame.shm";

// -----------------------------------------------------------------------------
// Windows 10/11 Media Foundation GUIDs & Interfaces
// -----------------------------------------------------------------------------
static const GUID kMF_VIRTUALCAMERA_PROVIDE_ASSOCIATED_CAMERA_SOURCES = {
    0xf0273718, 0x4a4d, 0x4ac5, {0xa1, 0x5d, 0x30, 0x5e, 0xb5, 0xe9, 0x06, 0x67}
};
static const GUID kMF_DEVICESTREAM_STREAM_CATEGORY = {
    0x2939e7b8, 0xa62e, 0x4579, {0xb6, 0x74, 0xd4, 0x07, 0x3d, 0xfa, 0xbb, 0xba}
};
static const GUID kMF_DEVICESTREAM_STREAM_ID = {
    0x11bd5120, 0xd124, 0x446b, {0x88, 0xe6, 0x17, 0x06, 0x02, 0x57, 0xff, 0xf9}
};
static const GUID kMF_DEVICESTREAM_FRAMESERVER_SHARED = {
    0x1cb378e9, 0xb279, 0x41d4, {0xaf, 0x97, 0x34, 0xa2, 0x43, 0xe6, 0x83, 0x20}
};
static const GUID kMF_DEVICESTREAM_ATTRIBUTE_FRAMESOURCE_TYPES = {
    0x17145fd1, 0x1b2b, 0x423c, {0x80, 0x01, 0x2b, 0x68, 0x33, 0xed, 0x35, 0x88}
};
static const GUID kMF_DEVICEMFT_SENSORPROFILE_COLLECTION = {
    0x36ebdc44, 0xb12c, 0x441b, {0x89, 0xf4, 0x08, 0xb2, 0xf4, 0x1a, 0x9c, 0xfc}
};
static const GUID kPINNAME_VIDEO_CAPTURE = {
    0xfb6c4281, 0x0353, 0x11d1, {0x90, 0x5f, 0x00, 0x00, 0xc0, 0xcc, 0x16, 0xba}
};
static const GUID kKSCAMERAPROFILE_Legacy = {
    0xb4894d81, 0x62b7, 0x4eec, {0x87, 0x40, 0x80, 0x65, 0x8c, 0x4a, 0x9d, 0x3e}
};
static const GUID kKSCAMERAPROFILE_HighFrameRate = {
    0x566e6113, 0x8c35, 0x48e7, {0xb8, 0x9f, 0xd2, 0x3f, 0xdc, 0x12, 0x19, 0xdc}
};
static const GUID kMFT_TRANSFORM_CLSID_Attribute = {
    0x6821c42b, 0x65a4, 0x4e82, {0x99, 0xbc, 0x9a, 0x88, 0x20, 0x5e, 0xcd, 0x0c}
};

static const IID kIID_IMFMediaStream2 = {
    0xc5bc37d6, 0x75c7, 0x46a1, {0xa1, 0x32, 0x81, 0xb5, 0xf7, 0x23, 0xc2, 0x0f}
};
static const IID kIID_IMFSampleAllocatorControl = {
    0xda62b958, 0x3a38, 0x4a97, {0xbd, 0x27, 0x14, 0x9c, 0x64, 0x0c, 0x07, 0x71}
};
static const IID kIID_IKsControl = {
    0x28f54685, 0x06fd, 0x11d2, {0xb2, 0x7a, 0x00, 0xa0, 0xc9, 0x22, 0x31, 0x96}
};

enum LBAllocatorUsage {
    kMFSampleAllocatorUsage_UsesProvidedAllocator = 0,
    kMFSampleAllocatorUsage_UsesCustomAllocator = 1,
    kMFSampleAllocatorUsage_DoesNotAllocate = 2
};

enum LBVirtualCameraType { kMFVirtualCameraType_SoftwareCameraSource = 0 };
enum LBVirtualCameraLifetime { kMFVirtualCameraLifetime_Session = 0, kMFVirtualCameraLifetime_System = 1 };
enum LBVirtualCameraAccess { kMFVirtualCameraAccess_CurrentUser = 0 };

struct LBSensorProfileId { GUID Type; UINT32 Index; UINT32 Unused; };

struct ILBMediaStream2 : public IMFMediaStream {
    virtual HRESULT STDMETHODCALLTYPE SetStreamState(MF_STREAM_STATE value) = 0;
    virtual HRESULT STDMETHODCALLTYPE GetStreamState(MF_STREAM_STATE* value) = 0;
};

struct ILBSampleAllocatorControl : public IUnknown {
    virtual HRESULT STDMETHODCALLTYPE SetDefaultAllocator(DWORD dwOutputStreamID, IUnknown* pAllocator) = 0;
    virtual HRESULT STDMETHODCALLTYPE GetAllocatorUsage(DWORD dwOutputStreamID, DWORD* pdwInputStreamID, LBAllocatorUsage* peUsage) = 0;
};

struct ILBSensorProfile : public IUnknown {
    virtual HRESULT STDMETHODCALLTYPE GetProfileId(LBSensorProfileId* pId) = 0;
    virtual HRESULT STDMETHODCALLTYPE AddProfileFilter(UINT32 StreamId, LPCWSTR wzFilterSetString) = 0;
    virtual HRESULT STDMETHODCALLTYPE IsMediaTypeSupported(UINT32 StreamId, IMFMediaType* pMediaType, BOOL* pfSupported) = 0;
    virtual HRESULT STDMETHODCALLTYPE AddBlockedControl(LPCWSTR wzBlockedControl) = 0;
};

struct ILBSensorProfileCollection : public IUnknown {
    virtual DWORD STDMETHODCALLTYPE GetProfileCount() = 0;
    virtual HRESULT STDMETHODCALLTYPE GetProfile(DWORD Index, ILBSensorProfile** ppProfile) = 0;
    virtual HRESULT STDMETHODCALLTYPE AddProfile(ILBSensorProfile* pProfile) = 0;
    virtual HRESULT STDMETHODCALLTYPE FindProfile(LBSensorProfileId* ProfileId, ILBSensorProfile** ppProfile) = 0;
    virtual void STDMETHODCALLTYPE RemoveProfileByIndex(DWORD Index) = 0;
    virtual void STDMETHODCALLTYPE RemoveProfile(LBSensorProfileId* ProfileId) = 0;
};

struct ILBVirtualCamera : public IMFAttributes {
    virtual HRESULT STDMETHODCALLTYPE AddDeviceSourceInfo(LPCWSTR DeviceSourceInfo) = 0;
    virtual HRESULT STDMETHODCALLTYPE AddProperty(const void* pKey, ULONG Type, const BYTE* pbData, ULONG cbData) = 0;
    virtual HRESULT STDMETHODCALLTYPE AddRegistryEntry(LPCWSTR EntryName, LPCWSTR SubkeyPath, DWORD dwRegType, const BYTE* pbData, ULONG cbData) = 0;
    virtual HRESULT STDMETHODCALLTYPE Start(IMFAsyncCallback* pCallback) = 0;
    virtual HRESULT STDMETHODCALLTYPE Stop() = 0;
    virtual HRESULT STDMETHODCALLTYPE Remove() = 0;
    virtual HRESULT STDMETHODCALLTYPE GetMediaSource(IMFMediaSource** ppMediaSource) = 0;
    virtual HRESULT STDMETHODCALLTYPE SendCameraProperty(REFGUID propertySet, ULONG propertyId, ULONG propertyFlags, void* propertyPayload, ULONG propertyPayloadLength, void* data, ULONG dataLength, ULONG* dataWritten) = 0;
    virtual HRESULT STDMETHODCALLTYPE CreateSyncEvent(REFGUID kseventSet, ULONG kseventId, ULONG kseventFlags, HANDLE eventHandle, void** cameraSyncObject) = 0;
    virtual HRESULT STDMETHODCALLTYPE CreateSyncSemaphore(REFGUID kseventSet, ULONG kseventId, ULONG kseventFlags, HANDLE semaphoreHandle, LONG semaphoreAdjustment, void** cameraSyncObject) = 0;
    virtual HRESULT STDMETHODCALLTYPE Shutdown() = 0;
};

typedef HRESULT(WINAPI* PFN_MFCreateSensorProfileCollection)(ILBSensorProfileCollection**);
typedef HRESULT(WINAPI* PFN_MFCreateSensorProfile)(REFGUID, UINT32, LPCWSTR, ILBSensorProfile**);
typedef HRESULT(WINAPI* PFN_MFCreateVirtualCamera)(
    LBVirtualCameraType,
    LBVirtualCameraLifetime,
    LBVirtualCameraAccess,
    LPCWSTR,
    LPCWSTR,
    const GUID*,
    ULONG,
    ILBVirtualCamera**);

// -----------------------------------------------------------------------------
// Shared Memory Frame Queue Layout
// -----------------------------------------------------------------------------
static const uint32_t kShmMagic = 0x4C42434D; // "LBCM"
static const uint32_t kShmHeaderBytes = 4096;
static const uint32_t kShmSlotHeaderBytes = 32;
static const uint32_t kShmSlotStride = 12600000;
static const uint32_t kShmNumSlots = 3;
static const uint32_t kShmTotalBytes = kShmHeaderBytes + kShmSlotStride * kShmNumSlots;

#pragma pack(push, 1)
struct LBShmHeader {
    uint32_t magic;
    uint32_t version;
    volatile uint32_t write_seq;
    volatile uint32_t state;
    uint32_t width;
    uint32_t height;
    uint32_t fps;
    uint32_t reserved;
    uint64_t timestamp_ns;
    uint32_t slot_stride;
    uint32_t num_slots;
    uint32_t reserved2[6];
};

struct LBSlotHeader {
    uint32_t width;
    uint32_t height;
    uint32_t seq;
    uint32_t reserved;
    uint64_t timestamp_ns;
    uint64_t reserved2;
};
#pragma pack(pop)

static HMODULE g_hModule = nullptr;
static volatile LONG g_moduleRefs = 0;

struct CritLock {
    CRITICAL_SECTION cs;
    CritLock() { InitializeCriticalSection(&cs); }
    ~CritLock() { DeleteCriticalSection(&cs); }
};

struct ScopedLock {
    CRITICAL_SECTION* cs;
    explicit ScopedLock(CritLock& l) : cs(&l.cs) { EnterCriticalSection(cs); }
    ~ScopedLock() { LeaveCriticalSection(cs); }
};

template <typename T>
static void SafeRelease(T*& p) {
    if (p) {
        p->Release();
        p = nullptr;
    }
}

class ShmFrameReader {
public:
    ShmFrameReader() = default;
    ~ShmFrameReader() { Close(); }

    bool EnsureOpen() {
        if (m_base) return true;
        HANDLE hFile = CreateFileW(
            kShmFilePath,
            GENERIC_READ,
            FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
            nullptr,
            OPEN_EXISTING,
            FILE_ATTRIBUTE_NORMAL,
            nullptr);
        if (hFile == INVALID_HANDLE_VALUE) return false;

        LARGE_INTEGER fileSize{};
        if (!GetFileSizeEx(hFile, &fileSize) || fileSize.QuadPart < (LONGLONG)kShmTotalBytes) {
            CloseHandle(hFile);
            return false;
        }

        HANDLE hMap = CreateFileMappingW(hFile, nullptr, PAGE_READONLY, 0, kShmTotalBytes, nullptr);
        if (!hMap) {
            CloseHandle(hFile);
            return false;
        }

        void* base = MapViewOfFile(hMap, FILE_MAP_READ, 0, 0, kShmTotalBytes);
        if (!base) {
            CloseHandle(hMap);
            CloseHandle(hFile);
            return false;
        }

        m_file = hFile;
        m_map = hMap;
        m_base = static_cast<const uint8_t*>(base);
        return true;
    }

    void Close() {
        if (m_base) { UnmapViewOfFile(m_base); m_base = nullptr; }
        if (m_map) { CloseHandle(m_map); m_map = nullptr; }
        if (m_file != INVALID_HANDLE_VALUE) { CloseHandle(m_file); m_file = INVALID_HANDLE_VALUE; }
    }

    bool GetCurrentFormat(uint32_t& outW, uint32_t& outH, uint32_t& outFps) {
        if (!EnsureOpen()) return false;
        const auto* hdr = reinterpret_cast<const LBShmHeader*>(m_base);
        if (hdr->magic != kShmMagic) return false;
        if (hdr->width >= 320 && hdr->width <= 3840 && hdr->height >= 240 && hdr->height <= 2160) {
            outW = hdr->width & ~1u;
            outH = hdr->height & ~1u;
            outFps = (hdr->fps >= 5 && hdr->fps <= 120) ? hdr->fps : 30;
            return true;
        }
        return false;
    }

    bool ReadFrameNV12(uint8_t* dstBase, LONG dstPitch, uint32_t dstW, uint32_t dstH, uint32_t& lastSeq) {
        if (!EnsureOpen()) {
            FillPlaceholderNV12(dstBase, dstPitch, dstW, dstH);
            return false;
        }

        const auto* hdr = reinterpret_cast<const LBShmHeader*>(m_base);
        if (hdr->magic != kShmMagic || hdr->state != 1) {
            FillPlaceholderNV12(dstBase, dstPitch, dstW, dstH);
            return false;
        }

        uint32_t seq = hdr->write_seq;
        MemoryBarrier();
        if (seq == 0) {
            FillPlaceholderNV12(dstBase, dstPitch, dstW, dstH);
            return false;
        }

        uint32_t slot = seq % kShmNumSlots;
        uint32_t stride = hdr->slot_stride ? hdr->slot_stride : kShmSlotStride;
        if (kShmHeaderBytes + (uint64_t)(slot + 1) * stride > kShmTotalBytes) {
            FillPlaceholderNV12(dstBase, dstPitch, dstW, dstH);
            return false;
        }

        const uint8_t* slotPtr = m_base + kShmHeaderBytes + (size_t)slot * stride;
        const auto* sh = reinterpret_cast<const LBSlotHeader*>(slotPtr);
        uint32_t srcW = sh->width & ~1u;
        uint32_t srcH = sh->height & ~1u;
        if (srcW < 2 || srcH < 2 || srcW > 3840 || srcH > 2160) {
            FillPlaceholderNV12(dstBase, dstPitch, dstW, dstH);
            return false;
        }

        size_t needBytes = (size_t)srcW * srcH * 3 / 2;
        if (kShmSlotHeaderBytes + needBytes > stride) {
            FillPlaceholderNV12(dstBase, dstPitch, dstW, dstH);
            return false;
        }

        const uint8_t* srcY = slotPtr + kShmSlotHeaderBytes;
        const uint8_t* srcUV = srcY + (size_t)srcW * srcH;
        uint8_t* dstY = dstBase;
        uint8_t* dstUV = dstBase + (size_t)dstPitch * dstH;

        if (srcW == dstW && srcH == dstH) {
            for (uint32_t y = 0; y < dstH; ++y) {
                memcpy(dstY + (size_t)y * dstPitch, srcY + (size_t)y * srcW, dstW);
            }
            for (uint32_t y = 0; y < dstH / 2; ++y) {
                memcpy(dstUV + (size_t)y * dstPitch, srcUV + (size_t)y * srcW, dstW);
            }
        } else {
            FillBlackNV12(dstY, dstUV, dstPitch, dstW, dstH);

            double scale = lb_min_d((double)dstW / (double)srcW, (double)dstH / (double)srcH);
            uint32_t fitW = lb_min_u32(dstW, lb_max_u32(2, ((uint32_t)(srcW * scale)) & ~1u));
            uint32_t fitH = lb_min_u32(dstH, lb_max_u32(2, ((uint32_t)(srcH * scale)) & ~1u));
            uint32_t offX = ((dstW - fitW) / 2) & ~1u;
            uint32_t offY = ((dstH - fitH) / 2) & ~1u;

            uint32_t stepX = (srcW << 16) / fitW;
            uint32_t stepY = (srcH << 16) / fitH;
            for (uint32_t y = 0; y < fitH; ++y) {
                uint32_t sy = (y * stepY) >> 16;
                if (sy >= srcH) sy = srcH - 1;
                const uint8_t* sRow = srcY + (size_t)sy * srcW;
                uint8_t* dRow = dstY + (size_t)(offY + y) * dstPitch + offX;
                uint32_t sxFixed = 0;
                for (uint32_t x = 0; x < fitW; ++x) {
                    dRow[x] = sRow[sxFixed >> 16];
                    sxFixed += stepX;
                }
            }

            uint32_t fitW2 = fitW / 2, fitH2 = fitH / 2;
            uint32_t srcW2 = srcW / 2, srcH2 = srcH / 2;
            uint32_t stepX2 = (srcW2 << 16) / fitW2;
            uint32_t stepY2 = (srcH2 << 16) / fitH2;
            for (uint32_t y = 0; y < fitH2; ++y) {
                uint32_t sy = (y * stepY2) >> 16;
                if (sy >= srcH2) sy = srcH2 - 1;
                const uint16_t* sRow = reinterpret_cast<const uint16_t*>(srcUV + (size_t)sy * srcW);
                uint16_t* dRow = reinterpret_cast<uint16_t*>(dstUV + (size_t)(offY / 2 + y) * dstPitch + offX);
                uint32_t sxFixed = 0;
                for (uint32_t x = 0; x < fitW2; ++x) {
                    dRow[x] = sRow[sxFixed >> 16];
                    sxFixed += stepX2;
                }
            }
        }

        lastSeq = seq;
        return true;
    }

    uint32_t PeekWriteSeq() {
        if (!EnsureOpen()) return 0;
        const auto* hdr = reinterpret_cast<const LBShmHeader*>(m_base);
        return (hdr->magic == kShmMagic && hdr->state == 1) ? hdr->write_seq : 0;
    }

private:
    static void FillBlackNV12(uint8_t* dstY, uint8_t* dstUV, LONG pitch, uint32_t w, uint32_t h) {
        for (uint32_t y = 0; y < h; ++y) memset(dstY + (size_t)y * pitch, 16, w);
        for (uint32_t y = 0; y < h / 2; ++y) memset(dstUV + (size_t)y * pitch, 128, w);
    }

    static void FillPlaceholderNV12(uint8_t* dstBase, LONG pitch, uint32_t w, uint32_t h) {
        uint8_t* dstY = dstBase;
        uint8_t* dstUV = dstBase + (size_t)pitch * h;
        for (uint32_t y = 0; y < h; ++y) memset(dstY + (size_t)y * pitch, 20, w);
        for (uint32_t y = 0; y < h / 2; ++y) memset(dstUV + (size_t)y * pitch, 128, w);
    }

    HANDLE m_file = INVALID_HANDLE_VALUE;
    HANDLE m_map = nullptr;
    const uint8_t* m_base = nullptr;
};

template <typename BaseInterface>
class AttributesImpl : public BaseInterface {
public:
    AttributesImpl() { MFCreateAttributes(&m_attrs, 8); }
    virtual ~AttributesImpl() { SafeRelease(m_attrs); }

    STDMETHODIMP GetItem(REFGUID k, PROPVARIANT* v) override { return m_attrs ? m_attrs->GetItem(k, v) : E_FAIL; }
    STDMETHODIMP GetItemType(REFGUID k, MF_ATTRIBUTE_TYPE* t) override { return m_attrs ? m_attrs->GetItemType(k, t) : E_FAIL; }
    STDMETHODIMP CompareItem(REFGUID k, REFPROPVARIANT v, BOOL* r) override { return m_attrs ? m_attrs->CompareItem(k, v, r) : E_FAIL; }
    STDMETHODIMP Compare(IMFAttributes* t, MF_ATTRIBUTES_MATCH_TYPE m, BOOL* r) override { return m_attrs ? m_attrs->Compare(t, m, r) : E_FAIL; }
    STDMETHODIMP GetUINT32(REFGUID k, UINT32* v) override { return m_attrs ? m_attrs->GetUINT32(k, v) : E_FAIL; }
    STDMETHODIMP GetUINT64(REFGUID k, UINT64* v) override { return m_attrs ? m_attrs->GetUINT64(k, v) : E_FAIL; }
    STDMETHODIMP GetDouble(REFGUID k, double* v) override { return m_attrs ? m_attrs->GetDouble(k, v) : E_FAIL; }
    STDMETHODIMP GetGUID(REFGUID k, GUID* v) override { return m_attrs ? m_attrs->GetGUID(k, v) : E_FAIL; }
    STDMETHODIMP GetStringLength(REFGUID k, UINT32* l) override { return m_attrs ? m_attrs->GetStringLength(k, l) : E_FAIL; }
    STDMETHODIMP GetString(REFGUID k, LPWSTR v, UINT32 c, UINT32* l) override { return m_attrs ? m_attrs->GetString(k, v, c, l) : E_FAIL; }
    STDMETHODIMP GetAllocatedString(REFGUID k, LPWSTR* v, UINT32* l) override { return m_attrs ? m_attrs->GetAllocatedString(k, v, l) : E_FAIL; }
    STDMETHODIMP GetBlobSize(REFGUID k, UINT32* s) override { return m_attrs ? m_attrs->GetBlobSize(k, s) : E_FAIL; }
    STDMETHODIMP GetBlob(REFGUID k, UINT8* b, UINT32 c, UINT32* s) override { return m_attrs ? m_attrs->GetBlob(k, b, c, s) : E_FAIL; }
    STDMETHODIMP GetAllocatedBlob(REFGUID k, UINT8** b, UINT32* s) override { return m_attrs ? m_attrs->GetAllocatedBlob(k, b, s) : E_FAIL; }
    STDMETHODIMP GetUnknown(REFGUID k, REFIID r, LPVOID* p) override { return m_attrs ? m_attrs->GetUnknown(k, r, p) : E_FAIL; }
    STDMETHODIMP SetItem(REFGUID k, REFPROPVARIANT v) override { return m_attrs ? m_attrs->SetItem(k, v) : E_FAIL; }
    STDMETHODIMP DeleteItem(REFGUID k) override { return m_attrs ? m_attrs->DeleteItem(k) : E_FAIL; }
    STDMETHODIMP DeleteAllItems() override { return m_attrs ? m_attrs->DeleteAllItems() : E_FAIL; }
    STDMETHODIMP SetUINT32(REFGUID k, UINT32 v) override { return m_attrs ? m_attrs->SetUINT32(k, v) : E_FAIL; }
    STDMETHODIMP SetUINT64(REFGUID k, UINT64 v) override { return m_attrs ? m_attrs->SetUINT64(k, v) : E_FAIL; }
    STDMETHODIMP SetDouble(REFGUID k, double v) override { return m_attrs ? m_attrs->SetDouble(k, v) : E_FAIL; }
    STDMETHODIMP SetGUID(REFGUID k, REFGUID v) override { return m_attrs ? m_attrs->SetGUID(k, v) : E_FAIL; }
    STDMETHODIMP SetString(REFGUID k, LPCWSTR v) override { return m_attrs ? m_attrs->SetString(k, v) : E_FAIL; }
    STDMETHODIMP SetBlob(REFGUID k, const UINT8* b, UINT32 c) override { return m_attrs ? m_attrs->SetBlob(k, b, c) : E_FAIL; }
    STDMETHODIMP SetUnknown(REFGUID k, IUnknown* u) override { return m_attrs ? m_attrs->SetUnknown(k, u) : E_FAIL; }
    STDMETHODIMP LockStore() override { return m_attrs ? m_attrs->LockStore() : E_FAIL; }
    STDMETHODIMP UnlockStore() override { return m_attrs ? m_attrs->UnlockStore() : E_FAIL; }
    STDMETHODIMP GetCount(UINT32* c) override { return m_attrs ? m_attrs->GetCount(c) : E_FAIL; }
    STDMETHODIMP GetItemByIndex(UINT32 i, GUID* k, PROPVARIANT* v) override { return m_attrs ? m_attrs->GetItemByIndex(i, k, v) : E_FAIL; }
    STDMETHODIMP CopyAllItems(IMFAttributes* d) override { return m_attrs ? m_attrs->CopyAllItems(d) : E_FAIL; }

protected:
    IMFAttributes* m_attrs = nullptr;
};

static HRESULT CreateNV12MediaType(uint32_t w, uint32_t h, uint32_t fps, IMFMediaType** ppType) {
    IMFMediaType* mt = nullptr;
    HRESULT hr = MFCreateMediaType(&mt);
    if (FAILED(hr)) return hr;

    mt->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video);
    mt->SetGUID(MF_MT_SUBTYPE, MFVideoFormat_NV12);
    mt->SetUINT32(MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive);
    mt->SetUINT32(MF_MT_ALL_SAMPLES_INDEPENDENT, TRUE);
    mt->SetUINT32(MF_MT_FIXED_SIZE_SAMPLES, TRUE);
    MFSetAttributeSize(mt, MF_MT_FRAME_SIZE, w, h);
    mt->SetUINT32(MF_MT_DEFAULT_STRIDE, w);
    mt->SetUINT32(MF_MT_SAMPLE_SIZE, (UINT32)((uint64_t)w * h * 3 / 2));
    MFSetAttributeRatio(mt, MF_MT_FRAME_RATE, fps, 1);
    MFSetAttributeRatio(mt, MF_MT_FRAME_RATE_RANGE_MIN, 15, 1);
    MFSetAttributeRatio(mt, MF_MT_FRAME_RATE_RANGE_MAX, fps >= 60 ? 60 : 30, 1);
    MFSetAttributeRatio(mt, MF_MT_PIXEL_ASPECT_RATIO, 1, 1);
    uint64_t bitrate = (uint64_t)w * h * 12ULL * fps;
    if (bitrate > 0xFFFFFFFFULL) bitrate = 0xFFFFFFFFULL;
    mt->SetUINT32(MF_MT_AVG_BITRATE, (UINT32)bitrate);

    *ppType = mt;
    return S_OK;
}

class LBMediaStream
    : public AttributesImpl<IMFAttributes>
    , public ILBMediaStream2
    , public IKsControl {
public:
    LBMediaStream() {
        InterlockedIncrement(&g_moduleRefs);
        QueryPerformanceFrequency(&m_qpcFreq);
    }

    ~LBMediaStream() override {
        Shutdown();
        InterlockedDecrement(&g_moduleRefs);
    }

    STDMETHODIMP QueryInterface(REFIID riid, void** ppv) override {
        if (!ppv) return E_POINTER;
        *ppv = nullptr;
        if (riid == IID_IUnknown || riid == IID_IMFMediaStream || riid == IID_IMFMediaEventGenerator || riid == kIID_IMFMediaStream2) {
            *ppv = static_cast<ILBMediaStream2*>(this);
        } else if (riid == IID_IMFAttributes) {
            *ppv = static_cast<IMFAttributes*>(this);
        } else if (riid == kIID_IKsControl) {
            *ppv = static_cast<IKsControl*>(this);
        } else {
            return E_NOINTERFACE;
        }
        AddRef();
        return S_OK;
    }

    STDMETHODIMP_(ULONG) AddRef() override { return InterlockedIncrement(&m_refs); }
    STDMETHODIMP_(ULONG) Release() override {
        ULONG r = InterlockedDecrement(&m_refs);
        if (r == 0) delete this;
        return r;
    }

    HRESULT Initialize(IMFMediaSource* source, DWORD streamId) {
        if (!source) return E_POINTER;
        m_source = source;
        m_source->AddRef();
        m_streamId = streamId;

        SetGUID(kMF_DEVICESTREAM_STREAM_CATEGORY, kPINNAME_VIDEO_CAPTURE);
        SetUINT32(kMF_DEVICESTREAM_STREAM_ID, streamId);
        SetUINT32(kMF_DEVICESTREAM_FRAMESERVER_SHARED, 1);
        SetUINT32(kMF_DEVICESTREAM_ATTRIBUTE_FRAMESOURCE_TYPES, 1);

        HRESULT hr = MFCreateEventQueue(&m_queue);
        if (FAILED(hr)) return hr;

        struct Mode { uint32_t w, h, fps; };
        Mode modes[16]{};
        size_t modeCount = 0;

        uint32_t curW = 1920, curH = 1080, curFps = 30;
        if (m_reader.GetCurrentFormat(curW, curH, curFps)) {
            modes[modeCount++] = {curW, curH, curFps};
        }

        const Mode defaults[] = {
            {1920, 1080, 30}, {1280, 720, 30}, {3840, 2160, 30},
            {2560, 1440, 30}, {640, 480, 30}, {1920, 1080, 60}, {1280, 720, 60},
        };
        for (const auto& d : defaults) {
            bool exists = false;
            for (size_t i = 0; i < modeCount; ++i) {
                if (modes[i].w == d.w && modes[i].h == d.h && modes[i].fps == d.fps) { exists = true; break; }
            }
            if (!exists && modeCount < 16) modes[modeCount++] = d;
        }

        IMFMediaType* mfTypes[16]{};
        DWORD mfTypeCount = 0;
        for (size_t i = 0; i < modeCount; ++i) {
            IMFMediaType* mt = nullptr;
            if (SUCCEEDED(CreateNV12MediaType(modes[i].w, modes[i].h, modes[i].fps, &mt))) {
                mfTypes[mfTypeCount++] = mt;
            }
        }
        if (mfTypeCount == 0) return E_FAIL;

        hr = MFCreateStreamDescriptor(m_streamId, mfTypeCount, mfTypes, &m_descriptor);
        if (SUCCEEDED(hr)) {
            IMFMediaTypeHandler* handler = nullptr;
            if (SUCCEEDED(m_descriptor->GetMediaTypeHandler(&handler))) {
                handler->SetCurrentMediaType(mfTypes[0]);
                handler->Release();
            }
            m_width = modes[0].w;
            m_height = modes[0].h;
            m_fps = modes[0].fps;
        }

        for (DWORD i = 0; i < mfTypeCount; ++i) mfTypes[i]->Release();
        return hr;
    }

    HRESULT SetAllocator(IUnknown* allocator) {
        if (!allocator) return E_POINTER;
        ScopedLock g(m_lock);
        SafeRelease(m_allocator);
        return allocator->QueryInterface(IID_IMFVideoSampleAllocatorEx, reinterpret_cast<void**>(&m_allocator));
    }

    LBAllocatorUsage GetAllocatorUsage() const { return kMFSampleAllocatorUsage_UsesProvidedAllocator; }

    HRESULT Start(IMFMediaType* type) {
        ScopedLock g(m_lock);
        if (!m_queue || !m_allocator) return MF_E_SHUTDOWN;

        IMFMediaType* activeType = type;
        IMFMediaType* queriedType = nullptr;
        if (!activeType && m_descriptor) {
            IMFMediaTypeHandler* handler = nullptr;
            if (SUCCEEDED(m_descriptor->GetMediaTypeHandler(&handler))) {
                handler->GetCurrentMediaType(&queriedType);
                activeType = queriedType;
                handler->Release();
            }
        }

        if (activeType) {
            UINT32 w = 0, h = 0, num = 30, den = 1;
            if (SUCCEEDED(MFGetAttributeSize(activeType, MF_MT_FRAME_SIZE, &w, &h)) && w >= 2 && h >= 2) {
                m_width = w; m_height = h;
            }
            if (SUCCEEDED(MFGetAttributeRatio(activeType, MF_MT_FRAME_RATE, &num, &den)) && den > 0 && num > 0) {
                m_fps = lb_max_u32(1, num / den);
            }
        }

        HRESULT hr = m_allocator->InitializeSampleAllocator(8, activeType);
        SafeRelease(queriedType);
        if (FAILED(hr)) return hr;

        m_lastSeq = 0;
        m_lastFrameQpc.QuadPart = 0;
        hr = m_queue->QueueEventParamVar(MEStreamStarted, GUID_NULL, S_OK, nullptr);
        if (SUCCEEDED(hr)) m_state = MF_STREAM_STATE_RUNNING;
        return hr;
    }

    HRESULT Stop() {
        ScopedLock g(m_lock);
        if (!m_queue) return MF_E_SHUTDOWN;
        if (m_allocator) m_allocator->UninitializeSampleAllocator();
        m_queue->QueueEventParamVar(MEStreamStopped, GUID_NULL, S_OK, nullptr);
        m_state = MF_STREAM_STATE_STOPPED;
        return S_OK;
    }

    void Shutdown() {
        ScopedLock g(m_lock);
        if (m_queue) { m_queue->Shutdown(); SafeRelease(m_queue); }
        SafeRelease(m_allocator);
        SafeRelease(m_descriptor);
        SafeRelease(m_source);
        SafeRelease(m_attrs);
        m_reader.Close();
        m_state = MF_STREAM_STATE_STOPPED;
    }

    STDMETHODIMP BeginGetEvent(IMFAsyncCallback* c, IUnknown* s) override {
        ScopedLock g(m_lock);
        return m_queue ? m_queue->BeginGetEvent(c, s) : MF_E_SHUTDOWN;
    }
    STDMETHODIMP EndGetEvent(IMFAsyncResult* r, IMFMediaEvent** e) override {
        if (!e) return E_POINTER; *e = nullptr;
        ScopedLock g(m_lock);
        return m_queue ? m_queue->EndGetEvent(r, e) : MF_E_SHUTDOWN;
    }
    STDMETHODIMP GetEvent(DWORD f, IMFMediaEvent** e) override {
        if (!e) return E_POINTER; *e = nullptr;
        ScopedLock g(m_lock);
        return m_queue ? m_queue->GetEvent(f, e) : MF_E_SHUTDOWN;
    }
    STDMETHODIMP QueueEvent(MediaEventType m, REFGUID t, HRESULT h, const PROPVARIANT* v) override {
        ScopedLock g(m_lock);
        return m_queue ? m_queue->QueueEventParamVar(m, t, h, v) : MF_E_SHUTDOWN;
    }

    STDMETHODIMP GetMediaSource(IMFMediaSource** s) override {
        if (!s) return E_POINTER; *s = nullptr;
        ScopedLock g(m_lock);
        if (!m_source) return MF_E_SHUTDOWN;
        *s = m_source; m_source->AddRef();
        return S_OK;
    }

    STDMETHODIMP GetStreamDescriptor(IMFStreamDescriptor** d) override {
        if (!d) return E_POINTER; *d = nullptr;
        ScopedLock g(m_lock);
        if (!m_descriptor) return MF_E_SHUTDOWN;
        *d = m_descriptor; m_descriptor->AddRef();
        return S_OK;
    }

    STDMETHODIMP RequestSample(IUnknown* pToken) override {
        PaceToNextFrame();
        ScopedLock g(m_lock);
        if (!m_allocator || !m_queue) return MF_E_SHUTDOWN;

        IMFSample* sample = nullptr;
        HRESULT hr = m_allocator->AllocateSample(&sample);
        if (FAILED(hr)) return hr;

        LONGLONG duration = 10000000LL / lb_max_u32(1, m_fps);
        sample->SetSampleTime(MFGetSystemTime());
        sample->SetSampleDuration(duration);

        IMFMediaBuffer* buf = nullptr;
        hr = sample->GetBufferByIndex(0, &buf);
        if (SUCCEEDED(hr) && buf) {
            IMF2DBuffer* buf2d = nullptr;
            if (SUCCEEDED(buf->QueryInterface(IID_IMF2DBuffer, reinterpret_cast<void**>(&buf2d))) && buf2d) {
                BYTE* scan0 = nullptr;
                LONG pitch = 0;
                if (SUCCEEDED(buf2d->Lock2D(&scan0, &pitch)) && scan0 && pitch > 0) {
                    m_reader.ReadFrameNV12(scan0, pitch, m_width, m_height, m_lastSeq);
                    buf2d->Unlock2D();
                    buf->SetCurrentLength((DWORD)((size_t)m_width * m_height * 3 / 2));
                }
                buf2d->Release();
            } else {
                BYTE* data = nullptr;
                DWORD maxLen = 0;
                if (SUCCEEDED(buf->Lock(&data, &maxLen, nullptr)) && data) {
                    size_t need = (size_t)m_width * m_height * 3 / 2;
                    if (maxLen >= need) m_reader.ReadFrameNV12(data, (LONG)m_width, m_width, m_height, m_lastSeq);
                    buf->Unlock();
                    buf->SetCurrentLength((DWORD)lb_min_sz(maxLen, need));
                }
            }
            buf->Release();
        }

        if (pToken) sample->SetUnknown(MFSampleExtension_Token, pToken);
        hr = m_queue->QueueEventParamUnk(MEMediaSample, GUID_NULL, S_OK, sample);
        sample->Release();
        return hr;
    }

    STDMETHODIMP SetStreamState(MF_STREAM_STATE value) override {
        if (m_state == value) return S_OK;
        switch (value) {
            case MF_STREAM_STATE_PAUSED:
                if (m_state != MF_STREAM_STATE_RUNNING) return MF_E_INVALID_STATE_TRANSITION;
                m_state = value;
                return S_OK;
            case MF_STREAM_STATE_RUNNING: return Start(nullptr);
            case MF_STREAM_STATE_STOPPED: return Stop();
            default: return MF_E_INVALID_STATE_TRANSITION;
        }
    }

    STDMETHODIMP GetStreamState(MF_STREAM_STATE* value) override {
        if (!value) return E_POINTER;
        *value = m_state;
        return S_OK;
    }

    STDMETHODIMP KsProperty(PKSPROPERTY p, ULONG, LPVOID, ULONG, ULONG* br) override {
        if (!p || !br) return E_POINTER; *br = 0; return HRESULT_FROM_WIN32(ERROR_SET_NOT_FOUND);
    }
    STDMETHODIMP KsMethod(PKSMETHOD m, ULONG, LPVOID, ULONG, ULONG* br) override {
        if (!m || !br) return E_POINTER; *br = 0; return HRESULT_FROM_WIN32(ERROR_SET_NOT_FOUND);
    }
    STDMETHODIMP KsEvent(PKSEVENT, ULONG, LPVOID, ULONG, ULONG* br) override {
        if (!br) return E_POINTER; *br = 0; return HRESULT_FROM_WIN32(ERROR_SET_NOT_FOUND);
    }

private:
    void PaceToNextFrame() {
        LARGE_INTEGER now{};
        QueryPerformanceCounter(&now);
        if (m_lastFrameQpc.QuadPart == 0) { m_lastFrameQpc = now; return; }
        double targetMs = 1000.0 / (double)lb_max_u32(1, m_fps);
        uint32_t prevSeq = m_lastSeq;
        for (;;) {
            QueryPerformanceCounter(&now);
            double elapsedMs = (double)(now.QuadPart - m_lastFrameQpc.QuadPart) * 1000.0 / (double)m_qpcFreq.QuadPart;
            if (elapsedMs >= targetMs) break;
            uint32_t curSeq = m_reader.PeekWriteSeq();
            if (curSeq != 0 && curSeq != prevSeq && elapsedMs >= targetMs * 0.45) break;
            Sleep(2);
        }
        QueryPerformanceCounter(&m_lastFrameQpc);
    }

    volatile LONG m_refs = 1;
    CritLock m_lock;
    DWORD m_streamId = 0;
    MF_STREAM_STATE m_state = MF_STREAM_STATE_STOPPED;
    uint32_t m_width = 1920, m_height = 1080, m_fps = 30, m_lastSeq = 0;
    LARGE_INTEGER m_qpcFreq{}, m_lastFrameQpc{};

    IMFMediaSource* m_source = nullptr;
    IMFStreamDescriptor* m_descriptor = nullptr;
    IMFMediaEventQueue* m_queue = nullptr;
    IMFVideoSampleAllocatorEx* m_allocator = nullptr;
    ShmFrameReader m_reader;
};

class LBMediaSource
    : public AttributesImpl<IMFAttributes>
    , public IMFMediaSourceEx
    , public IMFGetService
    , public IKsControl
    , public ILBSampleAllocatorControl {
public:
    LBMediaSource() {
        InterlockedIncrement(&g_moduleRefs);
        m_stream = new LBMediaStream();
        m_stream->Initialize(static_cast<IMFMediaSource*>(this), 0);
    }

    ~LBMediaSource() override {
        Shutdown();
        SafeRelease(m_stream);
        InterlockedDecrement(&g_moduleRefs);
    }

    STDMETHODIMP QueryInterface(REFIID riid, void** ppv) override {
        if (!ppv) return E_POINTER;
        *ppv = nullptr;
        if (riid == IID_IUnknown || riid == IID_IMFMediaSource || riid == IID_IMFMediaSourceEx || riid == IID_IMFMediaEventGenerator) {
            *ppv = static_cast<IMFMediaSourceEx*>(this);
        } else if (riid == IID_IMFAttributes) {
            *ppv = static_cast<IMFAttributes*>(this);
        } else if (riid == IID_IMFGetService) {
            *ppv = static_cast<IMFGetService*>(this);
        } else if (riid == kIID_IKsControl) {
            *ppv = static_cast<IKsControl*>(this);
        } else if (riid == kIID_IMFSampleAllocatorControl) {
            *ppv = static_cast<ILBSampleAllocatorControl*>(this);
        } else {
            return E_NOINTERFACE;
        }
        AddRef();
        return S_OK;
    }

    STDMETHODIMP_(ULONG) AddRef() override { return InterlockedIncrement(&m_refs); }
    STDMETHODIMP_(ULONG) Release() override {
        ULONG r = InterlockedDecrement(&m_refs);
        if (r == 0) delete this;
        return r;
    }

    HRESULT Initialize(IMFAttributes* attributes) {
        if (attributes) attributes->CopyAllItems(static_cast<IMFAttributes*>(this));

        HMODULE hSensor = LoadLibraryW(L"mfsensorgroup.dll");
        if (hSensor) {
            auto pCreateCol = reinterpret_cast<PFN_MFCreateSensorProfileCollection>(GetProcAddress(hSensor, "MFCreateSensorProfileCollection"));
            auto pCreateProf = reinterpret_cast<PFN_MFCreateSensorProfile>(GetProcAddress(hSensor, "MFCreateSensorProfile"));
            if (pCreateCol && pCreateProf) {
                ILBSensorProfileCollection* col = nullptr;
                if (SUCCEEDED(pCreateCol(&col)) && col) {
                    ILBSensorProfile* pLegacy = nullptr;
                    if (SUCCEEDED(pCreateProf(kKSCAMERAPROFILE_Legacy, 0, nullptr, &pLegacy)) && pLegacy) {
                        pLegacy->AddProfileFilter(0, L"((RES==;FRT<=30,1;SUT==))");
                        col->AddProfile(pLegacy);
                        pLegacy->Release();
                    }
                    ILBSensorProfile* pHfr = nullptr;
                    if (SUCCEEDED(pCreateProf(kKSCAMERAPROFILE_HighFrameRate, 0, nullptr, &pHfr)) && pHfr) {
                        pHfr->AddProfileFilter(0, L"((RES==;FRT>=60,1;SUT==))");
                        col->AddProfile(pHfr);
                        pHfr->Release();
                    }
                    SetUnknown(kMF_DEVICEMFT_SENSORPROFILE_COLLECTION, col);
                    col->Release();
                }
            }
        }

        IMFStreamDescriptor* sd = nullptr;
        HRESULT hr = m_stream->GetStreamDescriptor(&sd);
        if (FAILED(hr)) return hr;
        hr = MFCreatePresentationDescriptor(1, &sd, &m_descriptor);
        sd->Release();
        if (FAILED(hr)) return hr;
        return MFCreateEventQueue(&m_queue);
    }

    STDMETHODIMP BeginGetEvent(IMFAsyncCallback* c, IUnknown* s) override {
        ScopedLock g(m_lock); return m_queue ? m_queue->BeginGetEvent(c, s) : MF_E_SHUTDOWN;
    }
    STDMETHODIMP EndGetEvent(IMFAsyncResult* r, IMFMediaEvent** e) override {
        if (!e) return E_POINTER; *e = nullptr; ScopedLock g(m_lock); return m_queue ? m_queue->EndGetEvent(r, e) : MF_E_SHUTDOWN;
    }
    STDMETHODIMP GetEvent(DWORD f, IMFMediaEvent** e) override {
        if (!e) return E_POINTER; *e = nullptr; ScopedLock g(m_lock); return m_queue ? m_queue->GetEvent(f, e) : MF_E_SHUTDOWN;
    }
    STDMETHODIMP QueueEvent(MediaEventType m, REFGUID t, HRESULT h, const PROPVARIANT* v) override {
        ScopedLock g(m_lock); return m_queue ? m_queue->QueueEventParamVar(m, t, h, v) : MF_E_SHUTDOWN;
    }

    STDMETHODIMP CreatePresentationDescriptor(IMFPresentationDescriptor** pd) override {
        if (!pd) return E_POINTER; *pd = nullptr; ScopedLock g(m_lock);
        return m_descriptor ? m_descriptor->Clone(pd) : MF_E_SHUTDOWN;
    }

    STDMETHODIMP GetCharacteristics(DWORD* c) override {
        if (!c) return E_POINTER; *c = MFMEDIASOURCE_IS_LIVE; return S_OK;
    }

    STDMETHODIMP Pause() override { return MF_E_INVALID_STATE_TRANSITION; }

    STDMETHODIMP Shutdown() override {
        ScopedLock g(m_lock);
        if (!m_queue) return MF_E_SHUTDOWN;
        m_queue->Shutdown();
        SafeRelease(m_queue);
        if (m_stream) m_stream->Shutdown();
        SafeRelease(m_descriptor);
        SafeRelease(m_attrs);
        return S_OK;
    }

    STDMETHODIMP Start(IMFPresentationDescriptor* pd, const GUID* tf, const PROPVARIANT* pos) override {
        if (!pd || !pos) return E_POINTER;
        if (tf && *tf != GUID_NULL) return E_INVALIDARG;
        ScopedLock g(m_lock);
        if (!m_queue || !m_descriptor || !m_stream) return MF_E_SHUTDOWN;

        DWORD count = 0;
        HRESULT hr = pd->GetStreamDescriptorCount(&count);
        if (FAILED(hr) || count != 1) return E_INVALIDARG;

        BOOL selected = FALSE;
        IMFStreamDescriptor* desc = nullptr;
        hr = pd->GetStreamDescriptorByIndex(0, &selected, &desc);
        if (FAILED(hr)) return hr;

        BOOL thisSelected = FALSE;
        IMFStreamDescriptor* thisDesc = nullptr;
        m_descriptor->GetStreamDescriptorByIndex(0, &thisSelected, &thisDesc);
        SafeRelease(thisDesc);

        MF_STREAM_STATE state = MF_STREAM_STATE_STOPPED;
        m_stream->GetStreamState(&state);
        if (thisSelected && state == MF_STREAM_STATE_STOPPED) thisSelected = FALSE;
        else if (!thisSelected && state != MF_STREAM_STATE_STOPPED) thisSelected = TRUE;

        if (selected != thisSelected) {
            if (selected) {
                m_descriptor->SelectStream(0);
                m_queue->QueueEventParamUnk(MENewStream, GUID_NULL, S_OK, static_cast<ILBMediaStream2*>(m_stream));
                IMFMediaTypeHandler* handler = nullptr;
                IMFMediaType* mediaType = nullptr;
                if (SUCCEEDED(desc->GetMediaTypeHandler(&handler)) && handler) {
                    handler->GetCurrentMediaType(&mediaType);
                    handler->Release();
                }
                hr = m_stream->Start(mediaType);
                SafeRelease(mediaType);
                if (FAILED(hr)) { desc->Release(); return hr; }
            } else {
                m_descriptor->DeselectStream(0);
                m_stream->Stop();
            }
        }
        desc->Release();

        PROPVARIANT pvTime; PropVariantInit(&pvTime); pvTime.vt = VT_I8; pvTime.hVal.QuadPart = MFGetSystemTime();
        return m_queue->QueueEventParamVar(MESourceStarted, GUID_NULL, S_OK, &pvTime);
    }

    STDMETHODIMP Stop() override {
        ScopedLock g(m_lock);
        if (!m_queue || !m_descriptor) return MF_E_SHUTDOWN;
        if (m_stream) m_stream->Stop();
        m_descriptor->DeselectStream(0);
        PROPVARIANT pvTime; PropVariantInit(&pvTime); pvTime.vt = VT_I8; pvTime.hVal.QuadPart = MFGetSystemTime();
        return m_queue->QueueEventParamVar(MESourceStopped, GUID_NULL, S_OK, &pvTime);
    }

    STDMETHODIMP GetSourceAttributes(IMFAttributes** ppAttributes) override {
        if (!ppAttributes) return E_POINTER;
        *ppAttributes = static_cast<IMFAttributes*>(this);
        AddRef();
        return S_OK;
    }

    STDMETHODIMP GetStreamAttributes(DWORD sid, IMFAttributes** ppAttributes) override {
        if (!ppAttributes) return E_POINTER; *ppAttributes = nullptr;
        ScopedLock g(m_lock);
        if (sid != 0 || !m_stream) return E_FAIL;
        return m_stream->QueryInterface(IID_IMFAttributes, reinterpret_cast<void**>(ppAttributes));
    }

    STDMETHODIMP SetD3DManager(IUnknown*) override { return S_OK; }

    STDMETHODIMP GetService(REFGUID, REFIID, LPVOID* ppvObject) override {
        if (ppvObject) *ppvObject = nullptr;
        return MF_E_UNSUPPORTED_SERVICE;
    }

    STDMETHODIMP SetDefaultAllocator(DWORD sid, IUnknown* pAllocator) override {
        if (!pAllocator) return E_POINTER;
        ScopedLock g(m_lock);
        if (sid != 0 || !m_stream) return E_FAIL;
        return m_stream->SetAllocator(pAllocator);
    }

    STDMETHODIMP GetAllocatorUsage(DWORD sid, DWORD* inSid, LBAllocatorUsage* usage) override {
        if (!inSid || !usage) return E_POINTER;
        ScopedLock g(m_lock);
        if (sid != 0 || !m_stream) return E_FAIL;
        *inSid = 0; *usage = m_stream->GetAllocatorUsage();
        return S_OK;
    }

    STDMETHODIMP KsProperty(PKSPROPERTY p, ULONG, LPVOID, ULONG, ULONG* br) override {
        if (!p || !br) return E_POINTER; *br = 0; return HRESULT_FROM_WIN32(ERROR_SET_NOT_FOUND);
    }
    STDMETHODIMP KsMethod(PKSMETHOD m, ULONG, LPVOID, ULONG, ULONG* br) override {
        if (!m || !br) return E_POINTER; *br = 0; return HRESULT_FROM_WIN32(ERROR_SET_NOT_FOUND);
    }
    STDMETHODIMP KsEvent(PKSEVENT, ULONG, LPVOID, ULONG, ULONG* br) override {
        if (!br) return E_POINTER; *br = 0; return HRESULT_FROM_WIN32(ERROR_SET_NOT_FOUND);
    }

private:
    volatile LONG m_refs = 1;
    CritLock m_lock;
    LBMediaStream* m_stream = nullptr;
    IMFMediaEventQueue* m_queue = nullptr;
    IMFPresentationDescriptor* m_descriptor = nullptr;
};

class LBActivator : public AttributesImpl<IMFActivate> {
public:
    LBActivator() { InterlockedIncrement(&g_moduleRefs); }
    ~LBActivator() override { SafeRelease(m_source); InterlockedDecrement(&g_moduleRefs); }

    STDMETHODIMP QueryInterface(REFIID riid, void** ppv) override {
        if (!ppv) return E_POINTER;
        *ppv = nullptr;
        if (riid == IID_IUnknown || riid == IID_IMFActivate || riid == IID_IMFAttributes) {
            *ppv = static_cast<IMFActivate*>(this);
            AddRef();
            return S_OK;
        }
        return E_NOINTERFACE;
    }

    STDMETHODIMP_(ULONG) AddRef() override { return InterlockedIncrement(&m_refs); }
    STDMETHODIMP_(ULONG) Release() override {
        ULONG r = InterlockedDecrement(&m_refs);
        if (r == 0) delete this;
        return r;
    }

    HRESULT Initialize() {
        SetUINT32(kMF_VIRTUALCAMERA_PROVIDE_ASSOCIATED_CAMERA_SOURCES, 1);
        SetGUID(kMFT_TRANSFORM_CLSID_Attribute, CLSID_LensBridgeVCam);
        m_source = new LBMediaSource();
        return m_source->Initialize(static_cast<IMFAttributes*>(this));
    }

    STDMETHODIMP ActivateObject(REFIID riid, void** ppv) override {
        if (!ppv) return E_POINTER; *ppv = nullptr;
        return m_source ? m_source->QueryInterface(riid, ppv) : E_UNEXPECTED;
    }

    STDMETHODIMP ShutdownObject() override { return S_OK; }
    STDMETHODIMP DetachObject() override { SafeRelease(m_source); return S_OK; }

private:
    volatile LONG m_refs = 1;
    LBMediaSource* m_source = nullptr;
};

class LBClassFactory : public IClassFactory {
public:
    LBClassFactory() { InterlockedIncrement(&g_moduleRefs); }
    ~LBClassFactory() { InterlockedDecrement(&g_moduleRefs); }

    STDMETHODIMP QueryInterface(REFIID riid, void** ppv) override {
        if (!ppv) return E_POINTER; *ppv = nullptr;
        if (riid == IID_IUnknown || riid == IID_IClassFactory) {
            *ppv = static_cast<IClassFactory*>(this); AddRef(); return S_OK;
        }
        return E_NOINTERFACE;
    }
    STDMETHODIMP_(ULONG) AddRef() override { return InterlockedIncrement(&m_refs); }
    STDMETHODIMP_(ULONG) Release() override {
        ULONG r = InterlockedDecrement(&m_refs); if (r == 0) delete this; return r;
    }

    STDMETHODIMP CreateInstance(IUnknown* outer, REFIID riid, void** ppv) override {
        if (!ppv) return E_POINTER; *ppv = nullptr;
        if (outer) return CLASS_E_NOAGGREGATION;
        auto* act = new LBActivator();
        HRESULT hr = act->Initialize();
        if (SUCCEEDED(hr)) hr = act->QueryInterface(riid, ppv);
        act->Release();
        return hr;
    }
    STDMETHODIMP LockServer(BOOL) override { return S_OK; }

private:
    volatile LONG m_refs = 1;
};

BOOL APIENTRY DllMain(HMODULE hModule, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) {
        g_hModule = hModule;
        DisableThreadLibraryCalls(hModule);
    }
    return TRUE;
}

STDAPI DllCanUnloadNow() { return (g_moduleRefs == 0) ? S_OK : S_FALSE; }

STDAPI DllGetClassObject(REFCLSID rclsid, REFIID riid, LPVOID* ppv) {
    if (!ppv) return E_POINTER; *ppv = nullptr;
    if (rclsid == CLSID_LensBridgeVCam) {
        auto* f = new LBClassFactory();
        HRESULT hr = f->QueryInterface(riid, ppv);
        f->Release();
        return hr;
    }
    return CLASS_E_CLASSNOTAVAILABLE;
}

STDAPI DllRegisterServer() {
    wchar_t modulePath[MAX_PATH]{};
    if (!GetModuleFileNameW(g_hModule, modulePath, MAX_PATH)) return HRESULT_FROM_WIN32(GetLastError());

    wchar_t keyPath[256]{};
    wcscpy(keyPath, L"Software\\Classes\\CLSID\\");
    wcscat(keyPath, kClsidString);
    wcscat(keyPath, L"\\InprocServer32");

    HKEY hKey = nullptr;
    LSTATUS st = RegCreateKeyExW(HKEY_LOCAL_MACHINE, keyPath, 0, nullptr, 0, KEY_WRITE, nullptr, &hKey, nullptr);
    if (st != ERROR_SUCCESS) return HRESULT_FROM_WIN32(st);

    RegSetValueExW(hKey, nullptr, 0, REG_SZ, reinterpret_cast<const BYTE*>(modulePath), (DWORD)((wcslen(modulePath) + 1) * sizeof(wchar_t)));
    const wchar_t* model = L"Both";
    RegSetValueExW(hKey, L"ThreadingModel", 0, REG_SZ, reinterpret_cast<const BYTE*>(model), (DWORD)((wcslen(model) + 1) * sizeof(wchar_t)));
    RegCloseKey(hKey);
    return S_OK;
}

STDAPI DllUnregisterServer() {
    wchar_t keyPath[256]{};
    wcscpy(keyPath, L"Software\\Classes\\CLSID\\");
    wcscat(keyPath, kClsidString);
    LSTATUS st = RegDeleteTreeW(HKEY_LOCAL_MACHINE, keyPath);
    return (st == ERROR_FILE_NOT_FOUND) ? S_OK : HRESULT_FROM_WIN32(st);
}

static CritLock g_vcamLock;
static ILBVirtualCamera* g_vcam = nullptr;
static bool g_mfStarted = false;

extern "C" HRESULT WINAPI LensBridge_StartVirtualCamera(const wchar_t* friendlyName) {
    ScopedLock g(g_vcamLock);
    if (g_vcam) return S_OK;

    if (!g_mfStarted) {
        HRESULT hrMf = MFStartup(MF_VERSION, MFSTARTUP_NOSOCKET);
        if (FAILED(hrMf)) return hrMf;
        g_mfStarted = true;
    }

    HMODULE hSensor = LoadLibraryW(L"mfsensorgroup.dll");
    if (!hSensor) return HRESULT_FROM_WIN32(GetLastError());
    auto pCreate = reinterpret_cast<PFN_MFCreateVirtualCamera>(GetProcAddress(hSensor, "MFCreateVirtualCamera"));
    if (!pCreate) return E_NOTIMPL;

    const wchar_t* name = (friendlyName && friendlyName[0]) ? friendlyName : L"LensBridge Virtual Camera";
    ILBVirtualCamera* vcam = nullptr;
    HRESULT hr = pCreate(
        kMFVirtualCameraType_SoftwareCameraSource,
        kMFVirtualCameraLifetime_Session,
        kMFVirtualCameraAccess_CurrentUser,
        name,
        kClsidString,
        nullptr,
        0,
        &vcam);
    if (FAILED(hr) || !vcam) return FAILED(hr) ? hr : E_FAIL;

    hr = vcam->Start(nullptr);
    if (FAILED(hr)) {
        vcam->Remove();
        vcam->Release();
        return hr;
    }

    g_vcam = vcam;
    return S_OK;
}

extern "C" HRESULT WINAPI LensBridge_StopVirtualCamera() {
    ScopedLock g(g_vcamLock);
    if (g_vcam) {
        g_vcam->Remove();
        g_vcam->Release();
        g_vcam = nullptr;
    }
    return S_OK;
}
