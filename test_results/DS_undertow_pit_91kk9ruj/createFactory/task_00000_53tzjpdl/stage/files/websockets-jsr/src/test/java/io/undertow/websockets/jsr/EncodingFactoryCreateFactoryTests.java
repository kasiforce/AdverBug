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

package io.undertow.websockets.jsr;

import static java.nio.charset.StandardCharsets.UTF_8;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.io.Reader;
import java.io.Writer;
import java.lang.reflect.Constructor;
import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.stream.Stream;

import jakarta.websocket.Decoder;
import jakarta.websocket.DeploymentException;
import jakarta.websocket.Encoder;
import jakarta.websocket.EndpointConfig;

import io.undertow.servlet.api.ClassIntrospecter;
import io.undertow.servlet.api.InstanceFactory;
import io.undertow.servlet.api.InstanceHandle;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.MethodSource;

/**
 * Tests for {@link EncodingFactory#createFactory(ClassIntrospecter, List, List)}.
 *
 * <p>The tests drive the public entry point and observe its outcome through the returned
 * {@link EncodingFactory} (capability queries) and through the {@link Encoding} it produces
 * (actual decode/encode behaviour and instance lifecycle).</p>
 */
class EncodingFactoryCreateFactoryTests {

    private static final EndpointConfig ENDPOINT_CONFIG = new EndpointConfig() {
        @Override
        public List<Class<? extends Encoder>> getEncoders() {
            return Collections.emptyList();
        }

        @Override
        public List<Class<? extends Decoder>> getDecoders() {
            return Collections.emptyList();
        }

        @Override
        public Map<String, Object> getUserProperties() {
            return Collections.emptyMap();
        }
    };

    private RecordingClassIntrospecter introspecter;

    @BeforeEach
    void setUp() {
        introspecter = new RecordingClassIntrospecter();
        Recorder.reset();
    }

    // ------------------------------------------------------------------
    // Empty configuration
    // ------------------------------------------------------------------

    @Test
    void emptyDecoderAndEncoderListsProduceFactoryWithoutRegisteredTypes() throws Exception {
        final EncodingFactory factory = EncodingFactory.createFactory(introspecter, List.of(), List.of());

        assertFalse(factory.canDecodeText(TextPayload.class));
        assertFalse(factory.canDecodeBinary(BinaryPayload.class));
        assertFalse(factory.canEncodeText(TextPayload.class));
        assertFalse(factory.canEncodeBinary(BinaryPayload.class));
        assertTrue(introspecter.requestedClasses.isEmpty(), "introspecter must not be used for an empty configuration");
        assertEquals(0, introspecter.createdInstances);
    }

    // ------------------------------------------------------------------
    // Decoders
    // ------------------------------------------------------------------

    @Test
    void textDecoderIsRegisteredUnderDecodedTypeAndProducesInstancesLazily() throws Exception {
        final EncodingFactory factory = EncodingFactory.createFactory(introspecter, List.of(TextPayloadDecoder.class), List.of());

        assertTrue(factory.canDecodeText(TextPayload.class));
        assertFalse(factory.canDecodeBinary(TextPayload.class));
        assertFalse(factory.canEncodeText(TextPayload.class));
        assertFalse(factory.canEncodeBinary(TextPayload.class));

        assertEquals(List.of(TextPayloadDecoder.class), introspecter.requestedClasses);
        assertEquals(0, introspecter.createdInstances, "createFactory must not instantiate decoders eagerly");

        final Encoding encoding = factory.createEncoding(ENDPOINT_CONFIG);
        assertEquals(1, introspecter.createdInstances);
        assertEquals(1, Recorder.initialized.size());
        assertSame(ENDPOINT_CONFIG, Recorder.configs.get(0));

        final Object decoded = encoding.decodeText(TextPayload.class, "hello");
        assertInstanceOf(TextPayload.class, decoded);
        assertEquals("hello", ((TextPayload) decoded).value);
    }

