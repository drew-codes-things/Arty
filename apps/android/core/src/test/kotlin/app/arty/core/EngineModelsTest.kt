package app.arty.core

import org.json.JSONObject
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class EngineModelsTest {
    private fun listing(parts: String) = EngineModels.fromJson(JSONObject("{$parts}"))

    private fun offer(parts: String) = listing(""""offers":[{"name":"some:8b",$parts}]""").offers.single()

    private fun model(parts: String, top: String = """"can_change":true""") = listing("""$top,"card_bytes":11500000000,"models":[{"name":"spare:7b",$parts}]""")

    @Test
    fun `an offer says its size, its fit and the engine's reason, and can be downloaded`() {
        val whole = offer(""""bytes":5000000000,"is_estimated":true,"fits":"fits","why":"it is the best","why_not":""""")
        assertEquals(listOf("Download: about 5.0 GB", "Fits this machine", "The engine says: \"it is the best\""), whole.lines)
        assertEquals("", whole.whyNot)
        val partly = offer(""""bytes":300000000,"is_estimated":false,"fits":"partly","why":"","why_not":""""")
        assertEquals(listOf("Download: 300 MB", "Fits partly: the rest runs from ordinary memory"), partly.lines)
        assertEquals("", partly.whyNot)
    }

    @Test
    fun `an offer without a known size or fit, or that the brain refuses, always has a reason why not`() {
        assertEquals("No room.", offer(""""bytes":5000000000,"fits":"fits","why_not":"No room."""").whyNot)
        for (parts in listOf(""""bytes":0,"fits":"fits"""", """"fits":"fits"""", """"bytes":null,"fits":"fits"""", """"bytes":5000000000,"fits":"unknown"""", """"bytes":5000000000""")) {
            assertEquals(EngineModels.SIZE_NOT_KNOWN, offer(parts).whyNot, parts)
        }
        assertEquals(listOf("Download: size not known", "Not known whether it fits"), offer(""""bytes":0,"is_estimated":true""").lines)
    }

    @Test
    fun `the older answer with one suggestion and no size is shown without a way to download it`() {
        val older = listing(""""can_change":true,"free_bytes":50000000000,"offer":{"name":"some:8b","why":"it fits"},"offer_note":"","only_lists":false,"limits":["Seeing the size."]""")
        assertEquals("some:8b" to EngineModels.SIZE_NOT_KNOWN, older.offers.single().let { it.name to it.whyNot })
        assertEquals(listOf("Free on the engine's disk: 50.0 GB", EngineModels.BEST_FIRST), older.offerNotices)
        assertEquals(emptyList(), older.cardLines + older.leftOut)
        val none = listing(""""offer":null,"offer_note":"The engine suggests none."""")
        assertEquals(emptyList<ShelfOffer>() to listOf("The engine suggests none."), none.offers to none.offerNotices)
    }

    @Test
    fun `a model is removed only when changing is allowed, it has no job and the engine can do it`() {
        val free = model(""""in_use":""""")
        assertTrue(free.canRemove(free.models.single()))
        for (kept in listOf(
            model(""""in_use":"Main model""""), model(""""in_use":""""", """"can_change":false"""), model(""""in_use":""""", """"card":1"""),
            model(""""in_use":""""", """"can_change":true,"only_lists":true"""),
        )) assertFalse(kept.canRemove(kept.models.single()))
    }

    @Test
    fun `a model says its size, whether it fits and its job`() {
        val used = model(""""label":"Spare","bytes":4000000000,"fits":true,"in_use":"Main model"""")
        assertEquals("Spare", used.models.single().label)
        assertEquals(
            listOf("spare:7b", "On disk: 4.0 GB", "Fits the 11.5 GB of graphics memory set for models", "In use: Main model"), used.lines(used.models.single()),
        )
        val large = model(""""bytes":0,"fits":false""")
        assertEquals(
            listOf("On disk: size not known", "Doesn't fit the 11.5 GB of graphics memory set for models, so it runs partly on the processor and is slow"),
            large.lines(large.models.single()),
        )
        val unsure = model(""""bytes":999,"fits":null""")
        assertEquals(listOf("On disk: less than 1 MB"), unsure.lines(unsure.models.single()))
    }

    @Test
    fun `cards are shown only when there is more than one`() {
        val first = """{"id":"GPU-a","name":"Big Card","bytes":24000000000,"free_bytes":0}"""
        val top = """"cards_note":"The engine says so.","cards_how":"In engine.json.","models":[{"name":"a","card":{"now":"Card 1","suggested":"Card 2","why":"more room"}}]"""
        val two = listing("""$top,"cards":[$first,{"id":"","name":"Small Card","bytes":12000000000,"free_bytes":null},{"id":"x","name":"Odd","bytes":null}]""")
        assertEquals(
            listOf(
                "Card 1: Big Card, 24.0 GB, 0 MB free. Id: GPU-a", "Card 2: Small Card, 12.0 GB, free memory not known. It has no id, so it can't be chosen.",
                "Card 3: Odd, memory not known. Id: x", "The engine says so.", "In engine.json.",
            ),
            two.cardLines,
        )
        assertEquals(listOf("Graphics card: Card 1", "The engine suggests: Card 2", "The engine says: \"more room\""), two.lines(two.models.single()).drop(1))
        val one = listing("""$top,"cards":[$first]""")
        assertEquals(emptyList(), one.cardLines)
        assertEquals(listOf("On disk: size not known"), one.lines(one.models.single()))
    }

    private val twoCards = """"cards":[{"id":"GPU-a","name":"Big","bytes":0},{"id":"GPU-b","name":"Small","bytes":0}]"""

    private fun cardLines(use: String) =
        listing("""$twoCards,"models":[{"name":"a","card":{"now":"Card 1","suggested":"Card 1",$use}}]""").let { it.lines(it.models.single()).drop(1) }

    @Test
    fun `a model says who set its card, whether it fits there, that it waits and what the engine notes`() {
        assertEquals(
            listOf(
                "Graphics card: Card 1", "Set by: an app", "Doesn't fit there: too large", "It is loaded on another card now and moves the next time it is loaded.",
                "The engine says: \"it is slow\"",
            ),
            cardLines(""""set_by":"an app","fits":false,"fits_why":"too large","note":"it is slow","waits":true"""),
        )
        assertEquals("Fits there when nothing else is loaded", cardLines(""""set_by":"an app","fits":true,"fits_why":"","waits":false""").last())
        assertEquals("Not known whether it fits there", cardLines(""""set_by":"an app","fits":null""").last())
        assertEquals(listOf("Graphics card: Card 1"), cardLines(""""why":"""""))
    }

    @Test
    fun `a card can be chosen whenever the brain offers choices, and not without them`() {
        val models = """"models":[{"name":"a","card":{"now":"Card 1","choices":[{"card":"auto","words":"Automatic","is_now":true},{"card":"GPU-b","words":"Card 2: Small","is_now":false}]}}]"""
        fun choices(parts: String) = listing(parts).models.single().cardChoices
        assertEquals(listOf(CardChoice("auto", "Automatic", true), CardChoice("GPU-b", "Card 2: Small", false)), choices("$twoCards,$models"))
        for (fewer in listOf(models, """"cards":[],$models""", """"cards":[{"id":"GPU-a","name":"Big"}],$models""")) assertEquals(2, choices(fewer).size, fewer)
        assertEquals(emptyList(), choices("""$twoCards,"models":[{"name":"a","card":{"now":"Card 1"}}]""") + choices("""$twoCards,"models":[{"name":"a","card":null}]"""))
    }

    @Test
    fun `a stored card that is gone shows its state, its note and the ways back, and no word that nothing can be chosen`() {
        val back = """"choices":[{"card":"auto","words":"Automatic","is_now":false},{"card":"file","words":"The engine's own file","is_now":false}]"""
        val gone = """"models":[{"name":"a","card":{"now":"a card that isn't there now","suggested":"a card that isn't there now","set_by":"an app","fits":null,"note":"it is gone",$back}}]"""
        for (cards in listOf("[]", """[{"id":"GPU-a","name":"Big"}]""")) {
            val shelf = listing(""""cards":$cards,"no_card_choice":"Nothing to choose.",$gone""")
            assertEquals(
                listOf("Graphics card: a card that isn't there now", "Set by: an app", "Not known whether it fits there", "The engine says: \"it is gone\""),
                shelf.lines(shelf.models.single()).drop(1),
            )
            assertEquals(listOf("auto", "file"), shelf.models.single().cardChoices.map { it.card })
            assertEquals(emptyList<String>() to "", shelf.cardLines to shelf.cardNotice)
        }
        assertFalse("Nothing to choose." in listing("""$twoCards,"no_card_choice":"Nothing to choose.",$gone""").cardLines)
    }

    @Test
    fun `a choice without a card or words gives no button, and a missing suggestion no sentence`() {
        val broken = """{"words":"No card"},{"card":"GPU-a"},{"card":"","words":"Empty"},{"card":"GPU-a","words":" "},{"card":5,"words":"Number"},{"card":"GPU-a","words":null},"auto",null"""
        val shelf = listing("""$twoCards,"models":[{"name":"a","card":{"now":"Card 1","choices":[$broken,{"card":"auto","words":"Automatic"}]}}]""")
        assertEquals(listOf(CardChoice("auto", "Automatic", false)), shelf.models.single().cardChoices)
        for (none in listOf("", ""","suggested":null""", ""","suggested":""""")) {
            val told = listing("""$twoCards,"models":[{"name":"a","card":{"now":"Card 1"$none}}]""")
            assertEquals(listOf("Graphics card: Card 1"), told.lines(told.models.single()).drop(1), none)
        }
    }

    @Test
    fun `the reason why no card can be chosen is told once, beside the cards or alone`() {
        val reason = """"no_card_choice":"Nothing to choose.""""
        val several = listing("$twoCards,$reason")
        assertEquals("Nothing to choose." to "", several.cardLines.last() to several.cardNotice)
        val alone = listing(reason)
        assertEquals(emptyList<String>() to "Nothing to choose.", alone.cardLines to alone.cardNotice)
        val single = listing(""""cards":[{"id":"GPU-a","name":"Big"}],$reason""")
        assertEquals(emptyList<String>() to "", single.cardLines to single.cardNotice)
        assertEquals("", listing(twoCards).cardNotice + listing("").cardNotice)
    }

    @Test
    fun `a running download tells how far it is`() {
        fun words(total: Long, completed: Long) = ModelDownload("some:8b", total, completed).words
        assertEquals("some:8b is being downloaded. The engine hasn't told a size yet.", words(0, 0))
        assertEquals("some:8b is being downloaded: 0 MB of 5.0 GB, 0%.", words(5_000_000_000, 0))
        assertEquals("some:8b is being downloaded: 2.5 GB of 5.0 GB, 50%.", words(5_000_000_000, 2_500_000_000))
        assertEquals(ModelDownload("a", 5, 1), listing(""""downloading":{"name":"a","total":5,"completed":1}""").downloading)
        assertNull(listing(""""downloading":null""").downloading)
    }

    @Test
    fun `the end of the last download is told, a failure as a failure`() {
        fun last(ok: Boolean, cancelled: Boolean) = listing(""""last_download":{"name":"a","ok":$ok,"cancelled":$cancelled,"message":"Told."}""")
        assertEquals("a was downloaded. You can pick it under Models.", last(ok = true, cancelled = false).lastLine)
        assertEquals("a was not downloaded. Told.", last(ok = false, cancelled = true).lastLine)
        assertEquals(listOf(false, false, true), listOf(last(true, false), last(false, true), last(false, false)).map { it.hasFailedDownload })
        assertNull(listing(""""last_download":null""").lastLine)
    }

    @Test
    fun `the page says why nothing can be changed, what the engine left out and that the disk isn't seen`() {
        val closed = listing(""""can_change":false,"why_not":"Switched off.","free_bytes":null,"offers":[{"name":"a"}],"left_out":[{"name":"b","why":"too big"},{"name":"c","why":""}]""")
        assertEquals(listOf(EngineModels.ABOUT, "Switched off."), closed.notices)
        assertEquals(listOf(EngineModels.DISK_NOT_SEEN, EngineModels.BEST_FIRST), closed.offerNotices)
        assertEquals("Free on the engine's disk: 0 MB", listing(""""free_bytes":0,"offers":[{"name":"a"}]""").offerNotices.first())
        assertEquals(listOf("b: too big", "c: the engine gave no reason"), closed.leftOut)
        assertEquals(listOf(EngineModels.ABOUT), listing(""""can_change":true,"why_not":""""").notices)
    }
}
