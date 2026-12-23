package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue
import org.json.JSONObject

class DrawnPictureTest {
    private val boat = JSONObject("""{"id":"p1","state":"waiting","note":"","description":"a boat on a lake!","made_by":"Drawn by Arty"}""")

    @Test
    fun `a picture says what is happening until it is done`() {
        val waiting = DrawnPicture.fromJson(boat)
        assertTrue(waiting.beingMade)
        assertEquals("Waiting to draw...", waiting.line)
        assertEquals("Drawing...", waiting.copy(state = "drawing").line)
        assertEquals("That one didn't come out right.", waiting.copy(state = "refused", note = "That one didn't come out right.").line)
        assertEquals(DrawnPicture.GONE, waiting.copy(state = "something new").line)
        assertFalse(waiting.copy(state = "done").beingMade)
    }

    @Test
    fun `the saved file is named after the wish in plain letters`() {
        assertEquals("a-boat-on-a-lake.png", DrawnPicture.fromJson(boat).fileName)
        assertEquals("picture.png", DrawnPicture.waiting("p1").copy(description = "../..").fileName)
    }

    @Test
    fun `the report of a reply keeps the picture it started, also when it is saved`() {
        val report = TurnReport.fromJson(JSONObject().put("model", "m").put("picture", boat))
        assertEquals("p1", report?.pictureId)
        assertEquals("p1", TurnReport.fromJson(report?.toJson())?.pictureId)
        assertNull(TurnReport.fromJson(JSONObject("""{"picture":{"id":"../x"}}"""))?.pictureId)
        assertNull(TurnReport.fromJson(JSONObject("{}"))?.pictureId)
    }
}
