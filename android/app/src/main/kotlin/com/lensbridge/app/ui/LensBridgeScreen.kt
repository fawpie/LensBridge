package com.lensbridge.app.ui

import android.view.SurfaceHolder
import android.view.SurfaceView
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import com.lensbridge.app.service.ServiceUiState
import com.lensbridge.app.service.StreamStateHolder

private val BgObsidian = Color(0xFF09090B)
private val CardCharcoal = Color(0xFF111113)
private val ControlGraphite = Color(0xFF18181B)
private val HairlineBorder = Color(0xFF242429)
private val InkPrimary = Color(0xFFF4F4F5)
private val InkSecondary = Color(0xFFA1A1AA)
private val InkMuted = Color(0xFF71717A)
private val SubtleDangerBg = Color(0xFF1A1213)
private val SubtleDangerBorder = Color(0xFF452427)
private val SubtleDangerInk = Color(0xFFE5A5A8)

@Composable
fun LensBridgeScreen(
    state: ServiceUiState,
    hasCameraPermission: Boolean,
    onRequestPermission: () -> Unit,
    onStartServer: () -> Unit,
    onStopServer: () -> Unit,
    onBlackoutChanged: (Boolean) -> Unit,
) {
    var blackoutMode by remember { mutableStateOf(false) }

    if (blackoutMode) {
        DisposableEffect(Unit) {
            StreamStateHolder.setPreviewSurface(null)
            onBlackoutChanged(true)
            onDispose {
                onBlackoutChanged(false)
            }
        }
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(Color.Black)
                .clickable { blackoutMode = false },
            contentAlignment = Alignment.Center
        ) {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Text(
                    text = if (state.streaming) "● YAYINDA" else "BEKLEMEDE",
                    color = if (state.streaming) Color(0xFF52525B) else Color(0xFF3F3F46),
                    fontSize = 13.sp,
                    fontWeight = FontWeight.SemiBold,
                    letterSpacing = 1.2.sp,
                )
                Spacer(Modifier.height(8.dp))
                if (state.streaming) {
                    Text(
                        text = "${state.width}×${state.height} · ${String.format("%.0f", state.actualFps)} FPS",
                        color = Color(0xFF3F3F46),
                        fontSize = 12.sp,
                        fontFamily = FontFamily.Monospace,
                    )
                }
                Spacer(Modifier.height(24.dp))
                Text(
                    text = "Ekranı açmak için dokunun",
                    color = Color(0xFF27272A),
                    fontSize = 11.sp,
                )
            }
        }
        return
    }

    Surface(
        modifier = Modifier.fillMaxSize(),
        color = BgObsidian,
        contentColor = InkPrimary,
    ) {
        if (!hasCameraPermission) {
            PermissionGate(onRequestPermission = onRequestPermission)
            return@Surface
        }

        Column(
            modifier = Modifier
                .fillMaxSize()
                .statusBarsPadding()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp, vertical = 14.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            // Minimalist Monochrome Header
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    LensBridgeMark(modifier = Modifier.size(30.dp))
                    Spacer(Modifier.width(10.dp))
                    Column {
                        Text(
                            text = "LensBridge",
                            fontSize = 20.sp,
                            fontWeight = FontWeight.Bold,
                            color = InkPrimary,
                            letterSpacing = 0.2.sp,
                        )
                        Text(
                            text = "PC Kamera Köprüsü · v1.0.0",
                            fontSize = 11.sp,
                            color = InkMuted,
                        )
                    }
                }

                StatusPill(
                    text = when {
                        state.streaming -> "YAYINDA"
                        state.clientConnected -> "PC BAĞLI"
                        state.serverRunning -> "HAZIR"
                        else -> "KAPALI"
                    },
                    active = state.streaming || state.clientConnected,
                )
            }

            // Live Camera Preview
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .aspectRatio(16f / 9f)
                    .clip(RoundedCornerShape(12.dp))
                    .background(Color(0xFF050506))
                    .border(1.dp, HairlineBorder, RoundedCornerShape(12.dp)),
                contentAlignment = Alignment.Center,
            ) {
                CameraPreviewSurface()

                if (!state.streaming) {
                    Box(
                        modifier = Modifier
                            .fillMaxSize()
                            .background(Color(0xD809090B)),
                        contentAlignment = Alignment.Center,
                    ) {
                        Column(
                            horizontalAlignment = Alignment.CenterHorizontally,
                            modifier = Modifier.padding(18.dp)
                        ) {
                            Text(
                                text = if (state.clientConnected) {
                                    "PC bağlandı · Yayın bekleniyor"
                                } else if (state.serverRunning) {
                                    "PC uygulamasından bağlanın"
                                } else {
                                    "Sunucu kapalı"
                                },
                                color = InkPrimary,
                                fontSize = 14.sp,
                                fontWeight = FontWeight.Medium,
                            )
                            Spacer(Modifier.height(6.dp))
                            Text(
                                text = "Kamera, çözünürlük, FPS ve renk ayarları masaüstü uygulamasından kontrol edilir.",
                                color = InkMuted,
                                fontSize = 11.5.sp,
                                textAlign = TextAlign.Center,
                            )
                        }
                    }
                } else {
                    Row(
                        modifier = Modifier
                            .align(Alignment.TopStart)
                            .padding(10.dp)
                            .clip(RoundedCornerShape(6.dp))
                            .background(Color(0xCC09090B))
                            .border(1.dp, HairlineBorder, RoundedCornerShape(6.dp))
                            .padding(horizontal = 9.dp, vertical = 4.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(7.dp),
                    ) {
                        Box(
                            modifier = Modifier
                                .size(6.dp)
                                .clip(CircleShape)
                                .background(InkPrimary)
                        )
                        Text(
                            text = "${state.width}×${state.height} · ${String.format("%.1f", state.actualFps)} FPS · ${String.format("%.1f", state.actualMbps)} Mbps",
                            color = InkPrimary,
                            fontSize = 11.sp,
                            fontFamily = FontFamily.Monospace,
                        )
                    }
                }
            }

            if (!state.lastError.isNullOrBlank()) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(10.dp))
                        .background(SubtleDangerBg)
                        .border(1.dp, SubtleDangerBorder, RoundedCornerShape(10.dp))
                        .padding(12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = state.lastError,
                        color = SubtleDangerInk,
                        fontSize = 12.sp,
                        modifier = Modifier.weight(1f),
                    )
                    Text(
                        text = "Kapat",
                        color = InkPrimary,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.SemiBold,
                        modifier = Modifier
                            .padding(start = 10.dp)
                            .clickable { StreamStateHolder.clearError() }
                    )
                }
            }

            InfoCard(title = "BAĞLANTI BİLGİLERİ") {
                InfoRow("USB (ADB)", "Port ${state.port} · Otomatik")
                InfoRow(
                    "Wi-Fi Adresi",
                    if (state.wifiIp.isNotEmpty()) "${state.wifiIp}:${state.port}" else "Bağlı değil"
                )
                InfoRow(
                    "Aktif Lens",
                    state.activeCameraLabel.ifEmpty { "${state.cameras.size} lens hazır" }
                )
                if (state.clientConnected) {
                    InfoRow("Bağlı PC", state.clientAddress)
                }
            }

            if (state.cameras.isNotEmpty() && state.streaming) {
                InfoCard(title = "HIZLI LENS DEĞİŞTİR") {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        state.cameras.forEach { cam ->
                            val selected = cam.id == state.activeCameraId
                            FilterChip(
                                selected = selected,
                                onClick = { StreamStateHolder.selectCameraFromPhone(cam.id) },
                                label = { Text(text = cam.label, fontSize = 12.sp) },
                                colors = FilterChipDefaults.filterChipColors(
                                    selectedContainerColor = InkPrimary,
                                    selectedLabelColor = BgObsidian,
                                    containerColor = ControlGraphite,
                                    labelColor = InkSecondary,
                                )
                            )
                        }
                    }
                }
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Button(
                    onClick = { blackoutMode = true },
                    modifier = Modifier.weight(1f).height(46.dp),
                    shape = RoundedCornerShape(9.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = ControlGraphite),
                ) {
                    Text("Ekranı Karart", color = InkPrimary, fontWeight = FontWeight.Medium)
                }

                if (state.streaming) {
                    Button(
                        onClick = { StreamStateHolder.toggleTorchFromPhone() },
                        modifier = Modifier.weight(1f).height(46.dp),
                        shape = RoundedCornerShape(9.dp),
                        colors = ButtonDefaults.buttonColors(
                            containerColor = if (state.torchEnabled) InkPrimary else ControlGraphite
                        ),
                    ) {
                        Text(
                            text = if (state.torchEnabled) "Flaş: Açık" else "Flaş: Kapalı",
                            color = if (state.torchEnabled) BgObsidian else InkPrimary,
                            fontWeight = FontWeight.Medium,
                        )
                    }
                }
            }

            if (state.serverRunning) {
                OutlinedButton(
                    onClick = onStopServer,
                    modifier = Modifier.fillMaxWidth().height(46.dp),
                    shape = RoundedCornerShape(9.dp),
                    colors = ButtonDefaults.outlinedButtonColors(
                        containerColor = SubtleDangerBg,
                        contentColor = SubtleDangerInk,
                    ),
                ) {
                    Text("Sunucuyu Durdur", fontWeight = FontWeight.SemiBold)
                }
            } else {
                Button(
                    onClick = onStartServer,
                    modifier = Modifier.fillMaxWidth().height(46.dp),
                    shape = RoundedCornerShape(9.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = InkPrimary),
                ) {
                    Text("Sunucuyu Başlat", color = BgObsidian, fontWeight = FontWeight.Bold)
                }
            }
        }
    }
}

