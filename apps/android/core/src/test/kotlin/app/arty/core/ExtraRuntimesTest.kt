package app.arty.core

import org.json.JSONObject
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class ExtraRuntimesTest {
    private val iphone = File("../../ios/js")
    private val ready = """"id":"fast","name":"Fast","greyed_out":false,"can_be_installed":true,"installed":false"""

    private fun runtime(parts: String) = ExtraRuntimes.fromJson(JSONObject("""{"runtimes":[{$parts}]}""")).runtimes.single()

    private fun listing(top: String, parts: String = ready) =
        ExtraRuntimes.fromJson(JSONObject("""{"models":[{"name":"big","label":"Big one"}],"runtimes":[{$parts}],$top}"""))

    @Test
    fun `both pages say what the iPhone's pages say`() {
        val extras = iphone.resolve("extraruntimes.js").readText().replace("\\\"", "\"")
        for (words in listOf(
            ExtraRuntimes.ABOUT, ExtraRuntimes.NONE_LISTED, ExtraRuntimes.NO_BEST, ExtraRuntimes.SWITCHED_OFF, ExtraRuntimes.NOT_READY,
            ExtraRuntimes.NOT_ALL_MET, ExtraRuntimes.NO_MODEL, ExtraRuntimes.PICK_FIRST,
        )) assertTrue("\"$words\"" in extras, words)
        val pages = iphone.resolve("settingspages.js").readText()
        for (words in listOf(ExtraRuntimes.TITLE, OnlineTrust.TITLE, OnlineTrust.ABOUT, OnlineTrust.NONE_ADDED, OnlineTrust.TRUSTED, OnlineTrust.NOT_TRUSTED)) {
            assertTrue("\"$words\"" in pages, words)
        }
        assertEquals(listOf("Trusted.", "Not trusted any more."), listOf(true, false).map(OnlineTrust::changed))
    }

    @Test
    fun `installing needs the engine's switch, a runtime that can be installed and no other install`() {
        val open = listing(""""switched_on":true""")
        assertTrue(open.canInstall(open.runtimes.single()))
        for (closed in listOf(
            listing(""""switched_on":false"""), listing(""""switched_on":true,"installing":{"id":"x","name":"X"}"""),
            listing(""""switched_on":true""", ready.replace("\"greyed_out\":false", "\"greyed_out\":true")),
            listing(""""switched_on":true""", ready.replace("\"greyed_out\":false,", "")),
            listing(""""switched_on":true""", ready.replace("\"can_be_installed\":true", "\"can_be_installed\":false")),
            listing(""""switched_on":true""", ready.replace("\"installed\":false", "\"installed\":true")),
        )) assertFalse(closed.canInstall(closed.runtimes.single()))
    }

    @Test
    fun `using needs the switch, an installed runtime that can start and a model of the list`() {
        val installed = ready.replace("\"installed\":false", "\"installed\":true")
        val open = listing(""""switched_on":true""", installed)
        assertTrue(open.canUse(open.runtimes.single(), "big"))
        assertFalse(open.canUse(open.runtimes.single(), ""))
        for (closed in listOf(
            listing(""""switched_on":false""", installed), listing(""""switched_on":true"""), listing(""""switched_on":true""", """$installed,"start_note":"By hand.""""),
            listing(""""switched_on":true""", installed.replace("\"greyed_out\":false", "\"greyed_out\":true")),
        )) assertFalse(closed.canUse(closed.runtimes.single(), "big"))
    }

    @Test
    fun `each requirement says met, not met or not sure beside what the machine has`() {
        val needs = runtime("""$ready,"requirements":[{"needs":"24 GB","has":"32 GB","status":"met"},{"needs":"A card","has":"","status":"not met"},{"needs":"","has":"","status":"odd"}]""").needs
        assertEquals(
            listOf("Met. Needs 24 GB. This machine: 32 GB", "Not met. Needs A card. This machine: not told", "Not sure. Needs something the engine doesn't name. This machine: not told"),
            needs,
        )
    }

    @Test
    fun `the engine's reasons are said once, in quotes`() {
        val greyed = """"id":"a","name":"A","greyed_out":true,"can_be_installed":false,"installed":false"""
        assertEquals(listOf("Can't be picked. Not every requirement is met for certain."), runtime(greyed).notes)
        assertEquals(listOf("Not ready yet. The engine says: \"No checksum.\""), runtime("""$greyed,"why_not":"No checksum.","install_note":"No checksum."""").notes)
        assertEquals(
            listOf("Can't be picked. The engine says: \"Too small.\"", "Not ready yet. The engine says: \"No checksum.\"", "The engine says: \"By hand.\""),
            runtime("""$greyed,"why_not":"Too small.","install_note":"No checksum.","start_note":"By hand."""").notes,
        )
        assertEquals(emptyList(), runtime(ready).notes)
    }

    @Test
    fun `the facts, the models and why one went back are named, what is not known is left out`() {
        val full = runtime("""$ready,"version":"1.2","download_mb":0,"licence":"MIT","official_project":"https://example.com","reads":["gguf"],"not_stated":["speed"],"models":["big"],"went_back":{"big":"It crashed."}""")
        assertEquals(listOf("Version 1.2", "Download: less than 1 MB", "Licence: MIT", "Project: https://example.com", "Reads: .gguf files", "Its maker doesn't state: speed"), full.facts)
        assertEquals(listOf("Download: 1500 MB"), runtime("""$ready,"download_mb":1500""").facts)
        assertEquals(emptyList(), runtime("""$ready,"download_mb":null""").facts)
        val labelOf = listing(""""switched_on":true""")::labelOf
        assertEquals("Used by: Big one", full.usedBy(labelOf))
        assertEquals(listOf("Big one went back to the normal runtime. The engine says: \"It crashed.\""), full.wentBack(labelOf))
    }

    @Test
    fun `the page says how the last install went, the switch and the best pick`() {
        assertEquals("Fast was installed.", listing(""""last_install":{"name":"Fast","ok":true,"message":""}""").installLine)
        val failed = listing(""""last_install":{"name":"Fast","ok":false,"message":"No room."}""")
        assertEquals("Installing Fast failed or broke off. No room.", failed.installLine)
        assertTrue(failed.hasFailedInstall)
        val busy = listing(""""installing":{"name":"Fast"},"last_install":{"name":"Old","ok":false}""")
        assertTrue(busy.installLine.orEmpty().startsWith("Fast is being installed."))
        assertFalse(busy.hasFailedInstall)
        assertNull(listing(""""installing":null,"last_install":null""").installLine)
        assertEquals("${ExtraRuntimes.SWITCHED_OFF} The engine says: \"Off.\"", listing(""""switched_on":false,"switch_note":"Off."""").switchLine)
        assertNull(listing(""""switched_on":true""").switchLine)
        val best = listing(""""best_pick":{"id":"fast","why":"It fits."}""")
        assertNull(best.bestLine)
        assertEquals(listOf("Best pick") to "The engine says: \"It fits.\"", best.marks(best.runtimes.single()) to best.whyBest(best.runtimes.single()))
        val none = listing(""""best_pick":{"id":null,"why":""}""")
        assertEquals(ExtraRuntimes.NO_BEST, none.bestLine)
        assertEquals(emptyList(), none.marks(none.runtimes.single()))
        assertEquals(ExtraRuntimes.NONE_LISTED, ExtraRuntimes.fromJson(JSONObject("{}")).bestLine)
    }
}
