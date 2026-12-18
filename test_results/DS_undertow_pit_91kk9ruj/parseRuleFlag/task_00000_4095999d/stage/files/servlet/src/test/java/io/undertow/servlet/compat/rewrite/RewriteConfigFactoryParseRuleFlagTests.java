/*
 * JBoss, Home of Professional Open Source.
 * Copyright 2026 Red Hat, Inc., and individual contributors
 * as indicated by the @author tags.
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

package io.undertow.servlet.compat.rewrite;

import static org.junit.jupiter.api.Assertions.assertAll;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.function.Function;
import java.util.stream.Stream;

import jakarta.servlet.http.HttpServletResponse;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.Arguments;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.MethodSource;
import org.junit.jupiter.params.provider.ValueSource;

/**
 * Tests for the rewrite-rule flag parser exposed through
 * {@link RewriteConfigFactory#parseRuleFlag(String, RewriteRule, String)}.
 */
class RewriteConfigFactoryParseRuleFlagTests {

    private static final String LINE = "RewriteRule ^old$ /new";

    private static RewriteRule parse(String flag) {
        RewriteRule rule = new RewriteRule();
        RewriteConfigFactory.parseRuleFlag(LINE, rule, flag);
        return rule;
    }

    private static IllegalArgumentException assertLineOnlyInvalidFlag(String flag) {
        IllegalArgumentException exception = assertThrows(IllegalArgumentException.class, () -> parse(flag));
        assertEquals("UT015018: Error reading rewrite flags in line " + LINE, exception.getMessage());
        return exception;
    }

    private static Stream<Arguments> simpleFlagAliases() {
        return Stream.of(
                Arguments.of("forbidden", "forbidden", (Function<RewriteRule, Boolean>) RewriteRule::isForbidden),
                Arguments.of("F", "forbidden", (Function<RewriteRule, Boolean>) RewriteRule::isForbidden),
                Arguments.of("gone", "gone", (Function<RewriteRule, Boolean>) RewriteRule::isGone),
                Arguments.of("G", "gone", (Function<RewriteRule, Boolean>) RewriteRule::isGone),
                Arguments.of("host", "host", (Function<RewriteRule, Boolean>) RewriteRule::isHost),
                Arguments.of("H", "host", (Function<RewriteRule, Boolean>) RewriteRule::isHost),
                Arguments.of("last", "last", (Function<RewriteRule, Boolean>) RewriteRule::isLast),
                Arguments.of("L", "last", (Function<RewriteRule, Boolean>) RewriteRule::isLast),
                Arguments.of("next", "next", (Function<RewriteRule, Boolean>) RewriteRule::isNext),
                Arguments.of("N", "next", (Function<RewriteRule, Boolean>) RewriteRule::isNext),
                Arguments.of("nocase", "nocase", (Function<RewriteRule, Boolean>) RewriteRule::isNocase),
                Arguments.of("NC", "nocase", (Function<RewriteRule, Boolean>) RewriteRule::isNocase),
                Arguments.of("noescape", "noescape", (Function<RewriteRule, Boolean>) RewriteRule::isNoescape),
                Arguments.of("NE", "noescape", (Function<RewriteRule, Boolean>) RewriteRule::isNoescape),
                Arguments.of("qsappend", "qsappend", (Function<RewriteRule, Boolean>) RewriteRule::isQsappend),
                Arguments.of("QSA", "qsappend", (Function<RewriteRule, Boolean>) RewriteRule::isQsappend));
    }

    @ParameterizedTest(name = "{0} enables {1}")
    @MethodSource("simpleFlagAliases")
    @DisplayName("long and short aliases enable the expected simple rule flag")
    void simpleAliasesEnableExpectedFlag(String flag, String expectedBehavior, Function<RewriteRule, Boolean> state) {
        RewriteRule rule = parse(flag);

        assertAll(
                () -> assertTrue(state.apply(rule), () -> flag + " should enable " + expectedBehavior),
                () -> assertFalse(rule.isChain(), "chain must not be enabled by " + flag),
                () -> assertFalse(rule.isCookie(), "cookie must not be enabled by " + flag),
                () -> assertFalse(rule.isEnv(), "env must not be enabled by " + flag),
                () -> assertFalse(rule.isRedirect(), "redirect must not be enabled by " + flag),
                () -> assertFalse(rule.isType(), "type must not be enabled by " + flag),
                () -> assertEquals(0, rule.getSkip(), "skip must not be changed by " + flag));
    }