@Composable
private fun LensBridgeMark(modifier: Modifier = Modifier) {
    Canvas(modifier = modifier) {
        val c = Offset(size.width / 2f, size.height / 2f)
        val rOuter = size.minDimension * 0.34f
        val rInner = size.minDimension * 0.20f
        val rCore = size.minDimension * 0.085f
        drawCircle(color = InkPrimary, radius = rOuter, center = c, style = Stroke(width = size.minDimension * 0.07f))
        drawCircle(color = InkMuted, radius = rInner, center = c, style = Stroke(width = size.minDimension * 0.035f))
        drawLine(
            color = InkSecondary,
            start = Offset(size.width * 0.05f, c.y),
            end = Offset(size.width * 0.16f, c.y),
            strokeWidth = size.minDimension * 0.055f,
            cap = StrokeCap.Round
        )
        drawLine(
            color = InkSecondary,
            start = Offset(size.width * 0.84f, c.y),
            end = Offset(size.width * 0.95f, c.y),
            strokeWidth = size.minDimension * 0.055f,
            cap = StrokeCap.Round
        )
        drawCircle(color = InkPrimary, radius = rCore, center = c)
    }
}

@Composable
private fun CameraPreviewSurface() {
    DisposableEffect(Unit) {
        onDispose {
            StreamStateHolder.setPreviewSurface(null)
        }
    }
    AndroidView(
        modifier = Modifier.fillMaxSize(),
        factory = { ctx ->
            SurfaceView(ctx).apply {
                holder.addCallback(object : SurfaceHolder.Callback {
                    override fun surfaceCreated(holder: SurfaceHolder) {
                        StreamStateHolder.setPreviewSurface(holder.surface)
                    }
                    override fun surfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) {
                        StreamStateHolder.setPreviewSurface(holder.surface)
                    }
                    override fun surfaceDestroyed(holder: SurfaceHolder) {
                        StreamStateHolder.setPreviewSurface(null)
                    }
                })
            }
        }
    )
}