    @Test
    void parameterizedDecoderReturnTypeFallsBackToItsRawType() throws Exception {
        final EncodingFactory factory = EncodingFactory.createFactory(introspecter, List.of(ListPayloadDecoder.class), List.of());

        assertTrue(factory.canDecodeText(List.class), "a parameterized return type is registered under its raw type");
        assertFalse(factory.canDecodeText(Object.class));
        assertFalse(factory.canDecodeBinary(List.class));

        final Object decoded = factory.createEncoding(ENDPOINT_CONFIG).decodeText(List.class, "element");
        assertEquals(List.of("element"), decoded);
    }

    @Test
    void binaryDecoderIsRegisteredUnderDecodedTypeAndIsUsedForBinaryDecoding() throws Exception {
        final EncodingFactory factory = EncodingFactory.createFactory(introspecter, List.of(BinaryPayloadDecoder.class), List.of());

        assertTrue(factory.canDecodeBinary(BinaryPayload.class));
        assertFalse(factory.canDecodeText(BinaryPayload.class));
        assertFalse(factory.canEncodeBinary(BinaryPayload.class));
        assertFalse(factory.canEncodeText(BinaryPayload.class));

        final Encoding encoding = factory.createEncoding(ENDPOINT_CONFIG);
        assertEquals(1, Recorder.countInstancesOf(BinaryPayloadDecoder.class));

        final Object decoded = encoding.decodeBinary(BinaryPayload.class, "ping".getBytes(UTF_8));
        assertInstanceOf(BinaryPayload.class, decoded);
        assertEquals("ping", ((BinaryPayload) decoded).value);
    }

    @Test
    void binaryStreamDecoderIsRegisteredUnderDecodedTypeAndIsUsedForBinaryDecoding() throws Exception {
        final EncodingFactory factory = EncodingFactory.createFactory(introspecter, List.of(StreamBinaryPayloadDecoder.class), List.of());

        assertTrue(factory.canDecodeBinary(StreamBinaryPayload.class));
        assertFalse(factory.canDecodeText(StreamBinaryPayload.class));

        final Encoding encoding = factory.createEncoding(ENDPOINT_CONFIG);
        final Object decoded = encoding.decodeBinary(StreamBinaryPayload.class, "stream-bytes".getBytes(UTF_8));
        assertInstanceOf(StreamBinaryPayload.class, decoded);
        assertEquals("stream-bytes", ((StreamBinaryPayload) decoded).value);
    }

    @Test
    void textStreamDecoderIsRegisteredUnderDecodedTypeAndIsUsedForTextDecoding() throws Exception {
        final EncodingFactory factory = EncodingFactory.createFactory(introspecter, List.of(StreamTextPayloadDecoder.class), List.of());

        assertTrue(factory.canDecodeText(StreamTextPayload.class));
        assertFalse(factory.canDecodeBinary(StreamTextPayload.class));

        final Encoding encoding = factory.createEncoding(ENDPOINT_CONFIG);
        final Object decoded = encoding.decodeText(StreamTextPayload.class, "stream-text");
        assertInstanceOf(StreamTextPayload.class, decoded);
        assertEquals("stream-text", ((StreamTextPayload) decoded).value);
    }

    @Test
    void decoderReturnTypeIsResolvedThroughGenericSuperclasses() throws Exception {
        final EncodingFactory factory = EncodingFactory.createFactory(introspecter, List.of(GenericPayloadDecoder.class), List.of());

        assertTrue(factory.canDecodeText(GenericPayload.class),
                "the type variable of the inherited decode method must resolve to the concrete type argument");
        assertFalse(factory.canDecodeText(Object.class), "the decoded type must not fall back to Object");
        assertFalse(factory.canDecodeBinary(GenericPayload.class));
    }

    @Test
    void multipleDecodersForTheSameTypeAreAllRegisteredAndInitializedInDeclarationOrder() throws Exception {
        final EncodingFactory factory = EncodingFactory.createFactory(introspecter,
                List.of(FirstTextPayloadDecoder.class, SecondTextPayloadDecoder.class), List.of());

        assertTrue(factory.canDecodeText(TextPayload.class));
        assertEquals(1, Collections.frequency(introspecter.requestedClasses, FirstTextPayloadDecoder.class));
        assertEquals(1, Collections.frequency(introspecter.requestedClasses, SecondTextPayloadDecoder.class));

        final Encoding encoding = factory.createEncoding(ENDPOINT_CONFIG);
        assertEquals(2, introspecter.createdInstances, "both decoders registered for the type must be instantiated");
        assertEquals(1, Recorder.countInstancesOf(FirstTextPayloadDecoder.class));
        assertEquals(1, Recorder.countInstancesOf(SecondTextPayloadDecoder.class));

        final Object decoded = encoding.decodeText(TextPayload.class, "value");
        assertEquals("first:value", ((TextPayload) decoded).value);
    }

