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

package io.undertow.server.protocol.ajp;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;

import io.undertow.server.HttpServerExchange;
import io.undertow.server.protocol.ajp.AjpRequestParser.StringHolder;
import io.undertow.server.protocol.ajp.AjpRequestParser.StringType;
import io.undertow.util.BadRequestException;
import io.undertow.util.Headers;
import org.junit.jupiter.api.Test;

/**
 * Tests for {@link AjpRequestParser#parseString(java.nio.ByteBuffer, AjpRequestParseState, StringType)}.
 *
 * Each test drives the parser with raw AJP encoded bytes and verifies the returned
 * {@link StringHolder}, the buffer position and the state that is carried between
 * invocations (which is what makes the partial reads resume correctly).
 */
class AjpRequestParserParseStringTests {

    private static final int NON_ASCII_BYTE = 0x80;

    private static AjpRequestParser parser(boolean allowUnescapedCharactersInUrl) {
        return new AjpRequestParser("UTF-8", false, 100, 100, false, allowUnescapedCharactersInUrl);
    }

    private static AjpRequestParser parser(boolean doDecode, boolean allowUnescapedCharactersInUrl) {
        return new AjpRequestParser("UTF-8", doDecode, 100, 100, false, allowUnescapedCharactersInUrl);
    }

    /** Builds a buffer out of raw (possibly non ascii) byte values. */
    private static ByteBuffer bytes(int... values) {
        byte[] data = new byte[values.length];
        for (int i = 0; i < values.length; i++) {
            data[i] = (byte) values[i];
        }
        return ByteBuffer.wrap(data);
    }

    /** Builds a length prefixed AJP string, optionally followed by the null terminator. */
    private static ByteBuffer ajpString(String value, boolean terminator) {
        byte[] data = value.getBytes(StandardCharsets.ISO_8859_1);
        ByteBuffer buffer = ByteBuffer.allocate(2 + data.length + (terminator ? 1 : 0));
        buffer.put((byte) (data.length >>> 8));
        buffer.put((byte) data.length);
        buffer.put(data);
        if (terminator) {
            buffer.put((byte) 0);
        }
        buffer.flip();
        return buffer;
    }

    private static String repeat(char value, int count) {
        StringBuilder builder = new StringBuilder(count);
        for (int i = 0; i < count; i++) {
            builder.append(value);
        }
        return builder.toString();
    }

    private static void assertIncomplete(StringHolder holder) {
        assertNull(holder.value, "an incomplete read must not expose a value");
        assertNull(holder.header, "an incomplete read must not expose a header");
        assertFalse(holder.readComplete);
        assertFalse(holder.containsUrlCharacters);
        assertFalse(holder.containsUnencodedCharacters);
    }

    private static void assertComplete(StringHolder holder) {
        assertTrue(holder.readComplete, "the string should have been fully read");
    }

    // ------------------------------------------------------------------
    // empty buffer
    // ------------------------------------------------------------------

    @Test
    void emptyBufferReturnsIncompleteResultAndLeavesStateUntouched() throws Exception {
        AjpRequestParseState state = new AjpRequestParseState();

        StringHolder holder = parser(false).parseString(ByteBuffer.allocate(0), state, StringType.OTHER);

        assertIncomplete(holder);
        assertEquals(-1, state.stringLength);
        assertFalse(state.containsUrlCharacters);
        assertEquals(0, state.getCurrentStringLength());
    }

    // ------------------------------------------------------------------
    // happy path
    // ------------------------------------------------------------------

    @Test
    void completeStringIsReturnedAndStateIsReset() throws Exception {
        AjpRequestParser parser = parser(false);
        AjpRequestParseState state = new AjpRequestParseState();
        ByteBuffer buffer = ajpString("hello", true);

        StringHolder holder = parser.parseString(buffer, state, StringType.OTHER);

        assertComplete(holder);
        assertEquals("hello", holder.value);
        assertNull(holder.header);
        assertFalse(holder.containsUrlCharacters);
        assertFalse(holder.containsUnencodedCharacters);
        assertEquals(0, buffer.remaining(), "the null terminator must be consumed");
        assertEquals(-1, state.stringLength, "the length must be reset for the next string");
        assertEquals(0, state.getCurrentStringLength());

        // a second string can be parsed with the very same state
        StringHolder second = parser.parseString(ajpString("world", true), state, StringType.OTHER);
        assertComplete(second);
        assertEquals("world", second.value);
        assertEquals(-1, state.stringLength);
    }

