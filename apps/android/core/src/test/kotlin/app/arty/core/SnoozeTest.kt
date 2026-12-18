package app.arty.core

import java.time.Instant
import java.time.ZoneId
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class SnoozeTest {
    private val london = ZoneId.of("Europe/London")
    private fun at(iso: String) = Instant.parse(iso).toEpochMilli()
    private fun iso(ms: Long) = Instant.ofEpochMilli(ms).toString()

    @Test
    fun `the choices are an hour, tomorrow morning, a week and a time of your own`() {
        assertEquals(listOf("1 hour", "Until tomorrow 8:00", "1 week", "Pick a time"), SnoozeChoice.entries.map { it.label })
    }

    @Test
    fun `an hour is an hour of real time even across the clocks going forward`() {
        assertEquals("2027-03-28T01:30:00Z", iso(Snooze.until(SnoozeChoice.HOUR, at("2027-03-28T00:30:00Z"), london)))
    }

    @Test
    fun `tomorrow 8 00 is 8 00 on the clock tomorrow whatever the zone does overnight`() {
        assertEquals("2027-03-28T07:00:00Z", iso(Snooze.until(SnoozeChoice.TOMORROW, at("2027-03-27T20:00:00Z"), london)))
        assertEquals("2026-10-25T08:00:00Z", iso(Snooze.until(SnoozeChoice.TOMORROW, at("2026-10-24T20:00:00Z"), london)))
        assertEquals("2027-03-14T12:00:00Z", iso(Snooze.until(SnoozeChoice.TOMORROW, at("2027-03-13T23:00:00Z"), ZoneId.of("America/New_York"))))
        assertEquals("2026-12-18T02:30:00Z", iso(Snooze.until(SnoozeChoice.TOMORROW, at("2026-12-17T08:00:00Z"), ZoneId.of("Asia/Kolkata"))))
    }

    @Test
    fun `just after midnight tomorrow 8 00 is the coming 8 00 and not a day later`() {
        assertEquals("2026-12-17T08:00:00Z", iso(Snooze.until(SnoozeChoice.TOMORROW, at("2026-12-17T00:05:00Z"), ZoneId.of("UTC"))))
        assertEquals("2026-12-17T08:00:00Z", iso(Snooze.until(SnoozeChoice.TOMORROW, at("2026-12-17T07:59:59Z"), ZoneId.of("UTC"))))
        assertEquals("2026-12-18T08:00:00Z", iso(Snooze.until(SnoozeChoice.TOMORROW, at("2026-12-17T08:00:00Z"), ZoneId.of("UTC"))))
        assertEquals("2027-03-28T07:00:00Z", iso(Snooze.until(SnoozeChoice.TOMORROW, at("2027-03-28T00:30:00Z"), london)))
    }

    @Test
    fun `a week across the clocks going forward is still labelled with its date`() {
        val now = at("2027-03-24T12:00:00Z")
        assertEquals("Snoozed until 31 Mar 12:00", Snooze.label(Snooze.until(SnoozeChoice.WEEK, now, london), now, london))
    }

    @Test
    fun `tomorrow 8 00 across a month and a year end and a leap day`() {
        val utc = ZoneId.of("UTC")
        assertEquals("2027-01-01T08:00:00Z", iso(Snooze.until(SnoozeChoice.TOMORROW, at("2026-12-31T23:59:00Z"), utc)))
        assertEquals("2028-02-29T08:00:00Z", iso(Snooze.until(SnoozeChoice.TOMORROW, at("2028-02-28T10:00:00Z"), utc)))
    }

    @Test
    fun `tomorrow 8 00 in a zone whose change is half an hour`() {
        val lordHowe = ZoneId.of("Australia/Lord_Howe")
        val until = Snooze.until(SnoozeChoice.TOMORROW, at("2026-10-03T12:00:00Z"), lordHowe)
        assertTrue(until > at("2026-10-03T12:00:00Z"))
        assertEquals(8, Instant.ofEpochMilli(until).atZone(lordHowe).hour)
    }

    @Test
    fun `a week keeps the same time on the clock so it is 167 or 169 hours across a change`() {
        assertEquals("2027-03-31T11:00:00Z", iso(Snooze.until(SnoozeChoice.WEEK, at("2027-03-24T12:00:00Z"), london)))
        assertEquals("2026-10-28T13:00:00Z", iso(Snooze.until(SnoozeChoice.WEEK, at("2026-10-21T12:00:00Z"), london)))
    }

    @Test
    fun `a time of your own must be ahead and within a year`() {
        val now = at("2026-12-17T10:00:00Z")
        assertEquals(now + 60_000, Snooze.until(SnoozeChoice.CUSTOM, now, london, now + 60_000))
        assertTrue(assertFailsWith<SnoozeRefused> { Snooze.until(SnoozeChoice.CUSTOM, now, london, now) }.message!!.contains("future"))
        assertTrue(assertFailsWith<SnoozeRefused> { Snooze.until(SnoozeChoice.CUSTOM, now, london, null) }.message!!.contains("time"))
        assertTrue(assertFailsWith<SnoozeRefused> { Snooze.until(SnoozeChoice.CUSTOM, now, london, now + 400L * 24 * 3_600_000) }.message!!.contains("year"))
    }

    @Test
    fun `a chat is snoozed until the moment passes and not a moment longer`() {
        assertTrue(Snooze.isSnoozed(5_000L, 4_999L))
        assertFalse(Snooze.isSnoozed(5_000L, 5_000L))
        assertFalse(Snooze.isSnoozed(null, 5_000L))
    }

    @Test
    fun `opening a chat clears a snooze that is over and keeps one that is not`() {
        assertNull(Snooze.clearIfPast(5_000L, 6_000L))
        assertEquals(7_000L, Snooze.clearIfPast(7_000L, 6_000L))
        assertNull(Snooze.clearIfPast(null, 6_000L))
    }

    @Test
    fun `the label says the weekday and clock or the date when it is a week or more away`() {
        val utc = ZoneId.of("UTC")
        val now = at("2026-12-17T10:00:00Z")
        assertEquals("Snoozed until Fri 08:00", Snooze.label(at("2026-12-18T08:00:00Z"), now, utc))
        assertEquals("Snoozed until 11:05", Snooze.label(at("2026-12-17T11:05:00Z"), now, utc))
        assertEquals("Snoozed until 24 Dec 10:00", Snooze.label(at("2026-12-24T10:00:00Z"), now, utc))
    }

    @Test
    fun `a picked day and clock time become that moment in the phone's own zone`() {
        val pickedDay = at("2027-03-28T00:00:00Z")
        assertEquals("2027-03-28T07:30:00Z", iso(Snooze.customMillis(pickedDay, 8, 30, london)))
        assertEquals("2027-03-28T08:30:00Z", iso(Snooze.customMillis(pickedDay, 8, 30, ZoneId.of("UTC"))))
        assertEquals("2027-03-28T02:30:00Z", iso(Snooze.customMillis(pickedDay, 8, 0, ZoneId.of("Asia/Kolkata"))))
    }
}