    @Test
    void decoderImplementingSeveralDecoderInterfacesIsRegisteredForTheBinaryBranchOnly() throws Exception {
        final EncodingFactory factory = EncodingFactory.createFactory(introspecter, List.of(MultiProtocolDecoder.class), List.of());

        assertTrue(factory.canDecodeBinary(BinaryVariantPayload.class));
        assertFalse(factory.canDecodeText(TextVariantPayload.class));
        assertFalse(factory.canDecodeBinary(StreamVariantPayload.class));

        final Encoding encoding = factory.createEncoding(ENDPOINT_CONFIG);
        final Object decoded = encoding.decodeBinary(BinaryVariantPayload.class, "data".getBytes(UTF_8));
        assertEquals("binary:data", ((BinaryVariantPayload) decoded).value);
    }

    @Test
    void textStreamDecoderImplementingTextDecoderIsRegisteredForTheTextBranchOnly() throws Exception {
        final EncodingFactory factory = EncodingFactory.createFactory(introspecter, List.of(TextAndTextStreamDecoder.class), List.of());

        assertTrue(factory.canDecodeText(TextAndStreamPayload.class));
        assertFalse(factory.canDecodeBinary(TextAndStreamPayload.class));

        final Encoding encoding = factory.createEncoding(ENDPOINT_CONFIG);
        final Object decoded = encoding.decodeText(TextAndStreamPayload.class, "value");
        assertEquals("text:value", ((TextAndStreamPayload) decoded).value,
                "the Decoder.Text branch must win over the Decoder.TextStream branch");
    }

    // ------------------------------------------------------------------
    // Encoders
    // ------------------------------------------------------------------

    @Test
    void textEncoderIsRegisteredUnderEncodedTypeAndIsUsedForTextEncoding() throws Exception {
        final EncodingFactory factory = EncodingFactory.createFactory(introspecter, List.of(), List.of(TextPayloadEncoder.class));

        assertTrue(factory.canEncodeText(TextPayload.class));
        assertFalse(factory.canEncodeBinary(TextPayload.class));
        assertFalse(factory.canDecodeText(TextPayload.class));
        assertFalse(factory.canDecodeBinary(TextPayload.class));

        assertEquals(List.of(TextPayloadEncoder.class), introspecter.requestedClasses);
        assertEquals(0, introspecter.createdInstances);

        final Encoding encoding = factory.createEncoding(ENDPOINT_CONFIG);
        assertEquals(1, Recorder.countInstancesOf(TextPayloadEncoder.class));
        assertSame(ENDPOINT_CONFIG, Recorder.configs.get(0));
        assertEquals("text:hello", encoding.encodeText(new TextPayload("hello")));
    }

    @Test
    void multipleEncodersForTheSameTypeAreAllRegisteredAndInitializedInDeclarationOrder() throws Exception {
        final EncodingFactory factory = EncodingFactory.createFactory(introspecter,
                List.of(), List.of(FirstTextPayloadEncoder.class, SecondTextPayloadEncoder.class));

        assertTrue(factory.canEncodeText(TextPayload.class));
        assertEquals(1, Collections.frequency(introspecter.requestedClasses, FirstTextPayloadEncoder.class));
        assertEquals(1, Collections.frequency(introspecter.requestedClasses, SecondTextPayloadEncoder.class));

        final Encoding encoding = factory.createEncoding(ENDPOINT_CONFIG);
        assertEquals(2, introspecter.createdInstances, "both encoders registered for the type must be instantiated");
        assertEquals(1, Recorder.countInstancesOf(FirstTextPayloadEncoder.class));
        assertEquals(1, Recorder.countInstancesOf(SecondTextPayloadEncoder.class));

        assertEquals("first:value", encoding.encodeText(new TextPayload("value")));
    }

