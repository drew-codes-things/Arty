package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals

class ShellColoursTest {
    private fun toned(command: String, tone: ShellTone) = ShellColours.parts(command).filter { it.tone == tone }.map { it.text }

    @Test
    fun `the parts put together are always the command itself`() {
        listOf("", "ls", "a 'b", "echo \"x\\", "\$", "\${", "a\$b\"c\"'d'#e", "x=1 y='2' cmd -a # note 'q\nnext | last && (sub)", "echo \"a\\\"b\" c").forEach { command ->
            assertEquals(command, ShellColours.parts(command).joinToString("") { it.text })
        }
    }

    @Test
    fun `programs, quotes, variables and options have their own tone`() {
        val command = "D=/tmp/x; cat -n \"\$D/a b\" | grep 'one two' > \$OUT && ./run.sh"
        assertEquals(listOf("cat", "grep", "./run.sh"), toned(command, ShellTone.PROGRAM))
        assertEquals(listOf("\"\$D/a b\"", "'one two'"), toned(command, ShellTone.QUOTED))
        assertEquals(listOf("\$OUT"), toned(command, ShellTone.VARIABLE))
        assertEquals(listOf("-n"), toned(command, ShellTone.QUIET))
    }

    @Test
    fun `a value set before a program does not take its place`() {
        assertEquals(listOf("make"), toned("CC=gcc V=1 make all", ShellTone.PROGRAM))
    }

    @Test
    fun `a remark ends with its line and a hash inside a word starts none`() {
        assertEquals(listOf("# don't"), toned("ls a#b # don't\npwd", ShellTone.QUIET))
        assertEquals(listOf("ls", "pwd"), toned("ls a#b # don't\npwd", ShellTone.PROGRAM))
    }
}
