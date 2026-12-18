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

package io.undertow.protocols.http2;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

import org.junit.jupiter.api.Test;

import io.undertow.util.HttpString;

/**
 * Behavioural tests for {@link HpackDecoder#decode(ByteBuffer, boolean)}.
 *
 * <p>The tests drive the decoder only through its public decoding entry point and
 * observe the headers delivered to its configured {@link HpackDecoder.HeaderEmitter}.
 * Package-private accessors are used only to assert state changes that are direct
 * consequences of decoding a header block.</p>
 */
class HpackDecoderDecodeTests {

    private static final int COMPRESSION_ERROR = 9;
    private static final int PROTOCOL_ERROR = 1;

    @Test
    void emptyBufferIsHarmless() throws Exception {
        RecordingEmitter emitter = new RecordingEmitter();
        HpackDecoder decoder = decoder(4096, emitter);
        ByteBuffer buffer = bytes();

        decoder.decode(buffer, false);

        assertFalse(buffer.hasRemaining());
        assertTrue(emitter.headers.isEmpty());
    }

    @Test
    void decodesMultipleIndexedStaticHeadersInOrder() throws Exception {
        RecordingEmitter emitter = new RecordingEmitter();
        HpackDecoder decoder = decoder(4096, emitter);
        ByteBuffer buffer = bytes(0x82, 0x84, 0x87);

        decoder.decode(buffer, false);

        assertFalse(buffer.hasRemaining());
        assertEquals(List.of(
                header(":method", "GET", false),
                header(":path", "/", false),
                header(":scheme", "https", false)), emitter.headers);
    }

    @Test
    void indexedStaticEntryWithoutValueEmitsAnEmptyValue() throws Exception {
        RecordingEmitter emitter = new RecordingEmitter();
        HpackDecoder decoder = decoder(4096, emitter);

        decoder.decode(bytes(0x81), false);

        assertEquals(List.of(header(":authority", "", false)), emitter.headers);
    }

    @Test
    void zeroIsNotAValidIndexedHeaderTableIndex() {
        HpackDecoder decoder = decoder(4096, new RecordingEmitter());

        HpackException exception = assertThrows(HpackException.class,
                () -> decoder.decode(bytes(0x80), false));

        assertEquals(COMPRESSION_ERROR, exception.getCloseCode());
    }

    @Test
    void unknownDynamicIndexIsRejected() {
        HpackDecoder decoder = decoder(4096, new RecordingEmitter());

        HpackException exception = assertThrows(HpackException.class,
                () -> decoder.decode(bytes(0xBE), false));

        assertEquals(COMPRESSION_ERROR, exception.getCloseCode());
    }

    @Test
    void incompleteIndexedIntegerWithoutMoreDataIsAnError() {
        HpackDecoder decoder = decoder(4096, new RecordingEmitter());

        HpackException exception = assertThrows(HpackException.class,
                () -> decoder.decode(bytes(0xFF), false));

        assertEquals(COMPRESSION_ERROR, exception.getCloseCode());
    }

    @Test
    void incompleteIndexedIntegerWithMoreDataLeavesBufferUntouched() throws Exception {
        RecordingEmitter emitter = new RecordingEmitter();
        HpackDecoder decoder = decoder(4096, emitter);
        ByteBuffer buffer = bytes(0xFF);

        decoder.decode(buffer, true);

        assertEquals(0, buffer.position());
        assertTrue(emitter.headers.isEmpty());
    }

    @Test
    void incrementalLiteralIsEmittedAndBecomesAddressableInTheDynamicTable() throws Exception {
        RecordingEmitter emitter = new RecordingEmitter();
        HpackDecoder decoder = decoder(4096, emitter);

        decoder.decode(bytes(0x40, 0x06, 'x', '-', 't', 'e', 's', 't',
                0x05, 'v', 'a', 'l', 'u', 'e', 0xBE), false);

        assertEquals(List.of(
                header("x-test", "value", false),
                header("x-test", "value", false)), emitter.headers);
        assertEquals(1, decoder.getFilledTableSlots());
        assertEquals(32 + "x-test".length() + "value".length(), decoder.getCurrentMemorySize());
    }

    @Test
    void incrementalLiteralMayReuseAStaticHeaderName() throws Exception {
        RecordingEmitter emitter = new RecordingEmitter();
        HpackDecoder decoder = decoder(4096, emitter);

        decoder.decode(bytes(0x41, 0x01, 'x'), false);

        assertEquals(List.of(header(":authority", "x", false)), emitter.headers);
        assertEquals(1, decoder.getFilledTableSlots());
    }