    @Test
    void zeroLengthStringIsReturnedAsEmptyString() throws Exception {
        AjpRequestParseState state = new AjpRequestParseState();

        StringHolder holder = parser(false).parseString(bytes(0x00, 0x00, 0x00), state, StringType.OTHER);

        assertComplete(holder);
        assertNotNull(holder.value);
        assertEquals("", holder.value);
        assertEquals(-1, state.stringLength);
    }

    // ------------------------------------------------------------------
    // partial reads
    // ------------------------------------------------------------------

    @Test
    void lengthPrefixSplitAcrossBuffersIsResumedFromState() throws Exception {
        AjpRequestParser parser = parser(false);
        AjpRequestParseState state = new AjpRequestParseState();

        StringHolder first = parser.parseString(bytes(0x00), state, StringType.OTHER);

        assertIncomplete(first);
        assertEquals(0x00 | AjpRequestParser.STRING_LENGTH_MASK, state.stringLength,
                "the first length byte must be remembered with the sentinel bit set");

        StringHolder second = parser.parseString(bytes(0x02, 'h', 'i', 0x00), state, StringType.OTHER);

        assertComplete(second);
        assertEquals("hi", second.value);
        assertEquals(-1, state.stringLength);
    }

    @Test
    void stringBodySplitAcrossBuffersIsAccumulated() throws Exception {
        AjpRequestParser parser = parser(false);
        AjpRequestParseState state = new AjpRequestParseState();

        StringHolder first = parser.parseString(bytes(0x00, 0x05, 'a', 'b'), state, StringType.OTHER);

        assertIncomplete(first);
        assertEquals(5, state.stringLength, "the pending length must be stored in the state");
        assertEquals(2, state.getCurrentStringLength());

        StringHolder second = parser.parseString(bytes('c', 'd', 'e', 0x00), state, StringType.OTHER);

        assertComplete(second);
        assertEquals("abcde", second.value);
        assertEquals(-1, state.stringLength);
        assertEquals(0, state.getCurrentStringLength());
    }

    @Test
    void missingNullTerminatorLeavesStringPendingAndResumesLater() throws Exception {
        AjpRequestParser parser = parser(false);
        AjpRequestParseState state = new AjpRequestParseState();

        StringHolder first = parser.parseString(bytes(0x00, 0x03, 'a', 'b', 'c'), state, StringType.OTHER);

        assertIncomplete(first);
        assertEquals(3, state.stringLength);

        StringHolder second = parser.parseString(bytes(0x00), state, StringType.OTHER);

        assertComplete(second);
        assertEquals("abc", second.value);
        assertEquals(-1, state.stringLength);
    }

    @Test
    void multiByteLengthIsAccumulatedOverSeveralBuffers() throws Exception {
        AjpRequestParser parser = parser(false);
        AjpRequestParseState state = new AjpRequestParseState();

        String value = repeat((char) 'a', 256);
        byte[] data = value.getBytes(StandardCharsets.ISO_8859_1);
        ByteBuffer firstChunk = ByteBuffer.allocate(2 + 200);
        firstChunk.put((byte) 0x01).put((byte) 0x00).put(data, 0, 200).flip();

        StringHolder first = parser.parseString(firstChunk, state, StringType.OTHER);

        assertIncomplete(first);
        assertEquals(256, state.stringLength);
        assertEquals(200, state.getCurrentStringLength());

        ByteBuffer secondChunk = ByteBuffer.allocate(data.length - 200 + 1);
        secondChunk.put(data, 200, data.length - 200).put((byte) 0).flip();

        StringHolder second = parser.parseString(secondChunk, state, StringType.OTHER);

        assertComplete(second);
        assertEquals(value, second.value);
        assertEquals(256, second.value.length());
        assertEquals(-1, state.stringLength);
        assertEquals(0, state.getCurrentStringLength());
    }