    @Test
    void binaryEncoderIsRegisteredUnderEncodedTypeAndIsUsedForBinaryEncoding() throws Exception {
        final EncodingFactory factory = EncodingFactory.createFactory(introspecter, List.of(), List.of(BinaryPayloadEncoder.class));

        assertTrue(factory.canEncodeBinary(BinaryPayload.class));
        assertFalse(factory.canEncodeText(BinaryPayload.class));

        final Encoding encoding = factory.createEncoding(ENDPOINT_CONFIG);
        final ByteBuffer encoded = encoding.encodeBinary(new BinaryPayload("hello"));
        assertEquals("binary:hello", new String(encoded.array(), encoded.arrayOffset(), encoded.remaining(), UTF_8));
    }

    @Test
    void binaryStreamEncoderIsRegisteredUnderEncodedTypeAndIsUsedForBinaryEncoding() throws Exception {
        final EncodingFactory factory = EncodingFactory.createFactory(introspecter, List.of(), List.of(StreamBinaryPayloadEncoder.class));

        assertTrue(factory.canEncodeBinary(StreamBinaryPayload.class));
        assertFalse(factory.canEncodeText(StreamBinaryPayload.class));

        final Encoding encoding = factory.createEncoding(ENDPOINT_CONFIG);
        final ByteBuffer encoded = encoding.encodeBinary(new StreamBinaryPayload("hello"));
        assertEquals("stream-binary:hello", new String(encoded.array(), encoded.arrayOffset(), encoded.remaining(), UTF_8));
    }

    @Test
    void textStreamEncoderIsRegisteredUnderEncodedTypeAndIsUsedForTextEncoding() throws Exception {
        final EncodingFactory factory = EncodingFactory.createFactory(introspecter, List.of(), List.of(StreamTextPayloadEncoder.class));

        assertTrue(factory.canEncodeText(StreamTextPayload.class));
        assertFalse(factory.canEncodeBinary(StreamTextPayload.class));

        final Encoding encoding = factory.createEncoding(ENDPOINT_CONFIG);
        assertEquals("stream-text:hello", encoding.encodeText(new StreamTextPayload("hello")));
    }

    @Test
    void textStreamEncoderImplementingTextEncoderIsRegisteredForTheTextBranchOnly() throws Exception {
        final EncodingFactory factory = EncodingFactory.createFactory(introspecter, List.of(), List.of(TextAndTextStreamEncoder.class));

        assertTrue(factory.canEncodeText(TextOnlyVariantPayload.class));
        assertFalse(factory.canEncodeText(StreamVariantPayload.class),
                "the Encoder.Text branch must win over the Encoder.TextStream branch");
        assertFalse(factory.canEncodeBinary(TextOnlyVariantPayload.class));
    }

    // ------------------------------------------------------------------
    // Decoders and encoders together
    // ------------------------------------------------------------------

    @Test
    void decoderAndEncoderForTheSameTypeAreRegisteredInIndependentCategories() throws Exception {
        final EncodingFactory factory = EncodingFactory.createFactory(introspecter,
                List.of(TextPayloadDecoder.class), List.of(TextPayloadEncoder.class));

        assertTrue(factory.canDecodeText(TextPayload.class));
        assertTrue(factory.canEncodeText(TextPayload.class));
        assertFalse(factory.canDecodeBinary(TextPayload.class));
        assertFalse(factory.canEncodeBinary(TextPayload.class));

        final Encoding encoding = factory.createEncoding(ENDPOINT_CONFIG);
        assertEquals(2, introspecter.createdInstances);
        assertEquals(2, Recorder.initialized.size());
        for (EndpointConfig config : Recorder.configs) {
            assertSame(ENDPOINT_CONFIG, config, "every created instance must be initialised with the supplied EndpointConfig");
        }
        assertEquals("world", ((TextPayload) encoding.decodeText(TextPayload.class, "world")).value);
        assertEquals("text:world", encoding.encodeText(new TextPayload("world")));
    }

    // ------------------------------------------------------------------
    // Error paths
    // ------------------------------------------------------------------