    @ParameterizedTest(name = "{0} enables chaining")
    @ValueSource(strings = {"chain", "C"})
    @DisplayName("chain and C enable the chain flag")
    void chainAliasesEnableChain(String flag) {
        RewriteRule rule = parse(flag);

        assertAll(
                () -> assertTrue(rule.isChain()),
                () -> assertFalse(rule.isCookie()),
                () -> assertFalse(rule.isEnv()),
                () -> assertFalse(rule.isForbidden()));
    }

    @Test
    @DisplayName("full cookie flag parses every optional cookie attribute")
    void fullCookieFlagParsesAllAttributes() {
        RewriteRule rule = parse("cookie=sid:abc123:.example.com:120:/app:true:true");

        assertAll(
                () -> assertTrue(rule.isCookie()),
                () -> assertEquals("sid", rule.getCookieName()),
                () -> assertEquals("abc123", rule.getCookieValue()),
                () -> assertEquals(".example.com", rule.getCookieDomain()),
                () -> assertEquals(120, rule.getCookieLifetime()),
                () -> assertEquals("/app", rule.getCookiePath()),
                () -> assertTrue(rule.isCookieSecure()),
                () -> assertTrue(rule.isCookieHttpOnly()));
    }

    @ParameterizedTest(name = "{0} parses the required cookie attributes")
    @ValueSource(strings = {"cookie=session:token", "CO=session:token"})
    @DisplayName("both cookie prefixes parse required attributes and retain defaults for optional ones")
    void minimalCookieFlagUsesDefaults(String flag) {
        RewriteRule rule = parse(flag);

        assertAll(
                () -> assertTrue(rule.isCookie()),
                () -> assertEquals("session", rule.getCookieName()),
                () -> assertEquals("token", rule.getCookieValue()),
                () -> assertNull(rule.getCookieDomain()),
                () -> assertEquals(-1, rule.getCookieLifetime()),
                () -> assertNull(rule.getCookiePath()),
                () -> assertFalse(rule.isCookieSecure()),
                () -> assertFalse(rule.isCookieHttpOnly()));
    }

    @ParameterizedTest(name = "{0} sets secure={1} and httpOnly={2}")
    @CsvSource({
            "cookie=name:value:example.com:0:/path:false:false, false, false",
            "CO=name:value:example.com:0:/path:TRUE:yes, true, false"
    })
    @DisplayName("explicit cookie security attributes use boolean parsing")
    void explicitCookieSecurityAttributes(String flag, boolean secure, boolean httpOnly) {
        RewriteRule rule = parse(flag);

        assertAll(
                () -> assertEquals(secure, rule.isCookieSecure()),
                () -> assertEquals(httpOnly, rule.isCookieHttpOnly()));
    }

    @ParameterizedTest(name = "reject malformed cookie flag: {0}")
    @ValueSource(strings = {"cookie=name", "CO=name", "cookie=", "CO="})
    @DisplayName("cookie flags without name and value are rejected")
    void malformedCookieFlagIsRejected(String flag) {
        assertLineOnlyInvalidFlag(flag);
    }

    @Test
    @DisplayName("non-numeric cookie lifetime is reported as an invalid flag")
    void nonNumericCookieLifetimeIsRejected() {
        RewriteRule rule = new RewriteRule();

        IllegalArgumentException exception = assertThrows(IllegalArgumentException.class,
                () -> RewriteConfigFactory.parseRuleFlag(LINE, rule,
                        "cookie=name:value:example.com:not-a-number:/path"));
        assertEquals("UT015018: Error reading rewrite flags in line " + LINE, exception.getMessage());

        assertAll(
                () -> assertTrue(rule.isCookie(), "cookie parsing starts before the malformed lifetime is found"),
                () -> assertEquals("name", rule.getCookieName()),
                () -> assertEquals("value", rule.getCookieValue()),
                () -> assertEquals("example.com", rule.getCookieDomain()),
                () -> assertEquals(-1, rule.getCookieLifetime(), "the invalid lifetime must not be applied"));
    }

    @ParameterizedTest(name = "{0} splits at the first colon")
    @CsvSource(delimiter = '|', value = {
            "env=REQUEST_TARGET:value:with:colons|REQUEST_TARGET|value:with:colons",
            "E=REQUEST_TARGET:value:with:colons|REQUEST_TARGET|value:with:colons"
    })
    @DisplayName("env flags split only at the first colon so values may contain colons")
    void envFlagSplitsAtFirstColon(String flag, String expectedName, String expectedValue) {
        RewriteRule rule = parse(flag);

        assertAll(
                () -> assertTrue(rule.isEnv()),
                () -> assertEquals(1, rule.getEnvSize()),
                () -> assertEquals(expectedName, rule.getEnvName(0)),
                () -> assertEquals(expectedValue, rule.getEnvValue(0)));
    }

