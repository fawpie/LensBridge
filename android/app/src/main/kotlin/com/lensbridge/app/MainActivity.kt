package com.lensbridge.app

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.content.ContextCompat
import com.lensbridge.app.service.StreamService
import com.lensbridge.app.service.StreamStateHolder
import com.lensbridge.app.ui.LensBridgeScreen
import com.lensbridge.app.ui.theme.LensBridgeTheme

class MainActivity : ComponentActivity() {
    private var hasCameraPermission by mutableStateOf(false)

    private val permissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { results ->
        hasCameraPermission = results[Manifest.permission.CAMERA] == true || checkCameraPerm()
        if (hasCameraPermission) {
            StreamService.startService(this)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        hasCameraPermission = checkCameraPerm()
        if (hasCameraPermission) {
            StreamService.startService(this)
        } else {
            requestNeededPermissions()
        }

        setContent {
            LensBridgeTheme {
                val uiState by StreamStateHolder.state.collectAsState()
                LensBridgeScreen(
                    state = uiState,
                    hasCameraPermission = hasCameraPermission,
                    onRequestPermission = { requestNeededPermissions() },
                    onStartServer = { StreamService.startService(this) },
                    onStopServer = { StreamService.stopService(this) },
                    onBlackoutChanged = { isBlackout ->
                        val lp = window.attributes
                        lp.screenBrightness = if (isBlackout) 0.01f else WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE
                        window.attributes = lp
                    }
                )
            }
        }
    }

    override fun onResume() {
        super.onResume()
        hasCameraPermission = checkCameraPerm()
        if (hasCameraPermission && !StreamStateHolder.state.value.serverRunning) {
            StreamService.startService(this)
        }
    }

    private fun checkCameraPerm(): Boolean {
        return ContextCompat.checkSelfPermission(
            this,
            Manifest.permission.CAMERA
        ) == PackageManager.PERMISSION_GRANTED
    }

    private fun requestNeededPermissions() {
        val perms = mutableListOf(Manifest.permission.CAMERA)
        if (Build.VERSION.SDK_INT >= 33) {
            perms.add(Manifest.permission.POST_NOTIFICATIONS)
        }
        permissionLauncher.launch(perms.toTypedArray())
    }
}