    @Test
    void literalWithoutIndexingUsesALiteralNameAndDoesNotUpdateTheTable() throws Exception {
        RecordingEmitter emitter = new RecordingEmitter();
        HpackDecoder decoder = decoder(4096, emitter);

        decoder.decode(bytes(0x00, 0x06, 'x', '-', 't', 'e', 's', 't',
                0x05, 'v', 'a', 'l', 'u', 'e'), false);

        assertEquals(List.of(header("x-test", "value", false)), emitter.headers);
        assertEquals(0, decoder.getFilledTableSlots());
        assertEquals(0, decoder.getCurrentMemorySize());
    }

    @Test
    void literalWithoutIndexingMayReuseAStaticHeaderName() throws Exception {
        RecordingEmitter emitter = new RecordingEmitter();
        HpackDecoder decoder = decoder(4096, emitter);

        decoder.decode(bytes(0x01, 0x01, 'x'), false);

        assertEquals(List.of(header(":authority", "x", false)), emitter.headers);
    }

    @Test
    void literalWithoutIndexingMayReuseADynamicHeaderName() throws Exception {
        RecordingEmitter emitter = new RecordingEmitter();
        HpackDecoder decoder = decoder(4096, emitter);
        decoder.decode(bytes(0x40, 0x06, 'x', '-', 't', 'e', 's', 't',
                0x05, 'v', 'a', 'l', 'u', 'e'), false);
        emitter.headers.clear();

        // 0x0f 0x2f encodes dynamic table index 62 with a four-bit prefix.
        decoder.decode(bytes(0x0F, 0x2F, 0x01, 'z'), false);

        assertEquals(List.of(header("x-test", "z", false)), emitter.headers);
    }

    @Test
    void neverIndexedLiteralIsEmittedWithItsFlagAndDoesNotUpdateTheTable() throws Exception {
        RecordingEmitter emitter = new RecordingEmitter();
        HpackDecoder decoder = decoder(4096, emitter);

        decoder.decode(bytes(0x10, 0x06, 'x', '-', 't', 'e', 's', 't',
                0x05, 'v', 'a', 'l', 'u', 'e'), false);

        assertEquals(List.of(header("x-test", "value", true)), emitter.headers);
        assertEquals(0, decoder.getFilledTableSlots());
    }

    @Test
    void neverIndexedLiteralMayReuseAStaticHeaderName() throws Exception {
        RecordingEmitter emitter = new RecordingEmitter();
        HpackDecoder decoder = decoder(4096, emitter);

        decoder.decode(bytes(0x11, 0x01, 'x'), false);

        assertEquals(List.of(header(":authority", "x", true)), emitter.headers);
    }

    @Test
    void invalidNameIndexForALiteralHeaderIsRejected() {
        HpackDecoder decoder = decoder(4096, new RecordingEmitter());

        // 0x0f 0x2f encodes dynamic table index 62, but the table is empty.
        HpackException exception = assertThrows(HpackException.class,
                () -> decoder.decode(bytes(0x0F, 0x2F, 0x01, 'x'), false));

        assertEquals(COMPRESSION_ERROR, exception.getCloseCode());
    }

    @Test
    void truncatedHeaderNameWithMoreDataCanBeResumed() throws Exception {
        RecordingEmitter emitter = new RecordingEmitter();
        HpackDecoder decoder = decoder(4096, emitter);
        ByteBuffer buffer = bytes(0x40);

        decoder.decode(buffer, true);

        assertEquals(0, buffer.position());
        assertTrue(emitter.headers.isEmpty());
        assertEquals(0, decoder.getFilledTableSlots());
    }

    @Test
    void truncatedHeaderNameAtTheEndOfAHeaderBlockIsAnError() {
        HpackDecoder decoder = decoder(4096, new RecordingEmitter());

        HpackException exception = assertThrows(HpackException.class,
                () -> decoder.decode(bytes(0x40), false));

        assertEquals(COMPRESSION_ERROR, exception.getCloseCode());
    }

    @Test
    void truncatedNeverIndexedHeaderNameWithMoreDataCanBeResumed() throws Exception {
        RecordingEmitter emitter = new RecordingEmitter();
        HpackDecoder decoder = decoder(4096, emitter);
        ByteBuffer buffer = bytes(0x10);

        decoder.decode(buffer, true);

        assertEquals(0, buffer.position());
        assertTrue(emitter.headers.isEmpty());
    }

