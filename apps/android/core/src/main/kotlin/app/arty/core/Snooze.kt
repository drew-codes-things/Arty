package app.arty.core

import java.time.DayOfWeek
import java.time.Instant
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.ZonedDateTime
import java.time.temporal.ChronoUnit
import java.time.format.TextStyle
import java.util.Locale

enum class SnoozeChoice(val label: String) {
    HOUR("1 hour"),
    TOMORROW("Until tomorrow 8:00"),
    WEEK("1 week"),
    CUSTOM("Pick a time"),
}

class SnoozeRefused(message: String) : Exception(message)

object Snooze {
    private const val MORNING_HOUR = 8
    private const val DAYS_IN_WEEK = 7L
    private const val MAX_DAYS = 366L
    private const val MS_PER_HOUR = 3_600_000L
    private const val MS_PER_DAY = 24 * MS_PER_HOUR
    private val months = listOf("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

    fun until(choice: SnoozeChoice, nowMs: Long, zone: ZoneId, customMs: Long? = null): Long {
        val now = ZonedDateTime.ofInstant(Instant.ofEpochMilli(nowMs), zone)
        return when (choice) {
            SnoozeChoice.HOUR -> nowMs + MS_PER_HOUR
            SnoozeChoice.TOMORROW -> nextMorning(now)
            SnoozeChoice.WEEK -> now.plusDays(DAYS_IN_WEEK).toInstant().toEpochMilli()
            SnoozeChoice.CUSTOM -> custom(nowMs, customMs)
        }
    }

    private fun nextMorning(now: ZonedDateTime): Long {
        val today = now.withHour(MORNING_HOUR).withMinute(0).withSecond(0).withNano(0)
        return (if (today.isAfter(now)) today else today.plusDays(1)).toInstant().toEpochMilli()
    }

    fun customMillis(pickedDayUtcMs: Long, hour: Int, minute: Int, zone: ZoneId): Long {
        val day = Instant.ofEpochMilli(pickedDayUtcMs).atZone(ZoneOffset.UTC).toLocalDate()
        return day.atTime(LocalTime.of(hour, minute)).atZone(zone).toInstant().toEpochMilli()
    }

    private fun custom(nowMs: Long, customMs: Long?): Long {
        if (customMs == null) throw SnoozeRefused("Pick a time to snooze until.")
        if (customMs <= nowMs) throw SnoozeRefused("Pick a time in the future.")
        if (customMs - nowMs > MAX_DAYS * MS_PER_DAY) throw SnoozeRefused("Pick a time within a year.")
        return customMs
    }

    fun isSnoozed(snoozedUntil: Long?, nowMs: Long): Boolean = snoozedUntil != null && snoozedUntil > nowMs

    fun clearIfPast(snoozedUntil: Long?, nowMs: Long): Long? = snoozedUntil?.takeIf { it > nowMs }

    fun label(untilMs: Long, nowMs: Long, zone: ZoneId): String {
        val at = ZonedDateTime.ofInstant(Instant.ofEpochMilli(untilMs), zone)
        val today = ZonedDateTime.ofInstant(Instant.ofEpochMilli(nowMs), zone).toLocalDate()
        val clock = "%02d:%02d".format(at.hour, at.minute)
        return when {
            at.toLocalDate() == today -> "Snoozed until $clock"
            ChronoUnit.DAYS.between(today, at.toLocalDate()) >= DAYS_IN_WEEK -> "Snoozed until ${at.dayOfMonth} ${months[at.monthValue - 1]} $clock"
            else -> "Snoozed until ${weekday(at.dayOfWeek)} $clock"
        }
    }

    private fun weekday(day: DayOfWeek): String = day.getDisplayName(TextStyle.SHORT, Locale.ENGLISH)
}
