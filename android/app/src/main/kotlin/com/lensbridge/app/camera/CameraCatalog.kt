package com.lensbridge.app.camera

import android.content.Context
import android.graphics.SurfaceTexture
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaCodecList
import android.media.MediaFormat
import android.os.Build
import android.util.Log
import android.util.Range
import android.util.Size
import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.abs
import kotlin.math.roundToInt

data class ResolutionOption(
    val width: Int,
    val height: Int,
    val supportedFps: List<Int>,
) {
    fun toJson(): JSONObject = JSONObject().apply {
        put("width", width)
        put("height", height)
        put("label", formatLabel(width, height))
        put("fps", JSONArray(supportedFps))
    }

    companion object {
        fun formatLabel(w: Int, h: Int): String {
            val tag = when {
                w == 3840 && h == 2160 -> "4K UHD"
                w == 2560 && h == 1440 -> "2K QHD"
                w == 1920 && h == 1080 -> "Full HD"
                w == 1280 && h == 720 -> "HD"
                w == 854 && h == 480 || w == 848 && h == 480 || w == 720 && h == 480 -> "SD 480p"
                w == 640 && h == 480 -> "VGA 4:3"
                w == 640 && h == 360 -> "360p"
                else -> {
                    val ratio = w.toFloat() / h.toFloat()
                    when {
                        abs(ratio - 16f / 9f) < 0.05f -> "16:9"
                        abs(ratio - 4f / 3f) < 0.05f -> "4:3"
                        else -> "${w}x${h}"
                    }
                }
            }
            return "${w}x${h} ($tag)"
        }
    }
}

data class CameraDescriptor(
    val id: String,
    val openCameraId: String,
    val physicalCameraId: String?,
    val label: String,
    val facing: String, // "back", "front", "external"
    val focalLengthMm: Float,
    val sensorOrientation: Int,
    val hasFlash: Boolean,
    val minZoom: Float,
    val maxZoom: Float,
    val resolutions: List<ResolutionOption>,
    val aeFpsRanges: List<Range<Int>>,
) {
    fun toJson(): JSONObject = JSONObject().apply {
        put("id", id)
        put("openCameraId", openCameraId)
        put("physicalCameraId", physicalCameraId ?: JSONObject.NULL)
        put("label", label)
        put("facing", facing)
        put("focalLengthMm", (focalLengthMm * 10f).roundToInt() / 10.0)
        put("sensorOrientation", sensorOrientation)
        put("hasFlash", hasFlash)
        put("minZoom", (minZoom * 100f).roundToInt() / 100.0)
        put("maxZoom", (maxZoom * 100f).roundToInt() / 100.0)
        put("resolutions", JSONArray().apply {
            resolutions.forEach { put(it.toJson()) }
        })
    }
}

object CameraCatalog {
    private const val TAG = "CameraCatalog"

    private val PREFERRED_SIZES = listOf(
        Size(3840, 2160),
        Size(2560, 1440),
        Size(1920, 1080),
        Size(1600, 1200),
        Size(1440, 1080),
        Size(1280, 960),
        Size(1280, 720),
        Size(960, 720),
        Size(854, 480),
        Size(848, 480),
        Size(800, 600),
        Size(720, 480),
        Size(640, 480),
        Size(640, 360),
    )

    private val CANDIDATE_FPS = listOf(15, 24, 30, 60)

    private data class RawCandidate(
        val id: String,
        val openCameraId: String,
        val physicalCameraId: String?,
        val chars: CameraCharacteristics,
        val facing: String,
        val focal: Float,
    )

