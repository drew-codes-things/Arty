package app.arty.core

object HeyArtyWords {
    const val TITLE = "Hey Arty"
    const val SWITCH = "Listen for \"Hey Arty\""
    const val LISTENING = "Listening for \"Hey Arty\" on this phone only."
    const val STOP = "Stop listening"
    const val OFF = "Off. The microphone is not used."
    const val STARTING = "Starting..."
    const val MICROPHONE_BUSY = "Paused: the microphone is busy. Arty tries again by itself."
    const val NEEDS_MICROPHONE = "\"Hey Arty\" needs microphone access. You can allow it in Settings > Apps > Arty."
    const val NO_MODEL = "Not listening: the name model can't run on this phone."
    const val NOT_LISTENING_TITLE = "Not listening for \"Hey Arty\""
    const val NOT_LISTENING = "Android lets the microphone start only while Arty is open. Tap to open Arty; it then listens again."
    const val HEARD_TITLE = "Yes? I heard \"Hey Arty\""
    const val HEARD = "Tap and say what you want."
    const val NEEDS_NOTICE = "Not listening: Android's settings keep Arty from showing the notification that it listens."
    const val NOTICES_OFF = "Arty's notifications, or the one for listening, are off in Android's settings. Arty never listens without that notification. Turn it on and come back: Arty then listens if the switch is on."
    const val OPEN_NOTICE_SETTINGS = "Open notification settings"
    const val PARTS_TITLE = "Notices of ONNX Runtime and its parts"
    val BEFORE_YOU_SWITCH_IT_ON = listOf(
        "Off by default. While it is on, this phone's microphone listens for \"Hey Arty\", also when Arty isn't on the screen. It listens only as long as Arty's notice about it is shown: swipe the notice away and it comes back at once, turn it off in Android's settings and the listening stops within seconds.",
        "Nothing you say leaves the phone until the name was heard, and no sound is stored or logged: a small model on the phone listens for the name, and at most the last few seconds are held in memory.",
        "It takes up about 52 MB of this phone as part of the app, switched on or not. The voice model for \"Only my voice\" takes 29 MB more, and only if you fetch it.",
        "Similar names, such as \"Hey Archie\", or a television can wake it. Then the voice window opens or a notification comes, and nothing is sent unless something is said into that window.",
    )
    val WHAT_IT_DOES = listOf(
        "After the name it starts the same voice request as the microphone button, and your phone's own speech recognition takes over. Say the name, wait for the window, then ask.",
        "If Arty is on the screen, it starts at once. If it isn't, Android doesn't let an app open itself, so you get a notification with a sound and tap it.",
        "It pauses during calls, while another app records, while Arty is talking with you and on battery saver.",
        "Battery: the microphone stays open and keeps the phone from sleeping deeply, so the battery runs down faster. How much hasn't been measured on a phone yet. " +
            "A cheap check runs all the time, the model only when somebody speaks.",
        "Android 14 and later let the microphone start only while Arty is open. After a restart of the phone or an update of the app it does not listen until you open Arty once; a notification tells you so.",
    )
}