    @Test
    void decoderNotImplementingAKnownDecoderInterfaceIsRejected() {
        final DeploymentException exception = assertThrows(DeploymentException.class,
                () -> EncodingFactory.createFactory(introspecter, List.of(NotAWebSocketDecoder.class), List.of()));

        assertNotNull(exception.getMessage());
        assertTrue(exception.getMessage().contains("did not implement known decoder interface"),
                "unexpected message: " + exception.getMessage());
        assertTrue(exception.getMessage().contains(NotAWebSocketDecoder.class.getName()),
                "unexpected message: " + exception.getMessage());
        assertTrue(introspecter.requestedClasses.isEmpty(), "no instance factory may be created for a rejected decoder");
    }

    @Test
    void encoderNotImplementingAKnownEncoderInterfaceIsIgnored() throws Exception {
        final EncodingFactory factory = EncodingFactory.createFactory(introspecter, List.of(), List.of(NotAWebSocketEncoder.class));

        assertFalse(factory.canEncodeText(TextPayload.class));
        assertFalse(factory.canEncodeBinary(BinaryPayload.class));
        assertTrue(introspecter.requestedClasses.isEmpty());
        assertEquals(0, introspecter.createdInstances);
    }

    static Stream<Class<? extends Decoder>> decodersWithoutDefaultConstructor() {
        return Stream.of(NoDefaultCtorTextDecoder.class, NoDefaultCtorBinaryDecoder.class,
                NoDefaultCtorBinaryStreamDecoder.class);
    }

    @ParameterizedTest
    @MethodSource("decodersWithoutDefaultConstructor")
    void textBinaryAndBinaryStreamDecodersWithoutDefaultConstructorAreRejected(final Class<? extends Decoder> decoderClass) {
        final DeploymentException exception = assertThrows(DeploymentException.class,
                () -> EncodingFactory.createFactory(introspecter, List.of(decoderClass), List.of()));

        assertNotNull(exception.getMessage());
        assertTrue(exception.getMessage().contains("Could not determine type of decode method for class"),
                "unexpected message: " + exception.getMessage());
        assertTrue(exception.getMessage().contains(decoderClass.getName()), "unexpected message: " + exception.getMessage());
        assertInstanceOf(NoSuchMethodException.class, exception.getCause());
    }

    @Test
    void textStreamDecoderWithoutDefaultConstructorIsRejectedWithDefaultConstructorMessage() {
        final DeploymentException exception = assertThrows(DeploymentException.class,
                () -> EncodingFactory.createFactory(introspecter, List.of(NoDefaultCtorTextStreamDecoder.class), List.of()));

        assertNotNull(exception.getMessage());
        assertTrue(exception.getMessage().contains("does not have default constructor"),
                "unexpected message: " + exception.getMessage());
        assertTrue(exception.getMessage().contains(NoDefaultCtorTextStreamDecoder.class.getName()),
                "unexpected message: " + exception.getMessage());
        assertInstanceOf(NoSuchMethodException.class, exception.getCause());
    }

    static Stream<Class<? extends Encoder>> encodersWithoutDefaultConstructor() {
        return Stream.of(NoDefaultCtorTextEncoder.class, NoDefaultCtorBinaryEncoder.class,
                NoDefaultCtorBinaryStreamEncoder.class, NoDefaultCtorTextStreamEncoder.class);
    }

    @ParameterizedTest
    @MethodSource("encodersWithoutDefaultConstructor")
    void encodersWithoutDefaultConstructorAreRejected(final Class<? extends Encoder> encoderClass) {
        final DeploymentException exception = assertThrows(DeploymentException.class,
                () -> EncodingFactory.createFactory(introspecter, List.of(), List.of(encoderClass)));

        assertNotNull(exception.getMessage());
        assertTrue(exception.getMessage().contains("does not have default constructor"),
                "unexpected message: " + exception.getMessage());
        assertTrue(exception.getMessage().contains(encoderClass.getName()), "unexpected message: " + exception.getMessage());
        assertInstanceOf(NoSuchMethodException.class, exception.getCause());
    }

    // ------------------------------------------------------------------
    // Helpers and fixtures
    // ------------------------------------------------------------------

    /**
     * Records the classes for which instance factories are requested and creates plain instances
     * using the no-argument constructor, mirroring the container behaviour.
     */
    static final class RecordingClassIntrospecter implements ClassIntrospecter {

        final List<Class<?>> requestedClasses = new ArrayList<>();
        int createdInstances;

