package app.arty.ui

import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import app.arty.core.HiddenText

@Composable
internal fun HiddenNote(vararg texts: String) = HiddenNoteLine(HiddenText.noteFor(*texts))

@Composable
internal fun HiddenNoteLine(note: String?) {
    if (note != null) Text(note, style = MaterialTheme.typography.bodySmall, color = ArtyColors.Caution, modifier = Modifier.padding(top = 4.dp))
}
