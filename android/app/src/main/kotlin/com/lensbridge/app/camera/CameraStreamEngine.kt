package com.lensbridge.app.camera

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Rect
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureRequest
import android.hardware.camera2.params.OutputConfiguration
import android.hardware.camera2.params.SessionConfiguration
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaFormat
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.HandlerThread
import android.util.Log
import android.util.Range
import android.view.Surface
import java.util.concurrent.Executor
import java.util.concurrent.atomic.AtomicBoolean

data class StreamConfig(
    val camera: CameraDescriptor,
    val width: Int,
    val height: Int,
    val fps: Int,
    val bitrateBps: Int,
)

class CameraStreamEngine(
    private val context: Context,
    private val onEncodedPacket: (data: ByteArray, ptsUs: Long, flags: Int) -> Unit,
    private val onStarted: (StreamConfig) -> Unit,
    private val onError: (String) -> Unit,
) {
    companion object {
        private const val TAG = "CameraStreamEngine"
    }

    private val cameraManager = context.getSystemService(Context.CAMERA_SERVICE) as CameraManager

    private val cameraThread = HandlerThread("LensBridge-Camera").apply { start() }
    private val cameraHandler = Handler(cameraThread.looper)
    private val encoderThread = HandlerThread("LensBridge-Encoder").apply { start() }
    private val encoderHandler = Handler(encoderThread.looper)

    private val lock = Any()
    private val running = AtomicBoolean(false)

    private var cameraDevice: CameraDevice? = null
    private var captureSession: CameraCaptureSession? = null
    private var captureBuilder: CaptureRequest.Builder? = null
    private var mediaCodec: MediaCodec? = null
    private var encoderSurface: Surface? = null
    private var previewSurface: Surface? = null

    @Volatile
    private var activeConfig: StreamConfig? = null
    @Volatile
    private var cachedSpsPps: ByteArray? = null
    @Volatile
    private var currentZoom: Float = 1.0f
    @Volatile
    private var torchEnabled: Boolean = false
    @Volatile
    private var sensorActiveArray: Rect? = null
    @Volatile
    private var sessionGeneration: Int = 0

    fun setPreviewSurface(surface: Surface?) {
        cameraHandler.post {
            synchronized(lock) {
                if (previewSurface === surface) return@post
                previewSurface = surface
                if (running.get() && cameraDevice != null && encoderSurface != null) {
                    recreateCaptureSessionLocked()
                }
            }
        }
    }

    fun start(config: StreamConfig) {
        cameraHandler.post {
            val delayMs: Long
            val gen: Int
            synchronized(lock) {
                val hadCamera = cameraDevice != null
                stopInternalLocked()
                gen = ++sessionGeneration
                activeConfig = config
                delayMs = if (hadCamera) 150L else 0L
            }
            val launch = Runnable {
                synchronized(lock) {
                    if (gen != sessionGeneration) return@synchronized
                    currentZoom = 1.0f.coerceIn(config.camera.minZoom, config.camera.maxZoom)
                    torchEnabled = false
                    cachedSpsPps = null

                    try {
                        val chars = cameraManager.getCameraCharacteristics(config.camera.id)
                        sensorActiveArray = chars.get(CameraCharacteristics.SENSOR_INFO_ACTIVE_ARRAY_SIZE)
                    } catch (_: Exception) {
                        sensorActiveArray = null
                    }

                    try {
                        setupEncoderLocked(config, gen)
                        openCameraLocked(config, gen)
                    } catch (e: Exception) {
                        Log.e(TAG, "Failed to start stream", e)
                        stopInternalLocked()
                        onError("Kamera/kodlayıcı başlatılamadı: ${e.message ?: e.javaClass.simpleName}")
                    }
                }
            }
            if (delayMs > 0L) {
                cameraHandler.postDelayed(launch, delayMs)
            } else {
                launch.run()
            }
        }
    }

    fun stop() {
        cameraHandler.post {
            synchronized(lock) {
                stopInternalLocked()
            }
        }
    }

    fun release() {
        cameraHandler.post {
            synchronized(lock) {
                previewSurface = null
                stopInternalLocked()
            }
            cameraThread.quitSafely()
            encoderThread.quitSafely()
        }
    }

    fun setZoom(zoomRatio: Float) {
        cameraHandler.post {
            synchronized(lock) {
                val cfg = activeConfig ?: return@post
                currentZoom = zoomRatio.coerceIn(cfg.camera.minZoom, cfg.camera.maxZoom)
                applyRepeatingRequestLocked()
            }
        }
    }

    fun setTorch(enabled: Boolean) {
        cameraHandler.post {
            synchronized(lock) {
                val cfg = activeConfig ?: return@post
                torchEnabled = enabled && cfg.camera.hasFlash
                applyRepeatingRequestLocked()
            }
        }
    }

    fun updateBitrate(bitrateBps: Int) {
        encoderHandler.post {
            val codec = mediaCodec ?: return@post
            try {
                val params = Bundle().apply {
                    putInt(MediaCodec.PARAMETER_KEY_VIDEO_BITRATE, bitrateBps.coerceIn(500_000, 60_000_000))
                }
                codec.setParameters(params)
                activeConfig = activeConfig?.copy(bitrateBps = bitrateBps)
            } catch (e: Exception) {
                Log.w(TAG, "updateBitrate failed", e)
            }
        }
    }

    fun requestKeyFrame() {
        encoderHandler.post {
            val codec = mediaCodec ?: return@post
            try {
                cachedSpsPps?.let { sps ->
                    onEncodedPacket(sps, 0L, MediaCodec.BUFFER_FLAG_CODEC_CONFIG)
                }
                val params = Bundle().apply {
                    putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0)
                }
                codec.setParameters(params)
            } catch (e: Exception) {
                Log.w(TAG, "requestKeyFrame failed", e)
            }
        }
    }

    fun triggerAutoFocus() {
        cameraHandler.post {
            synchronized(lock) {
                val session = captureSession ?: return@post
                val device = cameraDevice ?: return@post
                val cfg = activeConfig ?: return@post
                try {
                    val triggerBuilder = createBaseRequestBuilderLocked(device, cfg)
                    triggerBuilder.set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_AUTO)
                    triggerBuilder.set(CaptureRequest.CONTROL_AF_TRIGGER, CaptureRequest.CONTROL_AF_TRIGGER_START)
                    session.capture(triggerBuilder.build(), null, cameraHandler)

                    cameraHandler.postDelayed({
                        synchronized(lock) {
                            applyRepeatingRequestLocked()
                        }
                    }, 1200L)
                } catch (e: Exception) {
                    Log.w(TAG, "triggerAutoFocus failed", e)
                }
            }
        }
    }

    private fun setupEncoderLocked(config: StreamConfig, gen: Int) {
        val format = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, config.width, config.height).apply {
            setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface)
            setInteger(MediaFormat.KEY_BIT_RATE, config.bitrateBps)
            setInteger(MediaFormat.KEY_FRAME_RATE, config.fps)
            setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 1)
            setInteger(MediaFormat.KEY_PRIORITY, 0)
            if (Build.VERSION.SDK_INT >= 29) {
                setInteger(MediaFormat.KEY_MAX_B_FRAMES, 0)
            }
            if (Build.VERSION.SDK_INT >= 30) {
                setInteger(MediaFormat.KEY_LATENCY, 1)
            }
            setInteger(MediaFormat.KEY_BITRATE_MODE, MediaCodecInfo.EncoderCapabilities.BITRATE_MODE_VBR)
        }

        val codec = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC)
        codec.setCallback(object : MediaCodec.Callback() {
            override fun onInputBufferAvailable(codec: MediaCodec, index: Int) {
                // Surface input mode — unused
            }

            override fun onOutputBufferAvailable(
                codec: MediaCodec,
                index: Int,
                info: MediaCodec.BufferInfo,
            ) {
                if (gen != sessionGeneration) {
                    try {
                        codec.releaseOutputBuffer(index, false)
                    } catch (_: Exception) {
                    }
                    return
                }
                try {
                    val buf = codec.getOutputBuffer(index)
                    if (buf != null && info.size > 0) {
                        buf.position(info.offset)
                        buf.limit(info.offset + info.size)
                        val bytes = ByteArray(info.size)
                        buf.get(bytes)

                        val isConfig = (info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG) != 0
                        val isKey = (info.flags and MediaCodec.BUFFER_FLAG_KEY_FRAME) != 0

                        if (isConfig) {
                            cachedSpsPps = bytes
                            onEncodedPacket(bytes, info.presentationTimeUs, info.flags)
                        } else {
                            if (isKey) {
                                cachedSpsPps?.let { sps ->
                                    if (!startsWithSps(bytes)) {
                                        onEncodedPacket(sps, info.presentationTimeUs, MediaCodec.BUFFER_FLAG_CODEC_CONFIG)
                                    }
                                }
                            }
                            onEncodedPacket(bytes, info.presentationTimeUs, info.flags)
                        }
                    }
                } catch (e: Exception) {
                    Log.w(TAG, "onOutputBufferAvailable error", e)
                } finally {
                    try {
                        codec.releaseOutputBuffer(index, false)
                    } catch (_: Exception) {
                    }
                }
            }

            override fun onError(codec: MediaCodec, e: MediaCodec.CodecException) {
                if (gen != sessionGeneration) return
                Log.e(TAG, "MediaCodec error", e)
                onError("Video kodlayıcı hatası: ${e.diagnosticInfo}")
            }

            override fun onOutputFormatChanged(codec: MediaCodec, format: MediaFormat) {
                if (gen != sessionGeneration) return
                try {
                    val csd0 = format.getByteBuffer("csd-0")
                    val csd1 = format.getByteBuffer("csd-1")
                    if (csd0 != null) {
                        val b0 = ByteArray(csd0.remaining()).also { csd0.duplicate().get(it) }
                        val b1 = if (csd1 != null) ByteArray(csd1.remaining()).also { csd1.duplicate().get(it) } else ByteArray(0)
                        val combined = ByteArray(b0.size + b1.size)
                        System.arraycopy(b0, 0, combined, 0, b0.size)
                        System.arraycopy(b1, 0, combined, b0.size, b1.size)
                        cachedSpsPps = combined
                        onEncodedPacket(combined, 0L, MediaCodec.BUFFER_FLAG_CODEC_CONFIG)
                    }
                } catch (_: Exception) {
                }
            }
        }, encoderHandler)

        try {
            codec.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
        } catch (e: Exception) {
            // Retry with minimal format flags if vendor codec dislikes latency/B-frame hints
            Log.w(TAG, "Retrying MediaCodec configure with minimal format", e)
            val fallback = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, config.width, config.height).apply {
                setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface)
                setInteger(MediaFormat.KEY_BIT_RATE, config.bitrateBps)
                setInteger(MediaFormat.KEY_FRAME_RATE, config.fps)
                setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 1)
            }
            codec.configure(fallback, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
        }

        encoderSurface = codec.createInputSurface()
        codec.start()
        mediaCodec = codec
    }

    @SuppressLint("MissingPermission")
    private fun openCameraLocked(config: StreamConfig, gen: Int) {
        val openId = config.camera.openCameraId
        cameraManager.openCamera(openId, object : CameraDevice.StateCallback() {
            override fun onOpened(camera: CameraDevice) {
                synchronized(lock) {
                    if (gen != sessionGeneration) {
                        camera.close()
                        return
                    }
                    cameraDevice = camera
                    running.set(true)
                    recreateCaptureSessionLocked()
                }
            }

            override fun onDisconnected(camera: CameraDevice) {
                synchronized(lock) {
                    if (gen != sessionGeneration) {
                        camera.close()
                        return
                    }
                    Log.w(TAG, "Camera disconnected")
                    stopInternalLocked()
                    onError("Kamera bağlantısı kesildi")
                }
            }

            override fun onError(camera: CameraDevice, error: Int) {
                synchronized(lock) {
                    if (gen != sessionGeneration) {
                        camera.close()
                        return
                    }
                    Log.e(TAG, "Camera open error: $error")
                    stopInternalLocked()
                    onError("Kamera açılamadı (hata kodu: $error)")
                }
            }
        }, cameraHandler)
    }

    private fun recreateCaptureSessionLocked() {
        val device = cameraDevice ?: return
        val encSurface = encoderSurface ?: return
        val cfg = activeConfig ?: return
        val gen = sessionGeneration

        try {
            captureSession?.close()
        } catch (_: Exception) {
        }
        captureSession = null

        val surfaces = mutableListOf(encSurface)
        val preview = previewSurface
        if (preview != null && preview.isValid) {
            surfaces.add(preview)
        }

        val stateCallback = object : CameraCaptureSession.StateCallback() {
            override fun onConfigured(session: CameraCaptureSession) {
                synchronized(lock) {
                    if (gen != sessionGeneration || cameraDevice !== device) {
                        session.close()
                        return
                    }
                    captureSession = session
                    applyRepeatingRequestLocked()
                    onStarted(cfg)
                }
            }

            override fun onConfigureFailed(session: CameraCaptureSession) {
                synchronized(lock) {
                    if (gen != sessionGeneration) return
                    // If preview surface caused configuration failure (e.g. 4K or physical camera), retry encoder-only!
                    if (surfaces.size > 1) {
                        Log.w(TAG, "CaptureSession configure failed with preview; retrying encoder-only")
                        previewSurface = null
                        recreateCaptureSessionLocked()
                    } else {
                        Log.e(TAG, "CaptureSession configure failed (encoder-only)")
                        stopInternalLocked()
                        onError("Bu çözünürlük/FPS kombinasyonu kamera tarafından reddedildi (${cfg.width}x${cfg.height}@${cfg.fps})")
                    }
                }
            }
        }

        try {
            if (Build.VERSION.SDK_INT >= 28) {
                val configs = surfaces.map { surface ->
                    OutputConfiguration(surface).apply {
                        if (cfg.camera.physicalCameraId != null) {
                            setPhysicalCameraId(cfg.camera.physicalCameraId)
                        }
                    }
                }
                val executor = Executor { command -> cameraHandler.post(command) }
                val sessionConfig = SessionConfiguration(
                    SessionConfiguration.SESSION_REGULAR,
                    configs,
                    executor,
                    stateCallback
                )
                device.createCaptureSession(sessionConfig)
            } else {
                @Suppress("DEPRECATION")
                device.createCaptureSession(surfaces, stateCallback, cameraHandler)
            }
        } catch (e: Exception) {
            Log.e(TAG, "createCaptureSession exception", e)
            onError("Kamera oturumu oluşturulamadı: ${e.message}")
        }
    }

    private fun createBaseRequestBuilderLocked(
        device: CameraDevice,
        cfg: StreamConfig,
    ): CaptureRequest.Builder {
        val builder = device.createCaptureRequest(CameraDevice.TEMPLATE_RECORD)
        encoderSurface?.takeIf { it.isValid }?.let { builder.addTarget(it) }
        previewSurface?.takeIf { it.isValid }?.let { builder.addTarget(it) }

        val fpsRange: Range<Int> = CameraCatalog.selectBestFpsRange(cfg.camera.aeFpsRanges, cfg.fps)
        builder.set(CaptureRequest.CONTROL_MODE, CaptureRequest.CONTROL_MODE_AUTO)
        builder.set(CaptureRequest.CONTROL_AE_MODE, CaptureRequest.CONTROL_AE_MODE_ON)
        builder.set(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE, fpsRange)
        builder.set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_VIDEO)
        builder.set(CaptureRequest.CONTROL_AWB_MODE, CaptureRequest.CONTROL_AWB_MODE_AUTO)
        builder.set(
            CaptureRequest.CONTROL_VIDEO_STABILIZATION_MODE,
            CaptureRequest.CONTROL_VIDEO_STABILIZATION_MODE_ON
        )
        builder.set(
            CaptureRequest.FLASH_MODE,
            if (torchEnabled && cfg.camera.hasFlash) CaptureRequest.FLASH_MODE_TORCH else CaptureRequest.FLASH_MODE_OFF
        )

        if (Build.VERSION.SDK_INT >= 30) {
            builder.set(CaptureRequest.CONTROL_ZOOM_RATIO, currentZoom)
        } else {
            val activeRect = sensorActiveArray
            if (activeRect != null && currentZoom > 1.01f) {
                val cropW = (activeRect.width() / currentZoom).toInt().coerceAtLeast(1)
                val cropH = (activeRect.height() / currentZoom).toInt().coerceAtLeast(1)
                val left = (activeRect.width() - cropW) / 2
                val top = (activeRect.height() - cropH) / 2
                builder.set(CaptureRequest.SCALER_CROP_REGION, Rect(left, top, left + cropW, top + cropH))
            }
        }
        return builder
    }

    private fun applyRepeatingRequestLocked() {
        val session = captureSession ?: return
        val device = cameraDevice ?: return
        val cfg = activeConfig ?: return
        try {
            val builder = createBaseRequestBuilderLocked(device, cfg)
            captureBuilder = builder
            session.setRepeatingRequest(builder.build(), null, cameraHandler)
        } catch (e: Exception) {
            Log.w(TAG, "setRepeatingRequest failed", e)
        }
    }

    private fun stopInternalLocked() {
        sessionGeneration++
        running.set(false)
        activeConfig = null
        captureBuilder = null
        cachedSpsPps = null

        try {
            captureSession?.stopRepeating()
        } catch (_: Exception) {
        }
        try {
            captureSession?.close()
        } catch (_: Exception) {
        }
        captureSession = null

        try {
            cameraDevice?.close()
        } catch (_: Exception) {
        }
        cameraDevice = null

        try {
            mediaCodec?.stop()
        } catch (_: Exception) {
        }
        try {
            mediaCodec?.release()
        } catch (_: Exception) {
        }
        mediaCodec = null

        try {
            encoderSurface?.release()
        } catch (_: Exception) {
        }
        encoderSurface = null
    }

    private fun startsWithSps(data: ByteArray): Boolean {
        if (data.size < 5) return false
        val nalOffset = when {
            data[0] == 0.toByte() && data[1] == 0.toByte() && data[2] == 0.toByte() && data[3] == 1.toByte() -> 4
            data[0] == 0.toByte() && data[1] == 0.toByte() && data[2] == 1.toByte() -> 3
            else -> return false
        }
        val nalType = data[nalOffset].toInt() and 0x1F
        return nalType == 7 // SPS
    }
}
