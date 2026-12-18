/*
 * JBoss, Home of Professional Open Source.
 * Copyright 2025 Red Hat, Inc., and individual contributors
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
package io.undertow.util;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

/**
 * Exercises the stateful {@link FlexBase64.Decoder#decode(ByteBuffer, ByteBuffer)} entry point.
 */
class FlexBase64DecodeTests {

    @Test
    void rejectsNullTargetBeforeReadingSource() {
        FlexBase64.Decoder decoder = FlexBase64.createDecoder();
        ByteBuffer source = ascii("TWFu");

        assertThrows(IllegalStateException.class, () -> decoder.decode(source, null));
        assertEquals(0, source.position());
    }

    @Test
    void emptySourceProducesNoOutputAndConsumesNothing() throws IOException {
        FlexBase64.Decoder decoder = FlexBase64.createDecoder();
        ByteBuffer source = ByteBuffer.allocate(0);
        ByteBuffer target = ByteBuffer.allocate(4);
        target.position(1);

        decoder.decode(source, target);

        assertEquals(0, source.position());
        assertEquals(1, target.position());
    }

    @Test
    void decodesPaddedAndUnpaddedValues() throws IOException {
        assertEquals("M", decodeText("TQ=="));
        assertEquals("Ma", decodeText("TWE="));
        assertEquals("Man", decodeText("TWFu"));
        assertEquals("Hello", decodeText("SGVsbG8="));
        assertEquals("Hello", decodeText("SGVsbG8"));
        assertEquals("ManMa", decodeText("TWFuTWE="));
        assertEquals("ManMa", decodeText("TWFuTWE"));
    }

    @Test
    void decodesBinaryDataExactly() throws IOException {
        byte[] decoded = decodeAll(FlexBase64.createDecoder(), "AAECAwQ=", 1);

        assertArrayEquals(new byte[] { 0, 1, 2, 3, 4 }, decoded);
    }

    @Test
    void decodesStandardAlphabet() throws IOException {
        assertArrayEquals(new byte[] { (byte) 0xFB, (byte) 0xFF },
                decodeAll(FlexBase64.createDecoder(), "+/8=", 16));
    }

    @Test
    void decodesUrlSafeAlphabet() throws IOException {
        assertArrayEquals(new byte[] { (byte) 0xFB, (byte) 0xFF },
                decodeAll(FlexBase64.createURLDecoder(), "-_8=", 16));
    }

    @Test
    void standardDecoderRejectsUrlSafeCharacters() {
        FlexBase64.Decoder decoder = FlexBase64.createDecoder();
        ByteBuffer source = ascii("-_8=");
        ByteBuffer target = ByteBuffer.allocate(16);

        IOException exception = assertThrows(IOException.class, () -> decoder.decode(source, target));
        assertTrue(exception.getMessage().contains("Invalid base64 character"));
    }

    @Test
    void urlDecoderRejectsStandardAlphabetCharacters() {
        FlexBase64.Decoder decoder = FlexBase64.createURLDecoder();
        ByteBuffer source = ascii("+/8=");
        ByteBuffer target = ByteBuffer.allocate(16);

        IOException exception = assertThrows(IOException.class, () -> decoder.decode(source, target));
        assertTrue(exception.getMessage().contains("Invalid base64 character"));
    }

    @Test
    void skipsWhitespaceThroughoutTheInput() throws IOException {
        assertEquals("Hello", decodeText("S G\tV\r\ns bG8="));
        assertEquals("Hello", decodeText("\r\nSGVsbG8=\r\n"));
        assertEquals("Man", decodeText("T W\tF\r\nu"));
    }

    @Test
    void resumesAcrossSmallTargetBuffers() throws IOException {
        FlexBase64.Decoder decoder = FlexBase64.createDecoder();
        ByteBuffer source = ascii("SGVsbG8=");
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        int calls = 0;

        while (source.hasRemaining() && calls < 100) {
            ByteBuffer target = ByteBuffer.allocate(1);
            decoder.decode(source, target);
            target.flip();
            byte[] chunk = new byte[target.remaining()];
            target.get(chunk);
            output.write(chunk);
            calls++;
        }

        assertFalse(source.hasRemaining(), "Decoder should eventually consume all input");
        assertEquals("Hello", new String(output.toByteArray(), StandardCharsets.US_ASCII));
        assertTrue(calls > 1, "The decoder should persist its state between calls");
    }

    @Test
    void resumesWhenSourceDataBecomesAvailableIncrementally() throws IOException {
        FlexBase64.Decoder decoder = FlexBase64.createDecoder();
        String encoded = "SGVsbG8=";
        ByteBuffer source = ascii(encoded);
        source.limit(2);

        ByteBuffer firstTarget = ByteBuffer.allocate(16);
        decoder.decode(source, firstTarget);
        assertEquals("H", text(firstTarget));
        assertFalse(source.hasRemaining());

        source.limit(encoded.length());
        ByteBuffer secondTarget = ByteBuffer.allocate(16);
        decoder.decode(source, secondTarget);
        assertEquals("ello", text(secondTarget));
        assertTrue(source.hasRemaining(), "The final padding character is still available");

        ByteBuffer thirdTarget = ByteBuffer.allocate(16);
        decoder.decode(source, thirdTarget);
        assertEquals("", text(thirdTarget));
        assertFalse(source.hasRemaining());
    }

