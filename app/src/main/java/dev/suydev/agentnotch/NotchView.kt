package dev.suydev.agentnotch

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.Shader
import android.graphics.Typeface
import android.graphics.drawable.Drawable
import android.os.Build
import android.view.Gravity
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.View
import android.view.WindowManager
import android.view.animation.DecelerateInterpolator
import android.widget.Toast
import androidx.core.content.ContextCompat
import kotlin.math.abs
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

class NotchView(context: Context) : View(context) {
    interface Listener {
        fun onOpenAgent(agent: Agent)
        fun onCloseNotch()
        fun onControl(agent: Agent, action: String, decision: String)
        fun onAck(agent: Agent)
        fun onPin(agent: Agent, pinned: Boolean)
        fun onMute(agent: Agent, muted: Boolean)
        fun onBudget(dailyInr: Double)
    }

    var listener: Listener? = null
    private val prefs = AppPrefs(context)
    private val density = resources.displayMetrics.density
    private fun dp(v: Float): Float = v * density

    private var snapshot: BridgeSnapshot? = null
    private var connection: String = "offline"
    private var expanded = false
    private var progress = 0f
    private var edge = prefs.edge
    private var scale = prefs.scale
    private var scrollOffset = 0f
    private var animator: ValueAnimator? = null

    private lateinit var wm: WindowManager
    private lateinit var params: WindowManager.LayoutParams
    private var anchorX = -1f
    private var anchorY = -1f

    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val stroke = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
    private val mono = Typeface.create("monospace", Typeface.BOLD)
    private val sans = Typeface.create("sans-serif", Typeface.NORMAL)
    private val bold = Typeface.create("sans-serif", Typeface.BOLD)

    private val claudeIcon: Drawable? = ContextCompat.getDrawable(context, R.drawable.ic_claude)
    private val opencodeIcon: Drawable? = ContextCompat.getDrawable(context, R.drawable.ic_opencode)

    private val rowRects = mutableListOf<Pair<RectF, Agent>>()
    private val actionRects = mutableListOf<Triple<RectF, String, Agent>>()
    private val detailRects = mutableListOf<Triple<RectF, String, Agent>>()
    private val filterRects = mutableListOf<Pair<RectF, String>>()
    private var listRect = RectF()
    private var closeRect = RectF()
    private var collapseRect = RectF()
    private var headerRect = RectF()
    private var tabAgentsRect = RectF()
    private var tabCostRect = RectF()
    private var searchRect = RectF()
    private var budgetMinusRect = RectF()
    private var budgetPlusRect = RectF()
    private var empty = false
    private var maxScroll = 0f
    private var snapHint: String? = null
    private val snapThreshold by lazy { dp(96f) }

    // v0.4 panel state
    private var tab = "agents"                 // "agents" | "cost"
    private var filter = "all"                 // "needs" | "running" | "done" | "all"
    private var searchOpen = false
    private var searchQuery = ""
    private var expandedId: String? = null
    private val pins = prefs.pins.toMutableSet()
    private val mutes = prefs.mutes.toMutableSet()
    private val dismissed = mutableSetOf<String>()
    private var swipeAgentId: String? = null
    private var swipeDx = 0f
    private var swiping = false
    private var downRow: Agent? = null
    private var contentH = 0f

    private data class RowBox(val agent: Agent, val top: Float, val height: Float, val expanded: Boolean)
    private var rows = listOf<RowBox>()
    private val baseRowH by lazy { dp(62f) }
    private val rowGap by lazy { dp(8f) }
    private val detailH by lazy { dp(262f) }

    // touch state
    private var activeId = -1
    private var downRawX = 0f
    private var downRawY = 0f
    private var lastX = 0f
    private var lastY = 0f
    private var downInList = false
    private var dragging = false
    private var scrolling = false
    private var moved = false
    private var tapCandidate = true
    private val touchSlop = dp(6f)