    @Test
    void emptyLiteralHeaderNameIsRejected() {
        HpackDecoder decoder = decoder(4096, new RecordingEmitter());

        HpackException exception = assertThrows(HpackException.class,
                () -> decoder.decode(bytes(0x40, 0x00), false));

        assertEquals(COMPRESSION_ERROR, exception.getCloseCode());
    }

    @Test
    void truncatedLiteralWithMoreDataCanBeResumed() throws Exception {
        RecordingEmitter emitter = new RecordingEmitter();
        HpackDecoder decoder = decoder(4096, emitter);
        ByteBuffer buffer = bytes(0x40, 0x01, 'a');

        decoder.decode(buffer, true);

        assertEquals(0, buffer.position());
        assertTrue(emitter.headers.isEmpty());
        assertEquals(0, decoder.getFilledTableSlots());
    }

    @Test
    void truncatedLiteralAtTheEndOfAHeaderBlockIsAnError() {
        HpackDecoder decoder = decoder(4096, new RecordingEmitter());

        HpackException exception = assertThrows(HpackException.class,
                () -> decoder.decode(bytes(0x40, 0x01, 'a'), false));

        assertEquals(COMPRESSION_ERROR, exception.getCloseCode());
    }

    @Test
    void huffmanEncodedLiteralValueIsDecoded() throws Exception {
        RecordingEmitter emitter = new RecordingEmitter();
        HpackDecoder decoder = decoder(4096, emitter);

        // RFC 7541 example: "www.example.com" Huffman encoded below :authority.
        decoder.decode(bytes(0x41, 0x8C,
                0xF1, 0xE3, 0xC2, 0xE5, 0xF2, 0x3A, 0x6B,
                0xA0, 0xAB, 0x90, 0xF4, 0xFF), false);

        assertEquals(List.of(header(":authority", "www.example.com", false)), emitter.headers);
        assertEquals(1, decoder.getFilledTableSlots());
    }

    @Test
    void maxTableSizeUpdateIsAcceptedAtTheStartOfAHeaderBlock() throws Exception {
        RecordingEmitter emitter = new RecordingEmitter();
        HpackDecoder decoder = decoder(4096, emitter);

        // 0x3f 0x09 encodes a table size of 40 with a five-bit prefix.
        decoder.decode(bytes(0x3F, 0x09, 0x82), false);

        assertEquals(40, decoder.getSpecifiedMemorySize());
        assertEquals(List.of(header(":method", "GET", false)), emitter.headers);
    }

    @Test
    void maxTableSizeUpdateAfterAHeaderIsRejected() {
        HpackDecoder decoder = decoder(4096, new RecordingEmitter());

        HpackException exception = assertThrows(HpackException.class,
                () -> decoder.decode(bytes(0x82, 0x20), false));

        assertEquals(COMPRESSION_ERROR, exception.getCloseCode());
    }

    @Test
    void maxTableSizeUpdateAboveTheConfiguredLimitIsAProtocolError() {
        HpackDecoder decoder = decoder(50, new RecordingEmitter());

        // 51 = 31 + 20, encoded with a five-bit prefix.
        HpackException exception = assertThrows(HpackException.class,
                () -> decoder.decode(bytes(0x3F, 0x14), false));

        assertEquals(PROTOCOL_ERROR, exception.getCloseCode());
    }

    @Test
    void incompleteMaxTableSizeUpdateWithMoreDataLeavesBufferUntouched() throws Exception {
        RecordingEmitter emitter = new RecordingEmitter();
        HpackDecoder decoder = decoder(4096, emitter);
        ByteBuffer buffer = bytes(0x3F);

        decoder.decode(buffer, true);

        assertEquals(0, buffer.position());
        assertEquals(4096, decoder.getSpecifiedMemorySize());
        assertTrue(emitter.headers.isEmpty());
    }

    @Test
    void reducingTheMaxTableSizeEvictsTheOldestEntry() throws Exception {
        RecordingEmitter emitter = new RecordingEmitter();
        HpackDecoder decoder = decoder(4096, emitter);
        decoder.decode(concat(literalIncremental("x-a", "1"), literalIncremental("x-b", "2")), false);
        emitter.headers.clear();

        // Set the allowed table size to 40 (enough for only the newest 36-byte entry),
        // then read dynamic index 62, which is the newest entry.
        decoder.decode(bytes(0x3F, 0x09, 0xBE), false);

        assertEquals(List.of(header("x-b", "2", false)), emitter.headers);
        assertEquals(40, decoder.getSpecifiedMemorySize());
        assertEquals(1, decoder.getFilledTableSlots());
        assertEquals(36, decoder.getCurrentMemorySize());
    }