    @Test
    void usesOnlyTheRemainingSourceAndTargetRegions() throws IOException {
        FlexBase64.Decoder decoder = FlexBase64.createDecoder();
        ByteBuffer source = ascii("xxTWFuyy");
        source.position(2);
        source.limit(6);

        ByteBuffer target = ByteBuffer.allocate(8);
        Arrays.fill(target.array(), (byte) 0x55);
        target.position(2);
        target.limit(6);

        decoder.decode(source, target);

        assertEquals(6, source.position());
        assertEquals(5, target.position());
        assertEquals((byte) 0x55, target.array()[0]);
        assertEquals((byte) 0x55, target.array()[1]);
        assertEquals((byte) 'M', target.array()[2]);
        assertEquals((byte) 'a', target.array()[3]);
        assertEquals((byte) 'n', target.array()[4]);
        assertEquals((byte) 0x55, target.array()[5]);
        assertEquals((byte) 0x55, target.array()[6]);
        assertEquals((byte) 0x55, target.array()[7]);
    }

    @Test
    void doesNotReadWhenTargetHasNoRemainingCapacity() throws IOException {
        FlexBase64.Decoder decoder = FlexBase64.createDecoder();
        ByteBuffer source = ascii("TWFu");
        ByteBuffer fullTarget = ByteBuffer.allocate(3);
        fullTarget.position(3);

        decoder.decode(source, fullTarget);
        assertEquals(0, source.position());
        assertEquals(3, fullTarget.position());

        ByteBuffer target = ByteBuffer.allocate(3);
        decoder.decode(source, target);

        assertEquals("Man", text(target));
        assertFalse(source.hasRemaining());
    }

    @Test
    void rejectsInvalidBase64Character() {
        FlexBase64.Decoder decoder = FlexBase64.createDecoder();
        ByteBuffer source = ascii("SG$sbG8=");
        ByteBuffer target = ByteBuffer.allocate(16);

        IOException exception = assertThrows(IOException.class, () -> decoder.decode(source, target));
        assertTrue(exception.getMessage().contains("Invalid base64 character"));
    }

    @ParameterizedTest
    @ValueSource(strings = { "=TWFu", "T=WFu", "TWFu=" })
    void rejectsUnexpectedPadding(String encoded) {
        FlexBase64.Decoder decoder = FlexBase64.createDecoder();
        ByteBuffer source = ascii(encoded);
        ByteBuffer target = ByteBuffer.allocate(16);

        IOException exception = assertThrows(IOException.class, () -> decoder.decode(source, target));
        assertEquals("Unexpected padding character", exception.getMessage());
    }

    @Test
    void rejectsMissingSecondPaddingCharacter() {
        FlexBase64.Decoder decoder = FlexBase64.createDecoder();
        ByteBuffer source = ascii("Zg=abc");
        ByteBuffer target = ByteBuffer.allocate(16);

        IOException exception = assertThrows(IOException.class, () -> decoder.decode(source, target));
        assertEquals("Expected padding character", exception.getMessage());
    }

    @Test
    void isReusableAfterCompletedPaddedInput() throws IOException {
        FlexBase64.Decoder decoder = FlexBase64.createDecoder();

        assertEquals("f", new String(decodeAll(decoder, "Zg==", 16), StandardCharsets.US_ASCII));
        assertEquals("fo", new String(decodeAll(decoder, "Zm8=", 16), StandardCharsets.US_ASCII));
        assertEquals("Man", new String(decodeAll(decoder, "TWFu", 16), StandardCharsets.US_ASCII));
    }

    private static String decodeText(String encoded) throws IOException {
        return new String(decodeAll(FlexBase64.createDecoder(), encoded, 32), StandardCharsets.US_ASCII);
    }

    private static byte[] decodeAll(FlexBase64.Decoder decoder, String encoded, int targetCapacity) throws IOException {
        ByteBuffer source = ascii(encoded);
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        int calls = 0;

        while (source.hasRemaining()) {
            if (++calls > 100) {
                fail("Decoder did not consume the input after 100 calls");
            }
            ByteBuffer target = ByteBuffer.allocate(targetCapacity);
            decoder.decode(source, target);
            target.flip();
            byte[] chunk = new byte[target.remaining()];
            target.get(chunk);
            output.write(chunk);
        }

        return output.toByteArray();
    }

    private static ByteBuffer ascii(String value) {
        return ByteBuffer.wrap(value.getBytes(StandardCharsets.US_ASCII));
    }

    private static String text(ByteBuffer target) {
        target.flip();
        byte[] bytes = new byte[target.remaining()];
        target.get(bytes);
        return new String(bytes, StandardCharsets.US_ASCII);
    }
}
