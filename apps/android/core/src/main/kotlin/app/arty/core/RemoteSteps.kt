package app.arty.core

object RemoteSteps {
    private const val COMMAND_TOOL = "run_command"
    private const val PROMPT = "$ "
    private const val CHANGE_MARK = "@@ "
    private val CHANGE_FIELDS = listOf("old_text", "new_text", "edits")

    internal fun lookOf(tool: String, readable: String, fields: Set<String>): TextLook = when {
        tool == COMMAND_TOOL && readable.startsWith(PROMPT) -> TextLook.COMMAND
        CHANGE_FIELDS.any { it in fields } -> TextLook.CHANGES
        else -> TextLook.PLAIN
    }

    fun rows(group: ToolGroup, isWorking: Boolean): List<StepRow> = group.steps.mapIndexed { index, step ->
        val state = stateOf(step, isWorking)
        StepRow("$index", state, RemoteWords.stepLine(step, isRunning = state == StepState.RUNNING), hasDetails = true)
    }

    private fun stateOf(step: ToolStep, isWorking: Boolean): StepState = when {
        step.failed -> StepState.FAILED
        step.output == null && isWorking -> StepState.RUNNING
        else -> StepState.DONE
    }

    fun opened(step: ToolStep, isWorking: Boolean): StepOpened.Shown {
        val asked = step.readable.removePrefix(if (step.look == TextLook.COMMAND) PROMPT else "").takeIf { it.isNotBlank() }
        val cameBack = step.output?.takeIf { it.isNotBlank() }
        val outputLook = if (cameBack?.lineSequence()?.any { it.startsWith(CHANGE_MARK) } == true) TextLook.CHANGES else TextLook.PLAIN
        return StepOpened.Shown(listOf(StepCall("", stateOf(step, isWorking), asked?.let { PlainOutput.asked(it, step.look) },
            cameBack?.let { PlainOutput.cameBack(it, outputLook) })))
    }

    fun isWorking(group: ToolGroup, transcript: RemoteTranscript, activity: Activity): Boolean =
        group.id == transcript.openGroup && activity.phase.isBusy
}
