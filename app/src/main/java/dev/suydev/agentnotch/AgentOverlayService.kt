package dev.suydev.agentnotch

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.content.res.Configuration
import android.graphics.PixelFormat
import android.hardware.display.DisplayManager
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.provider.Settings
import android.view.Display
import android.view.Gravity
import android.view.WindowManager
import android.widget.Toast
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlin.math.abs

class AgentOverlayService : Service(), NotchView.Listener {
    companion object {
        const val ACTION_START = "dev.suydev.agentnotch.action.START"
        const val ACTION_CLOSE = "dev.suydev.agentnotch.action.CLOSE"
        const val ACTION_ACK = "dev.suydev.agentnotch.action.ACK"
        const val ACTION_MUTE = "dev.suydev.agentnotch.action.MUTE"
        const val CHANNEL_SERVICE = "agent_notch_service"
        const val CHANNEL_ALERTS = "agent_notch_alerts"
        const val NOTIF_SERVICE = 4101
        fun start(context: Context) {
            val intent = Intent(context, AgentOverlayService::class.java).setAction(ACTION_START)
            ContextCompat.startForegroundService(context, intent)
        }
        fun close(context: Context) {
            val intent = Intent(context, AgentOverlayService::class.java).setAction(ACTION_CLOSE)
            try { context.startService(intent) } catch (_: Exception) {}
        }
    }

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private lateinit var prefs: AppPrefs
    private var view: NotchView? = null
    private var windowManager: WindowManager? = null
    private var windowContext: Context? = null
    private var collector: Job? = null
    private var alertJob: Job? = null
    private var wakeLock: PowerManager.WakeLock? = null
    private var overlayAdded = false

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        prefs = AppPrefs(this)
        createChannels()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val action = intent?.action
        if (action == ACTION_CLOSE) {
            closeNotch()
            return START_NOT_STICKY
        }
        if (action == ACTION_ACK) {
            val aid = intent?.getStringExtra("agentId").orEmpty()
            val seq = intent?.getIntExtra("seq", 0) ?: 0
            if (aid.isNotEmpty()) AgentRepository.post("/ack", org.json.JSONObject().put("agentId", aid).put("attentionSeq", seq))
            return START_STICKY
        }
        if (action == ACTION_MUTE) {
            val aid = intent?.getStringExtra("agentId").orEmpty()
            if (aid.isNotEmpty()) {
                val next = !prefs.mutes.contains(aid)
                val m = prefs.mutes.toMutableSet(); if (next) m.add(aid) else m.remove(aid); prefs.mutes = m
                AgentRepository.post("/mute", org.json.JSONObject().put("agentId", aid).put("muted", next))
            }
            return START_STICKY
        }
        if (intent == null && !prefs.overlayEnabled) {
            stopSelf()
            return START_NOT_STICKY
        }
        // Must call startForeground within 5s, before any other work.
        try {
            ServiceCompat.startForeground(
                this, NOTIF_SERVICE, buildServiceNotification("Watching Claude Code + OpenCode"),
                if (Build.VERSION.SDK_INT >= 34) ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE else 0,
            )
        } catch (e: Exception) {
            stopSelf()
            return START_NOT_STICKY
        }
        prefs.overlayEnabled = true
        if (!Settings.canDrawOverlays(this)) {
            Toast.makeText(applicationContext, "Overlay permission is missing", Toast.LENGTH_LONG).show()
            prefs.overlayEnabled = false
            ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
            stopSelf()
            return START_NOT_STICKY
        }
        ensureOverlay()
        startRepository()
        acquireWakeLock()
        return START_STICKY
    }

    private fun startRepository() {
        if (collector?.isActive != true) {
            AgentRepository.start(applicationContext)
            collector = scope.launch {
                launch {
                    AgentRepository.snapshot.collect { snap -> view?.updateState(snap, AgentRepository.connection.value) }
                }
                launch {
                    AgentRepository.connection.collect { conn ->
                        view?.updateState(AgentRepository.snapshot.value, conn)
                        updateServiceNotification(if (conn == "connected") "Watching Claude Code + OpenCode" else "Bridge offline — reconnecting")
                    }
                }
            }
        }
        if (alertJob?.isActive != true) {
            alertJob = scope.launch {
                AgentRepository.alerts.collect { alert -> postAlert(alert) }
            }
        }
    }

    private fun ensureOverlay() {
        if (overlayAdded && view != null) return
        try {
            val dm = getSystemService(DisplayManager::class.java)
            val display: Display = dm.getDisplay(Display.DEFAULT_DISPLAY) ?: return
            val wc = createDisplayContext(display).createWindowContext(WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY, null)
            val wm = wc.getSystemService(WindowManager::class.java)
            val params = WindowManager.LayoutParams(
                WindowManager.LayoutParams.WRAP_CONTENT,
                WindowManager.LayoutParams.WRAP_CONTENT,
                WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                    or WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL
                    or WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN
                    or WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS
                    or WindowManager.LayoutParams.FLAG_SPLIT_TOUCH
                    or WindowManager.LayoutParams.FLAG_WATCH_OUTSIDE_TOUCH,
                PixelFormat.TRANSLUCENT,
            ).apply {
                gravity = Gravity.TOP or Gravity.START
                title = "AgentNotch"
                layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS
                if (Build.VERSION.SDK_INT >= 30) {
                    setFitInsetsTypes(0)
                    setFitInsetsSides(0)
                }
                x = 0; y = 0
            }
            val v = NotchView(wc)
            v.listener = this
            wm.addView(v, params)
            v.attach(wm, params)
            view = v
            windowManager = wm
            windowContext = wc
            overlayAdded = true
        } catch (e: Exception) {
            Toast.makeText(applicationContext, "Could not add overlay: ${e.javaClass.simpleName}", Toast.LENGTH_LONG).show()
            prefs.overlayEnabled = false
            ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
            stopSelf()
        }
    }

    private fun removeOverlay() {
        val v = view
        val wm = windowManager
        if (v != null && wm != null) {
            try { wm.removeViewImmediate(v) } catch (_: Exception) {}
        }
        view = null
        windowManager = null
        overlayAdded = false
    }

    private fun closeNotch() {
        prefs.overlayEnabled = false
        removeOverlay()
        AgentRepository.stop()
        releaseWakeLock()
        ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    override fun onOpenAgent(agent: Agent) {
        val message = TermuxLauncher.launchSession(applicationContext, agent.launch)
        if (message != null) Toast.makeText(applicationContext, message, Toast.LENGTH_LONG).show()
        view?.setExpanded(false)
    }

    override fun onCloseNotch() {
        closeNotch()
    }

    override fun onAck(agent: Agent) {
        AgentRepository.post("/ack", org.json.JSONObject().put("agentId", agent.id).put("attentionSeq", agent.attentionSeq))
    }

    override fun onPin(agent: Agent, pinned: Boolean) {
        AgentRepository.post("/pin", org.json.JSONObject().put("agentId", agent.id).put("pinned", pinned))
    }

    override fun onMute(agent: Agent, muted: Boolean) {
        AgentRepository.post("/mute", org.json.JSONObject().put("agentId", agent.id).put("muted", muted))
    }

    override fun onBudget(dailyInr: Double) {
        AgentRepository.post("/budget", org.json.JSONObject().put("dailyInr", dailyInr))
    }

    override fun onControl(agent: Agent, action: String, decision: String) {
        if (agent.source != "opencode") {
            Toast.makeText(applicationContext, "Use Termux to answer Claude Code", Toast.LENGTH_SHORT).show()
            return
        }
        AgentRepository.control(agent.id, action, decision) { ok, message ->
            if (!ok) Toast.makeText(applicationContext, message ?: "Control failed", Toast.LENGTH_SHORT).show()
        }
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        view?.requestLayout()
        view?.invalidate()
    }

    override fun onDestroy() {
        collector?.cancel()
        alertJob?.cancel()
        scope.cancel()
        removeOverlay()
        AgentRepository.stop()
        releaseWakeLock()
        super.onDestroy()
    }

    private fun acquireWakeLock() {
        if (wakeLock?.isHeld == true) return
        try {
            val pm = getSystemService(PowerManager::class.java)
            wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "AgentNotch:bridge").apply {
                setReferenceCounted(false)
                acquire(10 * 60 * 1000L)
            }
        } catch (_: Exception) {}
    }

    private fun releaseWakeLock() {
        try { if (wakeLock?.isHeld == true) wakeLock?.release() } catch (_: Exception) {}
        wakeLock = null
    }

    // ── notifications ─────────────────────────────────────────────
    private fun createChannels() {
        val nm = getSystemService(NotificationManager::class.java)
        val service = NotificationChannel(CHANNEL_SERVICE, getString(R.string.service_channel), NotificationManager.IMPORTANCE_LOW).apply {
            description = "Keeps the Agent Notch overlay and bridge connection alive"
            setShowBadge(false)
        }
        val alerts = NotificationChannel(CHANNEL_ALERTS, getString(R.string.alert_channel), NotificationManager.IMPORTANCE_HIGH).apply {
            description = "Agent finished, waiting for you, or failed"
            enableVibration(true)
        }
        nm.createNotificationChannel(service)
        nm.createNotificationChannel(alerts)
    }

    private fun contentIntent(): PendingIntent {
        val intent = Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        return PendingIntent.getActivity(this, 1, intent, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
    }

    private fun buildServiceNotification(text: String): android.app.Notification {
        return NotificationCompat.Builder(this, CHANNEL_SERVICE)
            .setSmallIcon(R.drawable.ic_stat_notch)
            .setContentTitle("Agent Notch")
            .setContentText(text)
            .setContentIntent(contentIntent())
            .setOngoing(true)
            .setSilent(true)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
            .build()
    }

    private fun updateServiceNotification(text: String) {
        try {
            val nm = NotificationManagerCompat.from(this)
            if (nm.areNotificationsEnabled()) nm.notify(NOTIF_SERVICE, buildServiceNotification(text))
        } catch (_: Exception) {}
    }

    private fun postAlert(alert: Alert) {
        try {
            val nm = NotificationManagerCompat.from(this)
            if (Build.VERSION.SDK_INT >= 33 && ContextCompat.checkSelfPermission(this, android.Manifest.permission.POST_NOTIFICATIONS) != android.content.pm.PackageManager.PERMISSION_GRANTED) return
            val id = 5000 + abs(alert.agentId.hashCode()) % 2000
            val seen = PendingIntent.getService(this, 10, Intent(this, AgentOverlayService::class.java).setAction(ACTION_ACK)
                .putExtra("agentId", alert.agentId).putExtra("seq", alert.attentionSeq),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
            val mute = PendingIntent.getService(this, 11, Intent(this, AgentOverlayService::class.java).setAction(ACTION_MUTE)
                .putExtra("agentId", alert.agentId),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
            val notif = NotificationCompat.Builder(this, CHANNEL_ALERTS)
                .setSmallIcon(R.drawable.ic_stat_notch)
                .setContentTitle(alert.title)
                .setContentText(alert.body)
                .setStyle(NotificationCompat.BigTextStyle().bigText(alert.body))
                .setPriority(if (alert.urgent) NotificationCompat.PRIORITY_HIGH else NotificationCompat.PRIORITY_DEFAULT)
                .setAutoCancel(true)
                .setContentIntent(contentIntent())
                .setCategory(if (alert.urgent) NotificationCompat.CATEGORY_REMINDER else NotificationCompat.CATEGORY_STATUS)
                .addAction(0, "Mark seen", seen)
                .addAction(0, "Open Termux", contentIntent())
                .addAction(0, "Mute", mute)
                .build()
            nm.notify(id, notif)
        } catch (_: Exception) {}
    }
}
