package com.lensbridge.app.net

import java.io.DataInputStream
import java.io.DataOutputStream
import java.net.Inet4Address
import java.net.NetworkInterface
import java.nio.ByteBuffer

object Protocol {
    const val DEFAULT_PORT = 19847

    const val TYPE_CONTROL: Byte = 0x01
    const val TYPE_VIDEO: Byte = 0x02
    const val TYPE_PING: Byte = 0x03
    const val TYPE_PONG: Byte = 0x04

    const val MAX_PACKET_SIZE = 8 * 1024 * 1024 // 8 MB guard

    data class Frame(val type: Byte, val payload: ByteArray)

    fun readFrame(input: DataInputStream): Frame {
        val type = input.readByte()
        val length = input.readInt()
        if (length < 0 || length > MAX_PACKET_SIZE) {
            throw IllegalStateException("Invalid packet length: $length")
        }
        val data = ByteArray(length)
        input.readFully(data)
        return Frame(type, data)
    }

    fun writeFrame(output: DataOutputStream, type: Byte, payload: ByteArray) {
        output.writeByte(type.toInt())
        output.writeInt(payload.size)
        output.write(payload)
        output.flush()
    }

    fun writeControlJson(output: DataOutputStream, json: String) {
        val bytes = json.toByteArray(Charsets.UTF_8)
        writeFrame(output, TYPE_CONTROL, bytes)
    }

    fun packVideoPayload(ptsUs: Long, flags: Int, nalData: ByteArray): ByteArray {
        val buf = ByteBuffer.allocate(12 + nalData.size)
        buf.putLong(ptsUs)
        buf.putInt(flags)
        buf.put(nalData)
        return buf.array()
    }

    fun getLocalWifiIpv4(): String? {
        return try {
            val interfaces = NetworkInterface.getNetworkInterfaces()?.toList().orEmpty()
            val candidates = mutableListOf<Pair<Int, String>>()
            for (ni in interfaces) {
                if (!ni.isUp || ni.isLoopback) continue
                val name = ni.name.lowercase()
                val priority = when {
                    name.startsWith("wlan") -> 0
                    name.startsWith("eth") -> 1
                    name.startsWith("rndis") || name.startsWith("usb") -> 2
                    else -> 3
                }
                for (addr in ni.inetAddresses.toList()) {
                    if (addr is Inet4Address && !addr.isLoopbackAddress) {
                        val ip = addr.hostAddress ?: continue
                        candidates.add(priority to ip)
                    }
                }
            }
            candidates.minByOrNull { it.first }?.second
        } catch (_: Exception) {
            null
        }
    }
}
