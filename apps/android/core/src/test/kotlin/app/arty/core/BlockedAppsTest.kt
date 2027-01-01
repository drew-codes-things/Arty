package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull

class BlockedAppsTest {
    private val rules = ScreenRules("app.arty", emptyList())
    private val examples = checkNotNull(javaClass.getResource("/blocked-apps.txt")).readText().lines().filter { it.isNotBlank() }
        .map { it.split(": ", limit = 2) }.groupBy({ it.first() }, { it.last() })

    private fun partsOf(pattern: String): List<String> {
        val parts = mutableListOf("")
        var depth = 0
        for (letter in pattern) {
            if (letter == '(') depth++
            if (letter == ')') depth--
            if (letter == '|' && depth == 0) parts += "" else parts[parts.lastIndex] += letter
        }
        return parts
    }

    private fun assertEveryPartIsUsed(list: String, parts: List<String>, appOf: (String) -> AppFacts, matcherOf: (String) -> (String) -> Boolean) {
        val matchers = parts.associateWith(matcherOf)
        val partOf = examples.getValue(list).associateWith { example -> matchers.filterValues { it(example) }.keys }
        assertEquals(emptyMap(), partOf.filterValues { it.size != 1 })
        assertEquals(emptyList(), parts - partOf.values.flatten().toSet())
        for (example in partOf.keys) assertNotNull(rules.whyItCannotBeTicked(appOf(example)), example)
    }

    private fun insensitive(pattern: String) = Regex(pattern, RegexOption.IGNORE_CASE)

    @Test
    fun `every word of the lists of packages blocks an app of its own`() {
        for ((list, pattern) in mapOf("BANKS_WITHOUT_THE_WORD" to ScreenRules.BANKS_WITHOUT_THE_WORD, "NEVER_WORKED" to ScreenRules.NEVER_WORKED)) {
            assertEveryPartIsUsed(list, partsOf(pattern.pattern), { AppFacts(it, "Something") }) { insensitive(it)::containsMatchIn }
        }
    }

    @Test
    fun `every word of the lists of names blocks an app of its own`() {
        val words = partsOf(ScreenRules.NEVER_WORKED_NAMES.pattern.removePrefix("\\b(").removeSuffix(")\\b"))
        assertEveryPartIsUsed("NEVER_WORKED_NAMES", words, { AppFacts("org.example.unknown", it) }) { insensitive("\\b(?:$it)\\b")::containsMatchIn }
        val names = partsOf(ScreenRules.NEVER_WORKED_WHOLE_NAMES.pattern)
        assertEveryPartIsUsed("NEVER_WORKED_WHOLE_NAMES", names, { AppFacts("org.example.unknown", it) }) { insensitive(it)::matches }
    }
}
