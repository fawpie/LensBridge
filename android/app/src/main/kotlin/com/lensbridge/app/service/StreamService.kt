package com.lensbridge.app.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.MediaCodec
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.util.Log
import android.view.Surface
import androidx.core.app.NotificationCompat
import com.lensbridge.app.MainActivity
import com.lensbridge.app.camera.CameraCatalog
import com.lensbridge.app.camera.CameraDescriptor
import com.lensbridge.app.camera.CameraStreamEngine
import com.lensbridge.app.camera.StreamConfig
import com.lensbridge.app.net.Protocol
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedInputStream
import java.io.BufferedOutputStream
import java.io.DataInputStream
import java.io.DataOutputStream
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicLong

data class ServiceUiState(
    val serverRunning: Boolean = false,
    val clientConnected: Boolean = false,
    val clientAddress: String = "",
    val streaming: Boolean = false,
    val cameras: List<CameraDescriptor> = emptyList(),
    val activeCameraId: String? = null,
    val activeCameraLabel: String = "",
    val width: Int = 0,
    val height: Int = 0,
    val fps: Int = 0,
    val bitrateBps: Int = 8_000_000,
    val actualFps: Double = 0.0,
    val actualMbps: Double = 0.0,
    val torchEnabled: Boolean = false,
    val zoom: Float = 1.0f,
    val wifiIp: String = "",
    val port: Int = Protocol.DEFAULT_PORT,
    val lastError: String? = null,
)

object StreamStateHolder {
    private val _state = MutableStateFlow(ServiceUiState())
    val state: StateFlow<ServiceUiState> = _state.asStateFlow()

    @Volatile
    internal var serviceRef: StreamService? = null

    @Volatile
    internal var pendingPreviewSurface: Surface? = null

    internal fun update(transform: (ServiceUiState) -> ServiceUiState) {
        _state.update(transform)
    }

    fun setPreviewSurface(surface: Surface?) {
        pendingPreviewSurface = surface
        serviceRef?.attachPreviewSurface(surface)
    }

    fun selectCameraFromPhone(cameraId: String) {
        serviceRef?.switchCameraFromPhone(cameraId)
    }

    fun toggleTorchFromPhone() {
        serviceRef?.toggleTorchFromPhone()
    }

    fun clearError() {
        _state.update { it.copy(lastError = null) }
    }
}

class StreamService : Service() {
    companion object {
        private const val TAG = "StreamService"
        private const val CHANNEL_ID = "lensbridge_stream"
        private const val NOTIF_ID = 1001

        const val ACTION_START = "com.lensbridge.app.ACTION_START"
        const val ACTION_STOP = "com.lensbridge.app.ACTION_STOP"

        fun startService(context: Context) {
            val intent = Intent(context, StreamService::class.java).apply { action = ACTION_START }
            if (Build.VERSION.SDK_INT >= 26) {
                context.startForegroundService(intent)
            } else {
                context.startService(intent)
            }
        }

        fun stopService(context: Context) {
            val intent = Intent(context, StreamService::class.java).apply { action = ACTION_STOP }
            context.startService(intent)
        }
    }

    private data class OutboundPacket(
        val type: Byte,
        val payload: ByteArray,
        val isCritical: Boolean,
    )

    private var wakeLock: PowerManager.WakeLock? = null
    private var cameras: List<CameraDescriptor> = emptyList()
    private var engine: CameraStreamEngine? = null

    private val running = AtomicBoolean(false)
    private var serverSocket: ServerSocket? = null
    private var acceptThread: Thread? = null

    @Volatile
    private var activeClientSocket: Socket? = null
    private val outboundQueue = ArrayBlockingQueue<OutboundPacket>(8)

    private val frameCounter = AtomicLong(0)
    private val byteCounter = AtomicLong(0)
    private var lastStatsMs = System.currentTimeMillis()
    private var lastConfig: StreamConfig? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        StreamStateHolder.serviceRef = this
        createNotificationChannel()
        cameras = CameraCatalog.discover(this)
        val wifiIp = Protocol.getLocalWifiIpv4().orEmpty()
        StreamStateHolder.update {
            it.copy(
                cameras = cameras,
                wifiIp = wifiIp,
                port = Protocol.DEFAULT_PORT,
            )
        }

