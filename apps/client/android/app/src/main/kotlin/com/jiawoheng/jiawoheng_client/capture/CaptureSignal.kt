package com.jiawoheng.jiawoheng_client.capture

import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.abs
import kotlin.math.max

data class HeartTrigger(val atMs: Long, val baseline: Double, val peak: Double)

/** Locates a sustained relative change, never labels an emotion or a medical condition. */
class HeartChangeGate(
    private val warmupMs: Long = 45_000,
    private val sustainMs: Long = 10_000,
    private val cooldownMs: Long = 300_000,
    private val motionQuietMs: Long = 60_000,
) {
    var baseline: Double? = null
        private set
    var ready = false
        private set
    private var firstAt: Long? = null
    private var lastAt: Long? = null
    private var lastMotion: Long? = null
    private var lastTrigger: Long? = null
    private var candidateAt: Long? = null
    private var candidatePeak = 0.0
    private var candidateSide = 0
    private var count = 0

    fun reset() {
        resetBaseline()
        lastMotion=null; lastTrigger=null
    }
    private fun resetBaseline() {
        baseline = null; firstAt = null; lastAt = null; candidateAt = null; count = 0
        ready=false
    }

    fun sample(atMs: Long, bpm: Double, reliable: Boolean, moving: Boolean): HeartTrigger? {
        val previous = lastAt
        if (previous != null && atMs <= previous) return null
        if (previous != null && atMs - previous > 20_000) resetBaseline()
        lastAt = atMs
        if (!reliable || !bpm.isFinite() || bpm <= 0.0 || bpm>500.0) {
            candidateAt = null
            return null
        }
        if (moving) {
            lastMotion = atMs
            candidateAt = null
            return null
        }
        if (lastMotion?.let { atMs - it < motionQuietMs } == true) return null
        if (firstAt == null) firstAt = atMs
        val reference = baseline
        if (reference == null || count < 20 || atMs - firstAt!! < warmupMs) {
            count++
            baseline = if (reference == null) bpm else reference + (bpm - reference) / count
            return null
        }
        ready=true
        if (lastTrigger?.let { atMs - it < cooldownMs } == true) {
            baseline = reference * .99 + bpm * .01
            return null
        }
        if (abs(bpm - reference) < max(20.0, reference * .25)) {
            candidateAt = null
            baseline = reference * .99 + bpm * .01
            return null
        }
        val side=if(bpm>reference) 1 else -1
        if (candidateAt == null || candidateSide!=side) {
            candidateAt = atMs
            candidatePeak = bpm
            candidateSide=side
        }
        if (abs(bpm - reference) > abs(candidatePeak - reference)) candidatePeak = bpm
        if (atMs - candidateAt!! < sustainMs) return null
        lastTrigger = atMs
        candidateAt = null
        return HeartTrigger(atMs, reference, candidatePeak)
    }
}

/** Bounded, in-memory pre-roll. Nothing is persisted until a trigger. */
class PcmRing(private val capacity: Int) {
    private val data = ShortArray(capacity)
    private var cursor = 0
    private var length = 0
    init { require(capacity > 0) }
    @Synchronized fun append(samples: ShortArray, count: Int) {
        require(count in 0..samples.size)
        for (i in 0 until count) {
            data[cursor] = samples[i]
            cursor = (cursor + 1) % capacity
            length = minOf(capacity, length + 1)
        }
    }
    @Synchronized fun snapshot(): ShortArray = ShortArray(length) { i ->
        data[(cursor - length + i + capacity) % capacity]
    }
    @Synchronized fun clear() { data.fill(0); cursor = 0; length = 0 }
}

object PcmWav {
    const val RATE = 16000
    fun encode(samples: ShortArray): ByteArray {
        val bytes = samples.size * 2
        val out = ByteBuffer.allocate(44 + bytes).order(ByteOrder.LITTLE_ENDIAN)
        out.put("RIFF".toByteArray()).putInt(36 + bytes).put("WAVEfmt ".toByteArray())
        out.putInt(16).putShort(1).putShort(1).putInt(RATE).putInt(RATE * 2)
        out.putShort(2).putShort(16).put("data".toByteArray()).putInt(bytes)
        samples.forEach { out.putShort(it) }
        return out.array()
    }
}