    @Test
    void onlyTheCurrentStringIsConsumedFromTheBuffer() throws Exception {
        AjpRequestParser parser = parser(false);
        AjpRequestParseState state = new AjpRequestParseState();
        ByteBuffer buffer = bytes(0x00, 0x02, 'a', 'b', 0x00, 0x00, 0x01, 'c', 0x00);

        StringHolder first = parser.parseString(buffer, state, StringType.OTHER);

        assertComplete(first);
        assertEquals("ab", first.value);
        assertEquals(4, buffer.remaining(), "the following string must stay in the buffer");
        assertEquals(-1, state.stringLength);

        StringHolder second = parser.parseString(buffer, state, StringType.OTHER);

        assertComplete(second);
        assertEquals("c", second.value);
        assertEquals(0, buffer.remaining());
    }

    // ------------------------------------------------------------------
    // AJP '"null"' string
    // ------------------------------------------------------------------

    @Test
    void allOnesLengthIsReportedAsCompleteNull() throws Exception {
        AjpRequestParseState state = new AjpRequestParseState();
        ByteBuffer buffer = bytes(0xFF, 0xFF);

        StringHolder holder = parser(false).parseString(buffer, state, StringType.OTHER);

        assertComplete(holder);
        assertNull(holder.value);
        assertNull(holder.header);
        assertFalse(holder.containsUrlCharacters);
        assertFalse(holder.containsUnencodedCharacters);
        assertEquals(-1, state.stringLength);
        assertEquals(0, buffer.remaining());
    }

    @Test
    void allOnesLengthSplitAcrossBuffersIsReportedAsCompleteNull() throws Exception {
        AjpRequestParser parser = parser(false);
        AjpRequestParseState state = new AjpRequestParseState();

        StringHolder first = parser.parseString(bytes(0xFF), state, StringType.OTHER);

        assertIncomplete(first);
        assertEquals(0xFF | AjpRequestParser.STRING_LENGTH_MASK, state.stringLength);

        StringHolder second = parser.parseString(bytes(0xFF), state, StringType.OTHER);

        assertComplete(second);
        assertNull(second.value);
        assertEquals(-1, state.stringLength);
    }

    // ------------------------------------------------------------------
    // header names coded into the length field
    // ------------------------------------------------------------------

    @Test
    void codedHeaderLengthIsMappedToWellKnownHeader() throws Exception {
        AjpRequestParseState state = new AjpRequestParseState();
        ByteBuffer buffer = bytes(0xA0, 0x0B);

        StringHolder holder = parser(false).parseString(buffer, state, StringType.HEADER);

        assertComplete(holder);
        assertSame(Headers.HOST, holder.header);
        assertNull(holder.value);
        assertFalse(holder.containsUrlCharacters);
        assertFalse(holder.containsUnencodedCharacters);
        assertEquals(-1, state.stringLength);
        assertEquals(0, buffer.remaining(), "a coded header name must not consume the buffer payload");
    }

    @Test
    void codedHeaderLengthIsMappedForAuthorizationHeader() throws Exception {
        AjpRequestParseState state = new AjpRequestParseState();

        StringHolder holder = parser(false).parseString(bytes(0xA0, 0x05), state, StringType.HEADER);

        assertComplete(holder);
        assertSame(Headers.AUTHORIZATION, holder.header);
        assertNull(holder.value);
    }

    @Test
    void codedHeaderLengthSplitAcrossBuffersIsResumed() throws Exception {
        AjpRequestParser parser = parser(false);
        AjpRequestParseState state = new AjpRequestParseState();

        StringHolder first = parser.parseString(bytes(0xA0), state, StringType.HEADER);

        assertIncomplete(first);
        assertEquals(0xA0 | AjpRequestParser.STRING_LENGTH_MASK, state.stringLength);

        StringHolder second = parser.parseString(bytes(0x0B), state, StringType.HEADER);

        assertComplete(second);
        assertSame(Headers.HOST, second.header);
        assertEquals(-1, state.stringLength);
    }

    @Test
    void codedHeaderLengthWithZeroIndexProducesEmptyHeaderHolder() throws Exception {
        AjpRequestParseState state = new AjpRequestParseState();

        StringHolder holder = parser(false).parseString(bytes(0xA0, 0x00), state, StringType.HEADER);

        assertComplete(holder);
        assertNull(holder.header, "index 0 is not a known header name");
        assertNull(holder.value);
        assertEquals(-1, state.stringLength);
    }

