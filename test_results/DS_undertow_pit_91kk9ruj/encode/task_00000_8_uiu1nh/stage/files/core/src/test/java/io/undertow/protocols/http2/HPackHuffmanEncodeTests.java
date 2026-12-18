/*
 * JBoss, Home of Professional Open Source.
 * Copyright 2024 Red Hat, Inc., and individual contributors
 * as indicated by the @author tags.
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 *  Unless required by applicable law or agreed to in writing, software
 *  distributed under the License is distributed on an "AS IS" BASIS,
 *  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 *  See the License for the specific language governing permissions and
 *  limitations under the License.
 */

package io.undertow.protocols.http2;

import java.nio.ByteBuffer;
import java.util.stream.Stream;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.Arguments;
import org.junit.jupiter.params.provider.MethodSource;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * Tests for {@link HPackHuffman#encode(ByteBuffer, String, boolean)}.
 *
 * <p>The expected Huffman byte sequences are the reference vectors published in RFC 7541,
 * Appendix C, plus a few values taken from an independent HPACK implementation. The encoded
 * result is always a string literal consisting of the single "H" bit set (0x80) together with
 * the Huffman encoded length in the 7 bit prefix integer representation, followed by the
 * Huffman encoded payload.</p>
 */
public class HPackHuffmanEncodeTests {

    private static final int HUFFMAN_FLAG = 0x80;

    /**
     * Create a buffer that is guaranteed to have enough room for the encoded form. {@code encode}
     * requires at least {@code toEncode.length() + 1} remaining bytes.
     */
    private static ByteBuffer roomyBuffer(String toEncode) {
        return ByteBuffer.allocate(toEncode.length() + 32);
    }

    /** Reads the bytes of a buffer that has just been written to (position at the end). */
    private static byte[] writtenBytes(ByteBuffer written) {
        ByteBuffer copy = written.duplicate();
        copy.flip();
        byte[] result = new byte[copy.remaining()];
        copy.get(result);
        return result;
    }

    /** Reads the bytes in between the given positions of a buffer. */
    private static byte[] bytesBetween(ByteBuffer buffer, int start, int end) {
        ByteBuffer copy = buffer.duplicate();
        copy.position(start);
        copy.limit(end);
        byte[] result = new byte[copy.remaining()];
        copy.get(result);
        return result;
    }

    /**
     * Runs {@link HPackHuffman#encode(ByteBuffer, String, boolean)} on a roomy buffer and returns
     * the bytes that were written.
     */
    private static byte[] encodeToBytes(String toEncode, boolean forceLowercase) {
        ByteBuffer buffer = roomyBuffer(toEncode);
        assertTrue(HPackHuffman.encode(buffer, toEncode, forceLowercase),
                "encoding '" + toEncode + "' with forceLowercase=" + forceLowercase + " should succeed");
        byte[] written = writtenBytes(buffer);
        assertEquals(buffer.position(), written.length,
                "all written bytes must lie between position 0 and the resulting buffer position");
        return written;
    }

    private static void assertAllZero(ByteBuffer buffer) {
        for (int i = 0; i < buffer.capacity(); ++i) {
            assertEquals((byte) 0, buffer.get(i), "byte " + i + " of the buffer should not have been written");
        }
    }

    /**
     * Parses a string literal written by {@code encode} (H bit, 7 bit prefix length, payload) and
     * decodes the payload again through the public {@link HPackHuffman#decode(ByteBuffer, int,
     * StringBuilder)} entry point.
     */
    private static String decodeStringLiteral(byte[] literal) throws HpackException {
        ByteBuffer src = ByteBuffer.wrap(literal);
        assertTrue(src.hasRemaining(), "nothing was written to the buffer");
        int first = src.get() & 0xFF;
        assertEquals(HUFFMAN_FLAG, first & HUFFMAN_FLAG, "the Huffman flag bit must be set");
        int prefix = first & 0x7F;
        int numberOfBytes;
        if (prefix < 0x7F) {
            numberOfBytes = prefix;
        } else {
            int accumulated = 0;
            int shift = 0;
            int next;
            do {
                next = src.get() & 0xFF;
                accumulated += (next & 0x7F) << shift;
                shift += 7;
            } while ((next & 0x80) != 0);
            numberOfBytes = 0x7F + accumulated;
        }
        assertEquals(src.remaining(), numberOfBytes,
                "the length prefix must describe exactly the remaining payload bytes");
        StringBuilder target = new StringBuilder();
        HPackHuffman.decode(src, numberOfBytes, target);
        return target.toString();
    }

    private static byte[] hexToBytes(String hex) {
        byte[] result = new byte[hex.length() / 2];
        for (int i = 0; i < result.length; i++) {
            result[i] = (byte) Integer.parseInt(hex.substring(i * 2, i * 2 + 2), 16);
        }
        return result;
    }

    private static String repeat(char c, int count) {
        StringBuilder sb = new StringBuilder(count);
        for (int i = 0; i < count; ++i) {
            sb.append(c);
        }
        return sb.toString();
    }

    private static String hex(byte[] bytes) {
        StringBuilder sb = new StringBuilder(bytes.length * 2);
        for (byte b : bytes) {
            sb.append(String.format("%02x", b & 0xFF));
        }
        return sb.toString();
    }

    static Stream<Arguments> rfc7541HuffmanVectors() {
        return Stream.of(
                // C.4.2 / C.4.3 request examples
                Arguments.of("www.example.com", "f1e3c2e5f23a6ba0ab90f4ff"),
                Arguments.of("no-cache", "a8eb10649cbf"),
                Arguments.of("custom-key", "25a849e95ba97d7f"),
                Arguments.of("custom-value", "25a849e95bb8e8b4bf"),
                // C.6.1 / C.6.2 / C.6.3 response examples
                Arguments.of("302", "6402"),
                Arguments.of("private", "aec3771a4b"),
                Arguments.of("Mon, 21 Oct 2013 20:13:21 GMT", "d07abe941054d444a8200595040b8166e082a62d1bff"),
                Arguments.of("https://www.example.com", "9d29ad171863c78f0b97c8e9ae82ae43d3"),
                Arguments.of("gzip", "9bd9ab"),
                Arguments.of("foo=ASDJKHQKBZXOQWEOPIUAXQWEOIU; max-age=3600; version=1",
                        "94e7821dd7f2e6c7b335dfdfcd5b3960d5af27087f3672c1ab270fb5291f9587316065c003ed4ee5b1063d5007"));
    }

    @ParameterizedTest(name = "[{index}] \"{0}\" -> {1}")
    @MethodSource("rfc7541HuffmanVectors")
    @DisplayName("encode() writes the RFC 7541 Huffman encoding preceded by the H bit and the length")
    void encodesRfc7541Vectors(String toEncode, String expectedPayloadHex) throws Exception {
        byte[] expectedPayload = hexToBytes(expectedPayloadHex);
        byte[] expected = new byte[expectedPayload.length + 1];
        expected[0] = (byte) (HUFFMAN_FLAG | expectedPayload.length);
        System.arraycopy(expectedPayload, 0, expected, 1, expectedPayload.length);

        ByteBuffer buffer = roomyBuffer(toEncode);
        assertTrue(HPackHuffman.encode(buffer, toEncode, false));

        assertArrayEquals(expected, writtenBytes(buffer));
        assertEquals(expected.length, buffer.position());
        assertEquals(toEncode, decodeStringLiteral(expected));
    }

    @Test
    @DisplayName("encode() of the empty string writes only the H bit with a zero length")
    void encodesEmptyString() throws Exception {
        ByteBuffer buffer = ByteBuffer.allocate(16);

        assertTrue(HPackHuffman.encode(buffer, "", false));

        assertEquals(1, buffer.position());
        byte[] written = writtenBytes(buffer);
        assertArrayEquals(new byte[]{(byte) 0x80}, written);
        assertEquals("", decodeStringLiteral(written));
    }

    @Test
    @DisplayName("encode() of the empty string fails when the buffer has no space at all")
    void emptyStringRequiresSpaceForTheStringLiteral() {
        ByteBuffer buffer = ByteBuffer.allocate(0);

        assertFalse(HPackHuffman.encode(buffer, "", false));

        assertEquals(0, buffer.position());
    }

    @Test
    @DisplayName("encode() fails and writes nothing when remaining() equals the input length")
    void failsWhenRemainingEqualsInputLength() {
        String toEncode = "www.example.com";
        ByteBuffer buffer = ByteBuffer.allocate(toEncode.length());

        assertFalse(HPackHuffman.encode(buffer, toEncode, false));

        assertEquals(0, buffer.position());
        assertAllZero(buffer);
    }

    @Test
    @DisplayName("encode() succeeds with the smallest accepted buffer, remaining() == length + 1")
    void succeedsWithMinimalRemainingSpace() {
        String toEncode = repeat('a', 8);
        ByteBuffer buffer = ByteBuffer.allocate(toEncode.length() + 1);

        assertTrue(HPackHuffman.encode(buffer, toEncode, false));

        // 8 * 5 bits == 40 bits == 5 payload bytes plus one byte for the length prefix
        assertArrayEquals(new byte[]{(byte) 0x85, 0x18, (byte) 0xc6, 0x31, (byte) 0x8c, 0x63},
                writtenBytes(buffer));
        assertEquals(6, buffer.position());
    }

    @Test
    @DisplayName("encode() fails and rewinds the position when the encoded form would be longer than the input")
    void failsAndRewindsWhenEncodingWouldGrow() {
        ByteBuffer buffer = ByteBuffer.allocate(32);
        buffer.put((byte) 0x11).put((byte) 0x22);
        int start = buffer.position();

        // 0x00 is a 13 bit symbol, so its encoded form is longer than the single character input
        assertFalse(HPackHuffman.encode(buffer, "\u0000", false));

        assertEquals(start, buffer.position(), "the buffer position must be reset to where encoding started");
        assertEquals((byte) 0x11, buffer.get(0));
        assertEquals((byte) 0x22, buffer.get(1));
    }

    @Test
    @DisplayName("encode() fails when the buffer fills up in the middle of a multi byte code")
    void failsWhenBufferFillsUpWhileWritingAMultiByteCode() {
        // nine 8 bit symbols fill the buffer up to its limit, the following 13 bit symbol then needs
        // one more byte than the buffer can offer
        String toEncode = repeat('&', 9) + '\u0000';
        ByteBuffer buffer = ByteBuffer.allocate(toEncode.length() + 1);

        assertFalse(HPackHuffman.encode(buffer, toEncode, false));

        assertEquals(0, buffer.position(), "the buffer position must be reset to where encoding started");
    }

    @Test
    @DisplayName("encode() handles codes that straddle byte boundaries and keeps non ASCII characters intact")
    void encodesMultiByteCodeStraddlingByteBoundaries() throws Exception {
        String toEncode = repeat('a', 20) + '\u00ff';
        ByteBuffer buffer = roomyBuffer(toEncode);

        assertTrue(HPackHuffman.encode(buffer, toEncode, false));

        // 20 * 5 + 28 == 128 bits == 16 payload bytes plus one byte for the length prefix
        assertEquals(17, buffer.position());
        byte[] written = writtenBytes(buffer);
        assertArrayEquals(hexToBytes("9018c6318c6318c6318c6318c63fffffbb"), written);
        assertEquals(toEncode, decodeStringLiteral(written));
    }

    @Test
    @DisplayName("encode() splits symbols longer than a byte over several output bytes")
    void encodesSymbolsSpanningMultipleOutputBytes() throws Exception {
        // 40 * 5 + 30 == 230 bits == 29 payload bytes for a 41 character input
        String toEncode = repeat('a', 40) + '\n';
        ByteBuffer buffer = roomyBuffer(toEncode);

        assertTrue(HPackHuffman.encode(buffer, toEncode, false));

        byte[] written = writtenBytes(buffer);
        assertEquals(30, written.length);
        assertArrayEquals(hexToBytes(
                "9d18c6318c6318c6318c6318c6318c6318c6318c6318c6318c63fffffff3"), written);
        assertEquals(toEncode, decodeStringLiteral(written));
    }

    @Test
    @DisplayName("encode() uses a continuation byte when the payload needs 127 bytes or more")
    void encodesLongPayloadWithContinuationLengthByte() throws Exception {
        String toEncode = repeat('a', 204);
        ByteBuffer buffer = roomyBuffer(toEncode);

        assertTrue(HPackHuffman.encode(buffer, toEncode, false));

        // 204 * 5 == 1020 bits == 128 payload bytes, encoded as 0x7f plus one continuation byte
        byte[] written = writtenBytes(buffer);
        assertEquals(130, written.length);
        assertEquals((byte) 0xFF, written[0]);
        assertEquals(0x01, written[1]);
        assertEquals(130, buffer.position());
        assertEquals(toEncode, decodeStringLiteral(written));
    }

    @Test
    @DisplayName("encode() writes at the current buffer position and leaves earlier bytes untouched")
    void honoursInitialBufferPosition() throws Exception {
        ByteBuffer buffer = ByteBuffer.allocate(16);
        buffer.put((byte) 0x42).put((byte) 0x43);
        int start = buffer.position();

        assertTrue(HPackHuffman.encode(buffer, "gzip", false));

        assertEquals((byte) 0x42, buffer.get(0));
        assertEquals((byte) 0x43, buffer.get(1));
        assertEquals(start + 4, buffer.position());
        byte[] literal = bytesBetween(buffer, start, start + 4);
        assertArrayEquals(hexToBytes("839bd9ab"), literal);
        assertEquals("gzip", decodeStringLiteral(literal));
    }

    @Test
    @DisplayName("forceLowercase=true converts upper case characters before encoding")
    void forceLowercaseConvertsUppercaseInput() throws Exception {
        byte[] lowered = encodeToBytes("WWW.EXAMPLE.COM", true);

        assertArrayEquals(encodeToBytes("www.example.com", true), lowered);
        assertEquals("www.example.com", decodeStringLiteral(lowered));
    }

    @Test
    @DisplayName("forceLowercase=false keeps the original case of the input")
    void withoutForceLowercaseCaseIsPreserved() throws Exception {
        byte[] upper = encodeToBytes("WWW.EXAMPLE.COM", false);
        byte[] lower = encodeToBytes("www.example.com", false);

        assertNotEquals(hex(lower), hex(upper), "upper case characters use different Huffman codes");
        assertArrayEquals(hexToBytes("8de5cb92f83f21d1af3e05ef6ad1"), upper);
        assertEquals("WWW.EXAMPLE.COM", decodeStringLiteral(upper));
        assertEquals("www.example.com", decodeStringLiteral(lower));
    }

    @Test
    @DisplayName("forceLowercase leaves already lower case and non letter input untouched")
    void forceLowercaseDoesNotChangeLowercaseOrNonLetterInput() throws Exception {
        assertArrayEquals(encodeToBytes("www.example.com", false), encodeToBytes("www.example.com", true));

        // 0xff and 0xc0 are outside the ASCII A-Z range handled by the lower casing step
        String withNonAsciiLetters = repeat('a', 20) + "\u00ff\u00c0";
        byte[] lowercased = encodeToBytes(withNonAsciiLetters, true);
        assertArrayEquals(encodeToBytes(withNonAsciiLetters, false), lowercased);
        assertEquals(withNonAsciiLetters, decodeStringLiteral(lowercased));
    }

    @Test
    @DisplayName("encode() does not add a padding byte when the payload ends on a byte boundary")
    void noPaddingWhenPayloadEndsOnByteBoundary() throws Exception {
        // 6 + 7 + 5 + 6 == 24 bits == 3 payload bytes, a multiple of 8
        byte[] written = encodeToBytes("gzip", false);

        assertEquals(4, written.length);
        assertArrayEquals(hexToBytes("839bd9ab"), written);
        assertEquals("gzip", decodeStringLiteral(written));
    }

    @Test
    @DisplayName("encode() pads the unused trailing bits of the last byte with ones")
    void padsTrailingBitsWithOnes() throws Exception {
        // 5 * 5 == 25 bits -> 4 payload bytes, the last 7 bits are padding filled with ones
        byte[] written = encodeToBytes("aaaaa", false);

        assertEquals(5, written.length);
        assertArrayEquals(hexToBytes("8418c631ff"), written);
        assertEquals("aaaaa", decodeStringLiteral(written));
    }
}
