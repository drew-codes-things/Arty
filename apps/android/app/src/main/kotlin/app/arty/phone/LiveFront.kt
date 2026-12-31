package app.arty.phone

import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import app.arty.core.LiveCamera

class LiveFront(private val live: LiveCamera, private val isRebuilding: () -> Boolean) : DefaultLifecycleObserver {
    override fun onCreate(owner: LifecycleOwner) = live.pageBuilt()

    override fun onPause(owner: LifecycleOwner) = live.covered(isRebuilding())

    override fun onStop(owner: LifecycleOwner) = live.covered(isRebuilding())
}
