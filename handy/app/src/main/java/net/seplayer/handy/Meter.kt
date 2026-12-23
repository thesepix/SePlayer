package net.seplayer.handy

import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.log10
import kotlin.math.pow
import kotlin.math.tan

/** Lautheit nach EBU R128 (Gegenstück am PC: ffmpeg in `seplayer/loudness.py`). Ohne Android, damit es prüfbar bleibt. */
class Meter(rate: Int, private val channels: Int) {
    private class Filter(val b0: Double, val b1: Double, val b2: Double, val a1: Double, val a2: Double, channels: Int) {
        private val z1 = DoubleArray(channels)
        private val z2 = DoubleArray(channels)

        fun next(c: Int, x: Double): Double {
            val y = b0 * x + z1[c]
            z1[c] = b1 * x - a1 * y + z2[c]
            z2[c] = b2 * x - a2 * y
            return y
        }
    }

    private val shelf: Filter
    private val high: Filter
    private val step = rate / 10                   // ein Block sind 400 ms, alle 100 ms beginnt einer
    private val parts = ArrayList<Double>()        // Energie je 100 ms
    private var sum = 0.0
    private var n = 0

    init {
        var k = tan(PI * 1681.974450955533 / rate)
        var q = 0.7071752369554196
        val vh = 10.0.pow(3.999843853973347 / 20)
        val vb = vh.pow(0.4996667741545416)
        var a0 = 1 + k / q + k * k
        shelf = Filter((vh + vb * k / q + k * k) / a0, 2 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0,
            2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0, channels)
        k = tan(PI * 38.13547087602444 / rate)
        q = 0.5003270373238773
        a0 = 1 + k / q + k * k
        high = Filter(1.0, -2.0, 1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0, channels)
    }

    /** Ein Wert je Kanal, von -1 bis 1. */
    fun add(value: (Int) -> Double) {
        for (c in 0 until channels) {
            val y = high.next(c, shelf.next(c, value(c)))
            sum += y * y
        }
        if (++n == step) {
            parts += sum / step
            sum = 0.0
            n = 0
        }
    }

    /** LUFS oder null bei Stille. */
    fun result(): Double? {
        val blocks = List(maxOf(0, parts.size - 3)) { (parts[it] + parts[it + 1] + parts[it + 2] + parts[it + 3]) / 4 }
        val loud = blocks.filter { lufs(it) > -70 }
        if (loud.isEmpty()) return null
        val gate = lufs(loud.average()) - 10
        return lufs(loud.filter { lufs(it) > gate }.average())
    }

    private fun lufs(energy: Double) = if (abs(energy) < 1e-15) -150.0 else -0.691 + 10 * log10(energy)
}

const val TARGET = -16.0    // LUFS; etwas leiser als am PC, weil Android nur leiser machen kann
const val TYPICAL = -11.0   // solange ein Titel nicht gemessen ist

/** Faktor für die Lautstärke. Lauter als die Datei geht es nie, so verzerrt auch nichts. */
fun loudFactor(lufs: Double?): Float = 10.0.pow((TARGET - (lufs ?: TYPICAL)) / 20).coerceIn(0.05, 1.0).toFloat()