        @Override
        public <T> InstanceFactory<T> createInstanceFactory(final Class<T> clazz) throws NoSuchMethodException {
            requestedClasses.add(clazz);
            final Constructor<T> constructor = clazz.getDeclaredConstructor();
            return new InstanceFactory<T>() {
                @Override
                public InstanceHandle<T> createInstance() throws InstantiationException {
                    final T instance;
                    try {
                        instance = constructor.newInstance();
                    } catch (ReflectiveOperationException e) {
                        final InstantiationException failure = new InstantiationException(e.toString());
                        failure.initCause(e);
                        throw failure;
                    }
                    createdInstances++;
                    return new InstanceHandle<T>() {
                        @Override
                        public T getInstance() {
                            return instance;
                        }

                        @Override
                        public void release() {
                        }
                    };
                }
            };
        }
    }

    static final class Recorder {

        private static final List<Object> initialized = new ArrayList<>();
        private static final List<EndpointConfig> configs = new ArrayList<>();

        static void reset() {
            initialized.clear();
            configs.clear();
        }

        static void recordInit(final Object instance, final EndpointConfig config) {
            initialized.add(instance);
            configs.add(config);
        }

        static long countInstancesOf(final Class<?> type) {
            return initialized.stream().filter(type::isInstance).count();
        }
    }

    // ------------------------------ payloads ------------------------------

    public static final class TextPayload {
        public final String value;

        TextPayload(final String value) {
            this.value = value;
        }
    }

    public static final class BinaryPayload {
        public final String value;

        BinaryPayload(final String value) {
            this.value = value;
        }
    }

    public static final class StreamBinaryPayload {
        public final String value;

        StreamBinaryPayload(final String value) {
            this.value = value;
        }
    }

    public static final class StreamTextPayload {
        public final String value;

        StreamTextPayload(final String value) {
            this.value = value;
        }
    }

    public static final class GenericPayload {
        public final String value;

        GenericPayload(final String value) {
            this.value = value;
        }
    }

    public static final class BinaryVariantPayload {
        public final String value;

        BinaryVariantPayload(final String value) {
            this.value = value;
        }
    }

    public static final class TextVariantPayload {
        public final String value;

        TextVariantPayload(final String value) {
            this.value = value;
        }
    }

    public static final class StreamVariantPayload {
        public final String value;

        StreamVariantPayload(final String value) {
            this.value = value;
        }
    }

    public static final class TextAndStreamPayload {
        public final String value;

        TextAndStreamPayload(final String value) {
            this.value = value;
        }
    }

    public static final class TextOnlyVariantPayload {
        public final String value;

        TextOnlyVariantPayload(final String value) {
            this.value = value;
        }
    }

    // ------------------------------ decoders ------------------------------

    public static class TextPayloadDecoder implements Decoder.Text<TextPayload> {

        @Override
        public TextPayload decode(final String message) {
            return new TextPayload(message);
        }

        @Override
        public boolean willDecode(final String message) {
            return true;
        }

        @Override
        public void init(final EndpointConfig config) {
            Recorder.recordInit(this, config);
        }
    }

    public static class FirstTextPayloadDecoder implements Decoder.Text<TextPayload> {

        @Override
        public TextPayload decode(final String message) {
            return new TextPayload("first:" + message);
        }

        @Override
        public boolean willDecode(final String message) {
            return true;
        }

        @Override
        public void init(final EndpointConfig config) {
            Recorder.recordInit(this, config);
        }
    }

    public static class SecondTextPayloadDecoder implements Decoder.Text<TextPayload> {

        @Override
        public TextPayload decode(final String message) {
            return new TextPayload("second:" + message);
        }

        @Override
        public boolean willDecode(final String message) {
            return true;
        }

        @Override
        public void init(final EndpointConfig config) {
            Recorder.recordInit(this, config);
        }
    }

    public static class BinaryPayloadDecoder implements Decoder.Binary<BinaryPayload> {

        @Override
        public BinaryPayload decode(final ByteBuffer bytes) {
            final byte[] data = new byte[bytes.remaining()];
            bytes.get(data);
            return new BinaryPayload(new String(data, UTF_8));
        }

        @Override
        public boolean willDecode(final ByteBuffer bytes) {
            return true;
        }

