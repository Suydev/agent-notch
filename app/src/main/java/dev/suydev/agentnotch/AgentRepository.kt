package dev.suydev.agentnotch

import android.content.Context
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.sse.EventSource
import okhttp3.sse.EventSourceListener
import okhttp3.sse.EventSources
import java.util.concurrent.TimeUnit
import kotlin.math.min
import kotlin.random.Random

data class Alert(
    val agentId: String,
    val attentionSeq: Int,
    val title: String,
    val body: String,
    val urgent: Boolean,
    val openTermux: Boolean,
)

object AgentRepository {
    val snapshot = MutableStateFlow<BridgeSnapshot?>(null)
    val connection = MutableStateFlow("offline")
    val activePort = MutableStateFlow(0)
    val alerts = MutableSharedFlow<Alert>(extraBufferCapacity = 32)
    private val backupPorts = listOf(49376, 49377, 49378, 49379)

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var job: Job? = null
    private var eventSource: EventSource? = null
    private val client: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(2, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .retryOnConnectionFailure(true)
        .build()

    @Volatile
    private var suppressAlerts = true
    @Volatile
    private var appContext: Context? = null

    fun start(context: Context) {
        val app = context.applicationContext
        appContext = app
        if (job?.isActive == true) return
        val prefs = AppPrefs(app)
        snapshot.value = prefs.loadSnapshot()
        job = scope.launch { connectLoop(app) }
    }

    fun stop() {
        job?.cancel()
        job = null
        try { eventSource?.cancel() } catch (_: Exception) {}
        eventSource = null
        connection.value = "offline"
    }

    fun restart(context: Context) {
        stop()
        start(context)
    }

    private suspend fun connectLoop(app: Context) {
        var attempt = 0
        var portIndex = 0
        while (currentCoroutineContext().isActive) {
            val prefs = AppPrefs(app)
            val token = prefs.token
            if (token.isBlank()) {
                connection.value = "offline"
                delay(1500)
                continue
            }
            // Primary configured port first, then 3 backup ports; rotate on failure.
            val ports = (listOf(prefs.port) + backupPorts).distinct().take(4)
            val port = ports[portIndex % ports.size]
            val url = "http://127.0.0.1:$port/events"
            val request = Request.Builder()
                .url(url)
                .header("Authorization", "Bearer $token")
                .header("Accept", "text/event-stream")
                .build()
            val done = CompletableDeferred<Throwable?>()
            suppressAlerts = true
            connection.value = "connecting"
            val listener = object : EventSourceListener() {
                override fun onOpen(eventSource: EventSource, response: Response) {
                    attempt = 0
                    portIndex = ports.indexOf(port).coerceAtLeast(0)
                    activePort.value = port
                    connection.value = "connected"
                }

                override fun onEvent(eventSource: EventSource, id: String?, type: String?, data: String) {
                    handleSnapshot(data, app)
                }

                override fun onClosed(eventSource: EventSource) {
                    if (!done.isCompleted) done.complete(null)
                }

                override fun onFailure(eventSource: EventSource, t: Throwable?, response: Response?) {
                    if (!done.isCompleted) done.complete(t ?: RuntimeException("SSE closed"))
                }
            }
            try {
                eventSource = EventSources.createFactory(client).newEventSource(request, listener)
                val err = done.await()
                if (err != null) {
                    connection.value = "reconnecting"
                    portIndex = (portIndex + 1) % ports.size
                    val waitMs = min(15_000L, 500L shl min(attempt, 4)) + Random.nextLong(0, 300)
                    attempt += 1
                    delay(waitMs)
                }
            } catch (_: Exception) {
                connection.value = "reconnecting"
                portIndex = (portIndex + 1) % ports.size
                delay(1000)
            } finally {
                try { eventSource?.cancel() } catch (_: Exception) {}
                eventSource = null
            }
        }
    }

    /** Small POST helper for /ack, /pin, /mute, /budget. Calls back on Main. */
    fun post(path: String, payload: org.json.JSONObject, onResult: (Boolean) -> Unit = {}) {
        val app = appContext ?: return
        scope.launch {
            val prefs = AppPrefs(app)
            val port = activePort.value.takeIf { it > 0 } ?: prefs.port
            val request = Request.Builder()
                .url("http://127.0.0.1:$port$path")
                .header("Authorization", "Bearer ${prefs.token}")
                .post(payload.toString().toRequestBody("application/json".toMediaType()))
                .build()
            var ok = false
            try {
                client.newCall(request).execute().use { resp -> ok = resp.isSuccessful }
            } catch (_: Exception) {}
            withContext(Dispatchers.Main) { onResult(ok) }
        }
    }

    /** Direct control for OpenCode sessions: action = "interrupt" | "permission" (decision once/always/reject). */
    fun control(agentId: String, action: String, decision: String = "once", onResult: (Boolean, String?) -> Unit = { _, _ -> }) {
        val app = appContext ?: return
        scope.launch {
            val prefs = AppPrefs(app)
            val port = activePort.value.takeIf { it > 0 } ?: prefs.port
            val payload = buildJsonObject {
                put("agentId", agentId)
                put("action", action)
                if (action == "permission") put("decision", decision)
            }.toString()
            val request = Request.Builder()
                .url("http://127.0.0.1:$port/control")
                .header("Authorization", "Bearer ${prefs.token}")
                .post(payload.toRequestBody("application/json".toMediaType()))
                .build()
            var ok = false
            var message: String? = null
            try {
                client.newCall(request).execute().use { resp ->
                    ok = resp.isSuccessful
                    val text = resp.body?.string().orEmpty()
                    if (!ok) message = if (text.contains("Termux")) "Use Termux to answer Claude Code" else "Control failed (${resp.code})"
                }
            } catch (_: Exception) {
                message = "Bridge unreachable"
            }
            withContext(Dispatchers.Main) { onResult(ok, message) }
        }
    }

    private fun handleSnapshot(data: String, app: Context) {
        val next = try {
            AppJson.decodeFromString(BridgeSnapshot.serializer(), data)
        } catch (_: Exception) {
            return
        }
        val previous = snapshot.value
        if (!suppressAlerts && previous != null) {
            val oldById = previous.agents.associateBy { it.id }
            for (a in next.agents) {
                val old = oldById[a.id]
                val freshAttention = a.attentionSeq > 0 && (old == null || old.attentionSeq != a.attentionSeq)
                if (!freshAttention) continue
                when (a.attention) {
                    "blocked" -> alerts.tryEmit(Alert(a.id, a.attentionSeq, "Agent needs you", "${a.displayName}: ${a.headline.ifBlank { "Waiting for your approval" }}", true, false))
                    "error" -> alerts.tryEmit(Alert(a.id, a.attentionSeq, "Agent error", "${a.displayName}: ${a.headline.ifBlank { "Error" }}", true, false))
                    "soft" -> alerts.tryEmit(Alert(a.id, a.attentionSeq, "Agent finished", "${a.displayName}: ${a.headline.ifBlank { "Turn complete" }}", false, false))
                }
            }
        }
        suppressAlerts = false
        snapshot.value = next
        AppPrefs(app).saveSnapshot(next)
    }
}
