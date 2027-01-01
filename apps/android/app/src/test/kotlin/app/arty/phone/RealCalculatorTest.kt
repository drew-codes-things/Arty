package app.arty.phone

import android.text.InputType
import app.arty.core.AppFacts
import app.arty.core.PhoneState
import app.arty.core.ScreenMove
import app.arty.core.ScreenPlan
import app.arty.core.ScreenRules
import app.arty.core.ScreenRun
import app.arty.core.ScreenStep
import app.arty.core.ScreenWatch
import org.w3c.dom.Element
import javax.xml.parsers.DocumentBuilderFactory
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertIs
import kotlin.test.assertNull
import kotlin.test.assertTrue

class RealCalculatorTest {
    private val calculator = "com.miui.calculator"
    private val rules = ScreenRules("app.arty", setOf(calculator))
    private val app = AppFacts(calculator, "Calculator")
    private val root = checkNotNull(javaClass.getResourceAsStream("/calculator-screen.xml"))
        .use { DocumentBuilderFactory.newInstance().newDocumentBuilder().parse(it).documentElement }

    private data class Changes(val shown: String? = null, val without: Set<String> = emptySet(), val kindOfInput: Int = 0, val longest: Int = -1, val extra: List<FakeNode> = emptyList())

    private fun parts(of: Element) = (0 until of.childNodes.length).mapNotNull { of.childNodes.item(it) as? Element }

    private fun node(of: Element, changes: Changes): FakeNode? {
        if (of.getAttribute("content-desc") in changes.without) return null
        fun said(name: String) = of.getAttribute(name).ifEmpty { null }
        val isTheDisplay = of.getAttribute("class").endsWith("EditText")
        val (top, bottom) = Regex("""\[\d+,(\d+)]\[\d+,(\d+)]""").matchEntire(of.getAttribute("bounds"))!!.destructured
        return FakeNode(
            if (isTheDisplay) changes.shown ?: said("text") else said("text"), if (isTheDisplay) changes.shown ?: said("content-desc") else said("content-desc"),
            children = parts(of).mapNotNull { node(it, changes) }, clickable = of.getAttribute("clickable") == "true", editable = isTheDisplay,
            password = of.getAttribute("password") == "true", kindOfInput = if (isTheDisplay) changes.kindOfInput else 0, longest = if (isTheDisplay) changes.longest else -1,
            selected = of.getAttribute("selected") == "true", kind = of.getAttribute("class"), rows = top.toInt()..bottom.toInt(),
            belongsTo = calculator, id = said("resource-id"),
        )
    }

    private fun screen(changes: Changes = Changes()) =
        seenIn(listOf(FrontWindow(FakeNode(children = listOf(node(parts(root).single(), changes)) + changes.extra, belongsTo = calculator), pixelsPerDp = 3f)), calculator).screen

    @Test
    fun `the calculator of the phone can be read and worked`() {
        assertNull(rules.refusalOfScreen(screen()))
        assertNull(rules.refusalToPress(screen()))
        assertNull(rules.refusalOfScreen(screen(Changes(kindOfInput = InputType.TYPE_CLASS_NUMBER))))
    }

    @Test
    fun `twelve times twelve is pressed key by key on one card`() {
        val keys = listOf("1", "2", "multiply", "1", "2", "equals")
        val shown = listOf("0", "1", "12", "12\u00d7", "12\u00d71", "12\u00d712", "144").map { screen(Changes(shown = "\u202d$it")) }
        val run = ScreenRun(ScreenPlan("Calculator", keys.map { ScreenStep(ScreenStep.Kind.TAP, it) }), app, rules, 0L, shown.first())
        keys.forEachIndexed { done, key ->
            val now = 2_000L * (done + 1)
            val press = assertIs<ScreenMove.Act>(run.nextMove(shown[done], PhoneState(), now), key)
            assertEquals(key, shown[done].fields[checkNotNull(press.index)].label)
            run.stepWorked(now)
        }
        assertTrue(assertIs<ScreenMove.End>(run.nextMove(shown.last(), PhoneState(), 20_000)).report.isFinished)
    }

    @Test
    fun `the same keys without sums, or beside words about a code, are a pad for a secret`() {
        for (changes in listOf(
            Changes(without = setOf("equals")), Changes(without = setOf("plus", "minus", "multiply", "divide")), Changes(without = setOf("plus", "minus", "multiply")),
            Changes(longest = 6), Changes(extra = listOf(FakeNode("Enter your PIN", belongsTo = calculator))), Changes(extra = listOf(FakeNode("Account number", belongsTo = calculator))),
            Changes(extra = listOf(FakeNode("Type the digits", belongsTo = calculator))), Changes(extra = listOf(FakeNode(editable = true, password = true, belongsTo = calculator))),
            Changes(extra = listOf(FakeNode("0", editable = true, kindOfInput = InputType.TYPE_CLASS_NUMBER, belongsTo = calculator)), kindOfInput = InputType.TYPE_CLASS_NUMBER),
        )) assertEquals(ScreenWatch.SECRET, rules.refusalOfScreen(screen(changes)), changes.toString())
    }
}
