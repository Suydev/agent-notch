package dev.suydev.agentnotch

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

val AppJson: Json = Json {
    ignoreUnknownKeys = true
    explicitNulls = false
    coerceInputValues = true
    isLenient = true
}

@Serializable
data class AgentUsage(
    val inputTokens: Int = 0,
    val outputTokens: Int = 0,
    val cacheReadTokens: Int = 0,
    val cacheWriteTokens: Int = 0,
    val costInr: Double = 0.0,
    val estimated: Boolean = false,
) {
    val totalTokens: Int get() = inputTokens + outputTokens + cacheReadTokens + cacheWriteTokens
}

@Serializable
data class BudgetInfo(
    val dailyInr: Double = 0.0,
    val spentInr: Double = 0.0,
    val remainingInr: Double = 0.0,
    val percent: Double = 0.0,
)

@Serializable
data class ModelCost(
    val inputTokens: Int = 0,
    val outputTokens: Int = 0,
    val cacheReadTokens: Int = 0,
    val cacheWriteTokens: Int = 0,
    val costInr: Double = 0.0,
    val calls: Int = 0,
)

@Serializable
data class AgentCost(
    val name: String = "",
    val source: String = "",
    val model: String = "",
    val inputTokens: Int = 0,
    val outputTokens: Int = 0,
    val cacheReadTokens: Int = 0,
    val cacheWriteTokens: Int = 0,
    val costInr: Double = 0.0,
    val estimated: Boolean = false,
)

@Serializable
data class TodayUsage(
    val date: String = "",
    val inputTokens: Int = 0,
    val outputTokens: Int = 0,
    val cacheReadTokens: Int = 0,
    val cacheWriteTokens: Int = 0,
    val costInr: Double = 0.0,
    val byModel: Map<String, ModelCost> = emptyMap(),
    val byAgent: Map<String, AgentCost> = emptyMap(),
)

@Serializable
data class UsageInfo(
    val currency: String = "INR",
    val usdInr: Double = 88.0,
    val today: TodayUsage = TodayUsage(),
    val budget: BudgetInfo = BudgetInfo(),
)

@Serializable
data class BridgeSnapshot(
    val schemaVersion: Int = 1,
    val bootId: String = "",
    val revision: Long = 0,
    val generatedAt: Long = 0,
    val overall: String = "green",
    val counts: Map<String, Int> = emptyMap(),
    val sources: Map<String, SourceHealth> = emptyMap(),
    val agents: List<Agent> = emptyList(),
    val usage: UsageInfo = UsageInfo(),
    val budget: BudgetInfo = BudgetInfo(),
)

@Serializable
data class SourceHealth(val status: String = "", val lastEventAt: Long? = null, val detail: String = "")

@Serializable
data class Activity(val kind: String = "", val tool: String = "", val preview: String = "")

@Serializable
data class Launch(
    val source: String = "",
    val sessionId: String = "",
    val cwd: String = "",
    val shellName: String = "",
    val runner: String = "ubuntu",
    val termuxBinary: String = "",
    val ubuntuBinary: String = "",
    val args: List<String> = emptyList(),
    val resumeCommand: String = "",
)

@Serializable
data class Agent(
    val id: String,
    val source: String = "",
    val sessionId: String = "",
    val parentId: String? = null,
    val name: String = "",
    val project: String = "",
    val role: String = "main",
    val model: String = "",
    val modelProvider: String = "",
    val state: String = "working",
    val attention: String = "none",
    val attentionSeq: Int = 0,
    val ackedAttentionSeq: Int = 0,
    val headline: String = "",
    val thinking: String = "",
    val activity: Activity? = null,
    val currentCommand: String = "",
    val currentTool: String = "",
    val lastMessage: String = "",
    val lastPrompt: String = "",
    val usage: AgentUsage = AgentUsage(),
    val pinned: Boolean = false,
    val muted: Boolean = false,
    val userPrompt: String = "",
    val cwd: String = "",
    val launch: Launch? = null,
    val startedAt: Long = 0,
    val updatedAt: Long = 0,
    val completedAt: Long? = null,
) {
    val isActive: Boolean get() = state == "working" || state == "thinking" || state == "tool"
    val isWaiting: Boolean get() = state == "waiting" || attention == "blocked"
    val isError: Boolean get() = attention == "error" || state == "error"
    val isSoft: Boolean get() = attention == "soft"
    val isDone: Boolean get() = state == "done" || state == "idle" || attention == "soft"
    val needsYou: Boolean get() = isWaiting || isError
    val displayName: String get() = name.ifBlank { project.ifBlank { sessionId.take(8) } }
    val title: String get() = if (source == "opencode") "OpenCode" else "Claude Code"
}

@Serializable
data class CachedState(val snapshot: BridgeSnapshot? = null, val savedAt: Long = 0)