    @Test
    @DisplayName("multiple env flags accumulate in invocation order")
    void multipleEnvFlagsAccumulate() {
        RewriteRule rule = new RewriteRule();

        RewriteConfigFactory.parseRuleFlag(LINE, rule, "env=FIRST:one");
        RewriteConfigFactory.parseRuleFlag(LINE, rule, "E=SECOND:two");

        assertAll(
                () -> assertTrue(rule.isEnv()),
                () -> assertEquals(2, rule.getEnvSize()),
                () -> assertEquals("FIRST", rule.getEnvName(0)),
                () -> assertEquals("one", rule.getEnvValue(0)),
                () -> assertEquals("SECOND", rule.getEnvName(1)),
                () -> assertEquals("two", rule.getEnvValue(1)));
    }

    @ParameterizedTest(name = "reject malformed env flag: {0}")
    @ValueSource(strings = {"env=NO_COLON", "E=NO_COLON", "env=NAME:", "E=NAME:", "env="})
    @DisplayName("env flags without a non-empty name and value are rejected")
    void malformedEnvFlagIsRejected(String flag) {
        assertLineOnlyInvalidFlag(flag);
    }

    @ParameterizedTest(name = "{0} redirects with status {1}")
    @CsvSource({
            "redirect, 302",
            "R, 302",
            "redirect=301, 301",
            "R=307, 307"
    })
    @DisplayName("redirect flag aliases and explicit status codes are applied")
    void redirectAliasesAndCodes(String flag, int expectedCode) {
        RewriteRule rule = parse(flag);

        assertAll(
                () -> assertTrue(rule.isRedirect()),
                () -> assertEquals(expectedCode, rule.getRedirectCode()));
    }

    @Test
    @DisplayName("redirect without an explicit code uses HTTP 302")
    void redirectWithoutCodeUsesFoundStatus() {
        RewriteRule rule = parse("R");

        assertAll(
                () -> assertTrue(rule.isRedirect()),
                () -> assertEquals(HttpServletResponse.SC_FOUND, rule.getRedirectCode()));
    }

    @ParameterizedTest(name = "reject invalid redirect code: {0}")
    @ValueSource(strings = {"redirect=abc", "R="})
    @DisplayName("invalid redirect status codes propagate NumberFormatException")
    void invalidRedirectCodeIsRejected(String flag) {
        assertThrows(NumberFormatException.class, () -> parse(flag));
    }

    @ParameterizedTest(name = "{0} sets skip to {1}")
    @CsvSource({
            "skip=3, 3",
            "S=9, 9",
            "skip=-2, -2"
    })
    @DisplayName("skip flag aliases parse their numeric argument")
    void skipAliasesAndValues(String flag, int expectedSkip) {
        RewriteRule rule = parse(flag);

        assertEquals(expectedSkip, rule.getSkip());
    }

    @ParameterizedTest(name = "reject invalid skip value: {0}")
    @ValueSource(strings = {"skip=abc", "S="})
    @DisplayName("invalid skip values propagate NumberFormatException")
    void invalidSkipValueIsRejected(String flag) {
        assertThrows(NumberFormatException.class, () -> parse(flag));
    }

    @ParameterizedTest(name = "{0} sets type to {1}")
    @CsvSource({
            "type=text/plain, text/plain",
            "T=application/json, application/json"
    })
    @DisplayName("type flag aliases enable type and store their value")
    void typeAliasesAndValues(String flag, String expectedType) {
        RewriteRule rule = parse(flag);

        assertAll(
                () -> assertTrue(rule.isType()),
                () -> assertEquals(expectedType, rule.getTypeValue()));
    }

    @ParameterizedTest(name = "reject unknown rule flag: {0}")
    @ValueSource(strings = {"unknown", "proxy", "P", "Chain", ""})
    @DisplayName("unknown flags are rejected with the offending flag in the error message")
    void unknownFlagIsRejected(String flag) {
        IllegalArgumentException exception = assertThrows(IllegalArgumentException.class, () -> parse(flag));

        assertEquals("UT015017: Error reading rewrite flags in line " + LINE + " as " + flag,
                exception.getMessage());
    }
}
