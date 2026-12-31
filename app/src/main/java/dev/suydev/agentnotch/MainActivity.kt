package dev.suydev.agentnotch

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch

class MainActivity : Activity() {
    private lateinit var prefs: AppPrefs
    private lateinit var overlayBtn: Button
    private lateinit var notifBtn: Button
    private lateinit var termuxPermBtn: Button
    private lateinit var batteryBtn: Button
    private lateinit var tokenEdit: EditText
    private lateinit var portEdit: EditText
    private lateinit var statusText: TextView
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private var collectJob: Job? = null

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = AppPrefs(this)
        val scroll = ScrollView(this)
        scroll.setBackgroundColor(Color.parseColor("#06090D"))
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(22), dp(28), dp(22), dp(32))
        }
        scroll.addView(root)
        setContentView(scroll)

        root.addView(text("Agent Notch", 28f, Color.parseColor("#F5F5F7"), true))
        root.addView(text("A floating frosted-glass notch for Claude Code and OpenCode running inside Ubuntu on Termux.", 14f, Color.parseColor("#A1A1AA"), false).apply {
            setPadding(0, dp(6), 0, dp(18))
        })

        statusText = text("Bridge: offline", 14f, Color.parseColor("#7EE8BC"), true)
        root.addView(statusText)

        root.addView(section("1 · Permissions"))
        overlayBtn = button("Display over other apps") { openOverlaySettings() }
        notifBtn = button("Notifications") { requestNotificationPermission() }
        termuxPermBtn = button("Run commands in Termux environment") { requestTermuxPermission() }
        batteryBtn = button("Battery optimization: Unrestricted") { openBatterySettings() }
        root.addView(overlayBtn); root.addView(notifBtn); root.addView(termuxPermBtn); root.addView(batteryBtn)

        root.addView(section("2 · Bridge"))
        root.addView(text("Run the bridge inside Ubuntu, then paste the app_token from /root/.local/state/agent-notch/app_token.", 12.5f, Color.parseColor("#A1A1AA"), false).apply {
            setPadding(0, 0, 0, dp(8))
        })
        portEdit = EditText(this).apply {
            hint = "Port (49376)"
            inputType = InputType.TYPE_CLASS_NUMBER
            setTextColor(Color.parseColor("#F5F5F7")); setHintTextColor(Color.parseColor("#6E6E78"))
            setText(prefs.port.toString())
        }
        root.addView(portEdit)
        tokenEdit = EditText(this).apply {
            hint = "app_token"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            setTextColor(Color.parseColor("#F5F5F7")); setHintTextColor(Color.parseColor("#6E6E78"))
            setText(prefs.token)
        }
        root.addView(tokenEdit)

        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        row.addView(button("Save & Start", primary = true) {
            prefs.port = portEdit.text.toString().toIntOrNull() ?: 49376
            prefs.token = tokenEdit.text.toString()
            if (!Settings.canDrawOverlays(this)) {
                toast("Allow “Display over other apps” first")
                openOverlaySettings()
                return@button
            }
            prefs.overlayEnabled = true
            AgentRepository.restart(applicationContext)
            AgentOverlayService.start(this)
            toast("Agent Notch started")
            refreshPermissions()
        })
        row.addView(button("Stop & close") {
            prefs.overlayEnabled = false
            AgentOverlayService.close(this)
            AgentRepository.stop()
            toast("Agent Notch closed")
        })
        root.addView(row)
        root.addView(button("Start bridge in Termux (fallback)") {
            val msg = TermuxLauncher.startBridge(this)
            toast(msg ?: "Asked Termux to start the bridge — reconnecting on ports 49376–49379")
        })
        root.addView(text("Fallback ports: 49376 → 49377 → 49378 → 49379 (app rotates automatically; bridge binds the first free port on 0.0.0.0).", 11.5f, Color.parseColor("#6E6E78"), false).apply {
            setPadding(0, dp(6), 0, 0)
        })

        root.addView(section("3 · Termux launch"))
        root.addView(text(
            "Automatic resume needs: Termux 0.119+, allow-external-apps=true in ~/.termux/termux.properties, " +
                "“Run commands in Termux environment” granted, and Termux “Display over other apps” allowed. " +
                "Without them the row tap opens Termux and asks you to switch tabs.\n\n" +
                "Termux side:\n" +
                "  echo 'allow-external-apps=true' >> ~/.termux/termux.properties\n" +
                "  termux-reload-settings\n" +
                "  cd /root/agent-notch-app/backend && bash scripts/install.sh\n" +
                "  ./scripts/run-bridge.sh\n" +
                "  cat /root/.local/state/agent-notch/app_token",
            12f, Color.parseColor("#A1A1AA"), false
        ))
        root.addView(button("Open Termux") { TermuxLauncher.openTermux(this) })

        root.addView(section("4 · ColorOS / OPPO background reliability"))
        root.addView(text(
            "Enable: Auto launch · Allow foreground activity · Allow background activity · Don’t optimize battery · Lock Agent Notch in Recents. " +
                "Also allow Termux to run in background. Android does not expose these vendor toggles to apps, so check them manually.",
            12.5f, Color.parseColor("#A1A1AA"), false
        ))
        root.addView(button("Open app info") { openAppInfo() })

        root.addView(section("5 · Session status"))
        root.addView(text(
            "Tap a session row to open that exact session in Termux. Tap the notch to expand or close. " +
                "When no agents are running, the panel shows a Close notch button.",
            12.5f, Color.parseColor("#6E6E78"), false
        ))
    }

    private fun text(s: String, sizeSp: Float, color: Int, bold: Boolean): TextView = TextView(this).apply {
        text = s
        textSize = sizeSp
        setTextColor(color)
        typeface = if (bold) Typeface.create("sans-serif", Typeface.BOLD) else Typeface.create("sans-serif", Typeface.NORMAL)
        setLineSpacing(0f, 1.25f)
    }

    private fun section(title: String): TextView = text(title, 12f, Color.parseColor("#6E6E78"), true).apply {
        setPadding(0, dp(22), 0, dp(8))
        letterSpacing = 0.08f
    }

    private fun button(label: String, primary: Boolean = false, onClick: () -> Unit): Button = Button(this).apply {
        text = label
        isAllCaps = false
        textSize = 14f
        setTextColor(if (primary) Color.parseColor("#06090D") else Color.parseColor("#F5F5F7"))
        setBackgroundColor(if (primary) Color.parseColor("#30D158") else Color.parseColor("#1A1F28"))
        setOnClickListener { onClick() }
        layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(46)).apply {
            topMargin = dp(8); bottomMargin = dp(2)
        }
        gravity = Gravity.CENTER
    }

    override fun onStart() {
        super.onStart()
        collectJob = scope.launch {
            launch {
                AgentRepository.connection.collect { conn ->
                    val port = AgentRepository.activePort.value
                    statusText.text = if (conn == "connected" && port > 0) "Bridge: connected · port $port" else "Bridge: $conn"
                    statusText.setTextColor(Color.parseColor(if (conn == "connected") "#7EE8BC" else "#FFE58A"))
                }
            }
            launch {
                AgentRepository.activePort.collect { port ->
                    if (AgentRepository.connection.value == "connected" && port > 0) {
                        statusText.text = "Bridge: connected · port $port"
                    }
                }
            }
            launch {
                AgentRepository.snapshot.collect { snap ->
                    if (snap != null) {
                        val wait = snap.agents.count { it.isWaiting }
                        val err = snap.agents.count { it.isError }
                        val title = "Bridge: ${AgentRepository.connection.value} · ${snap.agents.size} agents"
                        statusText.text = if (wait > 0 || err > 0) "$title · $wait waiting · $err errors" else title
                    }
                }
            }
        }
    }

    override fun onStop() {
        collectJob?.cancel()
        super.onStop()
    }

    override fun onResume() {
        super.onResume()
        refreshPermissions()
    }

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    private fun refreshPermissions() {
        val overlay = Settings.canDrawOverlays(this)
        overlayBtn.text = "Display over other apps: ${if (overlay) "Allowed" else "Not allowed"}"
        val notif = NotificationManagerCompat.from(this).areNotificationsEnabled()
        notifBtn.text = "Notifications: ${if (notif) "Allowed" else "Not allowed"}"
        val termux = TermuxLauncher.hasRunCommandPermission(this)
        termuxPermBtn.text = "Run commands in Termux: ${if (termux) "Granted" else "Not granted"}"
        val pm = getSystemService(PowerManager::class.java)
        val exempt = pm.isIgnoringBatteryOptimizations(packageName)
        batteryBtn.text = "Battery optimization: ${if (exempt) "Unrestricted" else "Optimized (tap to change)"}"
        if (prefs.token.isBlank() && tokenEdit.text.isBlank()) tokenEdit.hint = "app_token (run: cat /root/.local/state/agent-notch/app_token)"
    }

    private fun openOverlaySettings() {
        try {
            startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")))
        } catch (_: Exception) {
            toast("Open Settings → Apps → Agent Notch → Display over other apps")
        }
    }

    private fun requestNotificationPermission() {
        if (Build.VERSION.SDK_INT >= 33) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 100)
        } else {
            toast("Notifications are enabled in system settings")
        }
    }

    private fun requestTermuxPermission() {
        try {
            requestPermissions(arrayOf("com.termux.permission.RUN_COMMAND"), 101)
        } catch (_: Exception) {
            openAppInfo()
        }
    }

    private fun openBatterySettings() {
        try {
            val pm = getSystemService(PowerManager::class.java)
            if (!pm.isIgnoringBatteryOptimizations(packageName)) {
                startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName")))
            } else {
                startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
            }
        } catch (_: Exception) {
            try { startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS)) } catch (_: Exception) {}
        }
    }

    private fun openAppInfo() {
        try {
            startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$packageName")))
        } catch (_: Exception) {}
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        refreshPermissions()
        if (requestCode == 101 && (grantResults.isEmpty() || grantResults[0] != android.content.pm.PackageManager.PERMISSION_GRANTED)) {
            toast("Grant it in App info → Permissions → Additional permissions, or via rish: pm grant $packageName com.termux.permission.RUN_COMMAND")
        }
    }

    private fun toast(s: String) = Toast.makeText(this, s, Toast.LENGTH_LONG).show()
}
