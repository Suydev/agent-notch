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
        val cwd = launch.cwd.ifBlank { "/root" }
        val args = mutableListOf("login", "--work-dir", cwd, "ubuntu", "--", launch.ubuntuBinary)
        args.addAll(launch.args)
        val shellName = launch.shellName.ifBlank {
            "agent-notch-${launch.source}-${launch.sessionId}"
        }
        val intent = Intent("com.termux.RUN_COMMAND").apply {
            setClassName(TERMUX_PKG, "com.termux.app.RunCommandService")
            putExtra("com.termux.RUN_COMMAND_PATH", PROOT_DISTRO)
            putExtra("com.termux.RUN_COMMAND_ARGUMENTS", args.toTypedArray())
            putExtra("com.termux.RUN_COMMAND_WORKDIR", TERMUX_HOME)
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