    fun discover(context: Context): List<CameraDescriptor> {
        val manager = context.getSystemService(Context.CAMERA_SERVICE) as CameraManager
        val videoCaps = findAvcEncoderCapabilities()
        val publicIds = try {
            manager.cameraIdList.toList()
        } catch (e: Exception) {
            Log.e(TAG, "cameraIdList failed", e)
            emptyList()
        }
        val publicIdSet = publicIds.toSet()

        val candidates = mutableListOf<RawCandidate>()
        val seenKeys = mutableSetOf<String>()

        fun tryAdd(id: String, openId: String, physId: String?) {
            val key = physId ?: id
            if (key in seenKeys) return
            val chars = try {
                manager.getCameraCharacteristics(id)
            } catch (_: Exception) {
                return
            }
            val caps = chars.get(CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES) ?: IntArray(0)
            if (CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES_BACKWARD_COMPATIBLE !in caps) {
                return
            }
            if (Build.VERSION.SDK_INT >= 29 &&
                CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES_SYSTEM_CAMERA in caps
            ) {
                return
            }
            val facingInt = chars.get(CameraCharacteristics.LENS_FACING) ?: CameraCharacteristics.LENS_FACING_BACK
            val facing = when (facingInt) {
                CameraCharacteristics.LENS_FACING_FRONT -> "front"
                CameraCharacteristics.LENS_FACING_BACK -> "back"
                else -> "external"
            }
            val focal = chars.get(CameraCharacteristics.LENS_INFO_AVAILABLE_FOCAL_LENGTHS)
                ?.firstOrNull() ?: 0f

            seenKeys.add(key)
            candidates.add(RawCandidate(id, openId, physId, chars, facing, focal))
        }

        // 1. Enumerate official public camera IDs + any physical sub-cameras exposed by logical multi-cameras
        //    (Never probe private/hidden vendor IDs outside cameraIdList, as some HALs crash or reject them.)
        for (id in publicIds) {
            val chars = try {
                manager.getCameraCharacteristics(id)
            } catch (_: Exception) {
                continue
            }
            tryAdd(id, id, null)

            if (Build.VERSION.SDK_INT >= 28) {
                val physIds = try {
                    chars.physicalCameraIds
                } catch (_: Exception) {
                    emptySet()
                }
                for (pid in physIds) {
                    if (pid == id) continue
                    // If physical ID is directly in publicIds, open directly; otherwise via logical parent
                    if (pid in publicIdSet) {
                        tryAdd(pid, pid, null)
                    } else {
                        tryAdd(pid, id, pid)
                    }
                }
            }
        }

        // Deduplicate: if a logical camera has the same facing & focal length as an already-included physical camera,
        // keep the cleanest entry (prefer physical camera ID 0 / direct IDs).
        val deduped = mutableListOf<RawCandidate>()
        for (c in candidates) {
            val duplicate = deduped.any { existing ->
                existing.facing == c.facing &&
                    abs(existing.focal - c.focal) < 0.08f &&
                    existing.physicalCameraId == null &&
                    c.id != existing.id
            }
            if (!duplicate) {
                deduped.add(c)
            }
        }

        // Determine descriptive Turkish labels based on relative focal lengths
        val backFocals = deduped.filter { it.facing == "back" && it.focal > 0f }.map { it.focal }.sorted()
        val mainBackFocal = when {
            backFocals.isEmpty() -> 0f
            backFocals.size == 1 -> backFocals[0]
            else -> backFocals.minByOrNull { abs(it - 4.8f) } ?: backFocals[backFocals.size / 2]
        }

        val descriptors = mutableListOf<CameraDescriptor>()
        var backIdx = 0
        var frontIdx = 0

        for (c in deduped) {
            val resolutions = extractResolutions(c.chars, videoCaps)
            if (resolutions.isEmpty()) continue

            val focalStr = if (c.focal > 0f) String.format("%.1fmm", c.focal) else ""
            val label = when (c.facing) {
                "back" -> {
                    backIdx++
                    val lensRole = when {
                        c.focal > 0f && backFocals.size > 1 && c.focal < mainBackFocal * 0.65f -> "Ultra Geniş Açı"
                        c.focal > 0f && backFocals.size > 1 && c.focal > mainBackFocal * 1.45f -> "Telefoto"
                        backIdx == 1 || abs(c.focal - mainBackFocal) < 0.3f -> "Ana Kamera"
                        else -> "Arka #$backIdx"
                    }
                    if (focalStr.isNotEmpty()) "Arka · $lensRole ($focalStr) [ID ${c.id}]"
                    else "Arka · $lensRole [ID ${c.id}]"
                }
                "front" -> {
                    frontIdx++
                    val suffix = if (frontIdx > 1) " #$frontIdx" else ""
                    if (focalStr.isNotEmpty()) "Ön Kamera$suffix ($focalStr) [ID ${c.id}]"
                    else "Ön Kamera$suffix [ID ${c.id}]"
                }
                else -> "Harici Kamera [ID ${c.id}]"
            }

            val sensorOrientation = c.chars.get(CameraCharacteristics.SENSOR_ORIENTATION) ?: 90
            val hasFlash = c.chars.get(CameraCharacteristics.FLASH_INFO_AVAILABLE) == true
            val (minZoom, maxZoom) = extractZoomRange(c.chars)
            val aeRanges = c.chars.get(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES)
                ?.toList()
                ?: listOf(Range(15, 30), Range(30, 30))

            descriptors.add(
                CameraDescriptor(
                    id = c.id,
                    openCameraId = c.openCameraId,
                    physicalCameraId = c.physicalCameraId,
                    label = label,
                    facing = c.facing,
                    focalLengthMm = c.focal,
                    sensorOrientation = sensorOrientation,
                    hasFlash = hasFlash,
                    minZoom = minZoom,
                    maxZoom = maxZoom,
                    resolutions = resolutions,
                    aeFpsRanges = aeRanges,
                )
            )
        }

        // Sort: Back Main first, then Back Ultrawide/Tele, then Front, then External
        return descriptors.sortedWith(
            compareBy<CameraDescriptor>(
                {
                    when (it.facing) {
                        "back" -> 0
                        "front" -> 1
                        else -> 2
                    }
                },
                { if (it.facing == "back" && abs(it.focalLengthMm - mainBackFocal) < 0.3f) 0 else 1 },
                { it.id.toIntOrNull() ?: 99 }
            )
        )
    }

