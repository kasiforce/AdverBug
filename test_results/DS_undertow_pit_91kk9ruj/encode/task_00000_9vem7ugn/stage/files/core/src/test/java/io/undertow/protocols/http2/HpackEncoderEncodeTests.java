package io.undertow.protocols.http2;

import io.undertow.util.HeaderMap;
import io.undertow.util.Headers;
import io.undertow.util.HttpString;
import org.junit.jupiter.api.Test;

import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.List;
import java.util.stream.Collectors;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class HpackEncoderEncodeTests {

    private static final HpackEncoder.HpackHeaderFunction NO_HUFFMAN_INDEXING = new HpackEncoder.HpackHeaderFunction() {
        @Override
        public boolean shouldUseIndexing(HttpString headerName, String value) {
            return true;
        }

        @Override
        public boolean shouldUseHuffman(HttpString header, String value) {
            return false;
        }

        @Override
        public boolean shouldUseHuffman(HttpString header) {
            return false;
        }
    };

    private static final HpackEncoder.HpackHeaderFunction NO_HUFFMAN_NO_INDEXING = new HpackEncoder.HpackHeaderFunction() {
        @Override
        public boolean shouldUseIndexing(HttpString headerName, String value) {
            return false;
        }

        @Override
        public boolean shouldUseHuffman(HttpString header, String value) {
            return false;
        }

        @Override
        public boolean shouldUseHuffman(HttpString header) {
            return false;
        }
    };

    @Test
    void emptyHeaderMapCompletesWithoutWriting() {
        HpackEncoder encoder = new HpackEncoder(4096, NO_HUFFMAN_INDEXING);
        ByteBuffer target = ByteBuffer.allocate(32);

        HpackEncoder.State state = encoder.encode(new HeaderMap(), target);

        assertEquals(HpackEncoder.State.COMPLETE, state);
        assertEquals(0, target.position());
    }

    @Test
    void encodesStaticTableExactMatchAsSingleIndexedField() throws Exception {
        HeaderMap headers = new HeaderMap().put(new HttpString(":method"), "GET");
        HpackEncoder encoder = new HpackEncoder(4096, NO_HUFFMAN_INDEXING);

        byte[] encoded = encodeCompletely(encoder, headers, 64);

        assertArrayEquals(new byte[]{(byte) 0x82}, encoded);
        List<EmittedHeader> emitted = decode(new HpackDecoder(), encoded);
        assertEquals(List.of(new EmittedHeader(":method", "GET", false)), emitted);
    }

    @Test
    void writesPseudoHeadersBeforeRegularHeadersRegardlessOfInsertionOrder() throws Exception {
        HeaderMap headers = new HeaderMap()
                .put(new HttpString("x-first"), "regular")
                .put(new HttpString(":method"), "GET")
                .put(new HttpString("x-second"), "also-regular")
                .put(new HttpString(":path"), "/");
        HpackEncoder encoder = new HpackEncoder(4096, NO_HUFFMAN_INDEXING);

        byte[] encoded = encodeCompletely(encoder, headers, 256);
        List<EmittedHeader> emitted = decode(new HpackDecoder(), encoded);

        assertEquals(4, emitted.size());
        assertTrue(emitted.get(0).name().startsWith(":"));
        assertTrue(emitted.get(1).name().startsWith(":"));
        assertFalse(emitted.get(2).name().startsWith(":"));
        assertFalse(emitted.get(3).name().startsWith(":"));
        assertEquals("GET", valueOf(emitted, ":method"));
        assertEquals("/", valueOf(emitted, ":path"));
        assertEquals("regular", valueOf(emitted, "x-first"));
        assertEquals("also-regular", valueOf(emitted, "x-second"));
    }

    @Test
    void skipsConnectionSpecificHeaders() throws Exception {
        HeaderMap headers = new HeaderMap()
                .put(Headers.CONNECTION, "close")
                .put(Headers.TRANSFER_ENCODING, "chunked")
                .put(Headers.KEEP_ALIVE, "timeout=5")
                .put(Headers.UPGRADE, "h2c")
                .put(new HttpString("x-kept"), "yes");
        HpackEncoder encoder = new HpackEncoder(4096, NO_HUFFMAN_INDEXING);

        byte[] encoded = encodeCompletely(encoder, headers, 256);
        List<EmittedHeader> emitted = decode(new HpackDecoder(), encoded);

        assertEquals(1, emitted.size());
        assertEquals(new EmittedHeader("x-kept", "yes", false), emitted.get(0));
    }

    @Test
    void sanitizesCarriageReturnsAndLineFeedsInValues() throws Exception {
        HeaderMap headers = new HeaderMap().put(new HttpString("x-multiline"), "a\rb\nc\r\nd");
        HpackEncoder encoder = new HpackEncoder(4096, NO_HUFFMAN_INDEXING);

        byte[] encoded = encodeCompletely(encoder, headers, 128);
        List<EmittedHeader> emitted = decode(new HpackDecoder(), encoded);

        assertEquals(1, emitted.size());
        assertEquals(new EmittedHeader("x-multiline", "a b c  d", false), emitted.get(0));
    }

    @Test
    void usesLiteralNeverIndexedRepresentationWhenIndexingIsDisabled() throws Exception {
        HeaderMap headers = new HeaderMap().put(new HttpString("x-test"), "value");
        HpackEncoder encoder = new HpackEncoder(4096, NO_HUFFMAN_NO_INDEXING);

        byte[] encoded = encodeCompletely(encoder, headers, 64);

        assertArrayEquals(new byte[]{
                (byte) 0x10, (byte) 0x06,
                (byte) 'x', (byte) '-', (byte) 't', (byte) 'e', (byte) 's', (byte) 't',
                (byte) 0x05, (byte) 'v', (byte) 'a', (byte) 'l', (byte) 'u', (byte) 'e'
        }, encoded);
        List<EmittedHeader> emitted = decode(new HpackDecoder(), encoded);
        assertEquals(List.of(new EmittedHeader("x-test", "value", true)), emitted);
    }

    @Test
    void usesLiteralIncrementalIndexingRepresentationForNewIndexableHeader() throws Exception {
        HeaderMap headers = new HeaderMap().put(new HttpString("x-test"), "value");
        HpackEncoder encoder = new HpackEncoder(4096, NO_HUFFMAN_INDEXING);

        byte[] encoded = encodeCompletely(encoder, headers, 64);

        assertArrayEquals(new byte[]{
                (byte) 0x40, (byte) 0x06,
                (byte) 'x', (byte) '-', (byte) 't', (byte) 'e', (byte) 's', (byte) 't',
                (byte) 0x05, (byte) 'v', (byte) 'a', (byte) 'l', (byte) 'u', (byte) 'e'
        }, encoded);
        List<EmittedHeader> emitted = decode(new HpackDecoder(), encoded);
        assertEquals(List.of(new EmittedHeader("x-test", "value", false)), emitted);
    }

    @Test
    void reusesDynamicTableNamesAndFullyIndexedValuesAcrossCalls() throws Exception {
        HttpString name = new HttpString("x-token");
        HpackEncoder encoder = new HpackEncoder(4096, NO_HUFFMAN_INDEXING);
        HpackDecoder decoder = new HpackDecoder();

        byte[] first = encodeCompletely(encoder, new HeaderMap().put(name, "alpha"), 128);
        assertEquals(0x40, first[0] & 0xc0);
        assertEquals(List.of(new EmittedHeader("x-token", "alpha", false)), decode(decoder, first));

        byte[] second = encodeCompletely(encoder, new HeaderMap().put(name, "beta"), 128);
        assertEquals(0x40, second[0] & 0xc0);
        assertEquals(List.of(new EmittedHeader("x-token", "beta", false)), decode(decoder, second));

        byte[] third = encodeCompletely(encoder, new HeaderMap().put(name, "beta"), 128);
        assertEquals(1, third.length);
        assertEquals(0x80, third[0] & 0x80);
        assertEquals(List.of(new EmittedHeader("x-token", "beta", false)), decode(decoder, third));
    }

    @Test
    void indexingDecisionUsesStrictlyLessThanMaxTableSizeBoundary() throws Exception {
        HeaderMap headers = new HeaderMap().put(new HttpString("x"), "abc");

        byte[] atBoundary = encodeCompletely(
                new HpackEncoder(36, NO_HUFFMAN_INDEXING), headers, 64);
        byte[] belowBoundary = encodeCompletely(
                new HpackEncoder(37, NO_HUFFMAN_INDEXING), headers, 64);

        assertEquals(0x10, atBoundary[0] & 0xf0);
        assertEquals(0x40, belowBoundary[0] & 0xc0);
        assertEquals(List.of(new EmittedHeader("x", "abc", true)),
                decode(new HpackDecoder(), atBoundary));
        assertEquals(List.of(new EmittedHeader("x", "abc", false)),
                decode(new HpackDecoder(), belowBoundary));
    }

    @Test
    void emitsTableSizeUpdateAndDisablesIndexingWhenSetToZero() throws Exception {
        HeaderMap headers = new HeaderMap().put(new HttpString("x-sized"), "value");
        HpackEncoder encoder = new HpackEncoder(4096, NO_HUFFMAN_INDEXING);
        encoder.setMaxTableSize(0);

        byte[] encoded = encodeCompletely(encoder, headers, 128);

        assertEquals(0x20, encoded[0] & 0xff);
        assertEquals(0x10, encoded[1] & 0xf0);
        List<EmittedHeader> emitted = decode(new HpackDecoder(), encoded);
        assertEquals(List.of(new EmittedHeader("x-sized", "value", true)), emitted);
    }

    @Test
    void emitsSmallestThenLatestTableSizeUpdateWhenSizeChangesBeforeEncoding() throws Exception {
        HeaderMap headers = new HeaderMap().put(new HttpString("x-sized"), "value");
        HpackEncoder encoder = new HpackEncoder(4096, NO_HUFFMAN_INDEXING);
        encoder.setMaxTableSize(0);
        encoder.setMaxTableSize(4096);

        byte[] encoded = encodeCompletely(encoder, headers, 128);

        assertEquals(0x20, encoded[0] & 0xff);
        assertEquals(0x3f, encoded[1] & 0xff);
        assertEquals(0xe1, encoded[2] & 0xff);
        assertEquals(0x1f, encoded[3] & 0xff);
        assertEquals(0x40, encoded[4] & 0xc0);
        assertEquals(List.of(new EmittedHeader("x-sized", "value", false)),
                decode(new HpackDecoder(), encoded));
    }

    @Test
    void returnsOverflowThenResumesWithCompleteHeader() throws Exception {
        String longValue = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ";
        HeaderMap headers = new HeaderMap().put(new HttpString("x-overflow"), longValue);
        HpackEncoder encoder = new HpackEncoder(4096, NO_HUFFMAN_INDEXING);

        ByteBuffer firstTarget = ByteBuffer.allocate(0);
        assertEquals(HpackEncoder.State.OVERFLOW, encoder.encode(headers, firstTarget));
        assertEquals(0, firstTarget.position());

        ByteBuffer secondTarget = ByteBuffer.allocate(512);
        assertEquals(HpackEncoder.State.COMPLETE, encoder.encode(headers, secondTarget));
        byte[] encoded = writtenBytes(secondTarget);

        assertNotEquals(0, encoded.length);
        assertEquals(List.of(new EmittedHeader("x-overflow", longValue, false)),
                decode(new HpackDecoder(), encoded));
    }

    @Test
    void resumesMultipleValuesAfterOverflowWithoutDuplicationOrLoss() throws Exception {
        HttpString name = new HttpString("x-multi");
        HeaderMap headers = new HeaderMap().add(name, "one").add(name, "two");
        HpackEncoder encoder = new HpackEncoder(4096, NO_HUFFMAN_INDEXING);

        assertEquals(HpackEncoder.State.OVERFLOW, encoder.encode(headers, ByteBuffer.allocate(0)));

        ByteBuffer secondTarget = ByteBuffer.allocate(256);
        assertEquals(HpackEncoder.State.COMPLETE, encoder.encode(headers, secondTarget));
        List<EmittedHeader> emitted = decode(new HpackDecoder(), writtenBytes(secondTarget));

        assertEquals(List.of(
                new EmittedHeader("x-multi", "one", false),
                new EmittedHeader("x-multi", "two", false)), emitted);
    }

    @Test
    void resumesOverflowOneByteAtATimeAcrossHeadersAndMultipleValues() throws Exception {
        // With a one-byte target, the last first-pass pseudo header can overflow. Resuming must
        // then restart the second pass instead of reporting COMPLETE with regular headers unencoded.
        HeaderMap headers = new HeaderMap()
                .put(new HttpString(":status"), "200")
                .add(new HttpString("x-multi"), "one")
                .add(new HttpString("x-multi"), "two")
                .put(new HttpString("x-other"), "three");
        HpackEncoder encoder = new HpackEncoder(4096, NO_HUFFMAN_INDEXING);
        ByteArrayOutputStream encoded = new ByteArrayOutputStream();

        HpackEncoder.State state;
        int calls = 0;
        do {
            ByteBuffer target = ByteBuffer.allocate(1);
            state = encoder.encode(headers, target);
            target.flip();
            while (target.hasRemaining()) {
                encoded.write(target.get());
            }
            calls++;
            assertTrue(calls < 500, "encoder did not make progress");
        } while (state == HpackEncoder.State.OVERFLOW);

        assertTrue(calls > 1, "calls=" + calls + ", map size=" + headers.size());
        List<EmittedHeader> emitted = decode(new HpackDecoder(), encoded.toByteArray());

        assertEquals(4, emitted.size(), "calls=" + calls + ", bytes=" + encoded.size() + ", emitted=" + emitted);
        assertEquals(new EmittedHeader(":status", "200", false), emitted.get(0));
        assertEquals(List.of("one", "two"), emitted.stream()
                .filter(h -> h.name().equals("x-multi"))
                .map(EmittedHeader::value)
                .collect(Collectors.toList()));
        assertEquals("three", valueOf(emitted, "x-other"));
    }

    @Test
    void rejectsDifferentHeaderMapWhileOverflowIsPending() {
        HpackEncoder encoder = new HpackEncoder(4096, NO_HUFFMAN_INDEXING);
        HeaderMap firstHeaders = new HeaderMap().put(new HttpString("x-first"), "alpha");
        HeaderMap secondHeaders = new HeaderMap().put(new HttpString("x-second"), "beta");

        assertEquals(HpackEncoder.State.OVERFLOW,
                encoder.encode(firstHeaders, ByteBuffer.allocate(0)));

        assertThrows(IllegalStateException.class,
                () -> encoder.encode(secondHeaders, ByteBuffer.allocate(256)));
    }

    @Test
    void defaultHeaderFunctionNeverIndexesContentLengthOrDateAcrossCalls() throws Exception {
        HeaderMap headers = new HeaderMap()
                .put(Headers.CONTENT_LENGTH, "123")
                .put(Headers.DATE, "today");
        HpackEncoder encoder = new HpackEncoder(4096);
        HpackDecoder decoder = new HpackDecoder();

        List<EmittedHeader> first = decode(decoder, encodeCompletely(encoder, headers, 256));
        List<EmittedHeader> second = decode(decoder, encodeCompletely(encoder, headers, 256));

        assertEquals(2, first.size());
        assertEquals(2, second.size());
        assertTrue(first.stream().allMatch(EmittedHeader::neverIndex));
        assertTrue(second.stream().allMatch(EmittedHeader::neverIndex));
        assertEquals("123", valueOf(first, "content-length"));
        assertEquals("today", valueOf(first, "date"));
    }

    @Test
    void lowercasesLiteralHeaderNames() throws Exception {
        HeaderMap headers = new HeaderMap().put(new HttpString("X-MiXeD"), "value");
        HpackEncoder encoder = new HpackEncoder(4096, NO_HUFFMAN_NO_INDEXING);

        byte[] encoded = encodeCompletely(encoder, headers, 64);

        List<EmittedHeader> emitted = decode(new HpackDecoder(), encoded);
        assertEquals(List.of(new EmittedHeader("x-mixed", "value", true)), emitted);
    }

    private static byte[] encodeCompletely(HpackEncoder encoder, HeaderMap headers, int capacity) {
        ByteBuffer target = ByteBuffer.allocate(capacity);
        assertEquals(HpackEncoder.State.COMPLETE, encoder.encode(headers, target));
        return writtenBytes(target);
    }

    private static byte[] writtenBytes(ByteBuffer target) {
        target.flip();
        byte[] bytes = new byte[target.remaining()];
        target.get(bytes);
        return bytes;
    }

    private static List<EmittedHeader> decode(HpackDecoder decoder, byte[] encoded) throws HpackException {
        RecordingEmitter emitter = new RecordingEmitter();
        decoder.setHeaderEmitter(emitter);
        decoder.decode(ByteBuffer.wrap(encoded), false);
        return emitter.headers;
    }

    private static String valueOf(List<EmittedHeader> emitted, String name) {
        return emitted.stream()
                .filter(h -> h.name().equals(name))
                .map(EmittedHeader::value)
                .findFirst()
                .orElseThrow(() -> new AssertionError("No emitted header named " + name));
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
