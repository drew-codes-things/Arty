package app.arty.ui

import app.arty.core.ArtyException
import app.arty.core.DrawnPicture
import kotlinx.coroutines.runBlocking
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class PictureBlockTest {
    private val waiting = DrawnPicture.waiting("p1")
    private val done = waiting.copy(state = "done")
    private val news = mutableListOf<String>()
    private var pauses = 0

    private class Answers(vararg answers: () -> DrawnPicture) : ArtyMedia {
        private val left = answers.toMutableList()
        override suspend fun file(link: String) = File(link)
        override fun save(link: String) = Unit
        override suspend fun picture(id: String) = left.removeAt(0)()
        override suspend fun stopPicture(id: String) = Unit
        override suspend fun pictureFile(id: String) = File("$id.png")
        override fun savePicture(picture: DrawnPicture) = Unit
    }

    private fun follow(vararg answers: () -> DrawnPicture) = runBlocking {
        followPicture("p1", Answers(*answers), onNews = { news += it.state }, pause = { pauses += 1 })
    }

    @Test
    fun `a picture is asked for until it is done and only then fetched`() {
        assertEquals(File("p1.png"), follow({ waiting }, { waiting.copy(state = "drawing") }, { done }).file)
        assertEquals(listOf("waiting", "drawing", "done"), news)
        assertEquals(2, pauses)
    }

    @Test
    fun `a refused picture is never fetched`() {
        assertNull(follow({ waiting.copy(state = "refused", note = "No.") }).file)
    }

    @Test
    fun `a break in the connection is tried again, and a picture that is gone ends it`() {
        val followed = follow({ throw ArtyException(503, "busy") }, { throw ArtyException(404, "not found") })
        assertEquals(DrawnPicture.GONE, followed.picture.line)
        assertEquals(1, pauses)
    }
}