        @Override
        public void init(final EndpointConfig config) {
            Recorder.recordInit(this, config);
        }
    }

    public static class StreamBinaryPayloadDecoder implements Decoder.BinaryStream<StreamBinaryPayload> {

        @Override
        public StreamBinaryPayload decode(final InputStream in) throws IOException {
            return new StreamBinaryPayload(new String(in.readAllBytes(), UTF_8));
        }

        @Override
        public void init(final EndpointConfig config) {
            Recorder.recordInit(this, config);
        }
    }

    public static class StreamTextPayloadDecoder implements Decoder.TextStream<StreamTextPayload> {

        @Override
        public StreamTextPayload decode(final Reader reader) throws IOException {
            final StringBuilder builder = new StringBuilder();
            final char[] buffer = new char[64];
            int read;
            while ((read = reader.read(buffer)) != -1) {
                builder.append(buffer, 0, read);
            }
            return new StreamTextPayload(builder.toString());
        }

        @Override
        public void init(final EndpointConfig config) {
            Recorder.recordInit(this, config);
        }
    }

    /**
     * Declares the decode method with a type variable so that the concrete payload type can only
     * be determined by walking the generic superclass chain.
     */
    public abstract static class GenericTextDecoder<T> implements Decoder.Text<T> {

        @Override
        public T decode(final String message) {
            return null;
        }

        @Override
        public boolean willDecode(final String message) {
            return true;
        }
    }

    public abstract static class IntermediateTextDecoder<U> extends GenericTextDecoder<U> {
    }

    public static class GenericPayloadDecoder extends IntermediateTextDecoder<GenericPayload> {
    }

    public static class ListPayloadDecoder implements Decoder.Text<List<String>> {

        @Override
        public List<String> decode(final String message) {
            return List.of(message);
        }

        @Override
        public boolean willDecode(final String message) {
            return true;
        }
    }

    public static class MultiProtocolDecoder
            implements Decoder.Binary<BinaryVariantPayload>, Decoder.Text<TextVariantPayload>,
            Decoder.BinaryStream<StreamVariantPayload> {

        @Override
        public BinaryVariantPayload decode(final ByteBuffer bytes) {
            final byte[] data = new byte[bytes.remaining()];
            bytes.get(data);
            return new BinaryVariantPayload("binary:" + new String(data, UTF_8));
        }

        @Override
        public boolean willDecode(final ByteBuffer bytes) {
            return true;
        }

        @Override
        public TextVariantPayload decode(final String message) {
            return new TextVariantPayload("text:" + message);
        }

        @Override
        public boolean willDecode(final String message) {
            return true;
        }

        @Override
        public StreamVariantPayload decode(final InputStream in) {
            return new StreamVariantPayload("stream");
        }
    }

    public static class TextAndTextStreamDecoder
            implements Decoder.Text<TextAndStreamPayload>, Decoder.TextStream<TextAndStreamPayload> {

        @Override
        public TextAndStreamPayload decode(final String message) {
            return new TextAndStreamPayload("text:" + message);
        }

        @Override
        public boolean willDecode(final String message) {
            return true;
        }

        @Override
        public TextAndStreamPayload decode(final Reader reader) {
            return new TextAndStreamPayload("stream");
        }
    }

    public static class NotAWebSocketDecoder implements Decoder {

        public String decode(final String message) {
            return message;
        }
    }

    public static class NoDefaultCtorTextDecoder implements Decoder.Text<TextPayload> {

        NoDefaultCtorTextDecoder(final String ignored) {
        }

        @Override
        public TextPayload decode(final String message) {
            return new TextPayload(message);
        }

        @Override
        public boolean willDecode(final String message) {
            return true;
        }
    }

    public static class NoDefaultCtorBinaryDecoder implements Decoder.Binary<BinaryPayload> {

        NoDefaultCtorBinaryDecoder(final String ignored) {
        }

        @Override
        public BinaryPayload decode(final ByteBuffer bytes) {
            return new BinaryPayload("ignored");
        }

        @Override
        public boolean willDecode(final ByteBuffer bytes) {
            return true;
        }
    }

    public static class NoDefaultCtorBinaryStreamDecoder implements Decoder.BinaryStream<StreamBinaryPayload> {