    private val scaleDetector = ScaleGestureDetector(context, object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
        override fun onScale(detector: ScaleGestureDetector): Boolean {
            if (expanded) return false
            val next = (scale * detector.scaleFactor).coerceIn(0.72f, 1.36f)
            if (abs(next - scale) > 0.002f) {
                scale = next
                prefs.scale = scale
                tapCandidate = false
                requestLayout()
                invalidate()
            }
            return true
        }
    })

    init {
        isClickable = true
        if (Build.VERSION.SDK_INT >= 31) {
            // Subtle glass reflection; the heavy lifting is drawn in Canvas.
            setLayerType(LAYER_TYPE_HARDWARE, null)
        }
    }

    fun attach(windowManager: WindowManager, layoutParams: WindowManager.LayoutParams) {
        wm = windowManager
        params = layoutParams
        if (anchorX < 0f || anchorY < 0f) {
            anchorX = (screenWidth() / 2).toFloat()
            anchorY = (screenHeight() / 2).toFloat()
        }
        if (Build.VERSION.SDK_INT >= 31) {
            try {
                params.setBlurBehindRadius(dp(14f).toInt())
                params.flags = params.flags or WindowManager.LayoutParams.FLAG_BLUR_BEHIND
                wm.updateViewLayout(this, params)
            } catch (_: Exception) {}
        }
        post { placeInitial() }
        postDelayed(object : Runnable {
            override fun run() {
                if (isAttachedToWindow) { invalidate(); postDelayed(this, 5000L) }
            }
        }, 5000L)
    }

    fun updateState(next: BridgeSnapshot?, nextConnection: String) {
        val changed = next?.revision != snapshot?.revision || nextConnection != connection
        snapshot = next
        connection = nextConnection
        if (changed) {
            clampScroll()
            invalidate()
        }
    }

    fun setExpanded(next: Boolean) {
        if (expanded == next) return
        expanded = next
        animator?.cancel()
        val from = progress
        val to = if (next) 1f else 0f
        animator = ValueAnimator.ofFloat(from, to).apply {
            duration = if (next) 320L else 220L
            interpolator = DecelerateInterpolator(if (next) 2.2f else 1.6f)
            addUpdateListener {
                progress = it.animatedValue as Float
                requestLayout()
                invalidate()
            }
            start()
        }
        if (!next) { scrollOffset = 0f; searchOpen = false; searchQuery = ""; swipeDx = 0f; swipeAgentId = null; swiping = false }
        // Keyboard/remote support: take key focus only while the panel is open.
        if (::wm.isInitialized && ::params.isInitialized) {
            try {
                if (Build.VERSION.SDK_INT >= 31) {
                    try {
                        params.setBlurBehindRadius(if (expanded) dp(26f).toInt() else dp(14f).toInt())
                        params.flags = params.flags or WindowManager.LayoutParams.FLAG_BLUR_BEHIND
                    } catch (_: Exception) {}
                }
                if (expanded) {
                    params.flags = params.flags and WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE.inv()
                    isFocusable = true
                    isFocusableInTouchMode = true
                    requestFocus()
                } else {
                    params.flags = params.flags or WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                    clearFocus()
                }
                wm.updateViewLayout(this, params)
            } catch (_: Exception) {}
        }
        invalidate()
    }

    private fun scrollListBy(delta: Float) {
        scrollOffset = (scrollOffset + delta).coerceIn(0f, maxScroll)
        invalidate()
    }

    override fun onGenericMotionEvent(event: MotionEvent): Boolean {
        if (expanded && event.action == MotionEvent.ACTION_SCROLL) {
            val dy = event.getAxisValue(MotionEvent.AXIS_VSCROLL)
            if (dy != 0f) {
                scrollListBy(-dy * dp(56f))
                return true
            }
        }
        return super.onGenericMotionEvent(event)
    }

    override fun onKeyDown(keyCode: Int, event: KeyEvent): Boolean {
        if (!expanded) return super.onKeyDown(keyCode, event)
        if (searchOpen) {
            if (keyCode == KeyEvent.KEYCODE_DEL) { searchQuery = searchQuery.dropLast(1); invalidate(); return true }
            if (keyCode == KeyEvent.KEYCODE_ENTER || keyCode == KeyEvent.KEYCODE_NUMPAD_ENTER) { searchOpen = false; invalidate(); return true }
            if (keyCode == KeyEvent.KEYCODE_ESCAPE) { searchOpen = false; searchQuery = ""; invalidate(); return true }
            val ch = event.unicodeChar.toChar()
            if (!ch.isISOControl() && ch != '\u0000') {
                if (searchQuery.length < 40) searchQuery += ch
                invalidate()
                return true
            }
            return true
        }
        return when (keyCode) {
            KeyEvent.KEYCODE_DPAD_DOWN, KeyEvent.KEYCODE_PAGE_DOWN -> { scrollListBy(dp(64f)); true }
            KeyEvent.KEYCODE_DPAD_UP, KeyEvent.KEYCODE_PAGE_UP -> { scrollListBy(-dp(64f)); true }
            KeyEvent.KEYCODE_ENTER, KeyEvent.KEYCODE_DPAD_CENTER, KeyEvent.KEYCODE_NUMPAD_ENTER -> {
                rowRects.firstOrNull()?.second?.let { listener?.onOpenAgent(it) }
                true
            }
            KeyEvent.KEYCODE_BACK, KeyEvent.KEYCODE_ESCAPE -> { setExpanded(false); true }
            else -> super.onKeyDown(keyCode, event)
        }
    }

    // ── sizing ────────────────────────────────────────────────────
    private fun screenWidth(): Int {
        return if (Build.VERSION.SDK_INT >= 30) {
            wm.currentWindowMetrics.bounds.width()
        } else resources.displayMetrics.widthPixels
    }

    private fun screenHeight(): Int {
        return if (Build.VERSION.SDK_INT >= 30) {
            wm.currentWindowMetrics.bounds.height()
        } else resources.displayMetrics.heightPixels
    }

    private fun topInset(): Int {
        val id = resources.getIdentifier("status_bar_height", "dimen", "android")
        return if (id > 0) resources.getDimensionPixelSize(id) else dp(24f).toInt()
    }

    private fun bottomInset(): Int {
        val id = resources.getIdentifier("navigation_bar_height", "dimen", "android")
        return if (id > 0) resources.getDimensionPixelSize(id) else 0
    }

    private fun collapsedW(): Float = (if (edge == "left" || edge == "right") 44f else 196f) * density * scale
    private fun collapsedH(): Float = (if (edge == "left" || edge == "right") 196f else 44f) * density * scale
    private fun panelW(): Float = min(screenWidth() - dp(20f), 420f * density) * min(scale, 1.15f)
    private fun panelH(): Float = min(screenHeight() - dp(80f), 500f * density) * min(scale, 1.15f)

    private fun curW(): Float = collapsedW() + (panelW() - collapsedW()) * progress
    private fun curH(): Float = collapsedH() + (panelH() - collapsedH()) * progress

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        setMeasuredDimension(curW().roundToInt().coerceAtLeast(1), curH().roundToInt().coerceAtLeast(1))
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        if (::wm.isInitialized) post { applyAnchor() }
    }

    private fun placeInitial() {
        val sw = screenWidth(); val sh = screenHeight()
        if (prefs.posX >= 0 && prefs.posY >= 0 && edge == "floating") {
            anchorX = prefs.posX.toFloat(); anchorY = prefs.posY.toFloat()
        } else if (edge == "left" || edge == "right") {
            anchorY = if (prefs.posY >= 0) prefs.posY.toFloat() else sh / 2f
        } else {
            anchorX = if (prefs.posX >= 0) prefs.posX.toFloat() else sw / 2f
        }
        applyAnchor()
    }

    private fun applyAnchor() {
        if (!::wm.isInitialized || !::params.isInitialized) return
        val sw = screenWidth(); val sh = screenHeight()
        val w = width.takeIf { it > 0 } ?: curW().roundToInt()
        val h = height.takeIf { it > 0 } ?: curH().roundToInt()
        val top = topInset(); val bottom = bottomInset()
        val x: Int
        val y: Int
        when (edge) {
            "top" -> { x = (anchorX - w / 2f).roundToInt().coerceIn(0, max(0, sw - w)); y = top }
            "bottom" -> { x = (anchorX - w / 2f).roundToInt().coerceIn(0, max(0, sw - w)); y = max(top, sh - bottom - h) }
            "left" -> { x = 0; y = (anchorY - h / 2f).roundToInt().coerceIn(top, max(top, sh - bottom - h)) }
            "right" -> { x = max(0, sw - w); y = (anchorY - h / 2f).roundToInt().coerceIn(top, max(top, sh - bottom - h)) }
            else -> {
                x = (anchorX - w / 2f).roundToInt().coerceIn(0, max(0, sw - w))
                y = (anchorY - h / 2f).roundToInt().coerceIn(top, max(top, sh - bottom - h))
            }
        }
        if (params.x != x || params.y != y) {
            params.x = x; params.y = y
            try { wm.updateViewLayout(this, params) } catch (_: Exception) {}
        }
        if (edge == "floating") { prefs.posX = anchorX.toInt(); prefs.posY = anchorY.toInt() }
        else if (edge == "left" || edge == "right") prefs.posY = anchorY.toInt()
        else prefs.posX = anchorX.toInt()
    }

    private fun snapOrFloat() {
        val sw = screenWidth().toFloat(); val sh = screenHeight().toFloat()
        val cx = params.x + width / 2f
        val cy = params.y + height / 2f
        val nearest = nearestEdgeFor(cx, cy)
        if (nearest != null) {
            edge = nearest
            if (nearest == "top" || nearest == "bottom") anchorX = cx else anchorY = cy
            prefs.edge = edge
            performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY)
            animateToAnchor()
        } else {
            edge = "floating"
            anchorX = cx; anchorY = cy
            prefs.edge = edge
            prefs.posX = cx.toInt(); prefs.posY = cy.toInt()
        }
        invalidate()
    }

    private fun nearestEdgeFor(cx: Float, cy: Float): String? {
        val sw = screenWidth().toFloat(); val sh = screenHeight().toFloat()
        val top = topInset().toFloat(); val bottom = bottomInset().toFloat()
        val dTop = cy - top; val dBottom = sh - bottom - cy; val dLeft = cx; val dRight = sw - cx
        return listOf("top" to dTop, "bottom" to dBottom, "left" to dLeft, "right" to dRight)
            .filter { it.second in 0f..snapThreshold }.minByOrNull { it.second }?.first
    }

    private fun animateToAnchor() {
        val sw = screenWidth(); val sh = screenHeight()
        val w = width; val h = height
        val top = topInset(); val bottom = bottomInset()
        val tx: Int; val ty: Int
        when (edge) {
            "top" -> { tx = (anchorX - w / 2f).roundToInt().coerceIn(0, max(0, sw - w)); ty = top }
            "bottom" -> { tx = (anchorX - w / 2f).roundToInt().coerceIn(0, max(0, sw - w)); ty = max(top, sh - bottom - h) }
            "left" -> { tx = 0; ty = (anchorY - h / 2f).roundToInt().coerceIn(top, max(top, sh - bottom - h)) }
            "right" -> { tx = max(0, sw - w); ty = (anchorY - h / 2f).roundToInt().coerceIn(top, max(top, sh - bottom - h)) }
            else -> return
        }
        val sx = params.x; val sy = params.y
        ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 260L
            interpolator = DecelerateInterpolator(2f)
            addUpdateListener {
                val t = it.animatedValue as Float
                params.x = (sx + (tx - sx) * t).roundToInt()
                params.y = (sy + (ty - sy) * t).roundToInt()
                try { wm.updateViewLayout(this@NotchView, params) } catch (_: Exception) {}
            }
            start()
        }
    }

    // ── touch ─────────────────────────────────────────────────────
    override fun onTouchEvent(event: MotionEvent): Boolean {
        scaleDetector.onTouchEvent(event)
        if (scaleDetector.isInProgress) {
            dragging = false; scrolling = false; tapCandidate = false
            return true
        }
        when (event.actionMasked) {
            MotionEvent.ACTION_OUTSIDE -> {
                // Tapping anywhere outside the expanded panel (another app, empty area) closes it.
                if (expanded) { setExpanded(false); return true }
                return false
            }
            MotionEvent.ACTION_DOWN -> {
                activeId = event.getPointerId(0)
                downRawX = event.rawX; downRawY = event.rawY
                lastX = event.rawX; lastY = event.rawY
                moved = false; dragging = false; scrolling = false; tapCandidate = true
                downInList = expanded && progress > 0.8f && listRect.contains(event.x, event.y)
                swiping = false; swipeDx = 0f
                downRow = if (downInList) rowAt(event.y) else null
                return true
            }
            MotionEvent.ACTION_MOVE -> {
                val idx = event.findPointerIndex(activeId)
                if (idx < 0) return true
                val rx = event.getX(idx) + (event.rawX - event.getX(idx)) // raw per-pointer via getRawX(index) unavailable; use average delta
                val rawDx = event.rawX - lastX
                val rawDy = event.rawY - lastY
                val dx = rawDx; val dy = rawDy
                if (!expanded) {
                    if (!dragging && hypot(event.rawX - downRawX, event.rawY - downRawY) > touchSlop) {
                        dragging = true; tapCandidate = false
                        edge = "floating"; prefs.edge = edge
                    }
                    if (dragging) {
                        val sw = screenWidth(); val sh = screenHeight()
                        params.x = (params.x + dx).roundToInt().coerceIn(0, max(0, sw - width))
                        params.y = (params.y + dy).roundToInt().coerceIn(topInset(), max(topInset(), sh - bottomInset() - height))
                        try { wm.updateViewLayout(this, params) } catch (_: Exception) {}
                        moved = true
                        val hint = nearestEdgeFor(params.x + width / 2f, params.y + height / 2f)
                        if (hint != snapHint) { snapHint = hint; invalidate() }
                    }
                } else if (downInList) {
                    val row = downRow
                    if (!swiping && row != null && abs(event.rawX - downRawX) > abs(event.rawY - downRawY) * 1.3f && abs(event.rawX - downRawX) > touchSlop) {
                        swiping = true; scrolling = false; tapCandidate = false
                        swipeAgentId = row.id
                    }
                    if (swiping) {
                        val maxSwipe = dp(84f)
                        swipeDx = (swipeDx + dx).coerceIn(-maxSwipe, maxSwipe)
                        invalidate()
                    } else {
                        if (!scrolling && abs(event.rawY - downRawY) > touchSlop) { scrolling = true; tapCandidate = false }
                        if (scrolling) {
                            scrollOffset = (scrollOffset - dy).coerceIn(0f, maxScroll)
                            invalidate()
                        }
                    }
                } else if (hypot(event.rawX - downRawX, event.rawY - downRawY) > touchSlop) {
                    tapCandidate = false
                }
                lastX = event.rawX; lastY = event.rawY
                return true
            }
            MotionEvent.ACTION_POINTER_UP -> {
                if (event.getPointerId(event.actionIndex) == activeId) {
                    val newIndex = if (event.actionIndex == 0) 1 else 0
                    if (newIndex < event.pointerCount) {
                        activeId = event.getPointerId(newIndex)
                        lastX = event.rawX; lastY = event.rawY
                    }
                }
                return true
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                if (event.actionMasked == MotionEvent.ACTION_CANCEL) { dragging = false; scrolling = false; snapHint = null; invalidate(); return true }
                snapHint = null
                if (!expanded) {
                    if (dragging) { snapOrFloat(); dragging = false; invalidate() }
                    else if (tapCandidate) { performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY); setExpanded(true) }
                } else if (swiping) {
                    val row = downRow
                    if (row != null && abs(swipeDx) > dp(36f)) {
                        performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY)
                        if (swipeDx > 0f) {
                            // Swipe right: pin/unpin (green reveal).
                            val next = !pins.contains(row.id)
                            if (next) pins.add(row.id) else pins.remove(row.id)
                            prefs.pins = pins
                            listener?.onPin(row, next)
                        } else {
                            // Swipe left: dismiss/ack (red reveal).
                            dismissed.add(row.id)
                            listener?.onAck(row)
                        }
                    }
                    swiping = false; swipeDx = 0f; swipeAgentId = null; downRow = null
                    invalidate()
                } else if (tapCandidate && progress > 0.8f) {
                    handleTap(event.x, event.y)
                }
                scrolling = false
                return true
            }
        }
        return super.onTouchEvent(event)
    }

    private fun handleTap(x: Float, y: Float) {
        if (collapseRect.contains(x, y)) { performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY); setExpanded(false); return }
        if (closeRect.contains(x, y)) { listener?.onCloseNotch(); return }
        if (tabAgentsRect.contains(x, y)) { if (tab != "agents") { tab = "agents"; scrollOffset = 0f; invalidate() }; return }
        if (tabCostRect.contains(x, y)) { if (tab != "cost") { tab = "cost"; scrollOffset = 0f; invalidate() }; return }
        for ((rect, action) in filterRects) {
            if (rect.contains(x, y)) {
                performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY)
                if (action == "search") { searchOpen = !searchOpen; if (!searchOpen) searchQuery = "" }
                else { filter = action; scrollOffset = 0f }
                invalidate(); return
            }
        }
        if (searchRect.contains(x, y)) { searchOpen = true; invalidate(); return }
        for ((rect, action, agent) in detailRects) {
            if (rect.contains(x, y)) {
                performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY)
                when (action) {
                    "open" -> listener?.onOpenAgent(agent)
                    "ack" -> { dismissed.add(agent.id); listener?.onAck(agent) }
                    "pin" -> {
                        val next = !pins.contains(agent.id)
                        if (next) pins.add(agent.id) else pins.remove(agent.id)
                        prefs.pins = pins
                        listener?.onPin(agent, next)
                    }
                    "mute" -> {
                        val next = !mutes.contains(agent.id)
                        if (next) mutes.add(agent.id) else mutes.remove(agent.id)
                        prefs.mutes = mutes
                        listener?.onMute(agent, next)
                    }
                }
                invalidate(); return
            }
        }
        for ((rect, action, agent) in actionRects) {
            if (rect.contains(x, y)) {
                performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY)
                val decision = when (action) { "approve" -> "once"; "deny" -> "reject"; else -> "" }
                listener?.onControl(agent, if (action == "stop") "interrupt" else "permission", decision)
                return
            }
        }
        if (budgetMinusRect.contains(x, y) || budgetPlusRect.contains(x, y)) {
            val cur = snapshot?.budget?.dailyInr ?: prefs.budgetInr
            val step = if (cur >= 1000) 100.0 else if (cur >= 100) 50.0 else if (cur >= 20) 10.0 else 5.0
            val next = if (budgetPlusRect.contains(x, y)) cur + step else max(0.0, cur - step)
            prefs.budgetInr = next
            listener?.onBudget(next)
            performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY)
            invalidate(); return
        }
        for ((rect, agent) in rowRects) {
            if (rect.contains(x, y)) {
                if (tab != "agents") return
                performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY)
                expandedId = if (expandedId == agent.id) null else agent.id
                invalidate()
                return
            }
        }
        if (headerRect.contains(x, y)) setExpanded(false)
    }

    private fun rowAt(y: Float): Agent? {
        val listY = y + scrollOffset
        return rows.firstOrNull { listY >= it.top && listY <= it.top + it.height }?.agent
    }

    private fun clampScroll() {
        val content = if (contentH > 0f) contentH else (snapshot?.agents?.size ?: 0) * (baseRowH + rowGap)
        maxScroll = max(0f, content - listRect.height())
        scrollOffset = scrollOffset.coerceIn(0f, maxScroll)
    }

    // ── drawing helpers ───────────────────────────────────────────
    private fun colorFor(overall: String): Triple<Int, Int, Int> = when (overall) {
        "error" -> Triple(0xFFFF453A.toInt(), 0xFFFF9E94.toInt(), 0xFFFF453A.toInt())
        "waiting" -> Triple(0xFFFFD60A.toInt(), 0xFFFFE58A.toInt(), 0xFFFFD60A.toInt())
        "attention" -> Triple(0xFFFFD60A.toInt(), 0xFFFFE58A.toInt(), 0xFFFFD60A.toInt())
        "offline" -> Triple(0xFF8E8E93.toInt(), 0xFFA1A1AA.toInt(), 0xFF8E8E93.toInt())
        else -> Triple(0xFF30D158.toInt(), 0xFF7EE8BC.toInt(), 0xFF30D158.toInt())
    }

    private fun effectiveOverall(): String {
        if (connection != "connected") return "offline"
        val s = snapshot ?: return "offline"
        if (s.agents.isEmpty()) return "green"
        return s.overall
    }

    private fun setText(sizeDp: Float, color: Int, tf: Typeface, align: Paint.Align = Paint.Align.LEFT, monoFont: Boolean = false) {
        paint.textSize = dp(sizeDp)
        paint.color = color
        paint.typeface = if (monoFont) mono else tf
        paint.textAlign = align
        paint.letterSpacing = 0f
    }

    private fun drawTextAt(canvas: Canvas, text: String, x: Float, cy: Float, sizeDp: Float, color: Int, tf: Typeface, align: Paint.Align = Paint.Align.LEFT, monoFont: Boolean = false) {
        setText(sizeDp, color, tf, align, monoFont)
        val fm = paint.fontMetrics
        val baseline = cy - (fm.ascent + fm.descent) / 2f
        canvas.drawText(text, x, baseline, paint)
    }

    private fun drawCaps(canvas: Canvas, text: String, x: Float, cy: Float, sizeDp: Float, color: Int) {
        setText(sizeDp, color, bold, Paint.Align.LEFT, monoFont = true)
        paint.letterSpacing = 0.12f
        val fm = paint.fontMetrics
        canvas.drawText(text, x, cy - (fm.ascent + fm.descent) / 2f, paint)
        paint.letterSpacing = 0f
    }

    private fun ellipsize(text: String, maxWidth: Float, sizeDp: Float, tf: Typeface, monoFont: Boolean = false): String {
        setText(sizeDp, Color.WHITE, tf, Paint.Align.LEFT, monoFont)
        if (paint.measureText(text) <= maxWidth) return text
        var end = text.length
        while (end > 1 && paint.measureText(text.substring(0, end) + "…") > maxWidth) end--
        return text.substring(0, end).trimEnd() + "…"
    }

    private fun drawGlass(canvas: Canvas, rect: RectF, radius: Float, attached: String?, tone: Int) {
        // Soft layered shadow (deeper for the expanded slab).
        paint.shader = null
        paint.style = Paint.Style.FILL
        paint.color = 0x3A000000
        canvas.drawRoundRect(rect.left, rect.top + dp(8f), rect.right, rect.bottom + dp(10f), radius, radius, paint)
        paint.color = 0x24000000
        canvas.drawRoundRect(rect.left - dp(3f), rect.top + dp(3f), rect.right + dp(3f), rect.bottom + dp(16f), radius, radius, paint)

        // Translucent tinted glass body: the wallpaper / app behind stays visible.
        val body = RectF(rect)
        paint.color = 0xCC0E131A.toInt()
        val grad = LinearGradient(0f, body.top, 0f, body.bottom,
            0xD41C222C.toInt(), 0xC4090C11.toInt(), Shader.TileMode.CLAMP)
        paint.shader = grad
        canvas.drawRoundRect(body, radius, radius, paint)
        paint.shader = null

        // Diagonal specular sheen (top-left light catch).
        val sheen = LinearGradient(body.left, body.top, body.right, body.bottom,
            0x1FFFFFFF, 0x05FFFFFF, Shader.TileMode.CLAMP)
        paint.shader = sheen
        canvas.drawRoundRect(body, radius, radius, paint)
        paint.shader = null

        // Attached edge: keep straight sides, no rounding on that edge.
        if (attached != null) {
            paint.color = when (attached) {
                "top" -> 0xD4161B23.toInt()
                "bottom" -> 0xC4090C11.toInt()
                else -> 0xCC10151C.toInt()
            }
            when (attached) {
                "top" -> canvas.drawRect(body.left, body.top, body.right, body.top + radius, paint)
                "bottom" -> canvas.drawRect(body.left, body.bottom - radius, body.right, body.bottom, paint)
                "left" -> canvas.drawRect(body.left, body.top, body.left + radius, body.bottom, paint)
                "right" -> canvas.drawRect(body.right - radius, body.top, body.right, body.bottom, paint)
            }
        }

        // Top inner light lip: a soft white band fading into the glass.
        val lipH = dp(34f)
        val lip = LinearGradient(0f, body.top, 0f, body.top + lipH,
            0x2EFFFFFF, 0x00FFFFFF, Shader.TileMode.CLAMP)
        paint.shader = lip
        canvas.save()
        val clip = Path().apply { addRoundRect(body, radius, radius, Path.Direction.CW) }
        canvas.clipPath(clip)
        canvas.drawRect(body.left, body.top, body.right, body.top + lipH, paint)
        // Bottom inner glow
        val glow = LinearGradient(0f, body.bottom - dp(26f), 0f, body.bottom,
            0x00FFFFFF, 0x16FFFFFF, Shader.TileMode.CLAMP)
        paint.shader = glow
        canvas.drawRect(body.left, body.bottom - dp(26f), body.right, body.bottom, paint)
        paint.shader = null
        canvas.restore()

        // Specular rim + inner hairline.
        stroke.style = Paint.Style.STROKE
        stroke.color = 0x66FFFFFF; stroke.strokeWidth = dp(1.2f)
        canvas.drawRoundRect(RectF(body.left + dp(0.6f), body.top + dp(0.6f), body.right - dp(0.6f), body.bottom - dp(0.6f)), radius - dp(0.6f), radius - dp(0.6f), stroke)
        stroke.color = 0x24FFFFFF; stroke.strokeWidth = dp(1f)
        canvas.drawRoundRect(RectF(body.left + dp(2.4f), body.top + dp(2.4f), body.right - dp(2.4f), body.bottom - dp(2.4f)), (radius - dp(2.4f)).coerceAtLeast(0f), (radius - dp(2.4f)).coerceAtLeast(0f), stroke)
        // Hide rim on the attached edge
        if (attached != null) {
            paint.shader = null; paint.style = Paint.Style.FILL; paint.color = 0xD4161B23.toInt()
            val c = dp(2f)
            when (attached) {
                "top" -> canvas.drawRect(body.left, body.top, body.right, body.top + c, paint)
                "bottom" -> canvas.drawRect(body.left, body.bottom - c, body.right, body.bottom, paint)
                "left" -> canvas.drawRect(body.left, body.top, body.left + c, body.bottom, paint)
                "right" -> canvas.drawRect(body.right - c, body.top, body.right, body.bottom, paint)
            }
        }
        // Status accent glow inside top edge
        paint.style = Paint.Style.FILL
        paint.color = (tone and 0x00FFFFFF) or 0x2A000000
        canvas.drawRoundRect(RectF(body.left + dp(radius * 0.6f), body.top + dp(1f), body.right - dp(radius * 0.6f), body.top + dp(2.6f)), dp(1f), dp(1f), paint)
    }

    private fun drawSignal(canvas: Canvas, cx: Float, cy: Float, overall: String, color: Int) {
        paint.style = Paint.Style.FILL
        paint.shader = null
        when (overall) {
            "green" -> {
                val hs = listOf(7f, 16f, 11f, 20f)
                var x = cx - dp(15f)
                for (h in hs) {
                    paint.color = color
                    val top = cy - dp(h) / 2f; val bottom = cy + dp(h) / 2f
                    canvas.drawRoundRect(x, top, x + dp(3f), bottom, dp(1.5f), dp(1.5f), paint)
                    x += dp(7f)
                }
            }
            "waiting" -> {
                paint.color = color
                canvas.drawRoundRect(cx - dp(6f), cy - dp(8f), cx - dp(2f), cy + dp(8f), dp(2f), dp(2f), paint)
                canvas.drawRoundRect(cx + dp(2f), cy - dp(8f), cx + dp(6f), cy + dp(8f), dp(2f), dp(2f), paint)
            }
            "attention", "error" -> drawTextAt(canvas, "!", cx, cy, 19f, color, bold, Paint.Align.CENTER, monoFont = true)
            else -> { paint.color = color; canvas.drawRoundRect(cx - dp(9f), cy - dp(2f), cx + dp(9f), cy + dp(2f), dp(2f), dp(2f), paint) }
        }
    }

    private fun drawLogo(canvas: Canvas, agent: Agent, left: Float, cy: Float, size: Float) {
        val d = if (agent.source == "opencode") opencodeIcon else claudeIcon
        val s = size.roundToInt()
        d?.setBounds(left.roundToInt(), (cy - s / 2f).roundToInt(), left.roundToInt() + s, (cy + s / 2f).roundToInt())
        d?.draw(canvas)
    }

    private fun drawPulse(canvas: Canvas, x: Float, cy: Float, color: Int) {
        paint.style = Paint.Style.FILL; paint.shader = null; paint.color = color
        canvas.drawRoundRect(x, cy - dp(3f), x + dp(2.5f), cy + dp(3f), dp(1.2f), dp(1.2f), paint)
        canvas.drawRoundRect(x + dp(4f), cy - dp(6.5f), x + dp(6.5f), cy + dp(6.5f), dp(1.2f), dp(1.2f), paint)
        canvas.drawRoundRect(x + dp(8f), cy - dp(4f), x + dp(10.5f), cy + dp(4f), dp(1.2f), dp(1.2f), paint)
    }

    private fun drawNotch(canvas: Canvas, rect: RectF, overall: String) {
        val (tone, toneTxt, _) = colorFor(overall)
        // A notch is an edge-anchored tab with real corners and straight sides — not a pill.
        val radius = if (edge == "floating") min(rect.width(), rect.height()) / 2f else dp(15f) * scale.coerceIn(0.85f, 1.15f)
        drawGlass(canvas, rect, radius, edge.takeIf { it != "floating" }, tone)
        val s = snapshot
        val count = if (s == null) "–" else s.agents.size.toString()
        val sub = when {
            connection != "connected" -> "bridge offline"
            s == null -> "connecting…"
            s.agents.isEmpty() -> "no agents running"
            else -> buildSummary(s)
        }
        val vertical = edge == "left" || edge == "right"
        if (vertical) {
            canvas.save()
            canvas.rotate(if (edge == "left") -90f else 90f, rect.centerX(), rect.centerY())
            val w = rect.height(); val h = rect.width()
            val rr = RectF(rect.centerX() - w / 2f, rect.centerY() - h / 2f, rect.centerX() + w / 2f, rect.centerY() + h / 2f)
            drawNotchContent(canvas, rr, count, sub, overall, tone, toneTxt, showSignal = true)
            canvas.restore()
        } else {
            drawNotchContent(canvas, rect, count, sub, overall, tone, toneTxt, showSignal = true)
        }
    }

    private fun formatElapsed(ms: Long): String {
        if (ms <= 0L) return ""
        val totalSec = ms / 1000L
        return when {
            totalSec < 60L -> "${totalSec}s"
            totalSec < 3600L -> "${totalSec / 60}m ${totalSec % 60}s"
            else -> "${totalSec / 3600}h ${(totalSec % 3600) / 60}m"
        }
    }

    private fun liveLabel(): String {
        if (connection == "connecting") return "CONNECTING"
        if (connection != "connected") return "OFFLINE"
        val generated = snapshot?.generatedAt ?: 0L
        if (generated <= 0L) return "LIVE"
        val ageSec = ((System.currentTimeMillis() - generated) / 1000L).coerceAtLeast(0L)
        return if (ageSec <= 10L) "LIVE" else "STALE ${ageSec}s"
    }

    private fun buildSummary(s: BridgeSnapshot): String {
        val working = s.agents.count { it.isActive }
        val waiting = s.agents.count { it.isWaiting }
        val errors = s.agents.count { it.isError }
        val soft = s.agents.count { it.isSoft }
        val badSources = s.sources.filter { it.value.status !in setOf("connected", "ok", "") }.keys
        if (errors == 0 && waiting == 0 && soft == 0 && badSources.isNotEmpty()) {
            val labels = badSources.map { if (it.startsWith("opencode")) "OpenCode" else "Claude" }.distinct()
            return labels.joinToString(" · ") + " offline"
        }
        return buildString {
            if (errors > 0) append("$errors error${if (errors > 1) "s" else ""} · ")
            if (waiting > 0) append("$waiting waiting · ")
            if (soft > 0) append("$soft done · ")
            append("$working running")
        }.removeSuffix(" · ")
    }

    private fun drawNotchContent(canvas: Canvas, rect: RectF, count: String, sub: String, overall: String, tone: Int, toneTxt: Int, showSignal: Boolean) {
        val cy = rect.centerY()
        val countSize = 24f * scale.coerceIn(0.8f, 1.2f)
        setText(countSize, 0xFFF5F5F7.toInt(), bold)
        val cw = paint.measureText(count)
        val left = rect.left + dp(14f)
        drawTextAt(canvas, count, left, cy - dp(1f), countSize, 0xFFF5F5F7.toInt(), bold)
        val lx = left + cw + dp(8f)
        val maxTextW = rect.right - dp(34f) - lx
        drawCaps(canvas, "AGENTS", lx, cy - dp(7f), 8f, 0xFF6E6E78.toInt())
        drawTextAt(canvas, ellipsize(sub, maxTextW, 10.5f, sans), lx, cy + dp(7f), 10.5f, toneTxt, sans)
        if (showSignal) drawSignal(canvas, rect.right - dp(20f), cy, overall, tone)
    }

    // ── v0.4 filtering / ordering helpers ─────────────────────────
    private fun matchesFilter(a: Agent): Boolean = when (filter) {
        "needs" -> a.needsYou || a.isSoft
        "running" -> a.isActive
        "done" -> a.isDone
        else -> true
    }

    private fun matchesSearch(a: Agent, q: String): Boolean {
        if (q.isBlank()) return true
        val hay = listOf(a.title, a.displayName, a.project, a.model, a.headline, a.userPrompt,
            a.lastMessage, a.currentCommand, a.currentTool).joinToString(" ").lowercase()
        return q.lowercase().split(" ").filter { it.isNotBlank() }.all { hay.contains(it) }
    }

    private fun visibleAgents(s: BridgeSnapshot?): List<Agent> {
        val all = s?.agents ?: return emptyList()
        val q = searchQuery.trim()
        val filtered = all.filter { a ->
            !dismissed.contains(a.id) && !mutes.contains(a.id) && matchesFilter(a) && matchesSearch(a, q)
        }
        // Pinned first, then keep backend order (running → waiting/error → done).
        val pinned = filtered.filter { pins.contains(it.id) || it.pinned }
        val rest = filtered.filter { !(pins.contains(it.id) || it.pinned) }
        return pinned + rest
    }

    private fun fmtInr(v: Double): String {
        val abs = kotlin.math.abs(v)
        return when {
            abs >= 1000 -> "₹" + String.format("%.1fk", v / 1000.0)
            abs >= 10 -> "₹" + String.format("%.0f", v)
            else -> "₹" + String.format("%.2f", v)
        }
    }

    private fun shortModel(m: String): String {
        val base = m.substringAfterLast('/')
        val trimmed = base.removePrefix("deepseek").removePrefix("claude-")
        return if (trimmed.length > 16) trimmed.take(15) + "…" else trimmed
    }

    private fun fmtTokens(n: Int): String = when {
        n >= 1_000_000 -> String.format("%.1fM", n / 1_000_000.0)
        n >= 1_000 -> String.format("%.1fk", n / 1000.0)
        else -> n.toString()
    }

    private fun drawPill(canvas: Canvas, rect: RectF, label: String, active: Boolean, tone: Int = 0xFF30D158.toInt()) {
        paint.style = Paint.Style.FILL; paint.shader = null
        paint.color = if (active) (tone and 0x00FFFFFF) or 0x33000000 else 0x14FFFFFF
        canvas.drawRoundRect(rect, rect.height() / 2f, rect.height() / 2f, paint)
        if (active) {
            stroke.color = (tone and 0x00FFFFFF) or 0x88000000.toInt(); stroke.strokeWidth = dp(1f); stroke.style = Paint.Style.STROKE
            canvas.drawRoundRect(rect, rect.height() / 2f, rect.height() / 2f, stroke)
        }
        drawTextAt(canvas, label, rect.centerX(), rect.centerY() - dp(0.5f), 9.5f,
            if (active) 0xFFF5F5F7.toInt() else 0xFFA1A1AA.toInt(), if (active) bold else sans, Paint.Align.CENTER)
    }

    // ── panel ─────────────────────────────────────────────────────
    private fun drawPanel(canvas: Canvas, rect: RectF, overall: String) {
        val (tone, toneTxt, _) = colorFor(overall)
        val radius = dp(24f)
        drawGlass(canvas, rect, radius, edge.takeIf { it != "floating" }, tone)
        val s = snapshot
        val headerH = dp(56f)
        headerRect.set(rect.left, rect.top, rect.right, rect.top + headerH)
        val cy = rect.top + headerH / 2f
        val count = if (s == null) "–" else s.agents.size.toString()
        val left = rect.left + dp(18f)
        setText(24f, 0xFFF5F5F7.toInt(), bold)
        val cw = paint.measureText(count)
        drawTextAt(canvas, count, left, cy - dp(1f), 24f, 0xFFF5F5F7.toInt(), bold)
        val lx = left + cw + dp(10f)
        val sub = when {
            connection != "connected" -> "bridge offline"
            s == null -> "connecting…"
            s.agents.isEmpty() -> "no agents running"
            else -> buildSummary(s)
        }
        drawCaps(canvas, "AGENTS", lx, cy - dp(8f), 8f, 0xFF6E6E78.toInt())
        drawTextAt(canvas, ellipsize(sub, rect.right - dp(148f) - lx, 10.5f, sans), lx, cy + dp(8f), 10.5f, toneTxt, sans)
        // Close (collapse) button: 44dp touch target, 30dp visual circle with ×
        val closeBtn = RectF(rect.right - dp(12f) - dp(44f), cy - dp(22f), rect.right - dp(12f), cy + dp(22f))
        collapseRect.set(closeBtn)
        val dot = dp(15f)
        val cxc = closeBtn.centerX(); val cyc = closeBtn.centerY()
        paint.style = Paint.Style.FILL; paint.shader = null; paint.color = 0x1FFFFFFF
        canvas.drawCircle(cxc, cyc, dot, paint)
        stroke.color = 0xFFF5F5F7.toInt(); stroke.strokeWidth = dp(1.8f); stroke.style = Paint.Style.STROKE; stroke.strokeCap = Paint.Cap.ROUND
        val xr = dp(4.6f)
        canvas.drawLine(cxc - xr, cyc - xr, cxc + xr, cyc + xr, stroke)
        canvas.drawLine(cxc + xr, cyc - xr, cxc - xr, cyc + xr, stroke)
        // Live connection readout left of the close button
        val live = liveLabel()
        val liveColor = when {
            live == "LIVE" -> 0xFF30D158.toInt()
            live.startsWith("STALE") || live == "CONNECTING" -> 0xFFFFD60A.toInt()
            else -> 0xFF8E8E93.toInt()
        }
        drawTextAt(canvas, live, closeBtn.left - dp(10f), cy - dp(1f), 8f, liveColor, mono, Paint.Align.RIGHT, true)
        setText(8f, liveColor, mono, Paint.Align.RIGHT, true)
        val liveW = paint.measureText(live)
        paint.style = Paint.Style.FILL; paint.shader = null; paint.color = liveColor
        canvas.drawCircle(closeBtn.left - dp(10f) - liveW - dp(7f), cy - dp(1f), dp(2.4f), paint)

        // Tabs: Agents | Cost
        val tabY = rect.top + headerH + dp(4f)
        val tabH = dp(28f)
        val tabW = dp(74f)
        tabAgentsRect.set(rect.left + dp(12f), tabY, rect.left + dp(12f) + tabW, tabY + tabH)
        tabCostRect.set(tabAgentsRect.right + dp(6f), tabY, tabAgentsRect.right + dp(6f) + tabW, tabY + tabH)
        drawPill(canvas, tabAgentsRect, "Agents", tab == "agents", 0xFF30D158.toInt())
        drawPill(canvas, tabCostRect, "Cost", tab == "cost", 0xFFFFD60A.toInt())
        // Search button on the right of tabs
        val sb = RectF(rect.right - dp(12f) - dp(30f), tabY, rect.right - dp(12f), tabY + tabH)
        drawPill(canvas, sb, "⌕", searchOpen || searchQuery.isNotBlank(), 0xFF5AC8FA.toInt())
        filterRects.add(sb to "search")

        val bodyTop = tabY + tabH + dp(6f)
        closeRect.setEmpty()
        rowRects.clear(); actionRects.clear(); detailRects.clear()
        filterRects.clear()
        filterRects.add(sb to "search")
        if (tab == "cost") {
            listRect.set(rect.left + dp(10f), bodyTop, rect.right - dp(10f), rect.bottom - dp(10f))
            drawCostTab(canvas, listRect, s, toneTxt)
            return
        }

        // Search field row (when open or query present)
        var listTop = bodyTop
        if (searchOpen || searchQuery.isNotBlank()) {
            val sr = RectF(rect.left + dp(12f), bodyTop, rect.right - dp(12f), bodyTop + dp(30f))
            searchRect.set(sr)
            paint.style = Paint.Style.FILL; paint.shader = null; paint.color = 0x1FFFFFFF
            canvas.drawRoundRect(sr, dp(9f), dp(9f), paint)
            val shown = if (searchQuery.isBlank()) "Search agents…" else searchQuery
            drawTextAt(canvas, ellipsize(shown, sr.width() - dp(20f), 11f, sans), sr.left + dp(10f), sr.centerY(), 11f,
                if (searchQuery.isBlank()) 0xFF6E6E78.toInt() else 0xFFF5F5F7.toInt(), sans)
            if (searchOpen && searchQuery.isBlank()) {
                paint.color = 0xFF5AC8FA.toInt()
                canvas.drawRect(sr.left + dp(12f) + dp(78f), sr.top + dp(7f), sr.left + dp(12f) + dp(79f), sr.bottom - dp(7f), paint)
            }
            listTop = sr.bottom + dp(6f)
        } else searchRect.setEmpty()

        // Filter chips: Needs you / Running / Done / All
        val chips = listOf("needs" to "Needs you", "running" to "Running", "done" to "Done", "all" to "All")
        val chipH = dp(24f)
        var cx = rect.left + dp(12f)
        val chipY = listTop
        for ((key, label) in chips) {
            setText(9.5f, 0, bold)
            val w = paint.measureText(label) + dp(18f)
            val cr = RectF(cx, chipY, cx + w, chipY + chipH)
            val n = when (key) {
                "needs" -> (s?.agents ?: emptyList()).count { it.needsYou || it.isSoft }
                "running" -> (s?.agents ?: emptyList()).count { it.isActive }
                "done" -> (s?.agents ?: emptyList()).count { it.isDone }
                else -> s?.agents?.size ?: 0
            }
            val activeTone = when (key) { "needs" -> 0xFFFFD60A.toInt(); "running" -> 0xFF30D158.toInt(); else -> 0xFF5AC8FA.toInt() }
            drawPill(canvas, cr, "$label $n", filter == key, activeTone)
            filterRects.add(cr to key)
            cx = cr.right + dp(5f)
        }
        listTop = chipY + chipH + dp(6f)

        listRect.set(rect.left + dp(10f), listTop, rect.right - dp(10f), rect.bottom - dp(10f))
        val agents = visibleAgents(s)
        empty = agents.isEmpty()
        if (agents.isEmpty()) {
            drawEmpty(canvas, rect, overall, toneTxt)
            return
        }

        // Layout: base rows + expanded detail height
        rows = buildRowLayout(agents, listRect.top)
        contentH = (rows.lastOrNull()?.let { it.top + it.height } ?: 0f) + dp(4f)
        maxScroll = max(0f, contentH - listRect.height())
        scrollOffset = scrollOffset.coerceIn(0f, maxScroll)
        val save = canvas.save()
        canvas.clipRect(listRect)
        for (r in rows) {
            val top = r.top - scrollOffset
            if (top + r.height < listRect.top - 1 || top > listRect.bottom + 1) continue
            val rr = RectF(listRect.left, top, listRect.right, top + r.height)
            drawRow(canvas, rr, r.agent, overall, r.expanded)
            rowRects.add(rr to r.agent)
        }
        canvas.restoreToCount(save)
        if (scrollOffset > 1f) {
            paint.shader = LinearGradient(0f, listRect.top, 0f, listRect.top + dp(18f), 0xE60A0E14.toInt(), 0x000A0E14, Shader.TileMode.CLAMP)
            canvas.drawRect(listRect.left, listRect.top, listRect.right, listRect.top + dp(18f), paint)
            paint.shader = null
        }
        if (maxScroll - scrollOffset > 1f) {
            paint.shader = LinearGradient(0f, listRect.bottom - dp(18f), 0f, listRect.bottom, 0x000A0E14, 0xE60A0E14.toInt(), Shader.TileMode.CLAMP)
            canvas.drawRect(listRect.left, listRect.bottom - dp(18f), listRect.right, listRect.bottom, paint)
            paint.shader = null
        }
    }

    private fun buildRowLayout(agents: List<Agent>, top0: Float): List<RowBox> {
        val out = ArrayList<RowBox>(agents.size)
        var y = top0
        for (a in agents) {
            val exp = expandedId == a.id
            val h = if (exp) baseRowH + detailH + dp(4f) else baseRowH
            out.add(RowBox(a, y, h, exp))
            y += h + rowGap
        }
        return out
    }

    private fun drawEmpty(canvas: Canvas, rect: RectF, overall: String, toneTxt: Int) {
        val cx = rect.centerX()
        var cy = listRect.top + listRect.height() * 0.26f
        val filtered = (snapshot?.agents?.isNotEmpty() == true)
        if (filtered) {
            // Filtered empty state: short hint, no Close notch button.
            drawTextAt(canvas, "No agents match", cx, cy, 14f, 0xFFF5F5F7.toInt(), bold, Paint.Align.CENTER)
            cy += dp(18f)
            drawTextAt(canvas, "Try another filter or clear the search", cx, cy, 10.5f, 0xFFA1A1AA.toInt(), sans, Paint.Align.CENTER)
            return
        }
        val hs = listOf(8f, 22f, 14f, 26f)
        var x = cx - dp(20f)
        for (h in hs) {
            paint.color = 0x40FFFFFF
            canvas.drawRoundRect(x, cy - dp(h) / 2f, x + dp(4f), cy + dp(h) / 2f, dp(2f), dp(2f), paint)
            x += dp(10f)
        }
        cy += dp(34f)
        drawTextAt(canvas, "No agents running", cx, cy, 15f, 0xFFF5F5F7.toInt(), bold, Paint.Align.CENTER)
        cy += dp(20f)
        val lines = listOf("Start Claude Code or OpenCode inside Ubuntu.", "Sessions appear here the moment they begin.")
        for (line in lines) {
            drawTextAt(canvas, line, cx, cy, 10.5f, 0xFFA1A1AA.toInt(), sans, Paint.Align.CENTER)
            cy += dp(15f)
        }
        cy += dp(18f)
        val bw = dp(126f); val bh = dp(34f)
        closeRect.set(cx - bw / 2f, cy - bh / 2f, cx + bw / 2f, cy + bh / 2f)
        paint.style = Paint.Style.FILL; paint.shader = null; paint.color = 0x14FFFFFF
        canvas.drawRoundRect(closeRect, bh / 2f, bh / 2f, paint)
        stroke.color = 0x59FFFFFF; stroke.strokeWidth = dp(1f); stroke.style = Paint.Style.STROKE
        canvas.drawRoundRect(closeRect, bh / 2f, bh / 2f, stroke)
        drawTextAt(canvas, "Close notch", cx, cy - dp(1f), 11f, 0xFFF5F5F7.toInt(), bold, Paint.Align.CENTER)
    }

    private fun drawRow(canvas: Canvas, rr: RectF, a: Agent, overall: String, expanded: Boolean) {
        val dim = connection != "connected"
        val waiting = a.isWaiting
        val error = a.isError
        val soft = a.isSoft
        val pinned = pins.contains(a.id) || a.pinned
        val rowTone = when {
            error -> 0xFFFF453A.toInt()
            waiting -> 0xFFFFD60A.toInt()
            soft -> 0xFFFFD60A.toInt()
            a.isActive -> 0xFF30D158.toInt()
            else -> 0xFF30D158.toInt()
        }
        val rowToneTxt = when {
            error -> 0xFFFF9E94.toInt()
            waiting || soft -> 0xFFFFE58A.toInt()
            else -> 0xFF7EE8BC.toInt()
        }

        // Swipe reveal (red on left-drag = dismiss, green on right-drag = pin)
        val swipeActive = swiping && swipeAgentId == a.id
        if (swipeActive && abs(swipeDx) > 1f) {
            val reveal = abs(swipeDx)
            paint.style = Paint.Style.FILL; paint.shader = null
            if (swipeDx < 0f) {
                paint.color = 0xFFFF453A.toInt()
                canvas.drawRoundRect(rr, dp(13f), dp(13f), paint)
                drawTextAt(canvas, if (abs(swipeDx) > dp(36f)) "DISMISS" else "→", rr.right - dp(16f), rr.top + dp(31f), 10f, 0xFFFFFFFF.toInt(), bold, Paint.Align.RIGHT)
            } else {
                paint.color = 0xFF30D158.toInt()
                canvas.drawRoundRect(rr, dp(13f), dp(13f), paint)
                drawTextAt(canvas, if (abs(swipeDx) > dp(36f)) (if (pinned) "UNPIN" else "PIN") else "←", rr.left + dp(16f), rr.top + dp(31f), 10f, 0xFF06090D.toInt(), bold, Paint.Align.LEFT)
            }
        }
        val shift = if (swipeActive) swipeDx else 0f
        val save = canvas.save()
        if (swipeActive && shift != 0f) canvas.translate(shift, 0f)

        val cardH = if (expanded) baseRowH + detailH + dp(4f) else baseRowH
        val card = RectF(rr.left, rr.top, rr.right, rr.top + cardH)
        paint.style = Paint.Style.FILL; paint.shader = null
        paint.color = when {
            waiting -> 0x26FFD60A
            error -> 0x24FF453A
            pinned -> 0x1A30D158
            else -> 0x0FFFFFFF
        }
        canvas.drawRoundRect(card, dp(13f), dp(13f), paint)
        if (waiting || error || pinned) {
            stroke.color = when { waiting -> 0x55FFD60A; error -> 0x55FF453A; else -> 0x5530D158 }
            stroke.strokeWidth = dp(1f); stroke.style = Paint.Style.STROKE
            canvas.drawRoundRect(card, dp(13f), dp(13f), stroke)
        }
        // node
        paint.style = Paint.Style.FILL; paint.shader = null
        paint.color = rowTone
        val nx = rr.left + dp(12f); val ny = rr.top + dp(14f)
        canvas.drawCircle(nx, ny, dp(3.6f), paint)
        if (waiting) {
            stroke.color = 0x99FFD60A.toInt(); stroke.strokeWidth = dp(1f); stroke.style = Paint.Style.STROKE
            canvas.drawCircle(nx, ny, dp(6.4f), stroke)
        }
        // logo + title line
        val logoLeft = rr.left + dp(23f)
        drawLogo(canvas, a, logoLeft, ny, dp(15f))
        val titleX = logoLeft + dp(21f)
        drawTextAt(canvas, a.title, titleX, ny, 12.5f, if (dim) 0x99F5F5F7.toInt() else 0xFFF5F5F7.toInt(), bold)
        setText(12.5f, 0xFFF5F5F7.toInt(), bold)
        val titleW = paint.measureText(a.title)
        val model = shortModel(a.model)
        val modelW = if (model.isBlank()) 0f else { setText(9f, 0xFF6E6E78.toInt(), mono, Paint.Align.RIGHT, true); paint.measureText(model) }
        if (model.isNotBlank()) drawTextAt(canvas, model, rr.right - dp(12f), ny, 9f, 0xFF6E6E78.toInt(), mono, Paint.Align.RIGHT, true)
        val elapsedMs = when {
            waiting || soft || error -> (a.completedAt ?: a.updatedAt) - a.startedAt
            else -> System.currentTimeMillis() - a.startedAt
        }
        val elapsed = formatElapsed(elapsedMs)
        val elapsedW = if (elapsed.isBlank()) 0f else { setText(8.5f, 0xFF6E6E78.toInt(), mono, Paint.Align.RIGHT, true); paint.measureText(elapsed) }
        if (elapsed.isNotBlank()) drawTextAt(canvas, elapsed, rr.right - dp(12f) - modelW - dp(9f), ny, 8.5f, 0xFF6E6E78.toInt(), mono, Paint.Align.RIGHT, true)
        val sessX = titleX + titleW + dp(7f)
        var sessMax = rr.right - dp(12f) - modelW - elapsedW - dp(16f) - sessX
        if (pinned) sessMax -= dp(14f)
        if (sessMax > dp(20f)) {
            val label = (if (pinned) "★ " else "") + a.displayName.ifBlank { a.sessionId.take(8) }
            drawTextAt(canvas, ellipsize(label, sessMax, 10.5f, sans), sessX, ny + dp(0.5f), 10.5f,
                if (pinned) 0xFF7EE8BC.toInt() else 0xFFA1A1AA.toInt(), sans)
        }
        // prompt
        val promptY = rr.top + dp(34f)
        drawTextAt(canvas, ellipsize(a.userPrompt.ifBlank { a.lastPrompt.ifBlank { a.headline.ifBlank { "Waiting for prompt" } } }, rr.width() - dp(24f), 12f, bold),
            rr.left + dp(12f), promptY, 12f, if (dim) 0x99F5F5F7.toInt() else 0xFFF5F5F7.toInt(), bold)
        // status line
        val statusY = rr.top + dp(50f)
        val sx = rr.left + dp(12f)
        val label: String
        val detail: String
        when {
            error -> { label = "Error"; detail = a.headline.ifBlank { "Tool failed" } }
            waiting -> { label = "Waiting for you"; detail = a.headline.ifBlank { "Approval needed" } }
            soft -> { label = "Finished"; detail = a.headline.ifBlank { "Turn complete" } }
            a.state == "tool" -> { label = "Running tool"; detail = (a.activity?.tool ?: a.currentTool) + "  " + (a.activity?.preview ?: a.currentCommand) }
            a.state == "thinking" || a.state == "working" -> { label = "Thinking"; detail = a.thinking.ifBlank { a.headline } }
            else -> { label = "Idle"; detail = a.headline.ifBlank { "No active turn" } }
        }
        var dx = sx
        if (a.isActive && !error && !waiting) {
            drawPulse(canvas, sx, statusY, rowTone)
            dx += dp(14f)
        }
        drawTextAt(canvas, label, dx, statusY, 10.5f, rowToneTxt, bold)
        setText(10.5f, rowToneTxt, bold)
        val lw = paint.measureText(label)
        val detailX = dx + lw + dp(7f)
        // Direct OpenCode controls: Approve/Deny on waiting rows, Stop on active rows.
        var actionLeft = rr.right - dp(12f)
        val bh = dp(21f)
        if (a.source == "opencode" && waiting) {
            val deny = RectF(rr.right - dp(12f) - dp(40f), statusY - bh / 2f, rr.right - dp(12f), statusY + bh / 2f)
            drawMiniButton(canvas, deny, "Deny", 0xFFFF453A.toInt())
            actionRects.add(Triple(deny, "deny", a))
            val approve = RectF(deny.left - dp(5f) - dp(54f), statusY - bh / 2f, deny.left - dp(5f), statusY + bh / 2f)
            drawMiniButton(canvas, approve, "Approve", 0xFF30D158.toInt())
            actionRects.add(Triple(approve, "approve", a))
            actionLeft = approve.left
        } else if (a.source == "opencode" && a.isActive && !error) {
            val stop = RectF(rr.right - dp(12f) - dp(40f), statusY - bh / 2f, rr.right - dp(12f), statusY + bh / 2f)
            drawMiniButton(canvas, stop, "Stop", 0xFFFF9E94.toInt())
            actionRects.add(Triple(stop, "stop", a))
            actionLeft = stop.left
        } else if (!expanded) {
            // Cost chip on the right of the status line when known.
            if (a.usage.costInr > 0.0) {
                val costTxt = fmtInr(a.usage.costInr)
                setText(9f, 0xFF6E6E78.toInt(), mono, Paint.Align.RIGHT, true)
                val cw2 = paint.measureText(costTxt)
                drawTextAt(canvas, costTxt, rr.right - dp(12f), statusY, 9f, 0xFF6E6E78.toInt(), mono, Paint.Align.RIGHT, true)
                actionLeft = rr.right - dp(12f) - cw2 - dp(6f)
            }
            // Expand chevron
            stroke.color = 0xFF6E6E78.toInt(); stroke.strokeWidth = dp(1.5f); stroke.style = Paint.Style.STROKE; stroke.strokeCap = Paint.Cap.ROUND
            val chevX = rr.right - dp(8f)
            canvas.drawLine(chevX - dp(4f), statusY - dp(2f), chevX, statusY + dp(2f), stroke)
            canvas.drawLine(chevX, statusY + dp(2f), chevX + dp(4f), statusY - dp(2f), stroke)
        }
        val avail = actionLeft - dp(6f) - detailX
        if (avail > dp(20f)) {
            drawTextAt(canvas, ellipsize(detail, avail, 10.5f, sans), detailX, statusY, 10.5f, 0xFFA1A1AA.toInt(), sans)
        }
        canvas.restoreToCount(save)

        if (expanded) {
            val dRect = RectF(rr.left, rr.top + baseRowH + dp(2f), rr.right, rr.top + cardH)
            drawAgentDetail(canvas, dRect, a)
        }
    }

    private fun drawAgentDetail(canvas: Canvas, r: RectF, a: Agent) {
        val pad = dp(12f)
        var y = r.top + dp(8f)
        val x = r.left + pad
        val w = r.width() - pad * 2
        // divider
        paint.style = Paint.Style.FILL; paint.shader = null; paint.color = 0x1FFFFFFF
        canvas.drawRect(x, y, x + w, y + dp(1f), paint)
        y += dp(10f)

        fun section(label: String, value: String, maxLines: Int, tone: Int) {
            drawCaps(canvas, label, x, y, 7.5f, 0xFF6E6E78.toInt())
            y += dp(10f)
            val text = value.ifBlank { "—" }
            val lineH = dp(11.5f)
            var start = 0
            var lines = 0
            while (start < text.length && lines < maxLines) {
                val remaining = text.length - start
                val maxW = w
                var end = start + 1
                // binary-ish trim by measuring
                var lo = start + 1; var hi = text.length; var best = start + 1
                while (lo <= hi) {
                    val mid = (lo + hi) / 2
                    setText(9.5f, 0xFFF5F5F7.toInt(), sans)
                    if (paint.measureText(text.substring(start, mid)) <= maxW) { best = mid; lo = mid + 1 } else hi = mid - 1
                }
                end = best
                val piece = text.substring(start, end)
                val last = lines == maxLines - 1 && end < text.length
                drawTextAt(canvas, if (last) piece.trimEnd() + "…" else piece, x, y, 9.5f, tone, sans)
                y += lineH
                start = end
                lines++
            }
            y += dp(4f)
        }

        val command = listOf(a.currentTool, a.currentCommand).filter { it.isNotBlank() }.joinToString("  ")
        section("CURRENT COMMAND / TOOL", command, 1, 0xFFF5F5F7.toInt())
        section("LAST ASSISTANT MESSAGE", a.lastMessage, 2, 0xFFF5F5F7.toInt())
        if (a.thinking.isNotBlank() && a.thinking != a.lastMessage && a.state == "thinking") section("THINKING", a.thinking, 2, 0xFFA1A1AA.toInt())
        section("USER PROMPT", a.userPrompt.ifBlank { a.lastPrompt }, 2, 0xFFA1A1AA.toInt())
        // Subagent tree: agents whose parentId == a.id
        val kids = (snapshot?.agents ?: emptyList()).filter { it.parentId == a.id }
        if (kids.isNotEmpty()) {
            val tree = kids.joinToString("  ·  ") { k ->
                val st = when { k.isError -> "!"; k.isWaiting -> "?"; k.isActive -> "●"; else -> "✓" }
                "$st ${k.displayName}"
            }
            section("SUBAGENTS (${kids.size})", tree, 2, 0xFF5AC8FA.toInt())
        }
        // Usage row
        val u = a.usage
        val usageTxt = "${fmtTokens(u.inputTokens)} in · ${fmtTokens(u.outputTokens)} out · ${fmtTokens(u.cacheReadTokens)} cache · ${fmtInr(u.costInr)}${if (u.estimated) " ~" else ""}"
        section("TOKENS · COST", usageTxt, 1, 0xFF7EE8BC.toInt())

        // Action buttons row: Open Termux | Ack | Pin | Mute
        val btnH = dp(30f)
        val by = r.bottom - dp(8f) - btnH
        val gap = dp(6f)
        val bw = (w - gap * 3) / 4f
        val actions = listOf(
            Triple("open", "Open", 0xFF30D158.toInt()),
            Triple("ack", "Mark seen", 0xFFFFD60A.toInt()),
            Triple("pin", if (pins.contains(a.id) || a.pinned) "Unpin" else "Pin", 0xFF5AC8FA.toInt()),
            Triple("mute", if (mutes.contains(a.id) || a.muted) "Unmute" else "Mute", 0xFFA1A1AA.toInt()),
        )
        for ((i, act) in actions.withIndex()) {
            val br = RectF(x + i * (bw + gap), by, x + i * (bw + gap) + bw, by + btnH)
            drawMiniButton(canvas, br, act.second, act.third)
            detailRects.add(Triple(br, act.first, a))
        }
    }

    private fun drawCostTab(canvas: Canvas, area: RectF, s: BridgeSnapshot?, toneTxt: Int) {
        val u = s?.usage
        val today = u?.today
        val budget = u?.budget ?: s?.budget ?: BudgetInfo()
        val x = area.left + dp(2f)
        val w = area.width() - dp(4f)
        var y = area.top + dp(6f)

        // Hero: today's spend + budget bar
        val spent = today?.costInr ?: 0.0
        drawCaps(canvas, "TODAY · SPENT", x, y + dp(4f), 8f, 0xFF6E6E78.toInt())
        drawTextAt(canvas, fmtInr(spent), x, y + dp(26f), 30f, 0xFFF5F5F7.toInt(), bold)
        val daily = if (budget.dailyInr > 0) budget.dailyInr else prefs.budgetInr
        val pct = if (daily > 0) (spent / daily * 100.0) else 0.0
        val barTone = when {
            pct >= 100 -> 0xFFFF453A.toInt()
            pct >= 80 -> 0xFFFFD60A.toInt()
            else -> 0xFF30D158.toInt()
        }
        // Budget label + -/+ controls on the right
        val plus = RectF(area.right - dp(30f), y + dp(2f), area.right - dp(4f), y + dp(28f))
        val minus = RectF(plus.left - dp(34f), y + dp(2f), plus.left - dp(8f), y + dp(28f))
        budgetPlusRect.set(plus); budgetMinusRect.set(minus)
        drawMiniButton(canvas, minus, "−", 0xFFA1A1AA.toInt())
        drawMiniButton(canvas, plus, "+", 0xFF30D158.toInt())
        val budgetTxt = if (daily > 0) "Budget " + fmtInr(daily) + " · " + String.format("%.0f%%", pct) else "No daily budget · tap +"
        drawTextAt(canvas, budgetTxt, minus.left - dp(8f), y + dp(15f), 9.5f,
            if (daily > 0 && pct >= 80) barTone else 0xFFA1A1AA.toInt(), mono, Paint.Align.RIGHT, true)
        y += dp(48f)
        // progress bar
        val barH = dp(6f)
        paint.style = Paint.Style.FILL; paint.shader = null; paint.color = 0x1FFFFFFF
        canvas.drawRoundRect(x, y, x + w, y + barH, barH / 2f, barH / 2f, paint)
        if (daily > 0) {
            val fill = (min(1.0, spent / daily).toFloat()) * w
            paint.color = barTone
            canvas.drawRoundRect(x, y, x + max(dp(4f), fill), y + barH, barH / 2f, barH / 2f, paint)
        }
        y += barH + dp(8f)
        val tokensTxt = "${fmtTokens(today?.inputTokens ?: 0)} in · ${fmtTokens(today?.outputTokens ?: 0)} out · ${fmtTokens(today?.cacheReadTokens ?: 0)} cached"
        drawTextAt(canvas, tokensTxt, x, y + dp(6f), 9.5f, 0xFFA1A1AA.toInt(), mono)
        y += dp(22f)

        // Per-model breakdown
        drawCaps(canvas, "BY MODEL", x, y + dp(4f), 8f, 0xFF6E6E78.toInt())
        y += dp(16f)
        val models = (today?.byModel ?: emptyMap()).entries.sortedByDescending { it.value.costInr }.take(5)
        if (models.isEmpty()) {
            drawTextAt(canvas, "No usage yet today", x, y + dp(6f), 10f, 0xFF6E6E78.toInt(), sans)
            y += dp(20f)
        }
        val totalModelCost = max(1e-9, models.sumOf { it.value.costInr })
        for ((name, m) in models) {
            val label = name.substringAfterLast('/')
            drawTextAt(canvas, ellipsize(label, w - dp(76f), 10f, mono, true), x, y + dp(6f), 10f, 0xFFF5F5F7.toInt(), mono, Paint.Align.LEFT, true)
            drawTextAt(canvas, fmtInr(m.costInr), x + w, y + dp(6f), 10f, 0xFF7EE8BC.toInt(), mono, Paint.Align.RIGHT, true)
            val frac = (m.costInr / totalModelCost).toFloat()
            paint.color = 0x1FFFFFFF
            canvas.drawRoundRect(x, y + dp(15f), x + w, y + dp(18f), dp(1.5f), dp(1.5f), paint)
            paint.color = 0xFF30D158.toInt()
            canvas.drawRoundRect(x, y + dp(15f), x + max(dp(3f), w * frac), y + dp(18f), dp(1.5f), dp(1.5f), paint)
            y += dp(24f)
        }
        y += dp(4f)

        // Per-agent breakdown (today)
        drawCaps(canvas, "BY AGENT", x, y + dp(4f), 8f, 0xFF6E6E78.toInt())
        y += dp(16f)
        val agents = (today?.byAgent ?: emptyMap()).entries.sortedByDescending { it.value.costInr }.take(6)
        if (agents.isEmpty()) {
            drawTextAt(canvas, "No agent spend yet today", x, y + dp(6f), 10f, 0xFF6E6E78.toInt(), sans)
            y += dp(20f)
        }
        for ((_, ac) in agents) {
            if (y + dp(26f) > area.bottom) break
            val nm = ac.name.ifBlank { "agent" }
            drawTextAt(canvas, ellipsize(nm, w * 0.55f, 10.5f, bold), x, y + dp(7f), 10.5f, 0xFFF5F5F7.toInt(), bold)
            val detail = "${fmtTokens(ac.inputTokens + ac.outputTokens)} tok · " + ac.model.substringAfterLast('/').take(18)
            drawTextAt(canvas, ellipsize(detail, w * 0.5f, 8.5f, mono, true), x, y + dp(19f), 8.5f, 0xFF6E6E78.toInt(), mono, Paint.Align.LEFT, true)
            drawTextAt(canvas, fmtInr(ac.costInr), x + w, y + dp(9f), 11f, 0xFF7EE8BC.toInt(), mono, Paint.Align.RIGHT, true)
            y += dp(30f)
        }
        y += dp(4f)

        // Session (live agents) cost
        drawCaps(canvas, "SESSION (LIVE AGENTS)", x, y + dp(4f), 8f, 0xFF6E6E78.toInt())
        y += dp(16f)
        val live = (s?.agents ?: emptyList()).sortedByDescending { it.usage.costInr }.take(4)
        if (live.isEmpty()) {
            drawTextAt(canvas, "No live sessions", x, y + dp(6f), 10f, 0xFF6E6E78.toInt(), sans)
            y += dp(18f)
        }
        for (a in live) {
            if (y + dp(22f) > area.bottom) break
            drawTextAt(canvas, ellipsize(a.displayName, w * 0.6f, 10f, sans), x, y + dp(7f), 10f, 0xFFA1A1AA.toInt(), sans)
            val c = if (a.usage.costInr > 0) fmtInr(a.usage.costInr) else "—"
            drawTextAt(canvas, c, x + w, y + dp(7f), 10f, 0xFFA1A1AA.toInt(), mono, Paint.Align.RIGHT, true)
            y += dp(20f)
        }
        contentH = y - area.top + dp(8f)
        maxScroll = max(0f, contentH - area.height())
        scrollOffset = scrollOffset.coerceIn(0f, maxScroll)
        // footer note
        if (y + dp(16f) <= area.bottom) {
            drawTextAt(canvas, "Costs in ₹ · estimates marked ~ · pricing: Sarvam & Anthropic docs", x, y + dp(6f), 8f, 0xFF6E6E78.toInt(), sans)
        }
    }

    private fun drawMiniButton(canvas: Canvas, rect: RectF, label: String, tone: Int) {
        paint.shader = null; paint.style = Paint.Style.FILL
        paint.color = (tone and 0x00FFFFFF) or 0x26000000
        canvas.drawRoundRect(rect, rect.height() / 2f, rect.height() / 2f, paint)
        stroke.color = (tone and 0x00FFFFFF) or 0x66000000; stroke.strokeWidth = dp(1f); stroke.style = Paint.Style.STROKE
        canvas.drawRoundRect(rect, rect.height() / 2f, rect.height() / 2f, stroke)
        drawTextAt(canvas, label, rect.centerX(), rect.centerY() - dp(0.5f), 8.5f, tone, bold, Paint.Align.CENTER)
    }

    private fun drawSnapHint(canvas: Canvas, w: Float, h: Float, hint: String, tone: Int) {
        paint.shader = null; paint.style = Paint.Style.FILL
        paint.color = (tone and 0x00FFFFFF) or (0xCC000000).toInt()
        val r = dp(3f)
        when (hint) {
            "top" -> canvas.drawRoundRect(dp(10f), 0f, w - dp(10f), dp(4f), r, r, paint)
            "bottom" -> canvas.drawRoundRect(dp(10f), h - dp(4f), w - dp(10f), h, r, r, paint)
            "left" -> canvas.drawRoundRect(0f, dp(10f), dp(4f), h - dp(10f), r, r, paint)
            "right" -> canvas.drawRoundRect(w - dp(4f), dp(10f), w, h - dp(10f), r, r, paint)
        }
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        if (!::wm.isInitialized) return
        val overall = effectiveOverall()
        val w = width.toFloat(); val h = height.toFloat()
        val rect = RectF(0f, 0f, w, h)
        if (progress <= 0.02f) {
            drawNotch(canvas, rect, overall)
        } else if (progress >= 0.98f) {
            drawPanel(canvas, rect, overall)
        } else {
            // morph: draw panel frame and cross-fade content
            drawPanel(canvas, rect, overall)
            paint.color = ((1f - progress).coerceIn(0f, 1f) * 180).toInt() shl 24
            canvas.drawRoundRect(rect, dp(20f), dp(20f), paint)
        }
        snapHint?.let { drawSnapHint(canvas, w, h, it, colorFor(overall).first) }
    }
}