    @Test
    void headerWithZeroHighByteIsReadAsRegularString() throws Exception {
        AjpRequestParseState state = new AjpRequestParseState();

        StringHolder holder = parser(false).parseString(ajpString("X-Custom", true), state, StringType.HEADER);

        assertComplete(holder);
        assertNull(holder.header, "a plain string header name must not be mapped");
        assertEquals("X-Custom", holder.value);
        assertEquals(-1, state.stringLength);
    }

    // ------------------------------------------------------------------
    // query string type
    // ------------------------------------------------------------------

    @Test
    void queryStringPlusAndPercentAreFlaggedAsUrlCharacters() throws Exception {
        AjpRequestParseState state = new AjpRequestParseState();

        StringHolder holder = parser(false).parseString(ajpString("a+b%20c", true), state, StringType.QUERY_STRING);

        assertComplete(holder);
        assertEquals("a+b%20c", holder.value);
        assertTrue(holder.containsUrlCharacters);
        assertFalse(holder.containsUnencodedCharacters);
        assertEquals(-1, state.stringLength);
        assertFalse(state.containsUrlCharacters, "the per string flag must be reset in the state");
        assertFalse(state.containsUnencodedUrlCharacters);
    }

    @Test
    void queryStringUnescapedByteIsRejectedWhenNotAllowed() {
        AjpRequestParseState state = new AjpRequestParseState();
        ByteBuffer buffer = bytes(0x00, 0x02, 'a', NON_ASCII_BYTE, 0x00);

        assertThrows(BadRequestException.class,
                () -> parser(false).parseString(buffer, state, StringType.QUERY_STRING));
        assertEquals(1, state.getCurrentStringLength(), "the bytes read before the failure stay in the state");
        assertEquals(-1, state.stringLength);
    }

    @Test
    void queryStringUnescapedByteIsFlaggedWhenAllowed() throws Exception {
        AjpRequestParseState state = new AjpRequestParseState();
        ByteBuffer buffer = bytes(0x00, 0x02, 'a', NON_ASCII_BYTE, 0x00);

        StringHolder holder = parser(true).parseString(buffer, state, StringType.QUERY_STRING);

        assertComplete(holder);
        assertEquals("a" + (char) 0x80, holder.value);
        assertTrue(holder.containsUrlCharacters);
        assertTrue(holder.containsUnencodedCharacters);
        assertTrue(state.containsUnencodedUrlCharacters,
                "the unencoded flag must be carried over to the next string of the request");
        assertFalse(state.containsUrlCharacters);
    }

    @Test
    void queryStringDelByteIsNotFlaggedAsUrlCharacter() throws Exception {
        AjpRequestParseState state = new AjpRequestParseState();

        StringHolder holder = parser(true).parseString(bytes(0x00, 0x01, 0x7F, 0x00), state, StringType.QUERY_STRING);

        assertComplete(holder);
        assertEquals(String.valueOf((char) 0x7F), holder.value);
        assertFalse(holder.containsUrlCharacters, "0x7F is not a url special character");
        assertFalse(holder.containsUnencodedCharacters);
    }

    // ------------------------------------------------------------------
    // url type
    // ------------------------------------------------------------------

    @Test
    void urlPercentIsFlaggedButPlusIsNot() throws Exception {
        AjpRequestParseState state = new AjpRequestParseState();

        StringHolder percent = parser(false).parseString(ajpString("/a%2Fb", true), state, StringType.URL);
        assertComplete(percent);
        assertEquals("/a%2Fb", percent.value);
        assertTrue(percent.containsUrlCharacters);
        assertFalse(percent.containsUnencodedCharacters);

        StringHolder plus = parser(false).parseString(ajpString("/a+b", true), state, StringType.URL);
        assertComplete(plus);
        assertEquals("/a+b", plus.value);
        assertFalse(plus.containsUrlCharacters, "a plus sign is only special for query strings");
        assertFalse(plus.containsUnencodedCharacters);
        assertFalse(state.containsUrlCharacters);
    }

