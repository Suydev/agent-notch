package dev.suydev.agentnotch

import android.content.Context

class AppPrefs(context: Context) {
    private val sp = context.applicationContext.getSharedPreferences("agent_notch_prefs", Context.MODE_PRIVATE)

    var port: Int
        get() = sp.getInt("port", 49376)
        set(value) = sp.edit().putInt("port", value.coerceIn(1024, 65535)).apply()

    var token: String
        get() = sp.getString("token", "") ?: ""
        set(value) = sp.edit().putString("token", value.trim()).apply()

    var overlayEnabled: Boolean
        get() = sp.getBoolean("overlay_enabled", false)
        set(value) = sp.edit().putBoolean("overlay_enabled", value).apply()

    var scale: Float
        get() = sp.getFloat("scale", 1f).coerceIn(0.72f, 1.36f)
        set(value) = sp.edit().putFloat("scale", value.coerceIn(0.72f, 1.36f)).apply()

    var edge: String
        get() = sp.getString("edge", "top") ?: "top"
        set(value) = sp.edit().putString("edge", value).apply()

    var posX: Int
        get() = sp.getInt("pos_x", -1)
        set(value) = sp.edit().putInt("pos_x", value).apply()

    var posY: Int
        get() = sp.getInt("pos_y", -1)
        set(value) = sp.edit().putInt("pos_y", value).apply()

    var pins: Set<String>
        get() = sp.getStringSet("pins", emptySet()) ?: emptySet()
        set(value) = sp.edit().putStringSet("pins", value).apply()

    var mutes: Set<String>
        get() = sp.getStringSet("mutes", emptySet()) ?: emptySet()
        set(value) = sp.edit().putStringSet("mutes", value).apply()

    var budgetInr: Double
        get() = sp.getFloat("budget_inr", 0f).toDouble()
        set(value) = sp.edit().putFloat("budget_inr", value.toFloat()).apply()

    var dismissed: Set<String>
        get() = sp.getStringSet("dismissed", emptySet()) ?: emptySet()
        set(value) = sp.edit().putStringSet("dismissed", value).apply()

    fun saveSnapshot(snapshot: BridgeSnapshot) {
        val cached = CachedState(snapshot = snapshot, savedAt = System.currentTimeMillis())
        sp.edit().putString("cached_state", AppJson.encodeToString(CachedState.serializer(), cached)).apply()
    }

    fun loadSnapshot(): BridgeSnapshot? {
        val raw = sp.getString("cached_state", null) ?: return null
        return try {
            AppJson.decodeFromString(CachedState.serializer(), raw).snapshot
        } catch (_: Exception) {
            null
        }
    }
}
