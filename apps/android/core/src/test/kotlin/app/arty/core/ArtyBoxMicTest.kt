package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals

class ArtyBoxMicTest {
    private val page = "https://arty.example.com/artybox/"
    private val video = "android.webkit.resource.VIDEO_CAPTURE"
    private val midi = "android.webkit.resource.MIDI_SYSEX"
    private val protectedMedia = "android.webkit.resource.PROTECTED_MEDIA_ID"
    private val microphone = listOf(ArtyBoxMic.AUDIO_CAPTURE)

    @Test
    fun theArtyBoxOriginGetsTheMicrophone() {
        assertEquals(microphone, ArtyBoxMic.grantable(page, "https://arty.example.com/", microphone))
        assertEquals(microphone, ArtyBoxMic.grantable(page, "https://arty.example.com:443", microphone))
    }

    @Test
    fun aRequestForMoreThanTheMicrophoneGetsOnlyTheMicrophone() {
        assertEquals(microphone, ArtyBoxMic.grantable(page, "https://arty.example.com/", listOf(video, ArtyBoxMic.AUDIO_CAPTURE, midi)))
    }

    @Test
    fun cameraAndOtherResourcesAreNeverGranted() {
        assertEquals(emptyList(), ArtyBoxMic.grantable(page, "https://arty.example.com/", listOf(video)))
        assertEquals(emptyList(), ArtyBoxMic.grantable(page, "https://arty.example.com/", listOf(midi, protectedMedia)))
        assertEquals(emptyList(), ArtyBoxMic.grantable(page, "https://arty.example.com/", emptyList()))
    }

    @Test
    fun otherOriginsGetNothing() {
        val others = listOf(
            "https://evil.example.com/",
            "http://arty.example.com/",
            "https://arty.example.com:8443/",
            "https://arty.example.com.evil.net/",
            "https://user@arty.example.com/",
            "",
            "not a url",
        )
        for (origin in others) assertEquals(emptyList(), ArtyBoxMic.grantable(page, origin, microphone), origin)
    }

    @Test
    fun anUnreadablePageGrantsNothing() {
        assertEquals(emptyList(), ArtyBoxMic.grantable("", "https://arty.example.com/", microphone))
    }
}