    @Test
    void urlUnescapedByteIsRejectedWhenNotAllowed() {
        AjpRequestParseState state = new AjpRequestParseState();
        ByteBuffer buffer = bytes(0x00, 0x03, '/', 'a', NON_ASCII_BYTE, 0x00);

        assertThrows(BadRequestException.class,
                () -> parser(false).parseString(buffer, state, StringType.URL));
        assertEquals(2, state.getCurrentStringLength(), "the bytes read before the failure stay in the state");
        assertEquals(-1, state.stringLength);
    }

    @Test
    void urlUnescapedByteIsFlaggedWhenAllowed() throws Exception {
        AjpRequestParseState state = new AjpRequestParseState();
        ByteBuffer buffer = bytes(0x00, 0x03, '/', 'a', NON_ASCII_BYTE, 0x00);

        StringHolder holder = parser(true).parseString(buffer, state, StringType.URL);

        assertComplete(holder);
        assertEquals("/a" + (char) 0x80, holder.value);
        assertTrue(holder.containsUrlCharacters);
        assertTrue(holder.containsUnencodedCharacters);
        assertTrue(state.containsUnencodedUrlCharacters);
    }

    @Test
    void urlPercentIsAcceptedEvenWhenUnescapedCharactersAreNotAllowed() throws Exception {
        AjpRequestParseState state = new AjpRequestParseState();

        StringHolder holder = parser(false).parseString(ajpString("/%2e%2e/", true), state, StringType.URL);

        assertComplete(holder);
        assertEquals("/%2e%2e/", holder.value);
        assertTrue(holder.containsUrlCharacters);
        assertFalse(holder.containsUnencodedCharacters);
    }

    // ------------------------------------------------------------------
    // other type
    // ------------------------------------------------------------------

    @Test
    void otherTypeNeverFlagsUrlCharacters() throws Exception {
        AjpRequestParseState state = new AjpRequestParseState();
        ByteBuffer buffer = bytes(0x00, 0x06, 'a', '+', '%', 'c', 0x7F, NON_ASCII_BYTE, 0x00);

        StringHolder holder = parser(true).parseString(buffer, state, StringType.OTHER);

        assertComplete(holder);
        assertEquals("a+%c" + (char) 0x7F + (char) 0x80, holder.value);
        assertFalse(holder.containsUrlCharacters);
        assertFalse(holder.containsUnencodedCharacters);
        assertFalse(state.containsUrlCharacters);
        assertFalse(state.containsUnencodedUrlCharacters);
    }

    // ------------------------------------------------------------------
    // flags spanning several buffers and several strings
    // ------------------------------------------------------------------

    @Test
    void urlCharacterFlagFoundInEarlierBufferIsPreservedWhenTheStringCompletes() throws Exception {
        AjpRequestParser parser = parser(false);
        AjpRequestParseState state = new AjpRequestParseState();

        StringHolder first = parser.parseString(bytes(0x00, 0x03, '%'), state, StringType.URL);
        assertIncomplete(first);
        assertEquals(3, state.stringLength);
        assertTrue(state.containsUrlCharacters, "the flag must survive the partial read");
        assertFalse(state.containsUnencodedUrlCharacters);

        StringHolder second = parser.parseString(bytes('a', 'b', 0x00), state, StringType.URL);

        assertComplete(second);
        assertEquals("%ab", second.value);
        assertTrue(second.containsUrlCharacters);
        assertFalse(second.containsUnencodedCharacters);
        assertEquals(-1, state.stringLength);
        assertFalse(state.containsUrlCharacters);
    }

    @Test
    void incompleteStringKeepsPreviouslyDetectedFlagsInState() throws Exception {
        AjpRequestParser parser = parser(true);
        AjpRequestParseState state = new AjpRequestParseState();

        // first string: completes and records an unencoded character in the state
        StringHolder first = parser.parseString(bytes(0x00, 0x01, NON_ASCII_BYTE, 0x00), state, StringType.URL);
        assertComplete(first);
        assertTrue(first.containsUnencodedCharacters);
        assertTrue(state.containsUnencodedUrlCharacters);

        // second string: partially read, the state must carry the flags along
        StringHolder second = parser.parseString(bytes(0x00, 0x02, '%'), state, StringType.URL);
        assertIncomplete(second);
        assertEquals(2, state.stringLength);
        assertTrue(state.containsUrlCharacters);
        assertTrue(state.containsUnencodedUrlCharacters,
                "the unencoded flag detected for an earlier string must not be forgotten");
    }