        engine = CameraStreamEngine(
            context = this,
            onEncodedPacket = { data, ptsUs, flags ->
                handleEncodedPacket(data, ptsUs, flags)
            },
            onStarted = { cfg ->
                lastConfig = cfg
                StreamStateHolder.update {
                    it.copy(
                        streaming = true,
                        activeCameraId = cfg.camera.id,
                        activeCameraLabel = cfg.camera.label,
                        width = cfg.width,
                        height = cfg.height,
                        fps = cfg.fps,
                        bitrateBps = cfg.bitrateBps,
                        zoom = 1.0f.coerceIn(cfg.camera.minZoom, cfg.camera.maxZoom),
                        torchEnabled = false,
                        lastError = null,
                    )
                }
                updateNotification("Yayında: ${cfg.width}x${cfg.height} @ ${cfg.fps} FPS")
                sendControlEvent(
                    JSONObject().apply {
                        put("event", "stream_started")
                        put("cameraId", cfg.camera.id)
                        put("cameraLabel", cfg.camera.label)
                        put("facing", cfg.camera.facing)
                        put("sensorOrientation", cfg.camera.sensorOrientation)
                        put("width", cfg.width)
                        put("height", cfg.height)
                        put("fps", cfg.fps)
                        put("bitrate", cfg.bitrateBps)
                        put("hasFlash", cfg.camera.hasFlash)
                        put("minZoom", cfg.camera.minZoom)
                        put("maxZoom", cfg.camera.maxZoom)
                    }
                )
            },
            onError = { msg ->
                Log.e(TAG, "Stream engine error: $msg")
                StreamStateHolder.update {
                    it.copy(streaming = false, lastError = msg, actualFps = 0.0, actualMbps = 0.0)
                }
                updateNotification("Hata: $msg")
                sendControlEvent(
                    JSONObject().apply {
                        put("event", "error")
                        put("message", msg)
                    }
                )
            }
        )
        StreamStateHolder.pendingPreviewSurface?.let { engine?.setPreviewSurface(it) }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            stopAll()
            stopSelf()
            return START_NOT_STICKY
        }

        startForegroundWithCameraType("PC bağlantısı bekleniyor (Port ${Protocol.DEFAULT_PORT})")
        acquireWakeLock()
        startServerIfNeeded()
        return START_STICKY
    }

    override fun onDestroy() {
        stopAll()
        engine?.release()
        engine = null
        if (StreamStateHolder.serviceRef === this) {
            StreamStateHolder.serviceRef = null
        }
        super.onDestroy()
    }

    internal fun attachPreviewSurface(surface: Surface?) {
        engine?.setPreviewSurface(surface)
    }

    internal fun switchCameraFromPhone(cameraId: String) {
        val cam = cameras.firstOrNull { it.id == cameraId } ?: return
        val current = lastConfig
        val targetRes = cam.resolutions.firstOrNull { it.width == current?.width && it.height == current.height }
            ?: cam.resolutions.firstOrNull { it.width == 1920 && it.height == 1080 }
            ?: cam.resolutions.firstOrNull { it.width == 1280 && it.height == 720 }
            ?: cam.resolutions.first()
        val targetFps = if (current != null && current.fps in targetRes.supportedFps) {
            current.fps
        } else {
            if (30 in targetRes.supportedFps) 30 else targetRes.supportedFps.maxOrNull() ?: 30
        }
        val bitrate = current?.bitrateBps ?: defaultBitrateFor(targetRes.width, targetRes.height, targetFps)
        engine?.start(StreamConfig(cam, targetRes.width, targetRes.height, targetFps, bitrate))
    }

    internal fun toggleTorchFromPhone() {
        val next = !StreamStateHolder.state.value.torchEnabled
        engine?.setTorch(next)
        StreamStateHolder.update { it.copy(torchEnabled = next) }
        sendControlEvent(JSONObject().apply {
            put("event", "torch_changed")
            put("enabled", next)
        })
    }

    private fun startServerIfNeeded() {
        if (running.getAndSet(true)) return
        val wifiIp = Protocol.getLocalWifiIpv4().orEmpty()
        StreamStateHolder.update { it.copy(serverRunning = true, wifiIp = wifiIp, lastError = null) }

        acceptThread = Thread({
            try {
                val ss = ServerSocket().apply {
                    reuseAddress = true
                    bind(InetSocketAddress("0.0.0.0", Protocol.DEFAULT_PORT))
                }
                serverSocket = ss
                Log.i(TAG, "TCP server listening on port ${Protocol.DEFAULT_PORT}")

                while (running.get()) {
                    val client = try {
                        ss.accept()
                    } catch (_: Exception) {
                        if (!running.get()) break
                        continue
                    }
                    handleClientConnection(client)
                }
            } catch (e: Exception) {
                if (running.get()) {
                    Log.e(TAG, "Server error", e)
                    StreamStateHolder.update { it.copy(lastError = "Sunucu hatası: ${e.message}") }
                }
            } finally {
                StreamStateHolder.update {
                    it.copy(serverRunning = false, clientConnected = false, clientAddress = "")
                }
            }
        }, "LensBridge-Server").apply { start() }
    }

    private fun handleClientConnection(socket: Socket) {
        // Close any previous client cleanly
        try {
            activeClientSocket?.close()
        } catch (_: Exception) {
        }
        activeClientSocket = socket
        outboundQueue.clear()

        try {
            socket.tcpNoDelay = true
            socket.sendBufferSize = 256 * 1024
            socket.soTimeout = 0
        } catch (_: Exception) {
        }

        val remoteAddr = socket.inetAddress?.hostAddress ?: "PC"
        Log.i(TAG, "Client connected: $remoteAddr")
        StreamStateHolder.update {
            it.copy(
                clientConnected = true,
                clientAddress = remoteAddr,
                wifiIp = Protocol.getLocalWifiIpv4().orEmpty(),
                lastError = null,
            )
        }
        updateNotification("PC bağlandı ($remoteAddr)")

        val writerAlive = AtomicBoolean(true)
        val outStream = DataOutputStream(BufferedOutputStream(socket.getOutputStream(), 65536))
        val inStream = DataInputStream(BufferedInputStream(socket.getInputStream(), 65536))

        val writerThread = Thread({
            try {
                while (writerAlive.get() && running.get() && !socket.isClosed) {
                    val pkt = outboundQueue.take()
                    Protocol.writeFrame(outStream, pkt.type, pkt.payload)
                }
            } catch (_: Exception) {
                // Socket closed or broken pipe
            } finally {
                writerAlive.set(false)
                try {
                    socket.close()
                } catch (_: Exception) {
                }
            }
        }, "LensBridge-Writer").apply { start() }

        // Immediately send capabilities upon connect
        sendCapabilities()

        try {
            while (running.get() && !socket.isClosed) {
                val frame = Protocol.readFrame(inStream)
                when (frame.type) {
                    Protocol.TYPE_CONTROL -> {
                        val jsonStr = String(frame.payload, Charsets.UTF_8)
                        handleControlCommand(jsonStr)
                    }
                    Protocol.TYPE_PING -> {
                        enqueueOutbound(Protocol.TYPE_PONG, frame.payload, isCritical = true)
                    }
                }
            }
        } catch (e: Exception) {
            Log.i(TAG, "Client disconnected: ${e.message}")
        } finally {
            writerAlive.set(false)
            writerThread.interrupt()
            try {
                socket.close()
            } catch (_: Exception) {
            }
            if (activeClientSocket === socket) {
                activeClientSocket = null
                engine?.stop()
                StreamStateHolder.update {
                    it.copy(
                        clientConnected = false,
                        clientAddress = "",
                        streaming = false,
                        actualFps = 0.0,
                        actualMbps = 0.0,
                    )
                }
                if (running.get()) {
                    updateNotification("PC bağlantısı bekleniyor (Port ${Protocol.DEFAULT_PORT})")
                }
            }
        }
    }

    private fun handleControlCommand(jsonStr: String) {
        try {
            val obj = JSONObject(jsonStr)
            when (obj.optString("cmd")) {
                "get_capabilities" -> {
                    cameras = CameraCatalog.discover(this)
                    StreamStateHolder.update { it.copy(cameras = cameras) }
                    sendCapabilities()
                }
                "start_stream" -> {
                    val camId = obj.optString("cameraId", cameras.firstOrNull()?.id ?: "0")
                    val cam = cameras.firstOrNull { it.id == camId } ?: cameras.firstOrNull()
                    if (cam == null) {
                        sendControlEvent(JSONObject().apply {
                            put("event", "error")
                            put("message", "Kullanılabilir kamera bulunamadı")
                        })
                        return
                    }
                    val reqW = obj.optInt("width", 1920)
                    val reqH = obj.optInt("height", 1080)
                    val res = cam.resolutions.firstOrNull { it.width == reqW && it.height == reqH }
                        ?: cam.resolutions.minByOrNull {
                            kotlin.math.abs(it.width * it.height - reqW * reqH)
                        }
                        ?: cam.resolutions.first()

                    val reqFps = obj.optInt("fps", 30)
                    val fps = if (reqFps in res.supportedFps) {
                        reqFps
                    } else {
                        res.supportedFps.minByOrNull { kotlin.math.abs(it - reqFps) } ?: 30
                    }

                    val bitrate = obj.optInt("bitrate", defaultBitrateFor(res.width, res.height, fps))
                        .coerceIn(1_000_000, 50_000_000)

                    engine?.start(StreamConfig(cam, res.width, res.height, fps, bitrate))
                }
                "stop_stream" -> {
                    engine?.stop()
                    StreamStateHolder.update {
                        it.copy(streaming = false, actualFps = 0.0, actualMbps = 0.0)
                    }
                    updateNotification("PC bağlı · Yayın durduruldu")
                    sendControlEvent(JSONObject().apply { put("event", "stream_stopped") })
                }
                "set_zoom" -> {
                    val z = obj.optDouble("zoom", 1.0).toFloat()
                    engine?.setZoom(z)
                    StreamStateHolder.update { it.copy(zoom = z) }
                }
                "set_torch" -> {
                    val enabled = obj.optBoolean("enabled", false)
                    engine?.setTorch(enabled)
                    StreamStateHolder.update { it.copy(torchEnabled = enabled) }
                }
                "set_bitrate" -> {
                    val bps = obj.optInt("bitrate", 8_000_000)
                    engine?.updateBitrate(bps)
                    StreamStateHolder.update { it.copy(bitrateBps = bps) }
                }
                "trigger_af" -> {
                    engine?.triggerAutoFocus()
                }
                "request_keyframe" -> {
                    engine?.requestKeyFrame()
                }
            }
        } catch (e: Exception) {
            Log.e(TAG, "Invalid control command: $jsonStr", e)
        }
    }

    private fun handleEncodedPacket(data: ByteArray, ptsUs: Long, flags: Int) {
        if (activeClientSocket == null) return
        val isConfig = (flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG) != 0
        val isKey = (flags and MediaCodec.BUFFER_FLAG_KEY_FRAME) != 0
        val payload = Protocol.packVideoPayload(ptsUs, flags, data)
        enqueueOutbound(Protocol.TYPE_VIDEO, payload, isCritical = isConfig || isKey)

        if (!isConfig) {
            val frames = frameCounter.incrementAndGet()
            val bytes = byteCounter.addAndGet(data.size.toLong())
            val now = System.currentTimeMillis()
            val dt = now - lastStatsMs
            if (dt >= 1000L) {
                val fps = frames * 1000.0 / dt
                val mbps = (bytes * 8.0) / (dt * 1000.0)
                frameCounter.set(0)
                byteCounter.set(0)
                lastStatsMs = now
                StreamStateHolder.update { it.copy(actualFps = fps, actualMbps = mbps) }
            }
        }
    }

    private fun sendCapabilities() {
        val state = StreamStateHolder.state.value
        val obj = JSONObject().apply {
            put("event", "capabilities")
            put("deviceModel", "${Build.MANUFACTURER} ${Build.MODEL}")
            put("androidVersion", Build.VERSION.RELEASE)
            put("wifiIp", Protocol.getLocalWifiIpv4().orEmpty())
            put("port", Protocol.DEFAULT_PORT)
            put("streaming", state.streaming)
            put("activeCameraId", state.activeCameraId ?: JSONObject.NULL)
            put("cameras", JSONArray().apply {
                cameras.forEach { put(it.toJson()) }
            })
        }
        sendControlEvent(obj)
    }

    private fun sendControlEvent(obj: JSONObject) {
        if (activeClientSocket == null) return
        enqueueOutbound(Protocol.TYPE_CONTROL, obj.toString().toByteArray(Charsets.UTF_8), isCritical = true)
    }

    private fun enqueueOutbound(type: Byte, payload: ByteArray, isCritical: Boolean) {
        val pkt = OutboundPacket(type, payload, isCritical)
        if (outboundQueue.offer(pkt)) return

        // Queue full -> drop oldest non-critical video frame to keep latency ultra-low
        if (isCritical) {
            outboundQueue.poll()
            outboundQueue.offer(pkt)
        } else {
            val removed = outboundQueue.removeIf { !it.isCritical }
            if (removed) {
                outboundQueue.offer(pkt)
            }
        }
    }

    private fun stopAll() {
        running.set(false)
        engine?.stop()
        try {
            activeClientSocket?.close()
        } catch (_: Exception) {
        }
        activeClientSocket = null
        try {
            serverSocket?.close()
        } catch (_: Exception) {
        }
        serverSocket = null
        acceptThread?.interrupt()
        acceptThread = null
        releaseWakeLock()
        StreamStateHolder.update {
            it.copy(
                serverRunning = false,
                clientConnected = false,
                clientAddress = "",
                streaming = false,
                actualFps = 0.0,
                actualMbps = 0.0,
            )
        }
    }

    private fun defaultBitrateFor(w: Int, h: Int, fps: Int): Int {
        val pixels = w.toLong() * h.toLong()
        val base = when {
            pixels >= 3840L * 2160L -> 20_000_000
            pixels >= 2560L * 1440L -> 14_000_000
            pixels >= 1920L * 1080L -> 8_000_000
            pixels >= 1280L * 720L -> 5_000_000
            else -> 2_500_000
        }
        return if (fps >= 50) (base * 1.4).toInt() else base
    }

    private fun acquireWakeLock() {
        if (wakeLock?.isHeld == true) return
        val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
        wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "LensBridge::StreamWakeLock").apply {
            setReferenceCounted(false)
            acquire(6 * 60 * 60 * 1000L) // up to 6 hours
        }
    }

    private fun releaseWakeLock() {
        try {
            if (wakeLock?.isHeld == true) wakeLock?.release()
        } catch (_: Exception) {
        }
        wakeLock = null
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= 26) {
            val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            val ch = NotificationChannel(
                CHANNEL_ID,
                "LensBridge Kamera Yayını",
                NotificationManager.IMPORTANCE_LOW
            ).apply {
                description = "Telefon kamerasını PC'ye aktarırken aktif bildirim"
            }
            nm.createNotificationChannel(ch)
        }
    }

    private fun buildNotification(statusText: String): Notification {
        val openIntent = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val stopIntent = PendingIntent.getService(
            this,
            1,
            Intent(this, StreamService::class.java).apply { action = ACTION_STOP },
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.presence_video_online)
            .setContentTitle("LensBridge Aktif")
            .setContentText(statusText)
            .setOngoing(true)
            .setContentIntent(openIntent)
            .addAction(android.R.drawable.ic_media_pause, "Durdur", stopIntent)
            .build()
    }

    private fun startForegroundWithCameraType(statusText: String) {
        val notification = buildNotification(statusText)
        if (Build.VERSION.SDK_INT >= 30) {
            startForeground(NOTIF_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA)
        } else {
            startForeground(NOTIF_ID, notification)
        }
    }

    private fun updateNotification(statusText: String) {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.notify(NOTIF_ID, buildNotification(statusText))
    }
}
