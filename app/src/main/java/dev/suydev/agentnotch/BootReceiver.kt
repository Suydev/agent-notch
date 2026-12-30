package dev.suydev.agentnotch

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.provider.Settings

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent?) {
        val prefs = AppPrefs(context)
        if (!prefs.overlayEnabled) return
        if (!Settings.canDrawOverlays(context)) return
        try {
            AgentOverlayService.start(context)
        } catch (_: Exception) {
            // Boot restrictions or OEM policy; user can start from the app.
        }
    }
}
