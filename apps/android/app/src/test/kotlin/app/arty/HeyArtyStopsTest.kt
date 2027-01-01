package app.arty

import android.app.Application
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.ViewModelStore
import app.arty.core.HeyArtyWords
import app.arty.core.KeptVoiceModel
import app.arty.core.OwnVoiceWords
import app.arty.core.SpeakerModel
import app.arty.core.SpeakerModelCard
import app.arty.core.VoiceEmbedding
import app.arty.core.VoiceModelDownload
import app.arty.wake.HeyArty
import kotlinx.coroutines.job
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.yield
import java.io.File
import java.io.IOException
import java.lang.reflect.Proxy
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.concurrent.thread
import kotlin.io.path.createTempDirectory
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

class HeyArtyStopsTest {
    private val folder = createTempDirectory("hey-arty").toFile()
    private val phone = MadeUpPhone(folder)
    private val model = File(folder, "voice-id/${SpeakerModelCard.FILE}")
    private var closed = 0
    private val voiceModel = KeptVoiceModel {
        SpeakerModel(object : VoiceEmbedding {
            override fun vectorOf(features: Array<FloatArray>) = floatArrayOf(1f)

            override fun close() {
                closed++
            }
        })
    }

    private class MadeUpPhone(private val folder: File) : Application() {
        var stops = 0
        val kept = mutableMapOf<String, Boolean>()

        override fun getApplicationContext(): Context = this

        override fun getNoBackupFilesDir() = folder

        override fun stopService(service: Intent?) = true.also { stops++ }

        override fun startService(service: Intent?): ComponentName? = null

        override fun getSharedPreferences(name: String?, mode: Int): SharedPreferences = standIn<SharedPreferences> { method, values ->
            when (method) {
                "getBoolean" -> kept[values[0]] ?: values[1]
                "edit" -> editor()
                else -> null
            }
        }

        private fun editor(): SharedPreferences.Editor = standIn { method, values ->
            if (method == "putBoolean") kept[values[0] as String] = values[1] as Boolean
            if (method == "apply") null else editor()
        }

        private inline fun <reified T> standIn(crossinline answer: (String, Array<Any?>) -> Any?): T =
            Proxy.newProxyInstance(T::class.java.classLoader, arrayOf(T::class.java)) { _, method, values -> answer(method.name, values ?: emptyArray()) } as T
    }

    @AfterTest
    fun clear() {
        folder.deleteRecursively()
    }

    private fun screen(ask: (VoiceModelDownload) -> Unit = {}) = HeyArtyViewModel(phone, voiceModel, ask)

    @Test
    fun `switching it off stops the service and is kept`() {
        phone.kept["on"] = true
        HeyArty.setOn(phone, false)
        assertEquals(1, phone.stops)
        assertFalse(HeyArty.isOn(phone))
        assertEquals(HeyArtyWords.OFF, HeyArty.status)
    }

    @Test
    fun `deleting the voice model closes its session`() {
        model.parentFile.mkdirs()
        model.writeText("made up")
        assertNotNull(voiceModel.of(HeyArty.voiceModelFile(phone)))
        screen().deleteModel()
        assertEquals(1, closed)
        assertFalse(model.exists())
    }

    @Test
    fun `a voice model that is picked while the page is left shows as soon as it is there`() = runBlocking {
        val begun = CountDownLatch(1)
        val isLeft = CountDownLatch(1)
        val screen = HeyArtyViewModel(phone, voiceModel, workedIn = this)
        screen.takeModelFrom {
            begun.countDown()
            isLeft.await(10, TimeUnit.SECONDS)
            model.parentFile.mkdirs()
            model.writeText("made up")
            null
        }
        yield()
        assertTrue(begun.await(10, TimeUnit.SECONDS))
        screen.stopLesson()
        assertTrue(screen.ownVoice.isWorking)
        assertFalse(screen.ownVoice.hasModel)
        isLeft.countDown()
        coroutineContext.job.children.forEach { it.join() }
        assertTrue(screen.ownVoice.hasModel)
        assertFalse(screen.ownVoice.isWorking)
        assertEquals(OwnVoiceWords.WRONG_FILE, screen.ownVoice.said)
    }

    @Test
    fun `a lesson still ends when the page is left`() = runBlocking {
        model.parentFile.mkdirs()
        model.writeText("made up")
        val screen = HeyArtyViewModel(phone, voiceModel, workedIn = this)
        screen.beginLesson()
        assertTrue(screen.ownVoice.isWorking)
        screen.stopLesson()
        coroutineContext.job.children.forEach { it.join() }
        assertFalse(screen.ownVoice.isWorking)
        assertEquals(null, screen.ownVoice.sentence)
    }

    @Test
    fun `leaving the page for good ends the download`() {
        val begun = CountDownLatch(1)
        val ended = CountDownLatch(1)
        val isLeft = AtomicBoolean()
        val screen = screen { download ->
            try {
                while (!isLeft.get()) {
                    download.write(1)
                    begun.countDown()
                    Thread.sleep(1)
                }
            } catch (error: IOException) {
                ended.countDown()
                throw error
            }
        }
        val pages = ViewModelStore()
        ViewModelProvider(pages, object : ViewModelProvider.Factory {
            @Suppress("UNCHECKED_CAST")
            override fun <T : ViewModel> create(modelClass: Class<T>): T = screen as T
        })[HeyArtyViewModel::class.java]
        val fetching = thread { screen.fetchedOrWhyNot() }
        assertTrue(begun.await(10, TimeUnit.SECONDS))
        pages.clear()
        val isEnded = ended.await(5, TimeUnit.SECONDS)
        isLeft.set(true)
        fetching.join()
        assertTrue(isEnded)
    }
}