    @Test
    void aLiteralEntryLargerThanTheTableClearsTheTable() throws Exception {
        RecordingEmitter emitter = new RecordingEmitter();
        HpackDecoder decoder = decoder(50, emitter);
        decoder.decode(ByteBuffer.wrap(literalIncremental("x-a", "1")), false);
        assertEquals(1, decoder.getFilledTableSlots());
        assertEquals(36, decoder.getCurrentMemorySize());

        // 32 + 11 + 10 = 53 bytes, which is larger than the 50-byte table.
        decoder.decode(ByteBuffer.wrap(literalIncremental("x-big-value", "0123456789")), false);

        assertEquals(0, decoder.getFilledTableSlots());
        assertEquals(0, decoder.getCurrentMemorySize());
        assertEquals(List.of(
                header("x-a", "1", false),
                header("x-big-value", "0123456789", false)), emitter.headers);
    }

    @Test
    void dynamicTableGrowsBeyondItsInitialCapacityAndRemainsIndexable() throws Exception {
        RecordingEmitter emitter = new RecordingEmitter();
        HpackDecoder decoder = decoder(4096, emitter);
        ByteArrayOutputStream block = new ByteArrayOutputStream();
        for (int i = 0; i < 11; i++) {
            block.writeBytes(literalIncremental("x-" + i, "v" + i));
        }
        decoder.decode(ByteBuffer.wrap(block.toByteArray()), false);
        emitter.headers.clear();

        // Dynamic index 62 is the most recently added entry; index 72 is the oldest
        // of the eleven entries in the grown dynamic table.
        decoder.decode(bytes(0xBE, 0xC8), false);

        assertEquals(List.of(
                header("x-10", "v10", false),
                header("x-0", "v0", false)), emitter.headers);
        assertEquals(11, decoder.getFilledTableSlots());
    }

    @Test
    void firstHeaderFlagIsResetOnlyAfterACompleteHeaderBlock() throws Exception {
        RecordingEmitter emitter = new RecordingEmitter();
        HpackDecoder decoder = decoder(4096, emitter);

        decoder.decode(bytes(0x82), true);
        assertThrows(HpackException.class, () -> decoder.decode(bytes(0x20), true));

        decoder.decode(bytes(0x84), false);
        decoder.decode(bytes(0x3F, 0x09), false);
        assertEquals(40, decoder.getSpecifiedMemorySize());
    }

    private static HpackDecoder decoder(int maxTableSize, RecordingEmitter emitter) {
        HpackDecoder decoder = new HpackDecoder(maxTableSize);
        decoder.setHeaderEmitter(emitter);
        return decoder;
    }

    private static EmittedHeader header(String name, String value, boolean neverIndex) {
        return new EmittedHeader(name, value, neverIndex);
    }

    private static ByteBuffer bytes(int... values) {
        byte[] data = new byte[values.length];
        for (int i = 0; i < values.length; i++) {
            data[i] = (byte) values[i];
        }
        return ByteBuffer.wrap(data);
    }

    private static ByteBuffer concat(byte[] first, byte[] second) {
        ByteBuffer result = ByteBuffer.allocate(first.length + second.length);
        result.put(first).put(second);
        result.flip();
        return result;
    }

    private static byte[] literalIncremental(String name, String value) {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        out.write(0x40);
        writeString(out, name);
        writeString(out, value);
        return out.toByteArray();
    }

    private static void writeString(ByteArrayOutputStream out, String value) {
        byte[] encoded = value.getBytes(StandardCharsets.ISO_8859_1);
        if (encoded.length >= 127) {
            throw new IllegalArgumentException("Test helper only supports short strings");
        }
        out.write(encoded.length);
        out.writeBytes(encoded);
    }

    private record EmittedHeader(String name, String value, boolean neverIndex) {
    }

    private static final class RecordingEmitter implements HpackDecoder.HeaderEmitter {
        private final List<EmittedHeader> headers = new ArrayList<>();

        @Override
        public void emitHeader(HttpString name, String value, boolean neverIndex) {
            headers.add(new EmittedHeader(name.toString(), value, neverIndex));
        }
    }
}