    private fun extractZoomRange(chars: CameraCharacteristics): Pair<Float, Float> {
        if (Build.VERSION.SDK_INT >= 30) {
            val range = chars.get(CameraCharacteristics.CONTROL_ZOOM_RATIO_RANGE)
            if (range != null) {
                return range.lower.coerceAtLeast(0.5f) to range.upper.coerceAtMost(20f)
            }
        }
        val maxDigital = chars.get(CameraCharacteristics.SCALER_AVAILABLE_MAX_DIGITAL_ZOOM) ?: 1f
        return 1f to maxDigital.coerceIn(1f, 10f)
    }

    private fun extractResolutions(
        chars: CameraCharacteristics,
        videoCaps: MediaCodecInfo.VideoCapabilities?,
    ): List<ResolutionOption> {
        val map = chars.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP) ?: return emptyList()
        val rawSizes = (map.getOutputSizes(MediaCodec::class.java)
            ?: map.getOutputSizes(SurfaceTexture::class.java)
            ?: emptyArray()).toList()

        val aeRanges = chars.get(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES)
            ?.toList()
            ?: listOf(Range(15, 30), Range(30, 30))
        val maxAeFps = aeRanges.maxOfOrNull { it.upper } ?: 30

        val validSizes = rawSizes.filter { sz ->
            sz.width >= 320 && sz.height >= 240 &&
                sz.width >= sz.height &&
                sz.width <= 3840 && sz.height <= 2160 &&
                sz.width % 2 == 0 && sz.height % 2 == 0 &&
                (videoCaps == null || videoCaps.isSizeSupported(sz.width, sz.height))
        }.distinctBy { it.width to it.height }

        // Keep standard preferred sizes first; also include clean 16:9 / 4:3 sizes if standard ones are scarce
        val preferredMatches = validSizes.filter { sz ->
            PREFERRED_SIZES.any { it.width == sz.width && it.height == sz.height }
        }

        val selectedSizes = if (preferredMatches.size >= 3) {
            preferredMatches
        } else {
            val extras = validSizes.filter { sz ->
                val r = sz.width.toFloat() / sz.height.toFloat()
                abs(r - 16f / 9f) < 0.04f || abs(r - 4f / 3f) < 0.04f
            }.take(10)
            (preferredMatches + extras).distinctBy { it.width to it.height }
        }.sortedByDescending { it.width * it.height }

        return selectedSizes.map { sz ->
            val minDurationNs = try {
                map.getOutputMinFrameDuration(MediaCodec::class.java, sz)
            } catch (_: Exception) {
                0L
            }
            val sensorMaxFps = if (minDurationNs > 0L) {
                (1_000_000_000.0 / minDurationNs).roundToInt()
            } else {
                maxAeFps
            }

            val fpsList = CANDIDATE_FPS.filter { fps ->
                val encoderOk = videoCaps == null || videoCaps.areSizeAndRateSupported(
                    sz.width,
                    sz.height,
                    fps.toDouble()
                )
                val aeOk = fps <= maxAeFps + 1
                val sensorOk = fps <= sensorMaxFps + 2
                encoderOk && aeOk && sensorOk
            }.ifEmpty {
                listOf(minOf(30, maxAeFps.coerceAtLeast(15)))
            }

            ResolutionOption(
                width = sz.width,
                height = sz.height,
                supportedFps = fpsList,
            )
        }
    }

    private fun findAvcEncoderCapabilities(): MediaCodecInfo.VideoCapabilities? {
        return try {
            val list = MediaCodecList(MediaCodecList.REGULAR_CODECS)
            val hardwareEncoders = list.codecInfos.filter { info ->
                info.isEncoder &&
                    info.supportedTypes.any { it.equals(MediaFormat.MIMETYPE_VIDEO_AVC, ignoreCase = true) }
            }
            val preferred = hardwareEncoders.firstOrNull { info ->
                if (Build.VERSION.SDK_INT >= 29) info.isHardwareAccelerated else !info.name.startsWith("OMX.google.")
            } ?: hardwareEncoders.firstOrNull()
            preferred?.getCapabilitiesForType(MediaFormat.MIMETYPE_VIDEO_AVC)?.videoCapabilities
        } catch (e: Exception) {
            Log.w(TAG, "Could not query AVC VideoCapabilities", e)
            null
        }
    }

    fun selectBestFpsRange(aeRanges: List<Range<Int>>, targetFps: Int): Range<Int> {
        if (aeRanges.isEmpty()) return Range(targetFps, targetFps)
        // 1. Exact fixed range [target, target]
        aeRanges.firstOrNull { it.lower == targetFps && it.upper == targetFps }?.let { return it }
        // 2. Variable range whose upper == targetFps (prefer highest lower bound for smooth webcam fps)
        aeRanges.filter { it.upper == targetFps }
            .maxByOrNull { it.lower }
            ?.let { return it }
        // 3. Closest upper >= targetFps
        aeRanges.filter { it.upper >= targetFps }
            .minWithOrNull(compareBy<Range<Int>> { it.upper - targetFps }.thenByDescending { it.lower })
            ?.let { return it }
        // 4. Highest available range
        return aeRanges.maxWithOrNull(compareBy<Range<Int>> { it.upper }.thenBy { it.lower })
            ?: Range(30, 30)
    }
}