        NoDefaultCtorBinaryStreamDecoder(final String ignored) {
        }

        @Override
        public StreamBinaryPayload decode(final InputStream in) {
            return new StreamBinaryPayload("ignored");
        }
    }

    public static class NoDefaultCtorTextStreamDecoder implements Decoder.TextStream<StreamTextPayload> {

        NoDefaultCtorTextStreamDecoder(final String ignored) {
        }

        @Override
        public StreamTextPayload decode(final Reader reader) {
            return new StreamTextPayload("ignored");
        }
    }

    // ------------------------------ encoders ------------------------------

    public static class TextPayloadEncoder implements Encoder.Text<TextPayload> {

        @Override
        public String encode(final TextPayload object) {
            return "text:" + object.value;
        }

        @Override
        public void init(final EndpointConfig config) {
            Recorder.recordInit(this, config);
        }
    }

    public static class FirstTextPayloadEncoder implements Encoder.Text<TextPayload> {

        @Override
        public String encode(final TextPayload object) {
            return "first:" + object.value;
        }

        @Override
        public void init(final EndpointConfig config) {
            Recorder.recordInit(this, config);
        }
    }

    public static class SecondTextPayloadEncoder implements Encoder.Text<TextPayload> {

        @Override
        public String encode(final TextPayload object) {
            return "second:" + object.value;
        }

        @Override
        public void init(final EndpointConfig config) {
            Recorder.recordInit(this, config);
        }
    }

    public static class BinaryPayloadEncoder implements Encoder.Binary<BinaryPayload> {

        @Override
        public ByteBuffer encode(final BinaryPayload object) {
            return ByteBuffer.wrap(("binary:" + object.value).getBytes(UTF_8));
        }

        @Override
        public void init(final EndpointConfig config) {
            Recorder.recordInit(this, config);
        }
    }

    public static class StreamBinaryPayloadEncoder implements Encoder.BinaryStream<StreamBinaryPayload> {

        @Override
        public void encode(final StreamBinaryPayload object, final OutputStream out) throws IOException {
            out.write(("stream-binary:" + object.value).getBytes(UTF_8));
        }

        @Override
        public void init(final EndpointConfig config) {
            Recorder.recordInit(this, config);
        }
    }

    public static class StreamTextPayloadEncoder implements Encoder.TextStream<StreamTextPayload> {

        @Override
        public void encode(final StreamTextPayload object, final Writer out) throws IOException {
            out.write("stream-text:" + object.value);
        }

        @Override
        public void init(final EndpointConfig config) {
            Recorder.recordInit(this, config);
        }
    }

    public static class TextAndTextStreamEncoder
            implements Encoder.Text<TextOnlyVariantPayload>, Encoder.TextStream<StreamVariantPayload> {

        @Override
        public String encode(final TextOnlyVariantPayload object) {
            return "text:" + object.value;
        }

        @Override
        public void encode(final StreamVariantPayload object, final Writer out) throws IOException {
            out.write("stream:" + object.value);
        }
    }

    public static class NotAWebSocketEncoder implements Encoder {
    }

    public static class NoDefaultCtorTextEncoder implements Encoder.Text<TextPayload> {

        NoDefaultCtorTextEncoder(final String ignored) {
        }

        @Override
        public String encode(final TextPayload object) {
            return "ignored";
        }
    }

    public static class NoDefaultCtorBinaryEncoder implements Encoder.Binary<BinaryPayload> {

        NoDefaultCtorBinaryEncoder(final String ignored) {
        }

        @Override
        public ByteBuffer encode(final BinaryPayload object) {
            return ByteBuffer.allocate(0);
        }
    }

    public static class NoDefaultCtorBinaryStreamEncoder implements Encoder.BinaryStream<StreamBinaryPayload> {

        NoDefaultCtorBinaryStreamEncoder(final String ignored) {
        }

        @Override
        public void encode(final StreamBinaryPayload object, final OutputStream out) {
        }
    }

    public static class NoDefaultCtorTextStreamEncoder implements Encoder.TextStream<StreamTextPayload> {

        NoDefaultCtorTextStreamEncoder(final String ignored) {
        }

        @Override
        public void encode(final StreamTextPayload object, final Writer out) {
        }
    }
}
