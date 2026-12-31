package dev.suydev.agentnotch

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import androidx.core.content.ContextCompat

object TermuxLauncher {
    const val TERMUX_PKG = "com.termux"
    private const val RUN_COMMAND_PERMISSION = "com.termux.permission.RUN_COMMAND"
    private const val PROOT_DISTRO = "/data/data/com.termux/files/usr/bin/proot-distro"
    private const val TERMUX_HOME = "/data/data/com.termux/files/home"

    fun isInstalled(context: Context): Boolean = try {
        context.packageManager.getPackageInfo(TERMUX_PKG, 0)
        true
    } catch (_: PackageManager.NameNotFoundException) {
        false
    }

    fun hasRunCommandPermission(context: Context): Boolean =
        ContextCompat.checkSelfPermission(context, RUN_COMMAND_PERMISSION) == PackageManager.PERMISSION_GRANTED

    fun openTermux(context: Context): Boolean {
        val intent = Intent().apply {
            component = ComponentName(TERMUX_PKG, "com.termux.app.TermuxActivity")
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        return try {
            context.startActivity(intent)
            true
        } catch (_: Exception) {
            false
        }
    }

    /** Fallback when the bridge/API is down: ask Termux to start the Ubuntu bridge supervisor. */
    fun startBridge(context: Context): String? {
        if (!isInstalled(context)) return "Termux is not installed"
        if (!hasRunCommandPermission(context)) {
            openTermux(context)
            return "Opened Termux — grant “Run commands in Termux environment” to start the bridge automatically"
        }
        val script = "cd /root/agent-notch-app/backend && while true; do python3 -m agent_notch >> /root/.local/state/agent-notch/bridge.log 2>&1; sleep 1; done"
        val intent = Intent("com.termux.RUN_COMMAND").apply {
            setClassName(TERMUX_PKG, "com.termux.app.RunCommandService")
            putExtra("com.termux.RUN_COMMAND_PATH", PROOT_DISTRO)
            putExtra("com.termux.RUN_COMMAND_ARGUMENTS", arrayOf("login", "-d", "ubuntu", "--", "bash", "-lc", script))
            putExtra("com.termux.RUN_COMMAND_WORKDIR", TERMUX_HOME)
            putExtra("com.termux.RUN_COMMAND_BACKGROUND", false)
            putExtra("com.termux.RUN_COMMAND_SESSION_ACTION", "2")
            putExtra("com.termux.RUN_COMMAND_SHELL_NAME", "agent-notch-bridge")
            putExtra("com.termux.RUN_COMMAND_SHELL_CREATE_MODE", "always")
            putExtra("com.termux.RUN_COMMAND_COMMAND_LABEL", "Start Agent Notch bridge")
        }
        return try {
            context.startService(intent)
            null
        } catch (e: Exception) {
            "Could not start the bridge (${e.javaClass.simpleName})"
        }
    }

    /** Returns null on success, or a user-facing message when we had to fall back. */
    fun launchSession(context: Context, launch: Launch?): String? {
        if (!isInstalled(context)) return "Termux is not installed"
        if (launch == null || launch.sessionId.isBlank() || launch.ubuntuBinary.isBlank()) {
            openTermux(context)
            return "Opened Termux — automatic resume is unavailable for this session"
        }
        if (!hasRunCommandPermission(context)) {
            openTermux(context)
            return "Opened Termux — grant “Run commands in Termux environment” to resume automatically"
        }
        val cwd = launch.cwd.ifBlank { if (launch.runner == "termux") TERMUX_HOME else "/root" }
        val termuxNative = launch.runner == "termux"
        val args = if (termuxNative) {
            launch.args.toMutableList()
        } else {
            mutableListOf("login", "--work-dir", cwd, "ubuntu", "--", launch.ubuntuBinary).apply { addAll(launch.args) }
        }
        val commandPath = if (termuxNative) launch.termuxBinary.ifBlank { "/data/data/com.termux/files/usr/bin/opencode" } else PROOT_DISTRO
        val workDir = if (termuxNative) cwd else TERMUX_HOME
        val shellName = launch.shellName.ifBlank {
            "agent-notch-${launch.source}-${launch.sessionId}"
        }
        val intent = Intent("com.termux.RUN_COMMAND").apply {
            setClassName(TERMUX_PKG, "com.termux.app.RunCommandService")
            putExtra("com.termux.RUN_COMMAND_PATH", commandPath)
            putExtra("com.termux.RUN_COMMAND_ARGUMENTS", args.toTypedArray())
            putExtra("com.termux.RUN_COMMAND_WORKDIR", workDir)
            putExtra("com.termux.RUN_COMMAND_BACKGROUND", false)
            putExtra("com.termux.RUN_COMMAND_SESSION_ACTION", "2")
            putExtra("com.termux.RUN_COMMAND_SHELL_NAME", shellName)
            putExtra("com.termux.RUN_COMMAND_SHELL_CREATE_MODE", "no-shell-with-name")
            putExtra("com.termux.RUN_COMMAND_COMMAND_LABEL", "Resume ${launch.source} session")
        }
        return try {
            context.startService(intent)
            openTermux(context)
            null
        } catch (e: Exception) {
            openTermux(context)
            "Could not run the Termux command (${e.javaClass.simpleName}); opened Termux instead"
        }
    }
}