    // ------------------------------------------------------------------
    // through the public entry point
    // ------------------------------------------------------------------

    @Test
    void parseDecodesUrlAndQueryStringOfAForwardRequest() throws Exception {
        AjpRequestParser parser = parser(true, false);
        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = new HttpServerExchange(null);

        parser.parse(forwardRequest("/a%20b", "x=1&y=hello+world"), state, exchange);

        assertTrue(state.isComplete());
        assertFalse(state.badRequest);
        assertEquals("GET", exchange.getRequestMethod().toString());
        assertEquals("/a%20b", exchange.getRequestURI());
        assertEquals("/a b", exchange.getRequestPath());
        assertEquals("x=1&y=hello+world", exchange.getQueryString());
        assertEquals("example.com", exchange.getRequestHeaders().getFirst(Headers.HOST));
        assertEquals("1", exchange.getQueryParameters().get("x").getFirst());
        assertEquals("hello world", exchange.getQueryParameters().get("y").getFirst());
    }

    @Test
    void parseRejectsUnescapedByteInRequestUriWhenNotAllowed() {
        AjpRequestParser parser = parser(false);
        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = new HttpServerExchange(null);

        ByteBuffer packet = forwardRequestWithRawUri(new byte[] { '/', 'a', (byte) 0x80 }, null);

        assertThrows(BadRequestException.class, () -> parser.parse(packet, state, exchange));
    }

    @Test
    void parseAcceptsUnescapedByteInRequestUriWhenAllowed() throws Exception {
        AjpRequestParser parser = parser(true);
        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = new HttpServerExchange(null);

        ByteBuffer packet = forwardRequestWithRawUri(new byte[] { '/', 'a', (byte) 0x80 }, null);

        parser.parse(packet, state, exchange);

        assertTrue(state.isComplete());
        assertEquals("/a" + (char) 0x80, exchange.getRequestPath());
    }

    // ------------------------------------------------------------------
    // packet helpers
    // ------------------------------------------------------------------

    private static ByteBuffer forwardRequest(String requestUri, String queryString) {
        return forwardRequestWithRawUri(requestUri.getBytes(StandardCharsets.ISO_8859_1), queryString);
    }

    /**
     * Builds a minimal but complete AJP13 forward request: magic number, data size, prefix code,
     * method, protocol, request uri, remote/server data, one HOST header and an optional
     * query_string attribute terminated by the attributes terminator.
     */
    private static ByteBuffer forwardRequestWithRawUri(byte[] requestUri, String queryString) {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        writeRaw(out, 0x12, 0x34);          // magic number
        writeRaw(out, 0x00, 0x00);          // data size, not validated by the parser
        writeRaw(out, 0x02);                // FORWARD_REQUEST prefix
        writeRaw(out, 0x02);                // method: GET
        writeString(out, "HTTP/1.1");       // protocol
        writeRawString(out, requestUri);    // request uri
        writeString(out, "127.0.0.1");      // remote addr
        writeString(out, "localhost");      // remote host
        writeString(out, "localhost");      // server name
        writeRaw(out, 0x00, 0x50);          // server port 80
        writeRaw(out, 0x00);                // is ssl
        writeRaw(out, 0x00, 0x01);          // number of headers
        writeRaw(out, 0xA0, 0x0B);          // coded header name: HOST
        writeString(out, "example.com");    // header value
        if (queryString != null) {
            writeRaw(out, 0x05);            // attribute code: query_string
            writeString(out, queryString);
        }
        writeRaw(out, 0xFF);                // attributes terminator / end of request
        return ByteBuffer.wrap(out.toByteArray());
    }

    private static void writeRaw(ByteArrayOutputStream out, int... values) {
        for (int value : values) {
            out.write(value & 0xFF);
        }
    }

    private static void writeString(ByteArrayOutputStream out, String value) {
        writeRawString(out, value.getBytes(StandardCharsets.ISO_8859_1));
    }

    private static void writeRawString(ByteArrayOutputStream out, byte[] data) {
        writeRaw(out, (data.length >>> 8) & 0xFF, data.length & 0xFF);
        out.write(data, 0, data.length);
        out.write(0);
    }
}