@Composable
private fun PermissionGate(onRequestPermission: () -> Unit) {
    Column(
        modifier = Modifier.fillMaxSize().padding(28.dp),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        LensBridgeMark(modifier = Modifier.size(52.dp))
        Spacer(Modifier.height(16.dp))
        Text(
            text = "Kamera İzni Gerekli",
            style = MaterialTheme.typography.headlineSmall,
            color = InkPrimary,
            fontWeight = FontWeight.Bold,
        )
        Spacer(Modifier.height(8.dp))
        Text(
            text = "Telefonunuzu PC kamerası olarak kullanmak için kamera erişimine izin vermeniz gerekir.",
            color = InkMuted,
            textAlign = TextAlign.Center,
            fontSize = 13.5.sp,
        )
        Spacer(Modifier.height(22.dp))
        Button(
            onClick = onRequestPermission,
            shape = RoundedCornerShape(9.dp),
            colors = ButtonDefaults.buttonColors(containerColor = InkPrimary),
        ) {
            Text("İzin Ver", color = BgObsidian, fontWeight = FontWeight.Bold)
        }
    }
}

@Composable
private fun StatusPill(text: String, active: Boolean) {
    Row(
        modifier = Modifier
            .clip(RoundedCornerShape(6.dp))
            .background(if (active) Color(0xFF1C1C20) else CardCharcoal)
            .border(1.dp, if (active) Color(0xFF52525B) else HairlineBorder, RoundedCornerShape(6.dp))
            .padding(horizontal = 10.dp, vertical = 5.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            modifier = Modifier
                .size(6.dp)
                .clip(CircleShape)
                .background(if (active) InkPrimary else InkMuted)
        )
        Spacer(Modifier.width(7.dp))
        Text(
            text = text,
            color = if (active) InkPrimary else InkSecondary,
            fontSize = 10.5.sp,
            fontWeight = FontWeight.SemiBold,
            letterSpacing = 0.8.sp,
        )
    }
}

@Composable
private fun InfoCard(title: String, content: @Composable () -> Unit) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(10.dp))
            .background(CardCharcoal)
            .border(1.dp, HairlineBorder, RoundedCornerShape(10.dp))
            .padding(14.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Text(
            text = title,
            color = InkMuted,
            fontSize = 10.5.sp,
            fontWeight = FontWeight.Bold,
            letterSpacing = 0.9.sp,
        )
        content()
    }
}

@Composable
private fun InfoRow(label: String, value: String) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(text = label, color = InkMuted, fontSize = 12.5.sp)
        Text(
            text = value,
            color = InkPrimary,
            fontSize = 12.5.sp,
            fontFamily = FontFamily.Monospace,
            textAlign = TextAlign.End,
            modifier = Modifier.padding(start = 12.dp),
        )
    }
}
