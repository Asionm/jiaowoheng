package com.jiawoheng.jiawoheng_client.capture

import org.junit.Assert.*
import org.junit.Test
import java.nio.ByteBuffer
import java.nio.ByteOrder

class CaptureSignalTest {
    private fun warm(gate: HeartChangeGate) { for(t in 0L..50L) assertNull(gate.sample(t*1000,72.0,true,false)) }
    @Test fun sustainedChangeTriggersOnceAndCooldownPreventsDuplicates() {
        val gate=HeartChangeGate(); warm(gate)
        assertTrue(gate.ready)
        for(t in 51L..60L) assertNull(gate.sample(t*1000,105.0,true,false))
        val event=gate.sample(61_000,105.0,true,false)!!
        assertEquals(72.0,event.baseline,0.001); assertEquals(105.0,event.peak,0.001)
        for(t in 62L..180L) assertNull(gate.sample(t*1000,105.0,true,false))
    }
    @Test fun isolatedSpikesUnreliableReadingsAndMovementDoNotTrigger() {
        val gate=HeartChangeGate(); warm(gate)
        assertNull(gate.sample(51_000,130.0,true,false))
        assertNull(gate.sample(52_000,72.0,true,false))
        for(t in 53L..70L) assertNull(gate.sample(t*1000,130.0,false,false))
        for(t in 71L..100L) assertNull(gate.sample(t*1000,130.0,true,true))
        for(t in 101L..150L) assertNull(gate.sample(t*1000,130.0,true,false))
    }
    @Test fun missingOrNonMonotonicSamplesCannotManufactureASustainedChange() {
        val gate=HeartChangeGate(); warm(gate)
        repeat(100) { assertNull(gate.sample(51_000,110.0,true,false)) }
        assertNull(gate.sample(100_000,110.0,true,false))
        assertNull(gate.sample(101_000,Double.NaN,true,false))
        assertNull(gate.sample(102_000,0.0,true,false))
    }
    @Test fun preRollIsChronologicalBoundedAndClearedOnStop() {
        val ring=PcmRing(4)
        ring.append(shortArrayOf(1,2,3),3); ring.append(shortArrayOf(4,5,6),3)
        assertArrayEquals(shortArrayOf(3,4,5,6),ring.snapshot())
        ring.clear(); assertEquals(0,ring.snapshot().size)
    }
    @Test fun changingDirectionDoesNotCountAsOneSustainedEvent() {
        val gate=HeartChangeGate(); warm(gate)
        for(t in 51L..80L) assertNull(gate.sample(t*1000,if(t%2L==0L) 40.0 else 105.0,true,false))
    }
    @Test fun dropoutResetsBaselineButPreservesTheCooldown() {
        val gate=HeartChangeGate();warm(gate)
        for(t in 51L..60L) assertNull(gate.sample(t*1000,105.0,true,false))
        assertNotNull(gate.sample(61_000,105.0,true,false))
        for(t in 100L..150L) assertNull(gate.sample(t*1000,72.0,true,false))
        for(t in 151L..200L) assertNull(gate.sample(t*1000,105.0,true,false))
    }
    @Test fun wavContainsExactlyTheBufferedSamples() {
        val wav=PcmWav.encode(shortArrayOf(1,-2,3))
        assertEquals("RIFF",String(wav,0,4)); assertEquals(50,wav.size)
        val data=ByteBuffer.wrap(wav).order(ByteOrder.LITTLE_ENDIAN)
        assertEquals(16000,data.getInt(24)); assertEquals(6,data.getInt(40))
        assertEquals((-2).toShort(),data.getShort(46))
    }
}
